"""Complete selected OSM dependencies from verified files at the same replication time."""

import datetime as dt
from pathlib import Path

import osmium

KINDS = ("n", "w", "r")
MAX_ADDITIONS = 20000
MAX_ROUNDS = 16


class IncompleteClosure(ValueError):
    def __init__(self, reason, unresolved):
        self.count = len(unresolved)
        self.examples = sorted(unresolved)[:500]
        super().__init__(f"{reason} ({self.count}): {self.examples[:30]}")


def references(obj, kind):
    if kind == "w":
        return (("n", node.ref) for node in obj.nodes)
    if kind == "r":
        return ((member.type, member.ref) for member in obj.members)
    return ()


def index(path):
    ids = set()
    refs = set()
    for obj in osmium.FileProcessor(path):
        kind = obj.type_str()
        key = (kind, obj.id)
        if key in ids or not obj.visible:
            raise ValueError(f"OSM_EXTRACT_OBJECT_CONFLICT: {key}")
        ids.add(key)
        refs.update(references(obj, kind))
    return ids, refs


def epoch(path):
    with osmium.io.Reader(str(path), osmium.osm.NOTHING) as reader:
        return reader.header().get("osmosis_replication_timestamp")


def materialize(obj, kind):
    children = tuple(references(obj, kind))
    tags = dict(obj.tags)
    metadata = dict(id=obj.id, timestamp=obj.timestamp, version=obj.version, visible=True)
    if kind == "n":
        if not obj.location.valid():
            raise ValueError(f"OSM_DEPENDENCY_NO_LOCATION: {obj.id}")
        coords = (obj.lon, obj.lat)
        data = osmium.osm.mutable.Node(location=coords, tags=tags, **metadata)
        signature = (obj.version, obj.timestamp, tags, coords)
    elif kind == "w":
        nodes = tuple(node.ref for node in obj.nodes)
        data = osmium.osm.mutable.Way(nodes=nodes, tags=tags, **metadata)
        signature = (obj.version, obj.timestamp, tags, nodes)
    else:
        members = tuple((member.type, member.ref, member.role) for member in obj.members)
        data = osmium.osm.mutable.Relation(members=members, tags=tags, **metadata)
        signature = (obj.version, obj.timestamp, tags, members)
    return data, children, signature


def geographic_selection(selected, output, spatial, required_relations):
    """Keep geographic roots and their dependencies without seeding train services."""
    relation_members = {}
    train_routes = set()
    for obj in osmium.FileProcessor(selected, osmium.osm.RELATION):
        relation_members[obj.id] = tuple(references(obj, "r"))
        if obj.tags.get("type") == "route" and obj.tags.get("route") == "train":
            train_routes.add(obj.id)
    relations = (relation_members.keys() - train_routes) | set(required_relations)
    ways, nodes = set(spatial["w"]), set(spatial["n"])
    remaining = list(relations)
    deps = {"r": relations, "w": ways, "n": nodes}
    while remaining:
        relation = remaining.pop()
        for kind, child in relation_members.get(relation, ()):
            if kind == "r" and child not in relations:
                remaining.append(child)
            deps[kind].add(child)
    excluded = sorted(train_routes - relations)
    if not excluded:
        return []
    for obj in osmium.FileProcessor(selected, osmium.osm.WAY).with_filter(osmium.filter.IdFilter(ways)):
        nodes.update(node.ref for node in obj.nodes)
    with osmium.SimpleWriter(str(output)) as writer:
        for obj in osmium.FileProcessor(selected):
            if obj.id in deps[obj.type_str()]:
                writer.add(obj)
    return excluded


def complete(selected, sources, expected_epoch, output):
    """Complete every edge or raise. Sources and selected bytes stay immutable."""
    selected, output = Path(selected), Path(output)
    cutoff = dt.datetime.fromisoformat(expected_epoch)
    if cutoff.utcoffset() != dt.timedelta(0):
        raise ValueError("OSM_DEPENDENCY_EPOCH")
    ids, refs = index(selected)
    additions = {}
    signatures = {}
    remaining_sources = iter(sources)
    available = []
    for _ in range(MAX_ROUNDS):
        pending = refs - ids - additions.keys()
        if not pending:
            break
        if len(pending) + len(additions) > MAX_ADDITIONS:
            raise IncompleteClosure("OSM_DEPENDENCY_OBJECT_LIMIT", pending)
        found = {}
        numeric = {ident for _, ident in pending | signatures.keys()}

        def read(source):
            stream = osmium.FileProcessor(source).with_filter(osmium.filter.IdFilter(numeric))
            for obj in stream:
                kind = obj.type_str()
                key = (kind, obj.id)
                if key not in pending and key not in signatures:
                    continue
                if not obj.visible:
                    raise ValueError(f"OSM_DEPENDENCY_DELETED: {key}")
                if obj.version <= 0 or obj.timestamp > cutoff:
                    raise ValueError(f"OSM_DEPENDENCY_VERSION_OR_EPOCH: {key}")
                data, children, signature = materialize(obj, kind)
                previous = signatures.get(key)
                if previous is None and key in found:
                    previous = found[key][2]
                if previous is not None and previous != signature:
                    raise ValueError(f"OSM_DEPENDENCY_VERSION_OR_PAYLOAD_CONFLICT: {key}")
                if key in pending:
                    found[key] = (data, children, signature)

        for source in available:
            read(source)
        while pending - found.keys():
            source = next(remaining_sources, None)
            if source is None:
                break
            if epoch(source) != expected_epoch:
                raise ValueError("OSM_DEPENDENCY_EPOCH")
            available.append(source)
            read(source)
        unresolved = pending - found.keys()
        if unresolved:
            raise IncompleteClosure("OSM_DEPENDENCY_ABSENT", unresolved)
        for key, (data, children, signature) in found.items():
            additions[key] = data
            signatures[key] = signature
            refs.update(children)
    unresolved = refs - ids - additions.keys()
    if unresolved:
        raise IncompleteClosure("OSM_DEPENDENCY_DEPTH_LIMIT", unresolved)
    if not additions:
        return []
    stage = output.with_name(output.name.removesuffix(".osm.pbf") + "-dependencies.osm.pbf")
    with osmium.SimpleWriter(str(stage)) as writer:
        for key in sorted(additions, key=lambda key: (KINDS.index(key[0]), key[1])):
            writer.add(additions[key])
    reader = osmium.MergeInputReader()
    reader.add_file(str(selected))
    reader.add_file(str(stage))
    with osmium.SimpleWriter(str(output)) as writer:
        reader.apply(writer, simplify=False)
    actual_ids, actual_refs = index(output)
    if actual_ids != ids | additions.keys() or actual_refs - actual_ids:
        raise ValueError("OSM_DEPENDENCY_OUTPUT_CLOSURE")
    return sorted(additions)

"""One-off December extract reproduction. Reads only public source and capsule."""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cloud
import osmium
from auto1_sources import ORIGIN, network_fetch

s = cloud.s
root = Path(sys.argv[1]).resolve()
root.mkdir()
url = ORIGIN + "ukraine-261202.osm.pbf"
_, headers, _ = network_fetch(url, "HEAD", 0)
_, _, checksum = network_fetch(url + ".md5", "GET", 4096)
snapshot = root / "dated.osm.pbf"
source = dict(url=url, date="2026-12-02", md5=checksum.decode().split()[0],
              bytes=int(headers["content-length"]))
source_sha = cloud.acquire(source, snapshot)
with osmium.io.Reader(str(snapshot), osmium.osm.NOTHING) as reader:
    epoch = reader.header().get("osmosis_replication_timestamp")
if epoch != "2026-12-01T20:58:13Z":
    raise ValueError(f"DECEMBER_INPUT_EPOCH: {epoch}")
cloud.header_gate(snapshot, source)

sys.path.insert(0, str(s.TOOLS))
from portable_supplement import unpack
capsule = s.config("osm261019.json")["capsules"][1]
archive = root / capsule["name"]
s.fetch(capsule["url"], archive, capsule["bytes"], capsule["sha256"])
unpack(archive, capsule["sha256"], root / "supplement")
sys.path.insert(0, str(s.SOURCE / "taxihelper2_workspace/tools/geo2"))
import common
common.OUT = root / "extract"
common.OUT.mkdir()
common.SOURCE = snapshot
import extract
extract.run()

def osm_id(kind, ident):
    return f"OSM:{kind}:{ident}"

ids = set()
edges = []
for obj in osmium.FileProcessor(common.OUT / "selected.osm.pbf"):
    kind = obj.type_str()
    parent = osm_id(kind, obj.id)
    ids.add(parent)
    if kind == "w":
        edges.extend((parent, osm_id("n", node.ref), "") for node in obj.nodes)
    elif kind == "r":
        edges.extend((parent, osm_id(m.type, m.ref), m.role) for m in obj.members)

def missing():
    return sorted((p,c,r) for p,c,r in edges if c not in ids)

before = missing()
print("Before Supplement:", len(before), before[:25], flush=True)
types = {"node": "n", "way": "w", "relation": "r"}
for record in s.read(root / "supplement/FETCH.json"):
    path = root / "supplement" / f"{record.get('type', 'relation')}-{record['id']}-full.osm"
    if s.sha(path) != record["sha256"]:
        raise ValueError("SUPPLEMENT_HASH")
    for element in ET.parse(path).getroot():
        if element.tag not in types:
            continue
        parent = osm_id(types[element.tag], element.get("id"))
        if parent in ids:
            continue
        ids.add(parent)
        edges.extend((parent, osm_id("n", n.get("ref")), "") for n in element.findall("nd"))
        edges.extend((parent, osm_id(types[m.get("type")], m.get("ref")), m.get("role", "")) for m in element.findall("member"))

after = missing()
print("After Supplement:", len(after), after[:25], flush=True)
evidence = dict(epoch=epoch,source_sha256=source_sha,before=before,after=after)
cloud.save(root / "CLOSURE-EVIDENCE.json",evidence)
requested = {child for _,child,_ in after}
present = set()
if requested:
    numeric_ids = {int(child.rsplit(":", 1)[1]) for child in requested}
    for obj in osmium.FileProcessor(snapshot).with_filter(osmium.filter.IdFilter(numeric_ids)):
        key = osm_id(obj.type_str(), obj.id)
        if key in requested:
            present.add(key)
evidence.update(present_in_ukraine=sorted(present), absent_in_ukraine=sorted(requested-present))
cloud.save(root / "CLOSURE-EVIDENCE.json",evidence)
print("Absent in dated country extract:",sorted(requested-present),flush=True)

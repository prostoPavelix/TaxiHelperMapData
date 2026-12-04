import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import osmium

from epoch_closure import complete, geographic_selection, index


class EpochClosureTest(unittest.TestCase):
    timestamp = "2026-12-01T20:58:13Z"

    def fixture(self, root, name, objects, epoch=None):
        header = osmium.io.Header()
        header.set("osmosis_replication_timestamp", epoch or self.timestamp)
        path = root / (name + ".osm.pbf")
        with osmium.SimpleWriter(str(path), header=header) as writer:
            for obj in objects:
                writer.add(obj)
        return path

    def build(self, root, alternate_epoch=None, alternate_version=None, leaves=True):
        mutable = osmium.osm.mutable
        info = {"version": 1, "timestamp": self.timestamp}
        selected = self.fixture(root, "selected", [
            mutable.Node(id=1, location=(25.3, 50.7), tags={"name": "local"}, **info),
            mutable.Relation(id=11, members=[("r", 12, "nested")], **info),
        ])
        objects = []
        if leaves and not alternate_version:
            objects.append(mutable.Node(id=2, location=(25.4, 50.8), **info))
        objects += [
            mutable.Way(id=21, nodes=[1, 2], tags={"waterway": "river"}, **info),
            mutable.Relation(id=12, members=[("w", 21, "main")], **info),
        ]
        provider = self.fixture(root, "provider", objects, alternate_epoch)
        providers = [provider]
        if alternate_version:
            providers.append(self.fixture(root, "conflict", [
                mutable.Node(id=2, location=(25.4, 50.8), **info),
                mutable.Relation(id=12, members=[("w", 22, "main")],
                                 version=alternate_version, timestamp=self.timestamp),
            ]))
        return selected, providers

    def test_nested_relation_way_and_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            selected, providers = self.build(root)
            out = root / "closed.osm.pbf"
            self.assertEqual([("n", 2), ("r", 12), ("w", 21)],
                             complete(selected, providers, self.timestamp, out))
            ids, refs = index(out)
            self.assertEqual(set(), refs - ids)
            saved = {}
            for obj in osmium.FileProcessor(out):
                if obj.type_str() == "r":
                    saved[obj.id] = [(m.type, m.ref, m.role) for m in obj.members]
            self.assertEqual({11: [("r", 12, "nested")], 12: [("w", 21, "main")]}, saved)

    def test_seals_closed_extract_as_compiler_input(self):
        import cloud
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate = root / "candidate"
            candidate.mkdir()
            selected, providers = self.build(candidate)
            selected.rename(candidate / "selected.osm.pbf")
            selected = candidate / "selected.osm.pbf"
            initial = cloud.s.sha(selected)
            cloud.save(candidate / "EXTRACTION.json", {
                "header": {"osmosis_replication_timestamp": self.timestamp},
                "extract_sha256": initial, "source_sha256": "a"*64, "root_settlements": [],
            })
            cloud.save(candidate / "CONFIG.json", {"pins": []})
            cloud.save(candidate / "SELECTION_IDS_PRIVATE.json", {"w": [], "n": [1]})
            with patch("cloud.epoch_sources", return_value=iter(providers)):
                proof_sha = cloud.close_epoch(root, selected, {})
            proof = cloud.s.read(candidate / "EPOCH_CLOSURE_RECEIPT.json")
            pins = {pin["role"]: pin["sha256"] for pin in cloud.s.read(candidate / "CONFIG.json")["pins"]}
            self.assertEqual(initial, proof["selected_sha256"])
            self.assertEqual(3, proof["added_count"])
            self.assertEqual(0, proof["missing_after"])
            self.assertEqual(proof_sha, pins["same_epoch_closure"])
            self.assertEqual(cloud.s.sha(selected), pins["same_epoch_closed_extract"])

    def test_excludes_only_train_service_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mutable = osmium.osm.mutable
            info = {"version": 1, "timestamp": self.timestamp}
            service = {"type": "route", "route": "train"}
            selected = self.fixture(root, "selected", [
                mutable.Node(id=1, location=(25.3, 50.7), tags={"railway": "station"}, **info),
                mutable.Way(id=3, nodes=[1], tags={"railway": "rail"}, **info),
                mutable.Relation(id=11, members=[("w", 3, ""), ("w", 99, "")], tags=service, **info),
                mutable.Relation(id=12, members=[("w", 3, "")], tags=service, **info),
                mutable.Relation(id=13, members=[("r", 12, "")], tags={"type": "site"}, **info),
            ])
            out = root / "scoped.osm.pbf"
            self.assertEqual([11], geographic_selection(selected, out, {"n": [], "w": [3]}, []))
            ids, refs = index(out)
            self.assertEqual({("n", 1), ("w", 3), ("r", 12), ("r", 13)}, ids)
            self.assertEqual(set(), refs - ids)

    def test_rejects_versions_epochs_and_missing_leaves(self):
        for opts, reason in [
            ({"alternate_version": 2}, "OSM_DEPENDENCY_VERSION_OR_PAYLOAD_CONFLICT"),
            ({"alternate_epoch": "2026-12-02T20:00:00Z"}, "OSM_DEPENDENCY_EPOCH"),
            ({"leaves": False}, "OSM_DEPENDENCY_ABSENT"),
        ]:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                selected, providers = self.build(root, **opts)
                out = root / "closed.osm.pbf"
                with self.assertRaisesRegex(ValueError, reason):
                    complete(selected, providers, self.timestamp, out)
                self.assertFalse(out.exists())

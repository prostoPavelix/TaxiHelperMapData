import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

class RoadStorage(unittest.TestCase):
    def test_pair(self):
        import road93
        self.assertEqual(len(road93.rings()),45)
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'side.db'
            pair=(b'a'*262145,b'b'*258208)
            receipt=road93.attach(file,pair)
            with sqlite3.connect(file) as db:
                self.assertEqual(db.execute('select max(length(data)) from road93_parts').fetchone()[0],131072)
                self.assertEqual(db.execute('select * from road93_meta').fetchone(),
                    (hashlib.sha256(pair[0]).hexdigest(),receipt['anchors'],262145,258208))
            db.close()

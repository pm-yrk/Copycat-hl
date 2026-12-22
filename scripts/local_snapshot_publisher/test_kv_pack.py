import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import publish_copycat_kv as kv


class PackTests(unittest.TestCase):
    def test_roundtrip_and_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = 1797959860
            for key, field in kv.FILES.items():
                path = root / key
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(json.dumps({field: int(now * 1000), "label": "£"}, ensure_ascii=False).encode())
                kv.os.utime(path, (now, now))
            db = sqlite3.connect(":memory:")
            with patch.dict(kv.os.environ, {"COPYCAT_KV_"+k: "test" for k in ("ACCOUNT_ID","NAMESPACE_ID","API_TOKEN")}), \
                    patch.object(kv.time, "time", return_value=now), \
                    patch.object(kv, "urlopen", return_value=io.BytesIO(b'{"success":true}')) as put:
                self.assertEqual(kv.upload(root, db), 0)
                self.assertEqual(kv.upload(root, db), 0)
                put.assert_called_once()
                request = put.call_args[0][0]
                header, data = request.data.split(bytes([10]), 1)
                directory = json.loads(header)
                self.assertEqual(set(directory), set(kv.FILES))
                for key, (offset, size) in directory.items():
                    self.assertEqual(data[offset:offset+size], (root / key).read_bytes())
            self.assertFalse(kv.reserve(db, kv.PACK, "new", now+119, 120))
            db.execute("update budget set attempts=850")
            db.commit()
            self.assertFalse(kv.reserve(db, kv.PACK, "new", now+120, 120))
            self.assertTrue(kv.reserve(db, kv.PACK, "new", now+86400, 120))
            db.close()
            (root / "api/status.json").write_text('{"updated_at_ms":1}')
            kv.os.utime(root / "api/status.json", (now, now))
            self.assertNotIn("api/status.json", kv.pack_files(root, now)[1])


if __name__ == "__main__":
    unittest.main()

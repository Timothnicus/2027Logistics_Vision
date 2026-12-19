import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from config import settings
from web.preview import Handler


class TestSettings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "settings.json"
        path.write_bytes(settings.FILE.read_bytes())
        swap = patch.object(settings, "FILE", path)
        swap.start()
        self.addCleanup(swap.stop)

    def test_roundtrip(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                before = settings.load()
                before["other_module"] = {"test": [1, 2]}
                settings.FILE.write_text(json.dumps(before))
                for key in settings.COLORS:
                    entry = before["material"]["hsv"][key]
                    body = {"color":key, "lower":[172,50,60], "upper":[8,255,235], "previous":entry}
                    req = Request(url+"/hsv/save", json.dumps(body).encode(), {"X-HSV":"1"})
                    with urlopen(req) as response:
                        updated = json.load(response)
                    self.assertTrue(updated["calibrated"])
                    before["material"]["hsv"][key] = updated
                    self.assertEqual(settings.load(), before)
                with urlopen(url+"/C100_HSV.md") as response:
                    self.assertIn("浅蓝色", response.read().decode())
                with self.assertRaises(HTTPError) as error:
                    urlopen(req)
                self.assertEqual(error.exception.code,409)
                error.exception.close()
            finally:
                server.shutdown()

    def test_invalid(self):
        original = settings.FILE.read_bytes()
        for lo in ([180,0,0],[0,260,0],[2,3,4],[False,0,0]):
            with self.assertRaises(ValueError):
                settings.save("red", lo, [10,1,255], settings.load()["material"]["hsv"]["red"])
            self.assertEqual(original, settings.FILE.read_bytes())

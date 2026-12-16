"""パネルの画面（/ui）を、メニューバーのパネルが古いまま覚えないようにする。

    python -m unittest tests.test_panel_cache
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from fastapi.testclient import TestClient
except ImportError:  # fastapi が入っていない環境では飛ばす
    TestClient = None


@unittest.skipIf(TestClient is None, "fastapi が入っていない")
class PanelNoCacheTest(unittest.TestCase):
    def test_ui_files_are_not_cached(self):
        from fastapi import FastAPI
        from core.api.server import NoCacheStaticFiles

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<p>hi</p>", encoding="utf-8")
            (Path(d) / "main.js").write_text("console.log(1)", encoding="utf-8")
            app = FastAPI()
            app.mount("/ui", NoCacheStaticFiles(directory=d, html=True), name="ui")
            client = TestClient(app)
            for path in ("/ui/", "/ui/main.js"):
                r = client.get(path)
                self.assertEqual(r.status_code, 200, path)
                self.assertEqual(r.headers.get("cache-control"), "no-store", path)


if __name__ == "__main__":
    unittest.main()

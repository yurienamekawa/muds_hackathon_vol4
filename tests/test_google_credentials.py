"""Google のログイン用ファイルをどこから読むか（.app に中に入れたもの・自分で置いたもの）。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = (
    "import sys; sys.frozen = True; sys._MEIPASS = sys.argv[1]\n"
    "from core import config; print(config.CLASSROOM_CREDENTIALS_PATH)\n"
)


def resolved(bundle: Path, data: Path) -> Path:
    env = {**os.environ, "FATIGUE_DATA_DIR": str(data)}
    out = subprocess.run([sys.executable, "-c", CODE, str(bundle)], cwd=ROOT, env=env,
                         capture_output=True, text=True, check=True)
    return Path(out.stdout.strip())


class GoogleCredentialsPathTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bundle = Path(tmp.name) / "Resources"
        self.data = Path(tmp.name) / "data"
        self.bundle.mkdir()
        self.data.mkdir()

    def test_uses_bundled_file_when_user_has_none(self):
        (self.bundle / "credentials.json").write_text("{}")
        self.assertEqual(resolved(self.bundle, self.data), self.bundle / "credentials.json")

    def test_user_file_wins(self):
        (self.bundle / "credentials.json").write_text("{}")
        (self.data / "credentials.json").write_text("{}")
        self.assertEqual(resolved(self.bundle, self.data), self.data / "credentials.json")

    def test_neither_points_to_user_dir(self):
        self.assertEqual(resolved(self.bundle, self.data), self.data / "credentials.json")


if __name__ == "__main__":
    unittest.main()

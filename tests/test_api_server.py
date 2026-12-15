import socket
import tempfile
import unittest
from pathlib import Path

from core.api.server import ApiServer
from core.storage.db import Database


class ApiServerTest(unittest.TestCase):
    def test_port_conflict_skips_api_without_error(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            db = Database(user_id="test", path=Path(tmp) / "test.db")
            server = ApiServer(db, port=port)
            try:
                with self.assertLogs("core.api.server", level="INFO") as captured:
                    server.start()
                self.assertIn("API のポート", "\n".join(captured.output))
                self.assertNotIn("ERROR", "\n".join(captured.output))
                self.assertEqual([thread.name for thread in server._threads], ["pipeline"])
            finally:
                server.stop()
                db.close()


if __name__ == "__main__":
    unittest.main()
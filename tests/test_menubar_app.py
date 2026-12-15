import unittest
from urllib.request import urlopen

from menubar.app import DemoPanelServer


class DemoPanelServerTest(unittest.TestCase):
    def test_serves_mock_panel_and_local_chart_asset(self):
        server = DemoPanelServer()
        try:
            with urlopen(server.url) as response:
                page = response.read().decode("utf-8")
            self.assertIn('src="vendor/chart.umd.js"', page)

            with urlopen(server.url.replace("/?mock=1", "/vendor/chart.umd.js")) as response:
                self.assertEqual(response.status, 200)
                asset = response.read()
            self.assertIn(b"Chart", asset[:512])
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
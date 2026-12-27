import json
import os
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch

from usiar.api import create_server


class ApiSecurityTests(unittest.TestCase):
    def test_health_endpoint_over_loopback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            server = create_server("127.0.0.1", 0, tmp + "/db.sqlite3")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/health"
                with urllib.request.urlopen(url, timeout=3) as response:
                    value = json.loads(response.read())
                self.assertEqual(value["status"], "ok")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_non_loopback_requires_token(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                create_server("0.0.0.0", 0, tmp + "/db.sqlite3")

    def test_loopback_can_bind_without_token(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            server = create_server("127.0.0.1", 0, tmp + "/db.sqlite3")
            try:
                self.assertEqual(server.server_address[0], "127.0.0.1")
            finally:
                server.server_close()


if __name__ == "__main__":
    unittest.main()

"""What the run's log lines hide."""

import logging
import tempfile
import unittest
from pathlib import Path

from live import logs


class LogsTest(unittest.TestCase):
    def test_a_login_token_is_never_written(self):
        token = "eyJhbGciOiJSUzI1NiJ9.eyJjbGllbnQiOiJ4In0.c2ln-bmF0_dXJl"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "console.log"
            stop = logs.record(path)
            try:
                logging.getLogger("NubraDataSocket").error("failed: 502, url='wss://api.nubra.io/ws?token=%s'", token)
                try:
                    raise ConnectionError(f"url='wss://x/ws?token={token}'")
                except ConnectionError:
                    logging.getLogger("run").exception("the run crashed")
            finally:
                stop()
            text = path.read_text()
        self.assertNotIn("eyJ", text)
        self.assertIn("NubraDataSocket: failed: 502, url='wss://api.nubra.io/ws?token=<token>'", text)
        self.assertIn("ConnectionError: url='wss://x/ws?token=<token>'", text)

    def test_a_new_https_connection_is_said_and_other_http_chatter_is_not(self):
        logs.setup()
        pool = logging.getLogger("urllib3.connectionpool")
        with self.assertLogs(pool, logging.DEBUG) as said:
            pool.debug("Starting new HTTPS connection (%d): %s:%s", 2, "api.nubra.io", "443")
            pool.debug("Resetting dropped connection: %s", "api.nubra.io")
            pool.debug('%s://%s:%s "%s %s %s" %s %s', "https", "api.nubra.io", 443, "GET", "/orders", "HTTP/1.1", 200, 9)
        self.assertEqual([record.getMessage() for record in said.records],
                         ["Starting new HTTPS connection (2): api.nubra.io:443",
                          "Resetting dropped connection: api.nubra.io"])


if __name__ == "__main__":
    unittest.main()

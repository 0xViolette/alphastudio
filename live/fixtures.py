"""What the live tests share."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from live import runs
from market import store


class RunsTestCase(unittest.TestCase):
    """Runs, the market store and the cache in a temporary folder, so a test never writes to the real ones."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for module, name in ((runs, "RUNS"), (runs, "CACHE"), (store, "ROOT")):
            patcher = mock.patch.object(module, name, self.root / name.lower())
            patcher.start()
            self.addCleanup(patcher.stop)

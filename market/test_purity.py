"""`market/` is a pure data layer: nothing from `live/`, no clock, threads or sockets."""

import ast
import unittest
from pathlib import Path

FORBIDDEN = {"live", "time", "threading", "socket", "subprocess", "asyncio"}


class PurityTest(unittest.TestCase):
    def test_imports(self):
        for path in Path(__file__).parent.glob("*.py"):
            if path.name.startswith("test_"):
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                         else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                for name in names:
                    self.assertNotIn(name.split(".")[0], FORBIDDEN, f"{path.name} imports {name}")

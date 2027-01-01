"""Regression checks for action discovery on read-only packaged installs."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.action_loader import discover_actions


class ActionDiscoveryPermissionTests(unittest.TestCase):
    def test_unwritable_actions_directory_does_not_abort_startup(self):
        with tempfile.TemporaryDirectory() as temp:
            actions = Path(temp) / "missing-actions"
            messages = []
            with patch.object(Path, "mkdir",
                              side_effect=PermissionError("read-only install")):
                registry = discover_actions(actions, logger=messages.append)

            self.assertEqual(registry.names(), set())
            self.assertIn("PermissionError", messages[0])
            self.assertIn("read-only install", messages[0])

    def test_unreadable_actions_directory_does_not_abort_startup(self):
        with tempfile.TemporaryDirectory() as temp:
            actions = Path(temp) / "actions"
            actions.mkdir()
            messages = []
            with patch.object(Path, "glob",
                              side_effect=PermissionError("access denied")):
                registry = discover_actions(actions, logger=messages.append)

            self.assertEqual(registry.names(), set())
            self.assertIn("PermissionError", messages[0])
            self.assertIn("access denied", messages[0])


if __name__ == "__main__":
    unittest.main()

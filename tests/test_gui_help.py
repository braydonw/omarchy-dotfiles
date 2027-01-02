"""GUI tests for the in-panel Help view."""

import unittest

from support.qml import QmlCase


class HelpGuiTests(QmlCase):
    def test_help_content_keys_and_return_paths(self):
        self.run_qml("tst_help.qml", timeout=90)


if __name__ == "__main__":
    unittest.main()

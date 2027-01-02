"""GUI tests for the History tab and for browsing a checkpoint's files."""

import unittest

from support.qml import QmlCase


class HistoryGuiTests(QmlCase):
    def test_history_view_and_checkpoint_browsing(self):
        self.run_qml("tst_history.qml", timeout=90)


if __name__ == "__main__":
    unittest.main()

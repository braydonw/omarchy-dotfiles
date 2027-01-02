"""GUI tests for the Files tab: Changed, Tracked, Untracked, and Ignored."""

import unittest

from support.qml import QmlCase


class FilesTests(QmlCase):
    def test_files(self):
        self.run_qml("tst_files.qml")


if __name__ == "__main__":
    unittest.main()

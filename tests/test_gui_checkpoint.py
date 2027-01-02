"""GUI tests for checkpoint review, grouped checkpoints, and the files in a saved checkpoint."""

import unittest

from support.qml import QmlCase


class CheckpointTests(QmlCase):
    def test_checkpoint(self):
        self.run_qml("tst_checkpoint.qml")


if __name__ == "__main__":
    unittest.main()

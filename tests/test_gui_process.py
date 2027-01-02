"""GUI tests for components/BoundedProcess.qml, the worker behind every panel request."""

import unittest

from support.qml import QmlCase


class BoundedProcessTests(QmlCase):
    def test_bounded_process(self):
        self.run_qml("tst_bounded_process.qml")


if __name__ == "__main__":
    unittest.main()

"""GUI tests for components/Field.qml: clipboard paste, capacity limits, and the clear button."""

import unittest

from support.qml import QmlCase


class FieldTests(QmlCase):
    def test_field(self):
        self.run_qml("tst_field.qml")


if __name__ == "__main__":
    unittest.main()

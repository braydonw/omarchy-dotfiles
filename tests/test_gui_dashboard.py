"""GUI tests for Dashboard.qml: workers, errors, confirmations, focus, navigation, and cursor recovery."""

import unittest

from support.qml import QmlCase


class DashboardTests(QmlCase):
    def test_dashboard(self):
        self.run_qml("tst_dashboard.qml")


if __name__ == "__main__":
    unittest.main()

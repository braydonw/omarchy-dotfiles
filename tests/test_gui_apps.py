"""GUI tests for the Apps and Extras tabs, their rows, and their details."""

import unittest

from support.qml import QmlCase


class AppsGuiTests(QmlCase):
    def test_apps_and_extras_lists_details_and_actions(self):
        self.run_qml("tst_apps.qml", timeout=90)


if __name__ == "__main__":
    unittest.main()

"""GUI tests for every group, row, and action in the Settings tab."""

import unittest

from support.qml import QmlCase


class SettingsGuiTests(QmlCase):
    def test_settings_groups_rows_and_actions(self):
        self.run_qml("tst_settings.qml", timeout=90)


if __name__ == "__main__":
    unittest.main()

"""GUI tests for saving launchers and choosing their icons."""

import unittest
from unittest import mock

from support import qml
from support.images import make_png
from support.qml import QmlCase

# Real images, so a preview that loads is told apart from one that does not.
PREVIEWS = (
    ".local/share/icons/hicolor/256x256/apps/demo.png",
    ".local/state/omarchy/current/icons/demo.png",
    "system/web-browser.png",
    "system/utilities-terminal.png",
)
ICON_PATH_STUB = """
  readonly property var iconLookups: []
  property var iconPaths: ({})
  function iconPath(name, check) {
    // Changed in place, because the preview binding that calls this would otherwise depend on it.
    iconLookups.push([name, check])
    return iconPaths[name] || ""
  }
"""


def stage_with_icon_lookup(qml_dir, stage=qml.stage_qml_env):
    """Add previews and Quickshell's icon theme lookup to the staged copies of the stubs."""
    stage(qml_dir)
    stub = qml_dir / "Quickshell/Quickshell.qml"
    head, marker, tail = stub.read_text(encoding="utf-8").partition("QtObject {\n")
    assert marker, "the Quickshell stub changed shape"
    stub.write_text(head + marker + ICON_PATH_STUB + tail, encoding="utf-8")
    for rel in PREVIEWS:
        (qml_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        (qml_dir / rel).write_bytes(make_png())
    return qml_dir


class LauncherGuiTests(QmlCase):
    def test_launcher_adoption_and_icon_changes(self):
        with mock.patch.object(qml, "stage_qml_env", stage_with_icon_lookup):
            self.run_qml("tst_launchers.qml", timeout=90)


if __name__ == "__main__":
    unittest.main()

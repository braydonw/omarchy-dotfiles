"""GUI tests for the Omasync.qml bar widget, its status checks, and the status file watcher."""

import os
import shutil
import signal
import subprocess
import time
import unittest

from support.qml import QmlCase
from support.sandbox import headless_qt_env


class BarWidgetTests(QmlCase):
    def test_bar_widget(self):
        self.run_qml("tst_bar_widget.qml")

    @unittest.skipUnless(shutil.which("quickshell"), "quickshell is needed for the real FileView check")
    def test_real_quickshell_file_view_sees_an_atomic_replacement_without_preload(self):
        target = self.base / "status.json"
        target.write_text('{"files":[]}\n')
        qml = self.base / "shell.qml"
        qml.write_text(
            f"""import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {{
  FileView {{
    path: {str(target)!r}
    preload: false
    watchChanges: true
    printErrors: false
    onFileChanged: {{
      console.log('QS_FILEVIEW_ATOMIC_OK')
      Qt.quit()
    }}
  }}
  Timer {{
    interval: 2500; running: true
    onTriggered: {{ console.log('QS_FILEVIEW_TIMEOUT'); Qt.quit() }}
  }}
}}
"""
        )
        runtime_dir = self.base / "runtime"
        runtime_dir.mkdir(mode=0o700)
        proc = subprocess.Popen(
            ["quickshell", "-n", "-p", str(qml)],
            env=headless_qt_env(self.home, runtime_dir=runtime_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            time.sleep(0.4)
            replacement = self.base / "status.json.tmp"
            replacement.write_text('{"files":[{"name":".config/x"}]}\n')
            os.replace(replacement, target)
            out, _ = proc.communicate(timeout=8)
        finally:
            # Quickshell can leave helpers behind, so end its whole process group.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if proc.stdout is not None and not proc.stdout.closed:
                proc.stdout.close()
            if proc.poll() is None:
                proc.wait(timeout=2)
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("QS_FILEVIEW_ATOMIC_OK", out)


if __name__ == "__main__":
    unittest.main()

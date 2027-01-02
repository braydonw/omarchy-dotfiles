"""Process limits, symlink-safe file access, locking, backups, and text cleaning in lib/common.py."""

import errno
import json
import os
import signal
import stat
import subprocess
import sys
import time
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from support.paths import LIB
from support.sandbox import SandboxCase

sys.path.insert(0, str(LIB))
import common


class CommonCase(SandboxCase):
    """Points the library at the disposable home, so these tests can call it directly."""

    def setUp(self):
        super().setUp()
        self.state = self.home / ".local/state/omasync"
        self.local = self.home / ".config/omasync/local.toml"
        paths = patch.multiple(
            common, HOME=self.home, STATE=self.state, LOCAL=self.local, OM=self.base / "omarchy"
        )
        paths.start()
        self.addCleanup(paths.stop)

    def mode(self, path):
        return stat.S_IMODE(path.lstat().st_mode)


class RunTests(CommonCase):
    def run_py(self, code, **options):
        options.setdefault("cwd", self.base)
        return common.run(sys.executable, "-S", "-c", "import os, sys, time\n" + code, **options)

    def test_output_forms(self):
        code = "print('héllo'); print('second'); sys.stderr.write('note')"
        self.assertEqual(self.run_py(code), "héllo\nsecond")
        self.assertEqual(self.run_py(code, raw=True), "héllo\nsecond\n".encode())
        result = self.run_py(code, return_result=True)
        self.assertEqual((result.returncode, result.stderr), (0, b"note"))
        self.assertFalse(result.truncated_stdout or result.truncated_stderr)
        self.assertEqual(self.run_py("sys.stdout.buffer.write(b'caf\\xe9')"), "caf\ufffd")

    def test_input_forms(self):
        echo = "sys.stdout.write(repr(sys.stdin.read()))"
        self.assertEqual(self.run_py(echo), "''")
        self.assertEqual(self.run_py(echo, data=b""), "''")
        self.assertEqual(self.run_py(echo, data="text"), "'text'")
        size = self.run_py("print(len(sys.stdin.read()))", data=b"x" * 1_000_000)
        self.assertEqual(size, "1000000")
        # A program that never reads its input must not block or fail the call.
        self.assertEqual(self.run_py("print('done')", data=b"x" * 1_000_000), "done")

    def test_environment_is_added_to_or_replaced(self):
        code = "print(os.environ.get('OMASYNC_A'), os.environ.get('OMASYNC_B'))"
        with patch.dict(os.environ, {"OMASYNC_A": "inherited"}):
            self.assertEqual(self.run_py(code, env={"OMASYNC_B": "added"}), "inherited added")
            replaced = self.run_py(code, env={"OMASYNC_B": "only"}, replace_env=True)
            self.assertEqual(replaced, "None only")

    def test_output_over_the_limit_stops_the_program(self):
        for stream, limit in (("stdout", "max_stdout"), ("stderr", "max_stderr")):
            with self.subTest(stream=stream):
                started = time.monotonic()
                with self.assertRaisesRegex(ValueError, "output exceeded limit"):
                    self.run_py(
                        f"sys.{stream}.write('x' * 5000); sys.{stream}.flush(); time.sleep(60)",
                        **{limit: 1000},
                    )
                self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(self.run_py("sys.stdout.write('x' * 1000)", max_stdout=1000), "x" * 1000)

    def test_truncation_keeps_the_start_of_the_output(self):
        started = time.monotonic()
        result = self.run_py(
            "sys.stdout.write('a' * 5000); sys.stdout.flush(); time.sleep(60)",
            max_stdout=1000,
            allow_truncation=True,
            return_result=True,
        )
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((result.returncode, result.stdout), (0, b"a" * 1000))
        self.assertTrue(result.truncated_stdout)
        self.assertFalse(result.truncated_stderr)
        # Long diagnostics are shortened without ending the program.
        result = self.run_py(
            "sys.stderr.write('e' * 5000); sys.stderr.flush(); print('finished')",
            max_stderr=1000,
            allow_truncation=True,
            return_result=True,
        )
        self.assertEqual((result.stdout, result.stderr), (b"finished\n", b"e" * 1000))
        self.assertTrue(result.truncated_stderr)
        self.assertFalse(result.truncated_stdout)

    def test_timeout_stops_the_whole_process_group(self):
        pid_file = self.base / "child.pid"
        with self.assertRaises(subprocess.TimeoutExpired):
            common.run("sh", "-c", f"sleep 60 & echo $! > '{pid_file}'; wait", cwd=self.base, timeout=1)
        status = Path("/proc") / pid_file.read_text().strip() / "stat"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if status.read_text().rpartition(")")[2].split()[0] == "Z":
                    break
            except (FileNotFoundError, ProcessLookupError):
                break
            time.sleep(0.02)
        else:
            self.fail("the background child kept running")

    def test_timeout_applies_after_the_output_closes(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_py("os.close(1); os.close(2); time.sleep(60)", timeout=1)

    def test_failures_report_the_programs_message(self):
        for options in ({}, {"return_result": True}):
            with self.subTest(options=options):
                for code, message in (
                    ("sys.stderr.write('went wrong'); sys.exit(2)", "^went wrong$"),
                    ("print('only stdout'); sys.exit(2)", "^only stdout$"),
                    ("sys.exit(7)", "exited with 7$"),
                    ("sys.stderr.write('e' * 9000); sys.exit(1)", "^e{1500}$"),
                ):
                    with self.assertRaisesRegex(ValueError, message):
                        self.run_py(code, **options)
        self.assertEqual(self.run_py("print('ignored'); sys.exit(3)", check=False), "")
        self.assertEqual(self.run_py("print('ignored'); sys.exit(3)", check=False, raw=True), b"")
        result = self.run_py("print('kept'); sys.exit(3)", check=False, return_result=True)
        self.assertEqual((result.returncode, result.stdout), (3, b"kept\n"))

    def test_failures_hide_credentials_in_urls(self):
        secret = "invented" + "-pass"
        code = f"sys.stderr.write('cannot read https://user:{secret}@example.com/x'); sys.exit(1)"
        for options in ({}, {"return_result": True}):
            with self.assertRaises(ValueError) as caught:
                self.run_py(code, **options)
            self.assertEqual(str(caught.exception), "cannot read https://***@example.com/x")

    def test_missing_program_and_interactive_runs(self):
        with self.assertRaises(FileNotFoundError):
            common.run(self.base / "absent", cwd=self.base)
        self.assertEqual(common.run("true", interactive=True, cwd=self.base), "")
        self.assertEqual(common.run("true", interactive=True, cwd=self.base, raw=True), b"")
        with self.assertRaisesRegex(ValueError, "false exited with 1"):
            common.run("false", interactive=True, cwd=self.base)
        result = common.run("false", interactive=True, cwd=self.base, check=False, return_result=True)
        self.assertEqual(result, common.RunResult(1, b"", b""))

    def test_kill_falls_back_to_the_process_itself(self):
        for group_error, kill_error, kills in (
            (None, None, 0),
            (ProcessLookupError(), None, 0),
            (PermissionError(), None, 1),
            (PermissionError(), ProcessLookupError(), 1),
        ):
            with self.subTest(group=group_error, kill=kill_error):
                proc = Mock(pid=12345)
                proc.kill.side_effect = kill_error
                with patch.object(common.os, "killpg", side_effect=group_error) as killpg:
                    common._kill_process_group(proc)
                killpg.assert_called_once_with(12345, signal.SIGKILL)
                self.assertEqual(proc.kill.call_count, kills)


class TrustedRootTests(CommonCase):
    """Every path is opened one folder at a time below a trusted root, and links are refused."""

    def setUp(self):
        super().setUp()
        self.outside = self.base / "outside"
        self.outside.mkdir()
        (self.outside / "file").write_text("outside\n")
        (self.home / "linked").symlink_to(self.outside)
        self.file = self.write("folder/file", "inside\n")
        (self.home / "folder/link").symlink_to(self.outside / "file")

    def operations(self, path):
        return {
            "read": lambda: common.read_bytes_under(self.home, path),
            "atomic": lambda: common.atomic(path, "new\n", root=self.home),
            "preflight": lambda: common.preflight_unlink_under(self.home, path),
            "unlink": lambda: common.unlink_under(self.home, path),
        }

    def assert_refused(self, path, reason, only=None):
        for name, operation in self.operations(path).items():
            if only is None or name in only:
                with self.subTest(operation=name), self.assertRaisesRegex(ValueError, reason):
                    operation()
        self.assertEqual((self.outside / "file").read_text(), "outside\n")
        self.assertEqual(self.file.read_text(), "inside\n")

    def test_paths_outside_the_root_are_refused(self):
        self.assert_refused(self.outside / "file", "Path outside trusted root")
        self.assert_refused(self.home / "folder/../../outside/file", "Invalid path")
        self.assert_refused(self.home, "Expected file path")

    def test_linked_folders_and_files_are_refused(self):
        self.assert_refused(self.home / "linked/file", "Refusing symlink")
        self.assert_refused(self.home / "folder/file/child", "Refusing symlink")
        self.assert_refused(self.home / "folder/link", "symlink")
        self.assertTrue((self.home / "folder/link").is_symlink())
        self.assertEqual(list(self.outside.iterdir()), [self.outside / "file"])

    def test_folders_and_pipes_are_not_files(self):
        os.mkfifo(self.home / "folder/pipe")
        for name in ("folder", "folder/pipe"):
            self.assert_refused(self.home / name, "Expected regular file")

    def test_reviewed_links_are_removed_without_touching_their_target(self):
        link = self.home / "folder/link"
        common.preflight_unlink_under(self.home, link, allow_symlink=True)
        self.assertTrue(link.is_symlink())
        common.unlink_under(self.home, link, allow_symlink=True)
        self.assertFalse(link.is_symlink())
        self.assertEqual((self.outside / "file").read_text(), "outside\n")

    def test_missing_files_can_be_an_error(self):
        for remove in (common.preflight_unlink_under, common.unlink_under):
            for name in ("folder/absent", "absent/file"):
                with self.subTest(remove=remove.__name__, name=name):
                    remove(self.home, self.home / name)
                    with self.assertRaises(FileNotFoundError):
                        remove(self.home, self.home / name, missing_ok=False)
        common.preflight_unlink_under(self.home, self.file, missing_ok=False)
        self.assertTrue(self.file.exists())
        common.unlink_under(self.home, self.file, missing_ok=False)
        self.assertFalse(self.file.exists())

    def test_read_limits_and_defaults(self):
        self.assertEqual(common.read_bytes_under(self.home, self.file, max_bytes=7), b"inside\n")
        with self.assertRaisesRegex(ValueError, "File too large"):
            common.read_bytes_under(self.home, self.file, max_bytes=6)
        for name in ("folder/absent", "absent/file"):
            path = self.home / name
            with self.assertRaises(FileNotFoundError):
                common.read_bytes_under(self.home, path)
            self.assertEqual(common.read_bytes_under(self.home, path, default=b"d"), b"d")
            self.assertEqual(common.read_text_under(self.home, path, default="d"), "d")
            self.assertEqual(common.read_json_under(self.home, path), {})
            self.assertEqual(common.read_json_under(self.home, path, default=[1]), [1])
            self.assertEqual((common.read(path, "d"), common.load(path)), ("d", {}))

    def test_json_round_trip_replaces_undecodable_names(self):
        path = self.home / "folder/data.json"
        common.dump(path, {"bad\udcff": ["é", "\udc80"]})
        self.assertIn("é", path.read_text("utf-8"))
        self.assertEqual(common.read_json_under(self.home, path), {"bad\ufffd": ["é", "\ufffd"]})

    def test_copy_file_sets_the_requested_mode(self):
        target = self.home / "new/deep/copy"
        common.copy_file_under(self.home, self.file, self.home, target, mode=0o640)
        self.assertEqual((target.read_text(), self.mode(target)), ("inside\n", 0o640))


class AtomicWriteTests(CommonCase):
    def test_modes_of_new_and_existing_files(self):
        new = self.home / "a/b/new"
        common.atomic(new, "text é\n")
        self.assertEqual((new.read_text("utf-8"), self.mode(new)), ("text é\n", 0o600))
        new.chmod(0o754)
        common.atomic(new, b"\x00bytes")
        self.assertEqual((new.read_bytes(), self.mode(new)), (b"\x00bytes", 0o754))
        common.atomic(new, "", mode=0o644)
        self.assertEqual((new.read_bytes(), self.mode(new)), (b"", 0o644))

    def test_state_folders_are_private(self):
        common.atomic(self.state / "deep/file", "x")
        self.assertEqual(self.mode(self.state / "deep"), 0o700)

    def test_failed_write_keeps_the_original_and_leaves_nothing_behind(self):
        path = self.write(".config/app", "original\n")
        path.chmod(0o640)
        for call in ("write", "fchmod", "fsync", "replace"):
            with (
                self.subTest(call=call),
                patch.object(common.os, call, side_effect=OSError(errno.ENOSPC, "full")),
                self.assertRaises(OSError),
            ):
                common.atomic(path, "replacement\n")
            self.assertEqual((path.read_text(), self.mode(path)), ("original\n", 0o640))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_temporary_name_collisions_are_retried_and_then_reported(self):
        path = self.write(".config/app", "original\n")
        taken = path.with_name(f".app.tmp.{os.getpid()}.taken")
        taken.write_text("other\n")
        with patch.object(common.secrets, "token_hex", side_effect=["taken", "free"]):
            common.atomic(path, "updated\n")
        self.assertEqual(path.read_text(), "updated\n")
        with (
            patch.object(common.secrets, "token_hex", return_value="taken"),
            self.assertRaisesRegex(ValueError, "Could not create temporary file"),
        ):
            common.atomic(path, "never\n")
        self.assertEqual((path.read_text(), taken.read_text()), ("updated\n", "other\n"))

    def test_folder_sync_is_optional_only_where_it_is_unsupported(self):
        path = self.home / "app"
        for code, ok in ((errno.EINVAL, True), (errno.EROFS, True), (errno.EIO, False)):
            with patch.object(common.os, "fsync", side_effect=[None, OSError(code, "sync")]):
                if ok:
                    common.atomic(path, str(code))
                    self.assertEqual(path.read_text(), str(code))
                else:
                    with self.assertRaises(OSError):
                        common.atomic(path, str(code))


class BackupTests(CommonCase):
    def test_backup_copies_content_modes_times_and_links(self):
        script = self.write(".config/app/run", "#!/bin/sh\n")
        script.chmod(0o755)
        os.utime(script, ns=(1_700_000_000_000_000_000, 1_700_000_001_000_000_000))
        link = self.home / ".config/app/link"
        link.symlink_to("/absent/target")
        dest = common.backup([script, link, self.home / ".config/absent", self.home / "no/file"])
        self.assertEqual(dest.parent, self.state / "backups")
        copy = dest / ".config/app/run"
        self.assertEqual((copy.read_text(), self.mode(copy)), ("#!/bin/sh\n", 0o755))
        self.assertEqual(copy.stat().st_mtime_ns, 1_700_000_001_000_000_000)
        self.assertEqual(os.readlink(dest / ".config/app/link"), "/absent/target")
        self.assertEqual(sorted(p.name for p in dest.rglob("*")), [".config", "app", "link", "run"])
        for folder in (dest, dest / ".config", dest / ".config/app"):
            self.assertEqual(self.mode(folder), 0o700)

    def test_backup_refuses_what_it_cannot_copy_safely(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "file").write_text("outside\n")
        (self.home / "linked").symlink_to(outside)
        big = self.write("big", "12345")
        for path, reason in (
            (outside / "file", "Path outside trusted root"),
            (self.home, "Expected file"),
            (self.home / "linked/file", "Refusing symlink"),
            (self.write("folder/file", "x").parent, "Expected file"),
            (big, "File too large"),
        ):
            with (
                self.subTest(path=path.name),
                patch.object(common, "MAX_BACKUP_BYTES", 4),
                self.assertRaisesRegex(ValueError, reason),
            ):
                common.backup([path])


class LockTests(CommonCase):
    def test_second_operation_is_refused_until_the_first_ends(self):
        with common.lock():
            self.assertEqual(self.mode(self.state), 0o700)
            self.assertEqual(self.mode(self.state / "lock"), 0o600)
            busy = self.assertRaisesRegex(common.BusyError, "Another Omasync operation is running")
            with busy, common.lock():
                self.fail("the lock was taken twice")
        with self.assertRaises(RuntimeError), common.lock():
            raise RuntimeError("failed inside the lock")
        with common.lock():
            pass

    def test_other_process_sees_the_lock(self):
        with common.lock():
            failure = self.cli("settings", "checks", "1h", fail=True)["failure"]
        self.assertIn("Another Omasync operation is running", failure)
        self.cli("settings", "checks", "1h")

    def test_unsafe_lock_files_are_refused(self):
        target = self.write("target", "keep\n")
        self.state.mkdir(parents=True)
        lock = self.state / "lock"
        for make, reason in (
            (lambda: lock.symlink_to(target), "Refusing symlink"),
            (lambda: os.mkfifo(lock), "Expected regular lock file"),
            (lock.mkdir, "Expected regular lock file"),
        ):
            make()
            refused = self.assertRaisesRegex(ValueError, reason)
            with self.subTest(reason=reason), refused, common.lock():
                self.fail("an unsafe lock was used")
            lock.rmdir() if lock.is_dir() else lock.unlink()
        self.state.rmdir()
        self.state.symlink_to(self.base)
        with self.assertRaisesRegex(ValueError, "Refusing symlink"), common.lock():
            self.fail("a linked state folder was used")
        self.assertEqual(target.read_text(), "keep\n")


class TextTests(unittest.TestCase):
    def test_clean_replaces_controls_and_direction_marks(self):
        for char in "\x00\x07\x1b\r\x7f\x80\x85\x9f\u061c\u200e\u200f\u202a\u202e\u2066\u2069\udcff":
            with self.subTest(char=ascii(char)):
                self.assertEqual(common.clean(f"a{char}b"), "a?b")
        self.assertEqual(common.clean("line\n\ttab é 日本"), "line\n\ttab é 日本")
        self.assertEqual(common.clean(12), "12")
        self.assertEqual(common.clean("\x1b[31mred\x1b[0m"), "?[31mred?[0m")

    def test_printable_replaces_surrogates_at_any_depth(self):
        value = {"k\udc80": ["v\udcff", ("t\ud800", 1)], "plain": {"x": None, "y": True}}
        result = common.printable(value)
        self.assertEqual(
            result, {"k\ufffd": ["v\ufffd", ["t\ufffd", 1]], "plain": {"x": None, "y": True}}
        )
        json.dumps(result, ensure_ascii=False).encode("utf-8")

    def error(self, message, **parts):
        result = common.structured_error(message, **parts)
        self.assertEqual(set(result), {"failure", "what", "todo", "details"})
        return result["what"], result["todo"], result["details"]

    def test_structured_error_splits_sentences(self):
        for message, parts in (
            (None, ("Canceled.", "", "")),
            ("Something failed", ("Something failed", "", "")),
            ("It failed. Try again.", ("It failed.", "Try again.", "")),
            ("It failed. Disk is full. Free space.", ("It failed.", "Free space.", "Disk is full.")),
            ("See v1.2 in foo.conf", ("See v1.2 in foo.conf", "", "")),
            ("It failed. Retry.\n\nLong log\n\nMore", ("It failed.", "Retry.", "Long log\n\nMore")),
            ("Bad\x1b\u202ename", ("Bad??name", "", "")),
        ):
            with self.subTest(message=message):
                self.assertEqual(self.error(message), parts)
        self.assertEqual(common.structured_error("A. B.\n\nC")["failure"], "A. B.\n\nC")

    def test_structured_error_shortens_long_headlines(self):
        files = ", ".join(f".config/file-{n}" for n in range(20))
        self.assertGreater(len(files), 160)
        self.assertEqual(self.error(f"Cannot read: {files}"), ("Cannot read.", "", files))
        self.assertEqual(
            self.error(f"Cannot read: {files}\n\nFull log"),
            ("Cannot read.", "", f"{files}\n\nFull log"),
        )
        # Headlines up to 160 characters, and long ones without a colon, stay whole.
        exact = "Cannot read: " + "x" * 147
        self.assertEqual(self.error(exact), (exact, "", ""))
        self.assertEqual(self.error(exact + "x"), ("Cannot read.", "", "x" * 148))
        self.assertEqual(self.error("y" * 200), ("y" * 200, "", ""))

    def test_structured_error_accepts_ready_parts(self):
        self.assertEqual(
            self.error("Full text", what="What\x07", todo="Do this", details="Why"),
            ("What?", "Do this", "Why"),
        )
        self.assertEqual(self.error("Full text", what="What"), ("What", "", ""))


class LauncherTablePruningTests(CommonCase):
    """Removing the last Omarchy launcher choice also removes its empty tables."""

    def update(self, text, changes):
        self.write(".config/omasync/local.toml", text)
        common.update(self.local, "launchers.omarchy", changes)
        result = self.local.read_text()
        tomllib.loads(result)
        return result

    def test_last_choice_removes_the_table_and_its_parent(self):
        text = 'version = 1\n\n[launchers.omarchy]\nBasecamp = "remove"\n\n[themes]\nkeep = ["a"]\n'
        result = self.update(text, {"Basecamp": None})
        self.assertEqual(result, 'version = 1\n\n[themes]\nkeep = ["a"]\n')
        self.assertNotIn("launchers", common.load(self.local))

    def test_other_launchers_keep_the_parent(self):
        web = '[[launchers.web]]\nname = "Docs"\nurl = "https://example.com"\n'
        result = self.update(f'[launchers.omarchy]\nBasecamp = "remove"\n\n{web}', {"Basecamp": None})
        self.assertEqual(result, web)

    def test_table_with_a_choice_or_a_comment_is_kept(self):
        both = '[launchers.omarchy]\nBasecamp = "remove"\nZoom = "remove"\n'
        self.assertEqual(self.update(both, {"Basecamp": None}), '[launchers.omarchy]\nZoom = "remove"\n')
        noted = '[launchers.omarchy]\nBasecamp = "remove"\n# My reason\n'
        self.assertIn("# My reason", self.update(noted, {"Basecamp": None}))

    def test_removing_an_absent_choice_changes_nothing(self):
        text = "version = 1\n"
        self.assertEqual(self.update(text, {"Basecamp": None}), text)


if __name__ == "__main__":
    unittest.main()

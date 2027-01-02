"""Configuration layers, profiles, in-place TOML edits, audits, and write rollback."""

import copy
import itertools
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from support.paths import CLI, LIB, ROOT
from support.sandbox import DotfilesCase, SandboxCase, isolated_env

BLOCKS = {
    "sync": '# Fetch cadence\n[sync]\ncheck_interval = "30m"  # half hour\n',
    "notifications": "[notifications]\nremote_changes = true\n# Trailing note\n",
    "apps": '# App picks\n# Second line\n[apps]\ninstall = [\n  "alpha",  # keep\n  "beta",\n]\nremove = []\n',
    "setup": '[setup]\nrun = ["sample"]\n',
    "defaults": '[defaults]\n# browser = "firefox"\n',
    "plugins": '[plugins]\n\ninstall = ["https://github.com/example/sample"]\n',
    "themes": "[ themes ]\ninstall = []\n",
    "launchers.omarchy": '[launchers.omarchy]\ninstall = ["Maps"]\n',
    "launchers.web": '# Notes site\n[[launchers.web]]\nname = "Mica"\nurl = "https://mica.example/"\n\n'
    '[[launchers.web]]\nname = "quartz"\nurl = "https://quartz.example/"\nicon = "quartz"\n',
    "launchers.tui": '[[launchers.tui]]\nname = "Opal"\ncommand = "opal"\nstyle = "tile"\n',
}
CANONICAL = list(BLOCKS)
OLD = (
    "apps setup launchers.omarchy plugins themes defaults sync notifications launchers.web launchers.tui"
)
ORDERS = {
    "canonical": CANONICAL,
    "old": OLD.split(),
    "launchers in the middle": [
        "sync",
        "launchers.web",
        "launchers.tui",
        "apps",
        "launchers.omarchy",
        "themes",
        "defaults",
        "notifications",
        "plugins",
        "setup",
    ],
    "reversed": CANONICAL[::-1],
}
CHANGES = {
    "sync": {"check_interval": "1h"},
    "notifications": {"unpushed_after": "4h"},
    "apps": {"install": ["alpha", "gamma"]},
    "setup": {"remove_preinstalls": False},
    "defaults": {"editor": "sample"},
    "plugins": {"skip": ["https://github.com/example/other"]},
    "themes": {"install": ["https://github.com/example/theme"]},
    "launchers.omarchy": {"remove": ["Mail"]},
}


class ConfigOrderTests(unittest.TestCase):
    """Import the real modules with a disposable home, so each case runs without a subprocess."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name) / "home"
        cls.home.mkdir()
        cls.worker = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-c",
                f"""
import json, sys
sys.path.insert(0, {str(LIB)!r})
import common, launchers
path = common.SHARED
path.parent.mkdir(parents=True, exist_ok=True)
for line in sys.stdin:
    text, kind, args = json.loads(line)
    path.write_text(text, newline="")
    try:
        if kind == "update":
            common.update(path, *args)
            out = path.read_bytes().decode()
        else:
            out = launchers.rewrite(path, *args)
        print(json.dumps([True, out]), flush=True)
    except ValueError as exc:
        print(json.dumps([False, str(exc)]), flush=True)
""",
            ],
            env=isolated_env(cls.home, git=False, extra={"OMARCHY_PATH": str(cls.home / "omarchy")}),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        cls.addClassCleanup(cls.stop)

    @classmethod
    def stop(cls):
        cls.worker.stdin.close()
        cls.worker.wait(timeout=10)
        cls.worker.stdout.close()

    def call(self, text, kind, *args, ok=True):
        self.worker.stdin.write(json.dumps([text, kind, args]) + "\n")
        self.worker.stdin.flush()
        success, out = json.loads(self.worker.stdout.readline())
        self.assertEqual(success, ok, out)
        return out

    def update(self, text, section, changes):
        return self.call(text, "update", section, changes)

    def rewrite(self, text, title, kind, entry):
        return self.call(text, "rewrite", title, kind, entry)

    def headings(self, text):
        seen = [line.strip().strip("[] ") for line in text.splitlines() if line.startswith("[")]
        return [name for name, _ in itertools.groupby(seen)]

    def table(self, data, section):
        for part in section.split("."):
            data = data.setdefault(part, {})
        return data

    def files(self):
        """Every order, whole and with each section missing, with and without a final newline."""
        for label, order in ORDERS.items():
            for missing in (None, *CANONICAL):
                kept = [name for name in order if name != missing]
                text = "version = 1\n\n" + "\n".join(BLOCKS[name] for name in kept)
                for body in (text, text.removesuffix("\n")):
                    yield label, kept, missing, body

    def expected_neighbors(self, kept, section):
        slot = CANONICAL.index(section)
        earlier = [name for name in CANONICAL[:slot] if name in kept]
        return (earlier[-1], True) if earlier else (CANONICAL[slot + 1], False)

    def assert_blocks_kept(self, text, names, context):
        for name in names:
            self.assertIn(BLOCKS[name], text, context)

    def test_update_places_missing_sections_and_edits_present_ones_in_place(self):
        for label, kept, missing, text in self.files():
            for section, changes in CHANGES.items():
                context = (label, missing, section, text[-1:] == "\n")
                with self.subTest(context):
                    out = self.update(text, section, changes)
                    data = tomllib.loads(text)
                    self.table(data, section).update(changes)
                    self.assertEqual(tomllib.loads(out), data)
                    self.assertTrue(out.endswith("\n") and not out.endswith("\n\n"))
                    self.assertNotIn("\n\n\n", out)
                    self.assert_blocks_kept(out, [n for n in kept if n != section], context)
                    names = self.headings(out)
                    if section in kept:
                        self.assertEqual(names, kept)
                        continue
                    neighbor, after = self.expected_neighbors(kept, section)
                    at = names.index(section)
                    self.assertEqual(names[at - 1 if after else at + 1], neighbor)
                    self.assertEqual([n for n in names if n != section], kept)

    def test_launcher_edits_stay_in_place_and_new_entries_sort_among_their_kind(self):
        web = {"url": "https://new.example/"}
        for label, kept, missing, text in self.files():
            data = tomllib.loads(text)
            for title, kind, entry in (
                ("Nacre", "web", {"name": "Nacre", **web}),
                ("agate", "web", {"name": "agate", **web}),
                ("Zircon", "web", {"name": "Zircon", **web}),
                ("Basalt", "tui", {"name": "Basalt", "command": "basalt"}),
            ):
                section = "launchers." + kind
                with self.subTest(label=label, missing=missing, title=title, newline=text[-1:] == "\n"):
                    out = self.rewrite(text, title, kind, entry)
                    parsed = tomllib.loads(out)
                    names = [item["name"] for item in parsed["launchers"][kind]]
                    self.assertEqual(names, sorted(names, key=str.casefold))
                    parsed["launchers"][kind] = [
                        item for item in parsed["launchers"][kind] if item["name"] != title
                    ]
                    expected = copy.deepcopy(data)
                    expected["launchers"].setdefault(kind, [])
                    self.assertEqual(parsed, expected)
                    self.assertTrue(out.endswith("\n") and not out.endswith("\n\n"))
                    self.assertNotIn("\n\n\n", out)
                    self.assert_blocks_kept(out, [n for n in kept if n != section], out)
                    order = self.headings(out)
                    if section in kept:
                        self.assertEqual(order, kept)
                    else:
                        neighbor, after = self.expected_neighbors(kept, section)
                        self.assertEqual(order[order.index(section) + (-1 if after else 1)], neighbor)
                    # Removing what was just added restores the file, apart from a final newline.
                    self.assertEqual(self.rewrite(out, title, "", None), text.rstrip("\n") + "\n")

    def test_changed_launcher_keeps_its_place_comments_and_neighbors(self):
        for label, kept, missing, text in self.files():
            if missing == "launchers.web":
                continue
            with self.subTest(label=label, missing=missing):
                out = self.rewrite(
                    text, "Mica", "web", {"name": "Mica", "url": "https://mica.example/", "icon": "mica"}
                )
                changed = BLOCKS["launchers.web"].replace(
                    'mica.example/"\n', 'mica.example/"\nicon = "mica"\n', 1
                )
                self.assertEqual(
                    out, text.replace(BLOCKS["launchers.web"].rstrip(), changed.rstrip()).rstrip() + "\n"
                )
                # Dropping the icon again returns the exact original.
                back = self.rewrite(out, "Mica", "web", {"name": "Mica", "url": "https://mica.example/"})
                self.assertEqual(back, text.rstrip("\n") + "\n")
                gone = self.rewrite(text, "quartz", "", None)
                self.assertEqual([e["name"] for e in tomllib.loads(gone)["launchers"]["web"]], ["Mica"])
                self.assert_blocks_kept(gone, [n for n in kept if n != "launchers.web"], gone)
                self.assertNotIn("\n\n\n", gone)
                # A comment above a removed entry survives, detached from whatever follows it.
                gone = self.rewrite(text, "Mica", "", None)
                self.assertIn('# Notes site\n\n[[launchers.web]]\nname = "quartz"', gone)

    def test_unsorted_entries_append_after_the_last_of_their_kind(self):
        text = (
            '[[launchers.web]]\nname = "Zed"\nurl = "https://zed.example/"\n\n'
            '[[launchers.web]]\nname = "Ant"\nurl = "https://ant.example/"  # first\n\n'
            '# Terminal section\n\n[[launchers.tui]]\nname = "Top"\ncommand = "top"\n'
        )
        out = self.rewrite(text, "Bee", "web", {"name": "Bee", "url": "https://bee.example/"})
        self.assertEqual(
            out,
            text.replace(
                "  # first\n",
                '  # first\n\n[[launchers.web]]\nname = "Bee"\nurl = "https://bee.example/"\n',
            ),
        )

    def test_inline_comments_survive_and_lookalikes_are_refused(self):
        text = '[sync]\n  check_interval = "30m#x"  # [apps] note # twice\n'
        self.assertEqual(
            self.update(text, "sync", {"check_interval": "1h"}),
            '[sync]\ncheck_interval = "1h"  # [apps] note # twice\n',
        )
        for bad in (
            'sync.check_interval = "1h"\n',
            '["sync"]\ncheck_interval = "1h"\n',
            'sync = { check_interval = "1h" }\n',
        ):
            with self.subTest(bad):
                self.assertIn(
                    "manually", self.call(bad, "update", "sync", {"check_interval": "4h"}, ok=False)
                )
                # Removing a key must not report success while the key stays in place.
                self.assertIn(
                    "manually", self.call(bad, "update", "sync", {"check_interval": None}, ok=False)
                )
        inline = 'launchers = { web = [{ name = "Ant", url = "https://ant.example/" }] }\n'
        entry = {"name": "Bee", "url": "https://bee.example/"}
        self.assertIn("manually", self.call(inline, "rewrite", "Bee", "web", entry, ok=False))

    def test_line_endings_follow_the_file(self):
        text = '[sync]\r\ncheck_interval = "30m"\r\n\r\n[apps]\r\ninstall = []\r\n'
        for out in (
            self.update(text, "sync", {"check_interval": "1h"}),
            self.update(text, "apps", {"install": ["alpha", "beta"]}),
            self.update(text, "themes", {"install": []}),
            self.rewrite(text, "Bee", "web", {"name": "Bee", "url": "https://bee.example/"}),
        ):
            self.assertEqual(out.count("\n"), out.count("\r\n"))
        self.assertNotIn("\r", self.update(text.replace("\r", ""), "sync", {"check_interval": "1h"}))

    def test_local_sections_go_first_and_unknown_sections_stay_last(self):
        text = '[themes]\ninstall = []\n\n[launchers.omarchy]\ninstall = ["Maps"]\n\n[sample]\nkey = 1\n'
        out = self.rewrite(text, "Bee", "web", {"name": "Bee", "url": "https://bee.example/"})
        self.assertEqual(self.headings(out), ["themes", "launchers.omarchy", "launchers.web", "sample"])
        out = self.update(out, "plugins", {"install": []})
        self.assertEqual(self.headings(out)[:2], ["plugins", "themes"])
        out = self.update(out, "checkpoints", {"model": "sample/model"})
        out = self.update(out, "machine", {"profile": "shared"})
        self.assertEqual(self.headings(out)[:3], ["machine", "checkpoints", "plugins"])
        self.assertEqual(self.headings(out)[-1], "sample")
        self.assertNotIn("[checkpoints]", self.update(out, "checkpoints", {"model": None}))

    def test_new_defaults_are_added_in_alphabetical_order(self):
        keys = ("agent", "browser", "dictation", "editor", "terminal")
        for order in itertools.permutations(keys):
            out = "version = 1\n"
            for key in order:
                out = self.update(out, "defaults", {key: "sample"})
            self.assertEqual(list(tomllib.loads(out)["defaults"]), list(keys), order)
        note = "[defaults]\n# What this machine opens\n"
        # A comment above the first key describes the table, and a later one describes its own key.
        out = self.update(
            note + 'editor = "a"\n# Fast one\nterminal = "b"\n', "defaults", {"agent": "c"}
        )
        self.assertEqual(out, note + 'agent = "c"\neditor = "a"\n# Fast one\nterminal = "b"\n')
        out = self.update(
            '[defaults]\nagent = "c"\n# Fast one\nterminal = "b"\n', "defaults", {"editor": "a"}
        )
        self.assertEqual(out, '[defaults]\nagent = "c"\neditor = "a"\n# Fast one\nterminal = "b"\n')
        # Keys the user ordered another way stay where they are, and other sections still append.
        out = self.update('[defaults]\nterminal = "b"\nagent = "c"\n', "defaults", {"editor": "a"})
        self.assertEqual(list(tomllib.loads(out)["defaults"]), ["editor", "terminal", "agent"])
        out = self.update('[sync]\nzeta = "b"\n', "sync", {"check_interval": "1h"})
        self.assertEqual(list(tomllib.loads(out)["sync"]), ["zeta", "check_interval"])

    def test_size_cap_and_example_order(self):
        self.assertIn(
            "maximum supported file size",
            self.call("# " + "x" * 511_980 + "\n", "update", "sync", {"check_interval": "1h"}, ok=False),
        )
        example = (ROOT / "examples/config.toml").read_text()
        self.assertEqual(self.headings(example), CANONICAL[:8])
        out = self.rewrite(example, "Bee", "web", {"name": "Bee", "url": "https://bee.example/"})
        out = self.rewrite(out, "Top", "tui", {"name": "Top", "command": "top"})
        self.assertEqual(self.headings(out), CANONICAL)

    def test_example_validates_with_every_commented_key_enabled(self):
        example = (ROOT / "examples/config.toml").read_text()
        enabled = re.sub(r"(?m)^# (?=\w+ = |\[\[)", "", example)
        self.assertEqual(self.headings(enabled), CANONICAL)
        data = tomllib.loads(enabled)
        self.assertEqual(list(data["defaults"]), ["agent", "browser", "dictation", "editor", "terminal"])
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            config = home / ".config/omasync"
            task = config / "setup" / data["setup"]["run"][0]
            task.mkdir(parents=True)
            (task / "install").write_text("#!/bin/sh\n")
            (task / "install").chmod(0o755)
            (task / "packages").write_text("sample\n")
            (task / "services").write_text("sample.service\n")
            for text in (example, enabled):
                (config / "config.toml").write_text(text)
                code = (
                    "import configuration as c, json; c.validate('shared');"
                    "print(json.dumps([c.SCHEMA['defaults'], c.config()]))"
                )
                p = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        f"import sys; sys.path.insert(0, {str(LIB)!r}); {code}",
                    ],
                    env=isolated_env(home, git=False),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(p.returncode, 0, p.stderr)
            supported, merged = json.loads(p.stdout)
        self.assertEqual(set(merged["defaults"]), set(supported))
        self.assertEqual(merged["setup"]["run"], ["example"])
        self.assertEqual((len(merged["launchers"]["web"]), len(merged["launchers"]["tui"])), (1, 1))


class ProfileTests(DotfilesCase):
    def test_profiles(self):
        config = self.write(
            ".config/omasync/config.toml", 'version=1\n[apps]\ninstall = [\n "test",\n]\n# retain\n'
        )
        self.write(".config/omasync/profiles/laptop.toml", '[apps]\nremove=["test"]\ninstall=["abc"]')
        self.fake_pacman(repository={"new": "new"})
        self.cli("apps", "remember", "new", "install")
        self.assertIn("# retain", config.read_text())
        data = json.loads(
            self.py('import configuration as c,json; print(json.dumps(c.config("laptop")))')
        )
        self.assertEqual(data["apps"]["install"], ["new", "abc"])
        self.assertEqual(data["apps"]["remove"], ["test"])
        self.cli("settings", "checks", "30m")
        self.assertEqual(self.cli("info")["checks"], "30m")
        self.cli("settings", "checks", "1m", fail=True)
        config.write_text('[apps]\ninstall=["--danger"]')
        self.cli("validate", fail=True)

    def test_examples_keep_profiles_without_bar(self):
        examples = {p.name: p.read_text() for p in (ROOT / "examples").glob("*.toml")}
        self.assertEqual(set(examples), {"config.toml", "desktop.toml", "laptop.toml", "local.toml"})
        for filename, text in examples.items():
            self.assertNotIn("bar", tomllib.loads(text), filename)
        for filename in ("desktop.toml", "laptop.toml"):
            self.write(f".config/omasync/profiles/{filename}", examples[filename])
        profiles = self.cli("profile", "list")["profiles"]
        self.assertIn("desktop", profiles)
        self.assertIn("laptop", profiles)
        for layer in (".config/omasync/config.toml", ".config/omasync/profiles/laptop.toml"):
            self.write(layer, '[bar]\nenable = ["omarchy.power"]\n')
            failure = self.cli("validate", fail=True)["failure"]
            self.assertIn("bar", failure)
            (self.home / layer).unlink()

    def test_profile_switch_preserves_layout_and_local_preferences(self):
        shell_text = '{"version":1,"bar":{"layout":{"right":[{"id":"example","type":"qml"}]}}}'
        prefs_text = '{"useDefaultInputDevice":false}'
        shell = self.write(".config/omarchy/shell.json", shell_text)
        prefs = self.write(".config/superwhisper/preferences.json", prefs_text)
        self.cli("add", str(shell))
        self.cli("checkpoint", "Track layout")
        self.assertNotIn("migrate", " ".join(self.cli("doctor")["findings"]))
        for name in ("desktop.toml", "laptop.toml"):
            self.write(
                f".config/omasync/profiles/{name}",
                "[notifications]\nremote_changes = false\n",
            )
        self.assertNotIn("drift", self.cli("status"))
        self.py("""
import configuration as c
c.apps.inventory = lambda config: []
for which in ("laptop", "desktop"):
    assert c.apply(which, lambda msg: None, lambda items: items)["profile"] == which
assert c.profile() == "desktop"
""")
        self.assertEqual(shell.read_text(), shell_text)
        self.assertEqual(prefs.read_text(), prefs_text)
        self.assertNotIn("split", self.cli("info"))
        shell.write_text(shell_text.replace("example", "omarchy.power"))
        changed = self.cli("status")["files"]
        self.assertEqual([row["name"] for row in changed], [".config/omarchy/shell.json"])
        self.assertIn("omarchy.power", self.cli("diff", ".config/omarchy/shell.json"))

    def test_shared_interval_and_overrides(self):
        self.assertEqual(self.cli("info")["checks"], "30m")
        local = self.write(".config/omasync/local.toml", '[machine]\nprofile="laptop"\n')
        self.write(".config/omasync/profiles/laptop.toml", '[sync]\ncheck_interval="1h"')
        self.assertEqual(self.cli("settings", "checks", "4h"), {"checks": "1h", "sharedChecks": "4h"})
        shared = self.home / ".config/omasync/config.toml"
        self.assertEqual(tomllib.loads(shared.read_text()), {"sync": {"check_interval": "4h"}})
        self.assertNotIn("sync", tomllib.loads(local.read_text()))
        local.write_text(local.read_text() + '[sync]\ncheck_interval="off"')
        self.assertEqual(self.cli("settings")["checks"], "off")
        self.assertEqual(self.cli("info")["sharedChecks"], "4h")
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/omasync/network.json").exists())
        self.assertTrue((self.home / ".local/state/omasync/status.json").exists())
        shared.write_text('[sync]\ncheck_interval="1m"')
        self.cli("validate", fail=True)

    def test_interval_and_reminders_stay_above_custom_launchers(self):
        reminders = '# Local reminders\n[notifications]\nuncommitted_after = "2h"\n'
        for initial in ("", reminders, (ROOT / "examples/config.toml").read_text()):
            shared = self.write(".config/omasync/config.toml", initial)
            self.py("""
import launchers as l
from common import SHARED, atomic
for kind, entry in [
    ("web", {"name": "Docs", "url": "https://example.org"}),
    ("tui", {"name": "Stats", "command": "top"}),
]:
    atomic(SHARED, l.rewrite(SHARED, entry["name"], kind, entry))
""")
            self.cli("settings", "checks", "1h")
            self.py("""
import launchers as l
from common import SHARED, atomic
atomic(SHARED, l.rewrite(SHARED, "Docs", "web", {"name": "Docs", "url": "https://example.org/new"}))
""")
            self.cli("settings", "checks", "4h")
            text = shared.read_text()
            headers = [line for line in text.splitlines() if line.startswith("[")]
            expected = [line for line in initial.splitlines() if line.startswith("[")]
            if "[sync]" not in expected:
                expected.insert(0, "[sync]")
            self.assertEqual(headers, expected + ["[[launchers.web]]", "[[launchers.tui]]"])
            self.assertEqual(tomllib.loads(text)["sync"]["check_interval"], "4h")
            if initial == reminders:
                self.assertIn(reminders, text)

    def test_multiline_sorted_app_lists_and_setup_order_preserved(self):
        self.py("""
import configuration as c
from common import SHARED, load, update

# Single entry stays on one line; multiple entries expand to one per line, sorted alphabetically.
c.remember("zeta", "install", "shared")
raw1 = SHARED.read_text()
assert 'install = ["zeta"]\\n' in raw1

c.remember("alpha", "install", "shared")
c.remember("Beta", "install", "shared")
raw3 = SHARED.read_text()
assert 'install = [\\n  "alpha",\\n  "Beta",\\n  "zeta",\\n]\\n' in raw3
assert load(SHARED)["apps"]["install"] == ["alpha", "Beta", "zeta"]

# Updating back down to a single entry collapses cleanly to one line.
c.remember("alpha", "forget", "shared")
c.remember("Beta", "forget", "shared")
raw_back = SHARED.read_text()
assert 'install = ["zeta"]\\n' in raw_back

# setup.run preserves explicit task ordering (not sorted) while formatting multiline when > 1 item.
update(SHARED, "setup", {"run": ["second", "first"]})
raw_setup = SHARED.read_text()
assert 'run = [\\n  "second",\\n  "first",\\n]\\n' in raw_setup
assert load(SHARED)["setup"]["run"] == ["second", "first"]
""")

    def test_toml_update_normalizes_spacing_and_prunes_empty_sections(self):
        self.py("""
from common import LOCAL, update

# Appending a section collapses extra trailing blank lines to one.
LOCAL.parent.mkdir(parents=True, exist_ok=True)
LOCAL.write_text('[machine]\\nprofile = "desktop"\\n\\n\\n')
update(LOCAL, "checkpoints", {"model": "opencode/sample"})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\n\\n[checkpoints]\\nmodel = "opencode/sample"\\n'
), repr(LOCAL.read_text())

# Removing the last key drops the empty section and its leading blank line.
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == '[machine]\\nprofile = "desktop"\\n', repr(LOCAL.read_text())

# Removing a key from a nonexistent section is a no-op.
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == '[machine]\\nprofile = "desktop"\\n', repr(LOCAL.read_text())

# Inserting a new key stays above the blank line and any comment attached to the next section.
LOCAL.write_text(
    '[machine]\\nprofile = "desktop"\\n\\n# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
)
update(LOCAL, "machine", {"role": "primary"})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\nrole = "primary"\\n\\n'
    '# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
), repr(LOCAL.read_text())

# Dropping a middle section preserves a single blank line and the next section's comment.
LOCAL.write_text(
    '[machine]\\nprofile = "desktop"\\n\\n[checkpoints]\\nmodel = "opencode/sample"\\n\\n'
    '# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
)
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\n\\n# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
), repr(LOCAL.read_text())
""")
        self.write(".config/omasync/local.toml", 'version = 1\n\n[machine]\nprofile = "shared"\n')
        self.cli("validate")
        self.write(".config/omasync/local.toml", 'version = 2\n\n[machine]\nprofile = "shared"\n')
        self.cli("validate", fail=True)

    def test_unknown_sections_are_refused_except_local_only_ones_in_local_toml(self):
        local_only = (
            '[machine]\nprofile = "shared"\n\n[repository]\npath = "~/.dotfiles"\n\n'
            '[checkpoints]\nmodel = "opencode/sample"\n'
        )
        self.write(".config/omasync/local.toml", local_only)
        self.assertTrue(self.cli("validate")["valid"])
        self.write(".config/omasync/local.toml", local_only + "\n[sample]\nkey = 1\n")
        self.assertIn("Unknown section: sample", self.cli("validate", fail=True)["failure"])
        self.assertIn("Unknown section: sample", self.cli("plan", fail=True)["failure"])
        (self.home / ".config/omasync/local.toml").unlink()
        # Shared files never hold settings that belong to one machine.
        for text in ('[machine]\nprofile = "shared"\n', '[checkpoints]\nmodel = "opencode/sample"\n'):
            self.write(".config/omasync/config.toml", text)
            self.assertIn("Unknown section", self.cli("validate", fail=True)["failure"])
        self.write(".config/omasync/config.toml", '[sync]\nsample = "1h"\n')
        self.assertIn("Unknown setting: sync.sample", self.cli("validate", fail=True)["failure"])

    def test_layers_apply_shared_then_profile_then_local(self):
        self.write(".config/omasync/config.toml", '[defaults]\neditor = "one"\nbrowser = "shared"\n')
        self.write(".config/omasync/profiles/laptop.toml", '[defaults]\neditor = "two"\nagent = "lap"\n')
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n\n[defaults]\neditor = "three"\n',
        )
        out = self.py(
            "import configuration as c, json\n"
            "print(json.dumps([c.config()['defaults'], c.config('shared')['defaults']]))"
        )
        active, shared = json.loads(out)
        self.assertEqual(active, {"editor": "three", "browser": "shared", "agent": "lap"})
        self.assertEqual(shared, {"editor": "three", "browser": "shared"})
        self.assertIn("Unknown profile: missing", self.cli("plan", "missing", fail=True)["failure"])

    def test_oversized_configuration_is_refused_and_left_alone(self):
        config = self.write(".config/omasync/config.toml", "# " + "x" * 511_998 + "\n")
        self.assertIn("File too large", self.cli("validate", fail=True)["failure"])
        self.assertIn("File too large", self.cli("settings", "checks", "1h", fail=True)["failure"])
        self.assertEqual(config.stat().st_size, 512_001)

    def test_manual_installers_other_than_ollama_are_refused(self):
        self.py("""
import apps, configuration as c
from unittest.mock import patch
entry = {"key": "sample", "display_name": "Sample", "installer_kind": "manual", "eligible": True}
with patch.object(apps, "enriched_catalog", lambda: {"sample": entry}):
    row = apps.lookup([], "sample")
assert row["installer_kind"] == "manual" and not apps.can_install(row)
try:
    apps.command(row, "install")
except ValueError as exc:
    assert str(exc) == "Install this item manually.", exc
else:
    raise AssertionError("ran a manual installer")
with patch.object(c.app_catalog, "menu_entries", lambda om: {"sample": entry}):
    try:
        c.remember("sample", "install", "shared")
    except ValueError as exc:
        assert str(exc) == "Install sample manually or pin a concrete package under apps.packages.", exc
    else:
        raise AssertionError("saved a manual installer")
    assert not c.SHARED.exists()
    c.remember("sample", "packages", "shared")
assert c.load(c.SHARED)["apps"] == {"packages": ["sample"]}
""")

    def test_custom_icon_search_stops_at_its_depth_limit(self):
        self.py("""
import configuration as c, shutil
from common import HOME
calls = []
c.shutil.which = lambda cmd: "/stub/" + cmd
c.run = lambda *args, **kw: calls.append(args)
icons = HOME / ".config/omarchy/icons"
c.refresh_custom_icons()
assert calls == []
def nested(depth):
    shutil.rmtree(icons, ignore_errors=True)
    folder = icons.joinpath(*["d"] * depth)
    folder.mkdir(parents=True)
    (folder / "sample.svg").write_text("<svg/>")
nested(8)
c.refresh_custom_icons()
assert calls == [("omarchy-theme-set-icons",)], calls
calls.clear()
nested(9)
c.refresh_custom_icons()
assert calls == [], calls
# Links are never followed, whether they name a folder or a file.
outside = HOME / "outside"
outside.mkdir()
(outside / "sample.svg").write_text("<svg/>")
shutil.rmtree(icons)
icons.mkdir()
(icons / "set").symlink_to(outside)
(icons / "sample.svg").symlink_to(outside / "sample.svg")
c.refresh_custom_icons()
assert calls == [], calls
""")


class WriteRollbackTests(SandboxCase):
    """A change that spans several files either reaches all of them or none."""

    BULK = """
import configuration as c, common
real, failures = c.atomic, ["once"]
def atomic(path, text, **kw):
    if path == c.LOCAL and failures:
        failures.pop()
        raise OSError("disk full")
    return real(path, text, **kw)
c.atomic = atomic
def save():
    try:
        c.apply_bulk_extras("plugins", [
            ("https://github.com/example/one", "install", "shared"),
            ("https://github.com/example/two", "skip", "local"),
        ])
    except ValueError as exc:
        return str(exc)
    raise AssertionError("expected the second write to fail")
"""

    def test_failed_write_deletes_a_file_it_created(self):
        local = self.write(".config/omasync/local.toml", '[machine]\nprofile = "shared"\n')
        self.py(
            self.BULK
            + """
message = save()
assert "disk full" in message and "Rolled back changes to 1 configuration file(s)." in message, message
assert not c.SHARED.exists()
"""
        )
        self.assertEqual(local.read_text(), '[machine]\nprofile = "shared"\n')

    def test_failed_write_restores_an_existing_file(self):
        original = "# Keep this\n[plugins]\ninstall = []\n"
        shared = self.write(".config/omasync/config.toml", original)
        self.py(self.BULK + 'assert "Rolled back" in save()\n')
        self.assertEqual(shared.read_text(), original)

    def test_failed_rollback_names_the_files_to_review(self):
        self.py(
            self.BULK
            + """
def unlink(*args, **kw):
    raise OSError("read-only")
c.unlink_under = unlink
message = save()
assert "Rollback incomplete; review these files manually" in message, message
assert str(c.SHARED) in message and "Rolled back" not in message, message
"""
        )

    def test_single_failed_write_keeps_its_own_error(self):
        self.py("""
import configuration as c
def atomic(*args, **kw):
    raise OSError("disk full")
c.atomic = atomic
try:
    c.remember_extra("plugins", "https://github.com/example/one", "install", "shared")
except OSError as exc:
    assert str(exc) == "disk full", exc
else:
    raise AssertionError("expected a failure")
assert not c.SHARED.exists()
""")


class AuditTests(SandboxCase):
    """Compare a disposable copy of Omarchy with the saved baseline."""

    def setUp(self):
        super().setUp()
        self.stock = self.base / "stock"
        self.env["OMARCHY_PATH"] = str(self.stock)
        self.set_stock("version", "4.0.0\n")
        self.set_stock("packages", "alpha\nbeta\n")
        self.set_stock("commands", json.dumps({"commands": []}))
        self.set_stock("default/regions/us/applications", "Maps\nMail\n")
        for title in ("Maps", "Mail", "Notes"):
            self.set_stock(f"applications/{title}.desktop", "[Desktop Entry]\n")
        self.set_stock("config/omarchy/shell.json", '{"version": 1}')
        self.set_stock("default/hypr/bindings/apps.lua", "-- one\n")
        self.stub_bin(
            "omarchy",
            f'cd "{self.stock}" || exit 1\ncase "$1" in\nversion) cat version ;;\n'
            "pkg) cat packages ;;\nregion) echo us ;;\ncommands) cat commands ;;\n*) exit 1 ;;\nesac\n",
        )
        self.saved = self.home / ".config/omasync/omarchy-baseline.json"

    def set_stock(self, path, text):
        target = self.stock / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def assert_unchanged(self, report):
        for section in ("packages", "launchers", "catalog"):
            self.assertEqual(report[section], {"added": [], "removed": []}, section)
        self.assertEqual(report["defaults_changed"], [])

    def test_first_run_reports_no_baseline_and_saves_only_after_review(self):
        report = self.cli("audit")
        self.assertFalse(report["baseline"])
        self.assertEqual((report["previous"], report["version"]), ("4.0.0", "4.0.0"))
        self.assert_unchanged(report)
        self.assertFalse(self.saved.exists())
        self.assertIn("--yes", self.cli("audit", "save", fail=True)["failure"])
        self.assertFalse(self.saved.exists())
        self.assert_unchanged(self.cli("audit", "save", "--yes"))
        self.assertTrue(self.cli("audit")["baseline"])
        data = json.loads(self.saved.read_text())
        self.assertEqual((data["packages"], data["launchers"]), (["alpha", "beta"], ["Mail", "Maps"]))
        self.assertEqual(data["bindings"], {"apps.lua": "-- one\n"})

    def test_later_runs_report_what_omarchy_changed_until_it_is_saved(self):
        self.cli("audit", "save", "--yes")
        before = self.saved.read_text()
        self.set_stock("version", "4.1.0\n")
        self.set_stock("packages", "beta\ngamma\n")
        self.set_stock("default/regions/us/applications", "Maps\nNotes\n")
        command = {"name": "service sample", "group": "install", "hidden": False, "args": ""}
        self.set_stock("commands", json.dumps({"commands": [command]}))
        for _ in range(2):
            report = self.cli("audit")
            self.assertEqual((report["previous"], report["version"]), ("4.0.0", "4.1.0"))
            self.assertEqual(report["packages"], {"added": ["gamma"], "removed": ["alpha"]})
            self.assertEqual(report["launchers"], {"added": ["Notes"], "removed": ["Mail"]})
            self.assertEqual(report["catalog"], {"added": ["sample"], "removed": []})
            self.assertEqual(report["defaults_changed"], [])
            self.assertEqual(self.saved.read_text(), before)
        self.assertEqual(self.cli("audit", "save", "--yes")["packages"]["added"], ["gamma"])
        report = self.cli("audit")
        self.assertEqual(report["previous"], "4.1.0")
        self.assert_unchanged(report)

    def test_changed_shell_and_binding_defaults_are_named(self):
        self.cli("audit", "save", "--yes")
        self.set_stock("config/omarchy/shell.json", '{"version": 2}')
        self.assertEqual(self.cli("audit")["defaults_changed"], ["shell"])
        self.set_stock("default/hypr/bindings/apps.lua", "-- two\n")
        self.assertEqual(self.cli("audit")["defaults_changed"], ["bindings", "shell"])
        self.set_stock("config/omarchy/shell.json", '{"version": 1}')
        self.set_stock("default/hypr/bindings/apps.lua", "-- one\n")
        # Files other than Lua bindings are not defaults.
        self.set_stock("default/hypr/bindings/README", "notes")
        self.assertEqual(self.cli("audit")["defaults_changed"], [])
        self.set_stock("default/hypr/bindings/extra.lua", "-- new\n")
        self.assertEqual(self.cli("audit")["defaults_changed"], ["bindings"])

    def test_unreadable_baseline_is_reported_and_kept(self):
        self.write(".config/omasync/omarchy-baseline.json", "{broken")
        failure = self.cli("audit", "save", "--yes", fail=True)["failure"]
        self.assertIn(f"Review {self.saved}", failure)
        self.assertEqual(self.saved.read_text(), "{broken")


if __name__ == "__main__":
    unittest.main()

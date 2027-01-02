"""Section order, in-place edits, and launcher placement in Omasync TOML files."""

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

import test_omasync

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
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
            env=test_omasync.isolated_env(
                cls.home, git=False, extra={"OMARCHY_PATH": str(cls.home / "omarchy")}
            ),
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
                    env=test_omasync.isolated_env(home, git=False),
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


if __name__ == "__main__":
    unittest.main()

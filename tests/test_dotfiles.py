"""All writes and Git operations stay inside a disposable HOME."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/dotfiles"


class Dotfiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.home / ".dotfiles"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.cmd("git", "init", "--bare", "-b", "main", self.repo)
        self.write(".config/foo", "one\n")
        self.cli("add", ".config/foo")
        self.initial = self.cli("checkpoint", "First")["id"]

    def cmd(self, *cmd, fail=False):
        p = subprocess.run(
            cmd, check=False, cwd=self.base, env=self.env, text=True, capture_output=True, timeout=20
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False):
        return json.loads(self.cmd(CLI, "--json", *args, fail=fail))

    def py(self, code):
        return self.cmd(
            sys.executable, "-c", f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});" + code
        )

    def write(self, path, data):
        f = self.home / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(data)
        return f

    def test_checkpoint_restore_keeps_history(self):
        f = self.write(".config/foo", "two")
        self.write(".config/new", "untracked")
        self.cli("checkpoint", "<img src='bad'>")
        self.assertIn("+two", self.cli("compare", self.initial))
        self.assertEqual(self.cli("history")[0]["name"], "<img src='bad'>")
        preview = self.cli("restore", self.initial, "--dry-run")
        self.assertEqual(preview, {"action": "restore", "oid": self.initial, "files": [".config/foo"]})
        self.assertEqual(f.read_text(), "two")
        self.cli("restore", self.initial, "--yes")
        self.assertEqual(f.read_text(), "one\n")
        self.assertEqual(len(self.cli("history")), 3)
        self.assertEqual(len(self.cli("tracked")), 1)
        self.assertEqual(self.cli("status")["files"], [])
        f.write_text("uncommitted")
        self.cli("restore", self.initial, "--dry-run", fail=True)
        self.cli("restore", self.initial, "--yes", fail=True)
        self.assertEqual(f.read_text(), "uncommitted")

    def test_checkpoint_selection_preserves_index(self):
        self.write(".config/foo", "updated")
        self.write("also", "not in this commit")
        self.cli("add", "also")
        result = self.cli("checkpoint-files", "--", "", ".config/foo")
        self.assertEqual(result["name"], "Update .config/foo")
        self.assertEqual(self.cli("status")["files"], [{"name": "also", "code": "A "}])
        self.assertNotIn("also", self.cli("compare", self.initial))
        self.cli("checkpoint-files", "--", "Track the extra file", "also")
        self.cli("untrack", "also")
        self.cli("checkpoint-files", "--", "Untrack", "also")
        self.assertTrue((self.home / "also").exists())
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(len(self.cli("tracked")), 1)

    def test_selection_rejects_partial_and_untracked(self):
        self.write(".config/foo", "version 2")
        self.cli("stage", ".config/foo")
        self.write(".config/foo", "version 3")
        self.write("new", "other")
        for args in ([".config/foo"], ["new"], []):
            self.cli("checkpoint-files", "--", "invalid", *args, fail=True)
        self.assertEqual(self.cli("history")[0]["name"], "First")
        self.assertEqual(self.cli("status")["files"][0]["code"], "MM")

    def test_rename_and_delete_selection(self):
        self.write(".config/hypr/input.lua", "input")
        self.cli("add", ".config/hypr/input.lua")
        self.assertEqual(self.cli("checkpoint")["name"], "Update Hyprland configuration")
        (self.home / ".config/foo").rename(self.home / ".config/new")
        self.cli("stage", ".config/foo", ".config/new")
        (self.home / ".config/hypr/input.lua").unlink()
        self.cli("checkpoint-files", "--", "Rename", ".config/new")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/hypr/input.lua", "code": " D"}])
        self.cli("checkpoint-files", "--", "", ".config/hypr/input.lua")
        self.assertEqual(self.cli("tracked"), [{"name": ".config/new", "code": "tracked"}])

    def test_free_model_isolation_and_response(self):
        self.py("""
import json, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
def run(cmd, **options):
    assert cmd[cmd.index("--model")+1] == "opencode/deepseek-v4.1-flash-free"
    assert "--standalone" in cmd and "--archived" in cmd
    assert options["input"] == b"+test" and "+test" not in cmd
    assert set(options["env"]) == {"PATH","HOME","LANG"}
    config = Path(cmd[cmd.index("/tmp/home/.config/opencode/opencode.json")-1])
    agent = json.loads(config.read_text())["agents"]["subject"]
    assert agent["permissions"] == [{"action":"*", "resource":"*", "effect":"deny"}]
    return SimpleNamespace(returncode=0,stdout=json.dumps(event).encode())
with patch.object(s,"models",return_value={s.MODEL:"Free"}), patch.object(Path,"is_file",return_value=True):
    s.subprocess.run = run
    event = {"type":"text","part":{"text":"Use dark theme"}}
    assert s.generate("+test") == "Use dark theme"
    event = {"type":"error","error":{"type":"provider.free-limit","status":429,"retryAfterMs":61000}}
    try: s.generate("+test")
    except ValueError as e: assert "Retry in 2 min" in str(e)
    else: raise AssertionError("expected rate limit")
    for event in [{"type":"error","error":{"status":429}},{"type":"text","part":{"text":"bad"+chr(10)+"reply"}}]:
        try: s.generate("+test")
        except ValueError: pass
        else: raise AssertionError("expected generation failure")
""")

    def test_model_list_handles_cold_start(self):
        self.py("""
import json, suggestion as s
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
def response(data):
    return SimpleNamespace(stdout=json.dumps({"data":data}))
with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep"), \
     patch.object(s.subprocess,"run",side_effect=[response([]),response(["sample"])]) as run, \
     patch.object(s,"free_models",return_value={"opencode/sample":"Sample"}) as free:
    assert s.models()=={"opencode/sample":"Sample"}
    free.assert_called_once_with(["sample"])
    assert run.call_count==2
    assert all(call.args[0][-1]=="/api/model" for call in run.call_args_list)
""")

    def test_model_picker_requires_zero_cost_and_no_fallback(self):
        self.py("""
import suggestion as s
from common import load
from unittest.mock import patch
zero={"input":0,"output":0,"cache":{"read":0,"write":0}}
model={"id":"sample","modelID":"sample","providerID":"opencode","type":"chat","name":"Sample",
       "enabled":True,"status":"active","cost":[zero]}
for change in [{"cost":[]},{"cost":[zero,dict(zero,output=1)]},{"enabled":False},{"type":"image"},
               {"modelID":"alias"},{"providerID":"another"},{"cost":[{"input":0}]}]:
    assert not s.free_models([dict(model,**change)])
options=s.free_models([model])
assert options=={"opencode/sample":"Sample"}
with patch.object(s,"models",return_value=options):
    s.set_model("opencode/sample")
    assert load(s.LOCAL)["checkpoints"]["model"]=="opencode/sample"
    try: s.set_model("opencode/paid")
    except ValueError: pass
    else: raise AssertionError("accepted paid model")
with patch.object(s,"models",return_value={s.MODEL:"Free"}),patch.object(s.subprocess,"run") as run:
    try: s.generate("+example")
    except ValueError: pass
    else: raise AssertionError("fell back to another model")
    run.assert_not_called()
with patch.object(s,"models",return_value={s.MODEL:"Free"}):
    s.set_model(s.MODEL)
    assert "model" not in load(s.LOCAL).get("checkpoints",{})
    assert s.chosen_model()==s.MODEL
with patch.object(s,"models",return_value=options):
    s.set_model("opencode/sample")
""")
        self.assertEqual(self.cli("settings")["model"], "opencode/sample")
        self.cli("validate")

    def test_suggestion_protects_deleted_secrets_and_private_files(self):
        self.write(".config/foo", "password = 'example'")
        self.cli("checkpoint", "sample")
        self.write(".config/foo", "ok")
        self.write(".npmrc", "example")
        self.cli("add", ".npmrc")
        self.assertIn("preview", self.cli("suggest", "--dry-run", ".config/foo"))
        self.py("""
import repository, suggestion
def unexpected(diff): raise AssertionError("generation should have been blocked")
suggestion.generate = unexpected
for path in [".config/foo", ".npmrc"]:
    try: suggestion.suggest(repository.Repo(), [path])
    except ValueError as e: assert "sensitive" in str(e).lower()
    else: raise AssertionError("expected refusal")
""")

    def test_laptop_setup_and_profile_review(self):
        self.py("""
import setup as s
import configuration as cfg
from common import LOCAL, HOME, load, profile
s.choice = lambda prompt,options: "laptop"
s.yes = lambda prompt: "Install" in prompt
s.commit_identity = lambda repo: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
cfg.run = lambda *args: ""
calls = []
run = s.run
s.run = lambda *a,**kw: calls.append(a) if a[0]=="systemctl" else run(*a,**kw)
s.wizard(lambda msg:None, lambda items: items)
assert calls[-1] == ("systemctl","--user","enable","--now","dotfiles.timer")
assert (HOME / ".config/systemd/user/dotfiles.service").is_file()
assert (HOME / ".agents/skills/dotfiles/SKILL.md").is_file()
assert "dotfiles" in cfg.BINDINGS.read_text()
assert "plugins/dotfiles/shell.bash" in (HOME/".bashrc").read_text()
assert load(LOCAL) == {"machine":{"profile":"laptop"}}
assert load(cfg.SHARED)["sync"] == {"check_interval":"30m"}
assert load(cfg.SHARED)["notifications"] == {
    "remote_changes": True, "uncommitted_after": "24h", "unpushed_after": "4h",
}
def cancel(items): raise ValueError("Canceled")
try: cfg.apply("desktop",None,cancel)
except ValueError as e: assert str(e) == "Canceled"
assert profile()=="laptop"
cfg.apply("shared",lambda msg:None,lambda items:items)
assert profile()=="shared"
""")

    def test_setup_preserves_existing_reminder_preferences(self):
        original = '[notifications]\nunpushed_after = "2h"\n'
        shared = self.write(".config/dotfiles/config.toml", original)
        self.py("""
import setup as s
import configuration as cfg
s.choice = lambda prompt, options: "shared"
s.yes = lambda prompt: False
s.commit_identity = lambda repo: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
s.wizard(lambda msg: None, lambda items: items)
assert cfg.config()["notifications"] == {"unpushed_after": "2h"}
""")
        self.assertEqual(shared.read_text(), original)

    def test_suggestion_only_uses_selected_changes(self):
        self.write(".config/foo", "selected")
        self.write("other", "unrelated")
        self.cli("add", "other")
        self.py("""
import suggestion, repository
suggestion.generate = lambda diff: diff
diff = suggestion.suggest(repository.Repo(), [".config/foo"])
assert "+selected" in diff and "unrelated" not in diff
""")
        self.assertEqual(len(self.cli("status")["files"]), 2)
        self.write(".config/foo", 'password = "example"')
        self.assertIn("sensitive", self.cli("suggest", ".config/foo", fail=True)["failure"])

    def test_app_categories(self):
        self.py("""
import apps
for key,kind in {"nut":"system","xpadneo-dkms":"system","opencode":"tui","nodejs":"cli",
                 "bitwarden-cli":"cli","t3code-bin":"native","unknown-package":"unknown"}.items():
    assert apps.package_type(key,"")==kind
""")

    def test_file_operations(self):
        key = ".config/a [x] & spaces"
        f = self.write(key, "x")
        self.cli("add", key)
        self.cli("unstage", key)
        self.cli("ignore", key)
        row = next(r for r in self.cli("ignored") if r["name"] == key)
        self.assertIn(".gitignore:", row["rule"])
        self.cli("unignore", key)
        self.cli("stage", key)
        self.cli("commit", "--staged")
        self.cli("untrack", key)
        self.assertTrue(f.exists())
        self.assertEqual(self.cli("status")["files"][0]["code"], "D ")

    def test_flat_views_and_search_across_pages(self):
        self.write(".gitignore", "/.outside/cache/\n/.outside/private.txt\n")
        (self.home / ".config/empty").mkdir()
        self.write(".config/app/nested/file", "example")
        self.write(".outside/nested/file", "inside a hidden folder")
        self.write(".local/share/example", "inside a previously unscanned folder")
        self.write(".sample [config]/file", "literal folder name")
        self.write(".outside/private.txt", "ignored file")
        self.write("Documents/file", "outside the discovery roots")
        (self.home / ".shortcut").symlink_to("Documents", target_is_directory=True)
        for n in range(252):
            self.write(f".outside/cache/file-{n:03}", "demo")
        files = [row["name"] for row in self.cli("untracked")]
        self.assertEqual(
            set(files),
            {
                ".config/app/nested/file",
                ".gitignore",
                ".local/share/example",
                ".outside/nested/file",
                ".sample [config]/file",
                ".shortcut",
            },
        )
        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertFalse(top["more"])
        self.assertEqual([row["name"] for row in top["rows"]], [".outside/"])
        self.assertTrue(top["rows"][0]["folder"])
        self.assertTrue(top["rows"][0]["partial"])
        outside = self.cli("file-page", "ignored", "0", "--", "", ".outside")
        self.assertEqual(
            [row["name"] for row in outside["rows"]],
            [".outside/cache/", ".outside/private.txt"],
        )
        self.assertTrue(outside["rows"][0]["folder"])
        self.assertFalse(outside["rows"][0]["partial"])
        self.assertFalse(outside["rows"][1]["folder"])
        first = self.cli("file-page", "ignored", "0", "--", "", ".outside/cache")
        self.assertTrue(first["more"])
        self.assertEqual(len(first["rows"]), 250)
        self.assertFalse(first["folder"]["partial"])
        last = self.cli("file-page", "ignored", "250", "--", "", ".outside/cache")
        self.assertFalse(last["more"])
        self.assertEqual(len(last["rows"]), 2)
        self.assertEqual(last["rows"][-1]["name"], ".outside/cache/file-251")
        self.assertEqual(
            [row["name"] for row in self.cli("file-page", "ignored", "0", "--", "FILE-251")["rows"]],
            [".outside/cache/file-251"],
        )

    def test_folders_first_sorting_across_views(self):
        self.write(".z-root", "root file")
        self.write(".a-root", "root file")
        self.write(".config/zeta.conf", "file in config")
        self.write(".config/Alpha/item.conf", "nested file")
        self.write(".config/beta/item.conf", "nested file")
        self.cli("add", ".z-root", ".a-root", ".config/zeta.conf", ".config/Alpha/item.conf")
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]],
            [".config/Alpha/item.conf", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.cli("checkpoint", "Add sample tree")
        self.assertEqual(
            [r["name"] for r in self.cli("tracked")],
            [".config/Alpha/item.conf", ".config/foo", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.write(".b-untracked", "u")
        self.write(".alpha/file.conf", "u")
        self.assertEqual(
            [r["name"] for r in self.cli("untracked")],
            [".alpha/file.conf", ".config/beta/item.conf", ".b-untracked"],
        )

    def test_ignored_drill_down_partial_and_folder_unignore(self):
        self.write(
            ".gitignore",
            "# Global\n*.log\n\n# Dotfiles\n"
            "/.app/*\n!/.app/data/\n/.app/data/*\n!/.app/data/settings.json\n"
            "/.config/only-child/state.json\n"
            "/.config/whole/*\n"
            "/.ssh/\n",
        )
        self.write(".app/cache/blob", "c")
        self.write(".app/data/logs/run.txt", "l")
        self.write(".app/data/settings.json", "{}")
        (self.home / ".app/empty").mkdir(parents=True)
        self.write(".app/tools/cloud/v1/bin", "b")
        self.write(".config/only-child/state.json", "{}")
        self.write(".config/whole/one.conf", "1")
        self.write(".config/whole/two.conf", "2")
        self.write(".ssh/id_sample", "key")
        self.write(".root.log", "log")
        self.cli("add", ".app/data/settings.json")

        # Empty ignored folder and deeply nested ignored folder both browse cleanly.
        empty = self.cli("file-page", "ignored", "0", "--", "", ".app/empty")
        self.assertEqual(empty["rows"], [])
        self.assertTrue(empty["folder"]["can_unignore"])
        nested = self.cli("file-page", "ignored", "0", "--", "", ".app/tools/cloud")
        self.assertEqual([r["name"] for r in nested["rows"]], [".app/tools/cloud/v1/"])
        self.assertTrue(nested["folder"]["can_unignore"])

        # Tracked and untracked views also support folder drill-down and search.
        tracked_top = self.cli("file-page", "tracked", "0", "--", "")
        self.assertEqual([r["name"] for r in tracked_top["rows"]], [".app/", ".config/"])
        tracked_app = self.cli("file-page", "tracked", "0", "--", "", ".app")
        self.assertEqual([r["name"] for r in tracked_app["rows"]], [".app/data/"])
        tracked_search = self.cli("file-page", "tracked", "0", "--", "settings")
        self.assertEqual([r["name"] for r in tracked_search["rows"]], [".app/data/settings.json"])

        # Ignoring a partial folder keeps tracked files unignored and ignores untracked siblings.
        self.write(".config/mix/keep.conf", "k")
        self.write(".config/mix/nested/stay.conf", "s")
        self.write(".config/mix/drop.conf", "d")
        self.cli("add", ".config/mix/keep.conf", ".config/mix/nested/stay.conf")
        untracked_mix = self.cli("file-page", "untracked", "0", "--", "", ".config/mix")
        self.assertTrue(untracked_mix["folder"]["partial"])
        self.assertTrue(untracked_mix["folder"]["can_ignore"])
        self.cli("ignore", ".config/mix")
        self.assertNotIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("ignored")])
        gi = (self.home / ".gitignore").read_text()
        self.assertIn("/.config/mix/*", gi)
        self.assertIn("!/.config/mix/keep.conf", gi)
        self.assertIn("!/.config/mix/nested/stay.conf", gi)
        # Unignoring the partial folder removes the wildcard and redundant negations.
        self.cli("unignore", ".config/mix")
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        gi = (self.home / ".gitignore").read_text()
        self.assertNotIn("/.config/mix/*", gi)
        self.assertNotIn("!/.config/mix/keep.conf", gi)

        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertEqual(
            [r["name"] for r in top["rows"]],
            [".app/", ".config/", ".ssh/", ".root.log"],
        )
        by_name = {r["name"]: r for r in top["rows"]}
        self.assertTrue(by_name[".app/"]["partial"])
        self.assertTrue(by_name[".ssh/"]["protected"])
        self.assertFalse(by_name[".root.log"]["folder"])

        # Drilling into a protected folder is refused.
        self.cli("file-page", "ignored", "0", "--", "", ".ssh", fail=True)

        # Container folder with only an ignored child file is marked partial so folder unignore isn't offered.
        only_child = self.cli("file-page", "ignored", "0", "--", "", ".config/only-child")
        self.assertTrue(only_child["folder"]["partial"])
        self.assertEqual(only_child["folder"]["rule"], "")
        self.assertEqual([r["name"] for r in only_child["rows"]], [".config/only-child/state.json"])

        # Fully ignored folder (via /*) can be browsed and unignored as a whole.
        whole = self.cli("file-page", "ignored", "0", "--", "", ".config/whole")
        self.assertFalse(whole["folder"]["partial"])
        self.assertIn("/.config/whole/*", whole["folder"]["rule"])
        self.assertEqual(
            [r["name"] for r in whole["rows"]],
            [".config/whole/one.conf", ".config/whole/two.conf"],
        )
        self.cli("unignore", ".config/whole")
        self.assertIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/whole/two.conf", [r["name"] for r in self.cli("untracked")])

        # Folder ignore re-excludes the folder cleanly.
        self.cli("ignore", ".config/whole")
        self.assertNotIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn("/.config/whole/", (self.home / ".gitignore").read_text())

        # Search prioritizes non-cache folder and file matches ahead of .cache/.
        self.write(".cache/whole/thumb.png", "img")
        self.write(".gitignore", (self.home / ".gitignore").read_text() + "/.cache/\n")
        hits = self.cli("file-page", "ignored", "0", "--", "whole")["rows"]
        self.assertEqual(hits[0]["name"], ".config/whole/")
        self.assertTrue(hits[0]["folder"])
        self.assertEqual(hits[-1]["name"], ".cache/whole/thumb.png")

    def test_gitignore_tree_sorting_and_custom_comments(self):
        self.write(".config/tool/keep.toml", "k")
        self.write(".config/tool/skip.toml", "s")
        self.write(".z-file", "z")
        self.write(".a-folder/item", "a")
        self.write(
            ".gitignore",
            "*.log\ntmp/\n/Work/\n/Desktop/\n/.z-file\n"
            "/.agents/skills/superwhisper\n/.agents/skills/omarchy-*\n"
            "/.agents/skills/omarchy\n/.agents/skills/dotfiles\n"
            "!/.config/tool/keep.toml\n/.config/tool/*\n/.a-folder/\n",
        )
        self.write(".config/demo.conf", "d")
        self.cli("ignore", ".config/demo.conf")
        text = (self.home / ".gitignore").read_text()
        self.assertEqual(
            text,
            "# Global\n"
            "tmp/\n"
            "*.log\n"
            "\n"
            "# Home\n"
            "/Desktop/\n"
            "/Work/\n"
            "\n"
            "# Dotfiles\n"
            "/.a-folder/\n"
            "/.agents/skills/dotfiles\n"
            "/.agents/skills/omarchy\n"
            "/.agents/skills/omarchy-*\n"
            "/.agents/skills/superwhisper\n"
            "/.config/tool/*\n"
            "!/.config/tool/keep.toml\n"
            "/.config/demo.conf\n"
            "/.z-file\n",
        )
        # Negation still wins after sorting.
        self.assertIn(".config/tool/keep.toml", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/tool/skip.toml", [r["name"] for r in self.cli("ignored")])

        # Intent-to-add files can be checkpointed directly via checkpoint-files.
        self.write(".config/intent.conf", "intent\n")
        self.cmd(
            "git",
            "--git-dir=" + str(self.repo),
            "--work-tree=" + str(self.home),
            "add",
            "-N",
            "--",
            ".config/intent.conf",
        )
        self.assertEqual(self.cli("status")["files"][0], {"name": ".config/intent.conf", "code": " A"})
        self.cli("checkpoint-files", "--", "Add intent file", ".config/intent.conf")
        self.assertIn(".config/intent.conf", [r["name"] for r in self.cli("tracked")])

        # Custom comments are preserved without rewriting manual sections.
        custom = "# My custom notes\n/.z-file\n"
        self.write(".gitignore", custom)
        self.write(".extra", "e")
        self.cli("ignore", ".extra")
        self.assertIn("# My custom notes\n", (self.home / ".gitignore").read_text())

    def test_prepare_cleans_default_exclude_boilerplate(self):
        exclude = self.repo / "info/exclude"
        exclude.write_text(
            "# git ls-files --others --exclude-from=.git/info/exclude\n"
            "# Lines that start with '#' are comments.\n"
            "# For a project mostly in C, the following would be a good set of\n"
            "# *.[oa]\n"
            "/.custom-local\n"
        )
        self.py("import repository; repository.Repo().prepare()")
        text = exclude.read_text()
        self.assertNotIn("mostly in C", text)
        self.assertIn("git ls-files --others --exclude-from=.git/info/exclude", text)
        self.assertIn("/.custom-local", text)
        self.assertIn("/.config/dotfiles/local.toml", text)

    def test_nested_unignore_keeps_siblings_ignored(self):
        self.write(".gitignore", "/.config/cache/\n")
        key = ".config/cache/one/sample [x]"
        for path in [key, ".config/cache/one/other", ".config/cache/two/file"]:
            self.write(path, "demo")
        self.cli("unignore", key)
        self.assertIn(key, [r["name"] for r in self.cli("untracked")])
        self.assertEqual(
            {r["name"] for r in self.cli("ignored")},
            {".config/cache/one/other", ".config/cache/two/file"},
        )
        self.cli("ignore", key)
        self.assertEqual(len(self.cli("ignored")), 3)
        self.cli("unignore", ".config/dotfiles/local.toml", fail=True)

    def test_untrack_ignore_and_rollback(self):
        self.cli("untrack-ignore", ".config/foo", "missing", fail=True)
        self.assertFalse((self.home / ".gitignore").exists())
        self.assertEqual(len(self.cli("tracked")), 1)
        self.cli("untrack-ignore", ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual(self.cli("tracked"), [])
        self.assertEqual(self.cli("ignored")[0]["name"], ".config/foo")

    def test_checkpoint_push_and_rejection(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.write(".config/foo", "change")
        self.write("other", "unrelated")
        self.cli("stage", "other")
        args = ("--yes", "checkpoint-push", "--", "Update sample", ".config/foo")
        self.cli(*args[1:], fail=True)
        saved = self.cli(*args)
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(self.cli("status")["files"], [{"name": "other", "code": "A "}])
        hook = remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.write(".config/foo", "next")
        rejected = self.cli(*args, fail=True)
        self.assertIn("push_error", rejected)
        self.assertEqual(self.cli("history")[0]["id"], rejected["id"])
        self.assertEqual(self.cli("status")["ahead"], 1)

    def test_protected(self):
        for path in (
            ".secrets.env",
            ".ssh/id_rsa",
            ".config/gh/hosts.yml",
            ".config/Bitwarden CLI/data.json",
            ".config/mise/conf.d/dotfiles-bitwarden.toml",
            ".config/dotfiles/local.toml",
        ):
            self.write(path, "# private")
            self.cli("add", path, fail=True)
        for path in ("../outside", ".config", "/etc/passwd", "."):
            self.cli("add", path, fail=True)
        for path in (".dotfiles", ".dotfiles/config", ".dotfiles/subfolder/example"):
            failure = self.cli("add", path, fail=True)["failure"]
            self.assertIn("Git metadata", failure)
        (self.home / "outside").symlink_to(self.base)
        self.cli("add", "outside/test", fail=True)
        self.write("oops", "-----BEGIN OPENSSH PRIVATE KEY-----")
        self.cli("add", "oops", fail=True)
        self.assertEqual(self.cli("status")["files"], [])

    def test_sync_and_divergence(self):
        remote = self.base / "origin"
        other = self.base / "laptop"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        f = other / ".config/foo"
        f.write_text("remote")
        self.cmd("git", "-C", other, "commit", "-am", "laptop")
        self.cmd("git", "-C", other, "push")
        self.assertEqual(self.cli("fetch")["behind"], 1)
        self.write(".config/foo", "local edit")
        self.cli("--yes", "checkpoint-push", "--", "blocked", ".config/foo", fail=True)
        self.assertEqual(self.cli("history")[0]["id"], self.initial)
        self.write(".config/foo", "one\n")
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "remote")
        f.write_text("again")
        self.cmd("git", "-C", other, "commit", "-am", "another")
        self.cmd("git", "-C", other, "push")
        self.write(".config/foo", "desktop")
        self.cli("commit")
        self.cli("sync", "--yes", fail=True)
        self.assertEqual((self.home / ".config/foo").read_text(), "desktop")
        self.assertEqual(self.cli("status")["ahead"], 1)

    def test_sync_dry_run_previews(self):
        remote = self.base / "origin"
        other = self.base / "laptop"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        new_branch = self.cli("push", "--dry-run")
        self.assertEqual(new_branch["action"], "push")
        self.assertEqual(new_branch["branch"], "main")
        self.assertEqual(new_branch["upstream"], "")
        self.cli("push", "--yes")
        self.assertEqual(self.cli("pull", "--dry-run")["action"], "noop")
        self.assertEqual(self.cli("push", "--dry-run")["ahead"], 0)
        self.write(".config/foo", "local-edit")
        sync_preview = self.cli("sync", "--dry-run")
        self.assertEqual(sync_preview["action"], "sync")
        self.assertEqual(sync_preview["files"], [".config/foo"])
        self.cli("commit", "local commit")
        push_preview = self.cli("push", "--dry-run")
        self.assertEqual(push_preview["action"], "push")
        self.assertEqual(push_preview["ahead"], 1)
        self.assertEqual(push_preview["upstream"], "origin/main")
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        (other / ".config/foo").write_text("incoming")
        self.cmd("git", "-C", other, "commit", "-am", "incoming")
        self.cmd("git", "-C", other, "push")
        pull_preview = self.cli("pull", "--dry-run")
        self.assertEqual(pull_preview["action"], "pull")
        self.assertEqual(pull_preview["files"], [".config/foo"])
        self.assertEqual((self.home / ".config/foo").read_text(), "local-edit")
        self.cli("push", "--dry-run", fail=True)
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "incoming")

    def test_setup_menu_visible_and_selection_captured(self):
        gum = self.write(
            "bin/gum",
            '#!/bin/sh\nprintf "%s\\n" "$3" >&2\nIFS= read -r first\nprintf "%s\\n" "$first"\n',
        )
        gum.chmod(0o755)
        self.env["PATH"] = str(gum.parent) + os.pathsep + self.env["PATH"]
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});"
                    "import setup; print(setup.choice('Connect your dotfiles', "
                    "['GitHub or Git URL', 'Start locally']))"
                ),
            ],
            env=self.env,
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(result.stderr.strip(), "Connect your dotfiles")
        self.assertEqual(result.stdout.strip(), "GitHub or Git URL")

    def test_github_web_login_and_existing_auth(self):
        self.py("""
import setup as s, os
from unittest.mock import Mock
for key in ("GH_TOKEN","GITHUB_TOKEN"):
    os.environ.pop(key,None)
for ssh in (True,False):
    s.shutil.which=lambda exe: None
    s.setup_bitwarden=lambda confirm: True
    s.choice=lambda title,opts: opts[1] if ssh or title!="Authentication" else opts[0]
    s.run=Mock(side_effect=["","","","example","example/dots"])
    url,helper=s.remote_choice(lambda msg:None)
    commands=[c.args for c in s.run.call_args_list]
    assert commands[0]==("omarchy","pkg","add","curated","github-cli")
    assert commands[2]==("gh","auth","login","--hostname","github.com","--web","--git-protocol",
                         "ssh" if ssh else "https","--skip-ssh-key")
    assert url==("git@github.com:" if ssh else "https://github.com/")+"example/dots.git"
    assert helper==("" if ssh else "!gh auth git-credential")
s.shutil.which=lambda exe:exe
s.run=Mock(return_value="example")
assert s.github_login(None,False)=="example" and s.run.call_count==1
s.choice=lambda title,opts:opts[-1]
s.input=lambda msg:"git@example.org:owner/repo.git"
assert s.remote_choice(None)==("git@example.org:owner/repo.git","") and s.run.call_count==1
""")

    def test_bitwarden_agent_retry_and_fallback(self):
        output = self.py("""
import os,socket,setup as s,subprocess
from unittest.mock import Mock
sock=s.HOME/".bitwarden-ssh-agent.sock"
s.shutil.which=lambda exe: exe if exe in ("ssh-add","bitwarden-desktop") else None
s.subprocess.Popen=Mock()
s.run=Mock(side_effect=AssertionError("unexpected package transaction"))
assert "missing" in s.bitwarden_agent()
s.input=lambda msg:"h"
assert s.setup_bitwarden(None) is False
assert s.subprocess.Popen.call_args.args[0]==["bitwarden-desktop"]
with socket.socket(socket.AF_UNIX) as agent:
    agent.bind(str(sock))
    s.subprocess.run=Mock(side_effect=[subprocess.TimeoutExpired("ssh-add",10),
        subprocess.CompletedProcess([],2),subprocess.CompletedProcess([],1),
        subprocess.CompletedProcess([],0,stdout="private-comment")])
    assert "respond" in s.bitwarden_agent()
    assert "reach" in s.bitwarden_agent()
    s.input=lambda msg:""
    assert s.setup_bitwarden(None)
    assert os.environ["SSH_AUTH_SOCK"]==str(sock)
    assert s.subprocess.run.call_args.kwargs["stdout"]==subprocess.DEVNULL
""")
        self.assertIn("no available keys", output)
        self.assertNotIn("private-comment", output)

    def test_fine_grained_token_clone_scopes_credentials_to_repo(self):
        self.write("helpers/git-credential-libsecret", "")
        self.py("""
import setup as s
s.choice=lambda title,opts:opts[2]
s.input=lambda prompt:"example/dots"
s.yes=lambda msg:True
real=s.run
commands=[]
def run(*cmd,**kw):
    commands.append(cmd)
    if cmd==("git","--exec-path"): return str(s.HOME/"helpers")
    if cmd[0]=="omarchy":return ""
    assert cmd[:3]==("git","clone","--bare") and cmd[-2]=="https://github.com/example/dots.git"
    return real(*cmd[:-2],s.HOME/".dotfiles",cmd[-1],**kw)
s.run=run
repo=s.Repo(s.HOME/"other.git")
s.clone(repo,lambda msg:None)
assert commands[1]==("omarchy","launch","browser","https://github.com/settings/personal-access-tokens")
assert repo.git("config","--local","--get-all","credential.https://github.com.helper")=="\\nlibsecret"
assert repo.git("config","--local","--get","credential.https://github.com.useHttpPath")=="true"
assert not s.Repo().git("config","--get","credential.https://github.com.helper",check=False)
for invalid in ("user:pass@github.com/repo","../dots","name/..","owner/a/b"):
    s.input=lambda prompt:invalid
    try:s.token_remote()
    except ValueError:pass
    else:raise AssertionError("accepted invalid repository")
""")

    def test_checkout_and_backup(self):
        # A tracked path inside Git's directory must never be restored there.
        git = ["git", "--git-dir", self.repo, "--work-tree", self.home]
        self.write(".dotfiles/example", "keep local")
        self.cmd(*git, "add", ".dotfiles/example")
        self.cmd(*git, "commit", "-m", "Fixture with protected path")
        self.write(".dotfiles/example", "unchanged")
        clone = self.home / ".test"
        self.cmd("git", "clone", "--bare", self.repo, clone)
        self.write(".config/foo", "keep me")
        self.py("from setup import checkout,Repo; checkout(Repo('~/.test'),lambda message:None)")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual((self.home / ".dotfiles/example").read_text(), "unchanged")
        backups = list(self.home.glob(".local/state/dotfiles/backups/*/.config/foo"))
        self.assertEqual(backups[0].read_text(), "keep me")

    def test_profiles(self):
        config = self.write(
            ".config/dotfiles/config.toml", 'version=1\n[apps]\ninstall = [\n "test",\n]\n# retain\n'
        )
        self.write(".config/dotfiles/profiles/laptop.toml", '[apps]\nremove=["test"]\ninstall=["abc"]')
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
        self.assertEqual(set(examples), {"config.toml", "desktop.toml", "laptop.toml"})
        for filename, text in examples.items():
            self.assertNotIn("bar", tomllib.loads(text), filename)
        for filename in ("desktop.toml", "laptop.toml"):
            self.write(f".config/dotfiles/profiles/{filename}", examples[filename])
        profiles = self.cli("profile", "list")["profiles"]
        self.assertIn("desktop", profiles)
        self.assertIn("laptop", profiles)
        for layer in (".config/dotfiles/config.toml", ".config/dotfiles/profiles/laptop.toml"):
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
                f".config/dotfiles/profiles/{name}",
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

    def test_local_settings_do_not_block_sync_or_checkpoint_push(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        shell = self.write(".config/omarchy/shell.json", '{"version":1}')
        self.cli("add", str(shell))
        self.cli("checkpoint", "Track layout")
        self.cli("push", "--yes")
        self.write(".config/dotfiles/templates/shell.json", "invalid, must never be loaded")
        self.write(".config/superwhisper/preferences.json", '{"useDefaultInputDevice":true}')
        shell.write_text('{"version":1,"bar":{"layout":{}}}')
        self.write(".config/foo", "selected change")
        saved = self.cli("--yes", "checkpoint-push", "--", "Selected change", ".config/foo")
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]], [".config/omarchy/shell.json"]
        )
        self.cli("sync", "--yes")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(self.cli("status")["ahead"], 0)
        self.assertEqual(
            self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(),
            self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip(),
        )

    def test_dry_run(self):
        self.cli("discard", ".config/foo", "--dry-run")
        self.cli("settings", "checks", "30m", "--dry-run")
        self.assertFalse((self.home / ".config/dotfiles/local.toml").exists())
        self.assertFalse((self.home / ".config/dotfiles/config.toml").exists())
        self.assertEqual(tomllib.loads((ROOT / "examples/config.toml").read_text())["version"], 1)

    def test_plain_text(self):
        view = "\n".join(p.read_text() for p in ROOT.rglob("*.qml"))
        self.assertEqual(view.count("Text {"), view.count("textFormat: Text.PlainText"))
        self.assertNotIn("Text.AutoText", view)
        self.assertIn("text: Safe.tipText(message)", view)
        self.assertIn(
            'tooltipText: Safe.tipText(row.panel.t("tip.install").arg(row.panel.displayName(row.entry)))',
            view,
        )
        plugin = (ROOT / "Dotfiles.qml").read_text()
        self.assertIn('return translations.t("status." + root.indicator)', plugin)
        self.assertIn('translations.t("status.dirtyBehind")', plugin)
        self.assertIn('translations.t("status.conflict")', plugin)
        self.assertNotIn("bar.run(", view)
        self.assertNotIn("shell=True", (ROOT / "lib/common.py").read_text())

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the QML JavaScript helper")
    def test_tooltip_text(self):
        helper = (ROOT / "components/Safe.js").read_text().removeprefix(".pragma library")
        value = 'Install <img src="https://example.invalid/icon">\x01\n' + "x" * 400
        result = self.cmd("node", "-e", helper + f"\nprocess.stdout.write(tipText({json.dumps(value)}))")
        self.assertEqual(len(result), 360)
        self.assertTrue(result.startswith('Install ‹img src="https://example.invalid/icon"› \n'))

    def test_protected_path_never_in_diff(self):
        self.write(".config/gh/hosts.yml", "example-credential")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/gh/hosts.yml")
        self.assertNotIn("example-credential", self.cli("diff"))
        self.cli("diff", ".config/gh/hosts.yml", fail=True)
        self.cli("checkpoint", fail=True)

    def test_curated_install_and_source_override(self):
        result = self.py("""
import apps,json
apps.run=lambda *args,**kw: 'pkg'
row=dict(name="brave-origin-bin",route=["browser","brave-origin"],manual=False,aur=False)
commands=[apps.command(row,"install")]
row["manual"]=True
commands.append(apps.command(row,"install"))
row.update(aur=True,manual=False)
commands.append(apps.command(row,"install"))
print(json.dumps(commands))
""")
        self.assertEqual(
            json.loads(result),
            [
                ["omarchy", "install", "browser", "brave-origin"],
                ["omarchy", "pkg", "add", "brave-origin-bin"],
                ["yay", "-Sa", "--", "brave-origin-bin"],
            ],
        )

    def test_node_conflict_uses_standalone_bitwarden(self):
        self.write(".config/dotfiles/config.toml", '[apps]\ninstall=["bitwarden-cli"]')
        self.py("""
import apps,configuration as c
from types import SimpleNamespace
apps.shutil=SimpleNamespace(which=lambda name:name)
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
provider="nodejs"
installed=False
calls=[]
def run(*args,**kw):
    global installed
    if args[:2]==("pacman","-Si"):return "Depends On      : nodejs-lts-jod  argon2  semver\\nOptional Deps : None"
    if args[:2]==("pacman","-Qq"):return provider
    if args[0]=="pacman":return ""
    if args[:2]==("mise","which"):return "bitwarden" if installed else ""
    assert args==("mise","use","--path",str(apps.BW_MISE),"bitwarden@latest")
    calls.append(args)
    installed=True
apps.run=run
row=c.plan()[0]["app"]
for provider in ("nodejs-lts-jod",""):
    assert apps.command(row,"install")==["omarchy","pkg","add","bitwarden-cli"]
provider="nodejs"
assert not apps.node_conflict("Depends On : nodejs\\nOptional Deps : nodejs-lts-jod")
try: apps.command(dict(row,manual=True),"install")
except apps.InstallError:pass
else:raise AssertionError("overrode explicit package source")
assert apps.command(dict(row,aur=True),"install")[0]=="yay"
confirmed=[]
assert c.apply(None,confirmed.append,lambda items:items)["applied"]==1
assert len(calls)==1 and "standalone" in confirmed[0]
assert not c.plan()
assert apps.inventory(c.config())[0]["source"]=="mise"
assert not c.LOCAL.exists()
""")

    def test_install_failure_recovery(self):
        self.write(".config/dotfiles/config.toml", '[apps]\ninstall=["one","two"]')
        self.py("""
import apps,configuration as c
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
attempts=[]
def run(*args,**kw):
    if args[0]=="pacman":return "package" if args[1]=="-Si" else ""
    attempts.append(args[-1])
    if args[-1]=="one":raise ValueError("omarchy exited with 1")
apps.run=run
choose=lambda items:items
try:c.apply(None,lambda msg:None,choose)
except apps.InstallError:pass
else:raise AssertionError("ignored failure without consent")
assert attempts==["one"]
steps=iter(["retry","skip"])
result=c.apply(None,lambda msg:None,choose,lambda key,e:next(steps))
assert result["skipped"]==["one"] and result["applied"]==1
assert attempts==["one","one","one","two"] and not c.LOCAL.exists()
c.apply(None,lambda msg:None,choose,lambda key,e:"ignore")
assert c.config()["apps"]["install"]==["two"]
assert c.load(c.LOCAL)["apps"]["ignore"]==["one"]
assert c.load(c.SHARED)["apps"]["install"]==["one","two"]
""")

    def test_launcher_types(self):
        cases = {
            "web": ('Exec=omarchy-launch-webapp "https://example.org/"', "web"),
            "handler": ("Exec=omarchy-webapp-handler-hey %u", "web"),
            "app": ("Exec=/usr/bin/chromium --app=https://example.org", "web"),
            "tui": ("Exec=omarchy-launch-tui btop\nTerminal=false", "tui"),
            "terminal": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e gitui", "tui"),
            "stock": ("Exec=htop\nTerminal=true", "tui"),
            "native": ("Exec=localsend\n[Desktop Action Other]\nExec=omarchy-launch-tui htop", "native"),
            "invalid": ('Exec="unterminated', "unknown"),
            "inert": ("Exec=touch should-never-exist", "native"),
        }
        for title, (entry, _) in cases.items():
            self.write(f"{title}.desktop", f"[Desktop Entry]\n{entry}\n")
        actual = self.py("""
import apps,json
print(json.dumps({p.stem:apps.launcher_type(p) for p in apps.HOME.glob("*.desktop")}))
""")
        self.assertEqual(json.loads(actual), {title: kind for title, (_, kind) in cases.items()})
        self.assertFalse((self.base / "should-never-exist").exists())

    def test_app_types_and_preferences_are_independent_of_installation(self):
        self.write("stock/applications/Maps.desktop", "[Desktop Entry]\nExec=omarchy-launch-webapp %u")
        self.write(
            ".local/share/applications/Monitor.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui btop"
        )
        rows = self.py("""
import apps,json
apps.OM = apps.HOME/"stock"
apps.defaults = lambda: {"localsend","btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps","Monitor"}
apps.run = lambda *args,**kw: "localsend 1.0\\nbtop 1.0" if args[1]=="-Q" else ""
cfg={"apps":{"remove":["localsend"]},"webapps":{"install":["Maps"]}}
print(json.dumps({r["name"]:[r["app_type"], r["installed"], r["desired"]]
                  for r in apps.inventory(cfg,"defaults")}))
""")
        self.assertEqual(
            json.loads(rows),
            {
                "localsend": ["native", True, "remove"],
                "btop": ["tui", True, ""],
                "launcher:Maps": ["web", False, "install"],
                "launcher:Monitor": ["tui", True, ""],
            },
        )

    def test_bindings_and_conflicts(self):
        result = self.py("""
import configuration as c
cfg=c.merge([{"keybindings":{"add":[{"key":"SUPER + CTRL + G","panel":"dotfiles"}]}}])
c.run=lambda *args: 'SUPER CTRL + G   → Existing'
try: c.bindings(cfg, "")
except ValueError as e: print(e)
else:raise AssertionError("overrode an existing shortcut")
""")
        self.assertIn("already in use", result)

    def test_bindings_preserve_concurrent_edits_and_roll_back_errors(self):
        self.write(".config/dotfiles/config.toml", '[keybindings]\nremove = ["SUPER + E"]\n')
        self.py("""
import configuration as c
c.apps.inventory = lambda config: []
c.run = lambda *a, **kw: "invalid" if a[1]=="configerrors" else ""
c.BINDINGS.parent.mkdir(parents=True)
def edit(message): c.BINDINGS.write_text("-- edited")
for confirm, error in [(edit,"changed"), (lambda msg:None,"invalid")]:
    try: c.apply(None,confirm,lambda items:items)
    except ValueError as e: assert error in str(e)
    else: raise AssertionError("unexpected binding write")
    assert c.BINDINGS.read_text()=="-- edited"
""")

    def test_custom_web_capture_plan_repair_and_forget(self):
        self.write(".config/dotfiles/config.toml", "version=1\n# Preserve this comment\n")
        self.write(".config/dotfiles/profiles/laptop.toml", "[apps]\ninstall=[]\n")
        self.write(
            ".local/share/applications/Example.desktop",
            """[Desktop Entry]
Name=Example
Type=Application
Exec=omarchy-launch-webapp "https://example.org/a%%20b"
Icon=example
""",
        )
        icon = self.write(".local/share/icons/hicolor/256x256/apps/example.png", "")
        icon.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
        )
        result = self.py("""
import apps,configuration as c,launchers as l,json
from pathlib import Path
apps.defaults=lambda:set()
apps.catalog=lambda:{}
apps.launchers=lambda:set()
apps.run=lambda *a,**kw:""
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args[:4])
    dest=Path(kw['env']['HOME'])/'.local/share/applications/Example.desktop'
    dest.parent.mkdir(parents=True)
    dest.write_text('[Desktop Entry]\\nName=Example\\nType=Application\\nIcon=example\\nExec=omarchy-launch-webapp "https://example.org/a%%20b"\\n')
l.run=native
key="launcher:Example"
saved=c.remember(key,"install","shared")
assert c.plan()==[]
assert l.definitions(c.config())['Example'][1]['url']=='https://example.org/a%20b'
c.remember(key,"remove","laptop")
assert c.plan("laptop")[0]["kind"]=="remove" and not c.plan()
c.remember(key,"forget","laptop")
assert not c.plan("laptop")
file=l.DESKTOP/'Example.desktop'
file.write_text(file.read_text().replace("example.org","different.example"))
assert c.plan()[0]["app"]["change"]=="Launch target changed"
file.unlink()
(l.ICONS/'example.png').unlink()
assert c.plan()[0]["name"]==key
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
(l.ICONS/'example.png').write_bytes(b'corrupt')
assert c.plan()[0]["app"]["change"]
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
c.remember(key,"remove","shared")
c.apply(None,lambda msg:None,lambda items:items)
assert not file.exists() and not c.plan()
c.remember(key,"forget","shared")
assert key not in [r["name"] for r in apps.inventory(c.config())]
print(json.dumps([saved["track_icon"],calls]))
""")
        path, calls = json.loads(result)
        self.assertEqual((self.home / path).read_bytes(), icon.read_bytes())
        self.assertEqual(calls, [["omarchy", "webapp", "install", "Example"]] * 2)
        self.assertIn("# Preserve", (self.home / ".config/dotfiles/config.toml").read_text())

    def test_create_tui_and_local_favicon(self):
        self.py("""
import launchers as l,configuration as c
from pathlib import Path
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args)
    dest=Path(kw["env"]["HOME"])/".local/share/applications"/(args[3]+".desktop")
    dest.parent.mkdir(parents=True)
    dest.write_text("[Desktop Entry]")
l.run=native
l.favicon=lambda url: l.PNG+b"1234IHDR"+b"\\x00\\x00\\x00\\x01"*2
for args in [["web","Docs","https://example.org","","local"],["tui","Monitor","btop","terminal","shared","float"]]:
    l.create(args,["shared","local"],c.config(),lambda msg:None)
assert calls[1]==("omarchy","tui","install","Monitor","btop","float","terminal")
assert l.icon_source(l.definitions(c.config())["Docs"][1])==l.STATE/"icons/docs.png"
assert "Docs" not in c.SHARED.read_text()
assert not (c.CONFIG/"icons/docs.png").exists()
assert l.definitions(c.config())["Monitor"][1]["command"]=="btop"
""")

    def test_reject_unsafe_launchers(self):
        for title, url in [
            ("../Example", "https://example.org"),
            ("Docs", "file:///etc/passwd"),
            ("Docs", "https://secret@example.org/"),
            ("Docs", "https://example.org/\\nExec=bad"),
        ]:
            self.cli("apps", "create", "web", title, url, "browser", "--yes", fail=True)
        self.cli("apps", "create", "tui", "Test", "sh -c whoami", "terminal", "--yes", fail=True)
        self.assertFalse((self.home / ".config/dotfiles/config.toml").exists())
        self.write(
            ".local/share/applications/Test.desktop",
            "[Desktop Entry]\nName=Test\nType=Application\nIcon=test\nExec=sh -c 'echo test'\n",
        )
        self.write(
            ".config/dotfiles/config.toml", '[[launchers.web]]\nname="Test"\nurl="https://example.org"\n'
        )
        self.py("""
import launchers as l,configuration as c
assert not l.inspect_entry("Test")
row=l.metadata("Test",l.definitions(c.config())["Test"],True)
assert row["protected"] and row["change"]
""")
        self.write(
            ".config/dotfiles/config.toml",
            '[[launchers.web]]\nname="Test"\nurl="https://example.org"\nicon="../other.png"\n',
        )
        self.cli("validate", fail=True)

    def test_favicon_uses_only_origin_and_never_shares_local_override(self):
        self.write(
            ".config/dotfiles/local.toml",
            '[[launchers.web]]\nname="Docs"\nurl="https://private.example/"\n',
        )
        self.py("""
import configuration as c,launchers as l
from types import SimpleNamespace
c.apps.launchers=lambda:set()
calls=[]
def fetch(args,**kw):
    calls.append(args[-1])
    return SimpleNamespace(returncode=0,stdout=b"not an image")
l.subprocess.run=fetch
assert l.favicon("https://example.org/path?query=private") is None
assert len(calls)==3 and all(url.startswith("https://example.org/") and "private" not in url for url in calls)
try: c.remember("launcher:Docs","install","shared")
except ValueError: pass
else: raise AssertionError("shared a local URL")
assert not c.SHARED.exists()
""")

    def test_interval_and_reminders_stay_above_custom_launchers(self):
        reminders = '# Local reminders\n[notifications]\nuncommitted_after = "2h"\n'
        for initial in ("", reminders, (ROOT / "examples/config.toml").read_text()):
            shared = self.write(".config/dotfiles/config.toml", initial)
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
            expected = ["[sync]", "[notifications]"] if initial else ["[sync]"]
            self.assertEqual(
                headers[headers.index("[sync]") :], expected + ["[[launchers.tui]]", "[[launchers.web]]"]
            )
            self.assertEqual(tomllib.loads(text)["sync"]["check_interval"], "4h")
            if initial == reminders:
                self.assertIn(reminders, text)

    def test_shared_interval_and_overrides(self):
        self.assertEqual(self.cli("info")["checks"], "30m")
        local = self.write(".config/dotfiles/local.toml", '[machine]\nprofile="laptop"\n')
        self.write(".config/dotfiles/profiles/laptop.toml", '[sync]\ncheck_interval="1h"')
        self.assertEqual(self.cli("settings", "checks", "4h"), {"checks": "1h", "sharedChecks": "4h"})
        shared = self.home / ".config/dotfiles/config.toml"
        self.assertEqual(tomllib.loads(shared.read_text()), {"sync": {"check_interval": "4h"}})
        self.assertNotIn("sync", tomllib.loads(local.read_text()))
        local.write_text(local.read_text() + '[sync]\ncheck_interval="off"')
        self.assertEqual(self.cli("settings")["checks"], "off")
        self.assertEqual(self.cli("info")["sharedChecks"], "4h")
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/dotfiles/network.json").exists())
        self.assertTrue((self.home / ".local/state/dotfiles/status.json").exists())
        shared.write_text('[sync]\ncheck_interval="1m"')
        self.cli("validate", fail=True)

    def notification_fixture(self):
        self.write(".config/dotfiles/local.toml", '[machine]\nprofile="shared"')
        for program in ("omarchy", "omarchy-shell"):
            stub = self.write(
                "bin/" + program,
                """#!/usr/bin/env python3
import json, pathlib, sys
with (pathlib.Path.home() / "messages").open("a") as f:
    print(json.dumps(sys.argv[1:]), file=f)
""",
            )
            stub.chmod(0o755)
        self.env["PATH"] = str(stub.parent) + os.pathsep + self.env["PATH"]
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.other = self.base / "other"
        self.cmd("git", "clone", remote, self.other)
        self.messages = self.write("messages", "")

    def incoming_commit(self, content, path=".config/foo"):
        (self.other / path).parent.mkdir(exist_ok=True, parents=True)
        (self.other / path).write_text(content)
        self.cmd("git", "-C", self.other, "add", "--", path)
        self.cmd("git", "-C", self.other, "commit", "-m", "<img src='untrusted'>")
        self.cmd("git", "-C", self.other, "push")

    def alerts(self):
        return [json.loads(line) for line in self.messages.read_text().splitlines()]

    def test_pulled_interval_controls_next_tick(self):
        self.notification_fixture()
        self.incoming_commit('[sync]\ncheck_interval="off"\n', ".config/dotfiles/config.toml")
        self.cli("pull", "--yes")
        self.assertEqual(self.cli("info")["checks"], "off")
        self.incoming_commit("another change")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 0)
        self.assertEqual(self.alerts(), [])
        self.cli("settings", "checks", "30m")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 1)
        self.assertEqual(self.alerts()[-1][3], "Dotfiles update needs review")
        self.assertEqual(
            self.cli("status")["files"], [{"name": ".config/dotfiles/config.toml", "code": " M"}]
        )

    def test_local_only_and_unreachable_origin(self):
        self.write(".config/dotfiles/local.toml", '[machine]\nprofile="shared"')
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/dotfiles/network.json").exists())
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cli("fetch")
        self.cmd("git", "--git-dir", self.repo, "remote", "set-url", "origin", self.base / "missing")
        self.cmd(CLI, "tick")
        self.assertTrue(self.cli("status")["error"])
        self.assertEqual(self.alerts(), [])

    def test_sticky_remote_changes_and_pull_cleanup(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cmd(CLI, "tick")
        self.cmd(CLI, "tick")
        self.assertEqual(
            self.alerts(),
            [
                [
                    "notification",
                    "send",
                    "--sticky",
                    "Dotfiles update available",
                    "1 incoming commit. Ready to pull.",
                    "--exec",
                    "omarchy-shell",
                    "dotfiles",
                    "open",
                ]
            ],
        )
        f = self.write(".config/foo", "edit")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-2], ["notifications", "dismiss", "Dotfiles update available"])
        self.assertIn("Review uncommitted changes", self.alerts()[-1][4])
        self.cli("pull", "--yes", fail=True)
        self.assertEqual(f.read_text(), "edit")
        self.assertEqual(len(self.alerts()), 3)
        f.write_text("one\n")
        self.incoming_commit("next")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 1)
        self.cli("fetch")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][4], "2 incoming commits. Ready to pull.")
        self.cli("pull", "--yes")
        self.assertEqual(f.read_text(), "next")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", "Dotfiles update available"])
        self.assertNotIn(
            "remote", json.loads((self.home / ".local/state/dotfiles/tick.json").read_text())
        )

    def test_divergence_and_unresolved_conflicts(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        f = self.write(".config/foo", "local")
        self.cli("checkpoint", "local")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][4], "1 incoming commit. 1 local commit. Integrate manually.")
        self.assertEqual(f.read_text(), "local")
        self.assertFalse(self.cli("status")["conflict"])
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "--work-tree",
            self.home,
            "merge",
            "--no-commit",
            "origin/main",
            fail=True,
        )
        self.assertTrue(self.cli("status")["conflict"])
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Dotfiles has unresolved conflicts")

    def test_blocked_pull_and_notification_controls(self):
        self.notification_fixture()
        self.incoming_commit("remote", "existing")
        local = self.write("existing", "local")
        self.cli("settings", "checks", "off")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 0)
        self.cli("fetch")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts(), [])
        config = self.write(".config/dotfiles/config.toml", "[notifications]\nremote_changes=false")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts(), [])
        config.write_text("[notifications]\nremote_changes=true")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Dotfiles pull blocked")
        self.assertEqual(local.read_text(), "local")
        self.cli("settings", "checks", "off")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", "Dotfiles pull blocked"])

    def test_reminder_timing_and_delivery_retry(self):
        self.notification_fixture()
        self.write(
            ".config/dotfiles/config.toml",
            '[notifications]\nuncommitted_after="1h"\nunpushed_after="30m"',
        )
        self.write(".config/foo", "checkpoint")
        self.cli("checkpoint", "local")
        self.write(".config/foo", "edit")
        self.py("""
import notifications as n
from repository import Repo
from unittest.mock import patch
repo = Repo()
with patch.object(n.time, "time", side_effect=[10000,11799,11800,13600,13601]), \
     patch.object(repo, "fetch") as fetch:
    for i in range(5):
        n.tick(repo)
        assert fetch.call_count == [1,1,2,3,3][i]
""")
        self.assertEqual(
            [a[3] for a in self.alerts()],
            ["Dotfiles has unpushed commits", "Dotfiles has uncommitted changes"],
        )
        for alert in self.alerts():
            self.assertEqual(alert[:3], ["notification", "send", "--sticky"])
            self.assertEqual(alert[-4:], ["--exec", "omarchy-shell", "dotfiles", "open"])
        self.incoming_commit("new")
        self.cli("fetch")
        self.py("""
import notifications as n
from repository import Repo
from unittest.mock import patch
with patch.object(n, "run", side_effect=ValueError("offline")):
    n.tick(Repo())
""")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Dotfiles branches diverged")

    def test_sticky_local_reminders_clear_independently_and_restart(self):
        self.notification_fixture()
        shared = self.write(
            ".config/dotfiles/config.toml",
            '[sync]\ncheck_interval="off"\n[notifications]\nuncommitted_after="1h"\nunpushed_after="1h"\n',
        )
        self.write(".config/foo", "one outgoing checkpoint")
        self.cli("checkpoint", "local")
        self.write(".config/foo", "pending edit")

        def tick_at(*times):
            self.py(f"""
import notifications as n
from repository import Repo
from unittest.mock import patch
for now in {times!r}:
    with patch.object(n.time, "time", return_value=now):
        n.tick(Repo())
""")

        tick_at(10000, 13599)
        self.assertEqual(self.alerts(), [])
        tick_at(13600, 14000)
        self.assertEqual(len(self.alerts()), 2)
        changes, commits = [a[3] for a in self.alerts()]
        self.assertNotEqual(changes, commits)
        self.cli("checkpoint", "another checkpoint")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", changes])
        tick_at(14100)
        self.assertEqual(len(self.alerts()), 3)
        self.cli("push", "--yes")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", commits])
        self.write(".config/foo", "new edits")
        tick_at(15000, 18599)
        self.assertEqual(len(self.alerts()), 4)
        tick_at(18600)
        self.assertEqual(self.alerts()[-1], self.alerts()[0])
        shared.write_text('[sync]\ncheck_interval="off"\n[notifications]\nuncommitted_after="off"\n')
        tick_at(18700, 18800)
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", changes])
        self.assertEqual(len(self.alerts()), 6)

    def test_setup_tasks_merge_profiles_and_local(self):
        self.write(".config/dotfiles/config.toml", '[setup]\nrun = ["shared-task"]\n')
        self.write(".config/dotfiles/profiles/laptop.toml", '[setup]\nrun = ["laptop-task"]\n')
        self.write(".config/dotfiles/profiles/desktop.toml", '[setup]\nrun = ["desktop-task"]\n')
        self.write(
            ".config/dotfiles/local.toml",
            '[machine]\nprofile = "laptop"\n\n[setup]\nrun = ["local-task"]\n',
        )
        for task in ("shared-task", "laptop-task", "desktop-task", "local-task"):
            install = self.write(
                f".config/dotfiles/setup/{task}/install",
                f'#!/bin/sh\necho {task} >> "$HOME/marker"\n',
            )
            install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert c.config("laptop")["setup"]["run"] == ["shared-task", "laptop-task", "local-task"]
assert c.config("desktop")["setup"]["run"] == ["shared-task", "desktop-task", "local-task"]
for which, expected in [("laptop", ["shared-task", "laptop-task", "local-task"]),
                        ("desktop", ["shared-task", "desktop-task", "local-task"])]:
    rows = c.plan(which)
    assert sorted(row["name"] for row in rows if row["kind"] == "setup") == sorted(expected)
assert not (HOME / "marker").exists()
c.apply("laptop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "laptop-task", "local-task", "shared-task"]
assert [row["name"] for row in c.plan("desktop")] == ["desktop-task"]
c.apply("desktop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "desktop-task", "laptop-task", "local-task", "shared-task"]
assert c.profile() == "desktop" and not c.plan()
""")

    def test_setup_task_plan_execution_cancel_and_receipt(self):
        self.write(".config/dotfiles/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/dotfiles/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        asset = self.write(".config/dotfiles/setup/example/files/asset.txt", "one\n")
        self.py(f"""
import importlib.machinery, importlib.util, configuration as c
from common import HOME
from pathlib import Path
from types import SimpleNamespace
c.apps.inventory = lambda config: []
marker = HOME / "marker"
def setup_rows(rows):
    return [(row["kind"], row["name"]) for row in rows if row["kind"] == "setup"]
assert setup_rows(c.plan()) == [("setup", "example")]
loader = importlib.machinery.SourceFileLoader("dotfiles_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
def run(module, command, args=(), dry=False):
    return module.main(SimpleNamespace(command=command, args=list(args), dry_run=dry, yes=True))
for command, args, dry in (("plan", [], False), ("apply", [], True),
                           ("profile", ["use", "shared"], True)):
    assert setup_rows(run(cli, command, args, dry)) == [("setup", "example")]
assert not marker.exists()
assert run(cli, "status")["profile"] == "shared"
assert run(cli, "doctor")["profile"] == "shared"
assert not marker.exists()
try:
    run(cli, "apply")
except ValueError as error:
    assert "without --yes" in str(error)
else:
    raise AssertionError("unattended task execution")
def canceled(items):
    raise ValueError("Canceled")
for choose in (canceled, lambda items: []):
    try:
        c.apply(None, lambda message: None, choose)
    except ValueError:
        pass
    assert not marker.exists()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
Path({str(asset)!r}).write_text("two\\n")
assert setup_rows(c.plan()) == [("setup", "example")]
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run", "run"]
assert not c.plan()
assert sorted(p.name for p in (HOME / ".config/dotfiles/setup/example").rglob("*")) == [
    "asset.txt", "files", "install"]
""")
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
""")

    def test_setup_task_failure_leaves_task_for_retry(self):
        self.write(".config/dotfiles/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/dotfiles/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\ntest -f "$HOME/allow"\n',
        )
        install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
def setup_names(rows):
    return [row["name"] for row in rows if row["kind"] == "setup"]
failed = False
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    failed = True
assert failed, "failed setup task was reported as successful"
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert setup_names(c.plan()) == ["example"]
(HOME / "allow").write_text("")
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
assert not c.plan()
""")

    def test_setup_task_requires_packages_and_rechecks_choice(self):
        self.write(".config/dotfiles/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/dotfiles/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        self.write(".config/dotfiles/setup/example/packages", "missing-dependency\n")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        pacman = fakebin / "pacman"
        pacman.write_text("#!/bin/sh\nexit 1\n")
        pacman.chmod(0o755)
        self.env["PATH"] = str(fakebin) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    pass
assert not (HOME / "marker").exists(), "executed with a missing package dependency"
(HOME / ".config/dotfiles/setup/example/packages").unlink()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert not c.plan()
(HOME / "marker").unlink()
(HOME / ".config/dotfiles/setup/example/asset.txt").write_text("reviewed\\n")
called = []
def changed(items):
    called.append(items)
    task = HOME / ".config/dotfiles/setup/example"
    (task / "asset.txt").write_text("changed after choice\\n")
    return items
try:
    c.apply(None, lambda message: None, changed)
except Exception:
    pass
assert called, "changed setup task was not offered for selection"
assert not (HOME / "marker").exists(), "executed after the task changed since choice"
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
""")

    def test_desktop_wizard_installs_packages_before_tasks(self):
        self.write(".config/dotfiles/config.toml", "")
        self.write(
            ".config/dotfiles/profiles/desktop.toml",
            '[apps]\ninstall = ["example"]\n[setup]\nrun = ["example"]\n',
        )
        self.write(".config/dotfiles/setup/example/packages", "example\n")
        self.write(
            ".config/dotfiles/setup/example/install",
            '#!/bin/sh\ntest -f "$HOME/installed" && echo task >> "$HOME/order"\n',
        ).chmod(0o755)
        pacman = self.write("bin/pacman", '#!/bin/sh\ntest -f "$HOME/installed" && echo "example 1"\n')
        pacman.chmod(0o755)
        self.env["PATH"] = str(pacman.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import setup as s, configuration as c
from common import HOME
s.choice = lambda prompt, options: "desktop"
s.yes = lambda prompt: False
s.commit_identity = lambda repo: None
c.audit = lambda save: None
c.apps.inventory = lambda cfg: [dict(name="example", desired="install", installed=(HOME/"installed").exists())]
def install(app, action, confirm):
    assert action == "install"
    (HOME/"installed").touch()
    with (HOME/"order").open("a") as out: print("package", file=out)
c.apps.apply = install
for _ in range(2):
    s.wizard(lambda message:None, lambda items:items)
    assert not c.plan()
    (HOME/"installed").unlink()
assert (HOME/"order").read_text().splitlines()==["package","task"]*2
""")

    def test_setup_service_health_is_read_only(self):
        self.write(".config/dotfiles/config.toml", '[setup]\nrun = ["example"]\n')
        script = self.write(
            ".config/dotfiles/setup/example/install", '#!/bin/sh\necho run >> "$HOME/ran"\n'
        )
        script.chmod(0o755)
        self.write(".config/dotfiles/setup/example/services", "example.service\n")
        fake = self.write(
            "bin/systemctl",
            '#!/bin/sh\ncase "$1" in\n'
            '  is-enabled) test -f "$HOME/enabled" && echo enabled;;\n'
            '  is-active) test -f "$HOME/active" && echo active;;\n'
            '  *) echo unexpected >> "$HOME/ran"; exit 1;;\nesac\n',
        )
        fake.chmod(0o755)
        self.env["PATH"] = str(fake.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
for flag in ("enabled","active"):
    (HOME / flag).touch()
c.apply(None, lambda msg:None, lambda items:items)
assert not c.plan()
for flag in ("enabled","active"):
    (HOME / flag).unlink()
    assert [r["kind"] for r in c.plan()]==["setup"]
    (HOME / flag).touch()
assert (HOME / "ran").read_text().splitlines()==["run"]
""")

    def test_doctor_checks_active_tasks_and_validate_checks_all_profiles(self):
        self.write(".config/dotfiles/profiles/desktop.toml", '[setup]\nrun = ["example"]\n')
        self.assertEqual(self.cli("doctor")["profile"], "shared")
        self.assertIn("example", self.cli("validate", fail=True)["failure"])
        self.write(".config/dotfiles/local.toml", '[machine]\nprofile = "desktop"\n')
        self.assertIn("example", self.cli("doctor", fail=True)["failure"])
        self.write(".config/dotfiles/setup/example/install", "#!/bin/sh\nexit 1\n").chmod(0o755)
        self.assertTrue(self.cli("validate")["valid"])
        self.assertEqual(self.cli("doctor")["profile"], "desktop")

    def test_setup_task_rejects_unsafe_paths_and_symlinks(self):
        self.py("""
import os, shutil, configuration as c
from common import HOME
c.apps.inventory = lambda config: []
base = HOME / ".config/dotfiles/setup"
config = HOME / ".config/dotfiles/config.toml"
config.parent.mkdir(parents=True, exist_ok=True)
marker = HOME / "marker"
script = '#!/bin/sh\\nprintf "run\\\\n" >> "$HOME/marker"\\n'
outside = HOME / "outside-install"
outside.write_text(script)
outside.chmod(0o755)
def reset():
    if base.is_symlink():
        base.unlink()
    elif base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
def task():
    path = base / "example"
    path.mkdir(parents=True)
    install = path / "install"
    install.write_text(script)
    install.chmod(0o755)
    return path
def rejected(label):
    try:
        rows = c.plan()
        if any(row["kind"] == "setup" for row in rows):
            c.apply(None, lambda message: None, lambda items: items)
    except Exception:
        return
    raise AssertionError("accepted " + label)
for name in ("../example", "folder/example", "/tmp/example", "."):
    config.write_text('[setup]\\nrun = [' + repr(name) + ']\\n')
    try:
        c.plan()
    except Exception:
        pass
    else:
        raise AssertionError("accepted traversal name " + repr(name))
config.write_text('[setup]\\nrun = ["example"]\\n')
reset()
outside_dir = HOME / "outside-task"
outside_dir.mkdir()
(outside_dir / "install").write_text(script)
(outside_dir / "install").chmod(0o755)
(base / "example").symlink_to(outside_dir, target_is_directory=True)
rejected("symlinked task directory")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
(path / "install").symlink_to(outside)
rejected("symlinked install")
assert not marker.exists()
reset(); path = task()
secret = HOME / "outside-asset"
secret.write_text("example")
(path / "asset.txt").symlink_to(secret)
rejected("symlinked asset")
assert not marker.exists()
reset(); path = task()
packages = HOME / "outside-packages"
packages.write_text("bash\\n")
(path / "packages").symlink_to(packages)
rejected("symlinked packages")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
os.mkfifo(path / "install", 0o755)
rejected("special install file")
assert not marker.exists()
reset(); path = task()
os.mkfifo(path / "data")
rejected("special asset file")
assert not marker.exists()
""")


if __name__ == "__main__":
    unittest.main()

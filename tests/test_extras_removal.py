"""Reviewed removal of installed plugins and themes."""

import json
import unittest

from support.extras_repos import VALID_PLUGIN_MANIFEST, ExtrasRepoCase


class ExtrasRemovalTests(ExtrasRepoCase):
    """Removal refuses anything that could lose work."""

    def test_remove_theme_refuses_active_and_theme_active_during_confirm(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        (self.omarchy / "themes/aurora").mkdir(parents=True)
        self.write_file(self.home / ".local/state/omarchy/current/theme.name", "aurora\n")
        self.py(
            """
import configuration as cfg
from pathlib import Path
assert cfg.is_bundled_theme("aurora") is True
theme = cfg.HOME / ".config/omarchy/themes/aurora"
confirm_called = []
def confirm(message):
    confirm_called.append(message)
    raise AssertionError("confirm must not run when theme is active")
try:
    cfg.remove_theme("aurora", confirm)
except ValueError as exc:
    assert "currently active" in str(exc) and "aurora" in str(exc), exc
else:
    raise AssertionError("active theme removal did not fail")
assert not confirm_called
assert theme.is_dir()
active = cfg.HOME / ".local/state/omarchy/current/theme.name"
active.write_text("other\\n")
def activate_during_confirm(message):
    active.parent.mkdir(parents=True, exist_ok=True)
    active.write_text("aurora\\n")
try:
    cfg.remove_theme("aurora", activate_during_confirm)
except ValueError as exc:
    assert "currently active" in str(exc), exc
else:
    raise AssertionError("theme activated during confirm was not refused")
assert theme.is_dir()
"""
        )
        self.assertEqual(self.log.read_text(), "")

    def test_remove_refuses_dirty_stash_unpublished_branches_and_missing_origin_refs(self):
        self.py(
            """
import configuration as cfg
import shutil
import subprocess

def git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, text=True, capture_output=True
    ).stdout.strip()

def make_theme(slug, *, files=None, refs=True):
    path = cfg.HOME / ".config/omarchy/themes" / slug
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    for rel, content in (files or {"colors.toml": "background = '#101010'\\n"}).items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "Initial commit")
    git(path, "remote", "add", "origin", "https://github.com/example/omarchy-aurora-theme.git")
    if refs:
        git(path, "update-ref", "refs/remotes/origin/main", git(path, "rev-parse", "HEAD"))
    return path

def refused(slug, fragment):
    path = cfg.HOME / ".config/omarchy/themes" / slug
    def confirm(message):
        raise AssertionError(f"confirm must not run for {slug}")
    try:
        cfg.remove_theme(slug, confirm)
    except ValueError as exc:
        assert fragment in str(exc), (slug, fragment, exc)
    else:
        raise AssertionError(f"expected removal refusal for {slug}")
    assert path.exists(), slug

path = make_theme("tmod")
(path / "colors.toml").write_text("changed\\n")
refused("tmod", "dirty theme")
path = make_theme("tstaged")
(path / "colors.toml").write_text("changed\\n")
git(path, "add", "colors.toml")
refused("tstaged", "dirty theme")
path = make_theme("tuntracked")
(path / "extra.txt").write_text("extra\\n")
refused("tuntracked", "dirty theme")
path = make_theme("tignored", files={".gitignore": "*.ignored\\n", "colors.toml": "x = 1\\n"})
(path / "secret.ignored").write_text("secret\\n")
refused("tignored", "dirty theme")
path = make_theme("tstashed")
(path / "colors.toml").write_text("changed\\n")
git(path, "stash", "push", "-q")
assert git(path, "status", "--porcelain") == ""
refused("tstashed", "stashed changes")
path = make_theme("tunpub")
(path / "new.txt").write_text("new\\n")
git(path, "add", "-A")
git(path, "commit", "-q", "-m", "Local")
refused("tunpub", "unpublished local commits")
path = make_theme("tdetached")
git(path, "checkout", "-q", "--detach", "HEAD")
(path / "detached.txt").write_text("detached\\n")
git(path, "add", "-A")
git(path, "commit", "-q", "-m", "Detached")
refused("tdetached", "has unpublished local commits")
path = make_theme("tbranch")
git(path, "checkout", "-q", "-b", "feature")
(path / "feature.txt").write_text("feature\\n")
git(path, "add", "-A")
git(path, "commit", "-q", "-m", "Feature")
git(path, "checkout", "-q", "main")
refused("tbranch", "unpublished local commits or branches")
path = make_theme("tmissing", refs=False)
refused("tmissing", "cannot verify local commits against remote origin")
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_remove_refuses_linked_worktree_non_git_self_mismatch_and_ambiguous(self):
        dev = self.make_plugin_repo(
            "dev-linked",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked"},
        )
        plugins_dir = self.home / ".config/omarchy/plugins"
        plugins_dir.mkdir(parents=True, exist_ok=True)
        (plugins_dir / "example.linked").symlink_to(dev)
        self.make_installed_plugin(
            "example.linkedfield",
            origin="https://github.com/example/linkedfield.git",
        )
        wt = plugins_dir / "example.wt"
        wt.mkdir()
        self.write_file(wt / ".git", "gitdir: /tmp/not-a-real-worktree\n")
        self.make_installed_plugin(
            "braydonw.omasync",
            origin="https://github.com/example/omasync.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "braydonw.omasync"},
        )
        self.make_installed_plugin(
            "example.alias",
            origin="https://github.com/example/alias.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "braydonw.omasync"},
        )
        self.make_installed_plugin(
            "example.running",
            origin="https://github.com/example/running.git",
        )
        self.make_installed_plugin(
            "example.mismatch",
            origin="https://github.com/example/mismatch.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.other"},
        )
        plain_theme = self.home / ".config/omarchy/themes/plain"
        plain_theme.mkdir(parents=True)
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_theme(
            "aurora-copy", origin="https://github.com/example/omarchy-aurora-theme.git"
        )
        self.make_installed_plugin("example.one", origin="https://github.com/example/sample.git")
        self.make_installed_plugin("example.two", origin="https://github.com/example/sample.git")
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run for unsafe removal")

def expect_error(kind, target, fragment):
    try:
        if kind == "plugin":
            cfg.remove_plugin(target, no_confirm)
        else:
            cfg.remove_theme(target, no_confirm)
    except ValueError as exc:
        assert fragment in str(exc), (kind, target, fragment, exc)
    else:
        raise AssertionError(f"expected refusal for {kind} {target}")

expect_error("plugin", "example.linked", "symlinked plugin folder")
expect_error("plugin", "example.wt", "not a Git checkout; remove it manually")
expect_error("plugin", "braydonw.omasync", "Refusing to remove Omasync itself.")
expect_error("plugin", "example.alias", "Refusing to remove Omasync itself.")
expect_error("plugin", "example.mismatch", "does not match manifest id")
linkedfield = cfg.HOME / ".config/omarchy/plugins/example.linkedfield"
try:
    cfg.check_removable(
        "plugin", {"id": "example.linkedfield", "path": linkedfield, "linked": True}
    )
except ValueError as exc:
    assert "linked development plugin" in str(exc), exc
else:
    raise AssertionError("linked development plugin entry was not refused")
plain = cfg.HOME / ".config/omarchy/themes/plain"
try:
    cfg.check_removable("theme", {"slug": "plain", "path": plain})
except ValueError as exc:
    assert "not a Git checkout; remove it manually" in str(exc), exc
else:
    raise AssertionError("plain theme folder was not refused")
running = cfg.HOME / ".config/omarchy/plugins/example.running"
orig_root = cfg.extras.OMASYNC_ROOT
cfg.extras.OMASYNC_ROOT = running.resolve()
try:
    expect_error("plugin", "example.running", "Refusing to remove Omasync itself.")
finally:
    cfg.extras.OMASYNC_ROOT = orig_root
expect_error(
    "theme",
    "https://github.com/Example/omarchy-aurora-theme",
    "Multiple installed themes share https://github.com/example/omarchy-aurora-theme; pass the exact folder name (aurora, aurora-copy).",
)
expect_error(
    "plugin",
    "https://github.com/Example/Sample",
    "Multiple installed plugins share https://github.com/example/sample; pass the exact folder name (example.one, example.two).",
)
messages = []
result = cfg.remove_theme("aurora", messages.append)
assert result["removed"] is True and result["slug"] == "aurora", result
assert (cfg.HOME / ".config/omarchy/themes/aurora-copy").is_dir()
result = cfg.remove_plugin("example.one", messages.append)
assert result["removed"] is True and result["id"] == "example.one", result
assert (cfg.HOME / ".config/omarchy/plugins/example.two").is_dir()
"""
        )
        self.assertIn("omarchy theme remove aurora", self.log.read_text())
        self.assertIn("omarchy plugin remove example.one --yes", self.log.read_text())

    def test_remove_success_partial_failure_and_saved_config_intact(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        config = self.write_shared(
            "version = 1\n"
            "[themes]\n"
            'install = ["https://github.com/example/omarchy-aurora-theme"]\n'
            "[plugins]\n"
            'install = ["https://github.com/example/sample"]\n'
        )
        before = config.read_text()
        self.py(
            """
import configuration as cfg
import os
from pathlib import Path

config = cfg.HOME / ".config/omasync/config.toml"
before = config.read_text()
theme_messages = []
theme_result = cfg.remove_theme("aurora", theme_messages.append)
assert theme_result["removed"] is True and theme_result["configured"] is True, theme_result
assert theme_result["kind"] == "theme" and theme_result["slug"] == "aurora", theme_result
message = theme_messages[0]
assert "Remove theme aurora (https://github.com/example/omarchy-aurora-theme)?" in message, message
assert "configured in [themes]" in message, message
assert "Saved configuration is left intact" in message, message
assert not (cfg.HOME / ".config/omarchy/themes/aurora").exists()
assert config.read_text() == before
plugin_messages = []
plugin_result = cfg.remove_plugin("example.sample", plugin_messages.append)
assert plugin_result["removed"] is True and plugin_result["configured"] is True, plugin_result
assert plugin_result["kind"] == "plugin" and plugin_result["id"] == "example.sample", plugin_result
message = plugin_messages[0]
assert "Remove plugin example.sample (https://github.com/example/sample)?" in message, message
assert "configured in [plugins]" in message, message
assert "Saved configuration is left intact" in message, message
assert not (cfg.HOME / ".config/omarchy/plugins/example.sample").exists()
assert config.read_text() == before

fail = Path(os.environ["OMASYNC_TEST_REMOVE_FAIL"])
delete_first = Path(os.environ["OMASYNC_TEST_REMOVE_DELETE"])

def make_theme(slug, repo):
    path = cfg.HOME / ".config/omarchy/themes" / slug
    path.mkdir(parents=True)
    cfg.run("git", "-C", str(path), "init", "-q", "-b", "main")
    (path / "colors.toml").write_text("x = 1\\n")
    cfg.run("git", "-C", str(path), "add", "-A")
    cfg.run("git", "-C", str(path), "commit", "-q", "-m", "Initial commit")
    cfg.run("git", "-C", str(path), "remote", "add", "origin", repo)
    cfg.run(
        "git", "-C", str(path), "update-ref", "refs/remotes/origin/main",
        cfg.run("git", "-C", str(path), "rev-parse", "HEAD"),
    )
    return path

def make_plugin(folder, repo):
    path = cfg.HOME / ".config/omarchy/plugins" / folder
    path.mkdir(parents=True)
    cfg.run("git", "-C", str(path), "init", "-q", "-b", "main")
    (path / "manifest.json").write_text(
        '{"schemaVersion":1,"id":"%s","name":"Sample","version":"1.0.0",'
        '"kinds":["service"],"entryPoints":{"service":"service.sh"}}' % folder
    )
    (path / "service.sh").write_text("#!/bin/sh\\n")
    cfg.run("git", "-C", str(path), "add", "-A")
    cfg.run("git", "-C", str(path), "commit", "-q", "-m", "Initial commit")
    cfg.run("git", "-C", str(path), "remote", "add", "origin", repo)
    cfg.run(
        "git", "-C", str(path), "update-ref", "refs/remotes/origin/main",
        cfg.run("git", "-C", str(path), "rev-parse", "HEAD"),
    )
    return path

make_plugin("example.partial", "https://github.com/example/partial.git")
make_theme("forest", "https://github.com/example/omarchy-forest-theme.git")
fail.write_text("1")
delete_first.write_text("1")
try:
    cfg.remove_plugin("example.partial", lambda message: None)
except ValueError as exc:
    text = str(exc)
    assert "Plugin example.partial directory was removed" in text, text
    assert "omarchy plugin remove failed: remove failed" in text, text
    assert "Recover with: omarchy-shell shell rescanPlugins" in text, text
else:
    raise AssertionError("expected partial plugin removal failure")
assert not (cfg.HOME / ".config/omarchy/plugins/example.partial").exists()
try:
    cfg.remove_theme("forest", lambda message: None)
except ValueError as exc:
    text = str(exc)
    assert "Theme forest directory was removed" in text, text
    assert "omarchy theme remove failed: remove failed" in text, text
else:
    raise AssertionError("expected partial theme removal failure")
assert not (cfg.HOME / ".config/omarchy/themes/forest").exists()
fail.unlink()
delete_first.unlink()

keep_plugin = make_plugin("example.keep", "https://github.com/example/keep.git")
keep_theme = make_theme("meadow", "https://github.com/example/omarchy-meadow-theme.git")
fail.write_text("1")
try:
    cfg.remove_plugin("example.keep", lambda message: None)
except ValueError as exc:
    assert "remove failed" in str(exc), exc
else:
    raise AssertionError("expected plugin removal failure with intact directory")
assert keep_plugin.is_dir()
try:
    cfg.remove_theme("meadow", lambda message: None)
except ValueError as exc:
    assert "remove failed" in str(exc), exc
else:
    raise AssertionError("expected theme removal failure with intact directory")
assert keep_theme.is_dir()
fail.unlink()
assert config.read_text() == before
"""
        )
        self.assertEqual(config.read_text(), before)
        log = self.log.read_text()
        self.assertIn("omarchy theme remove aurora", log)
        self.assertNotIn("omarchy theme remove aurora --yes", log)
        self.assertIn("omarchy plugin remove example.sample --yes", log)

    def test_worktrees_and_local_only_branches_block_removal(self):
        theme_path = self.make_installed_theme(
            "linkedworktree", origin="https://github.com/example/omarchy-linkedworktree-theme.git"
        )
        theme_wt = self.base / "theme-linked-wt"
        self.git(theme_path, "worktree", "add", "--detach", str(theme_wt), "HEAD")
        self.write_file(theme_wt / "detached.txt", "unpublished\n")
        self.git(theme_wt, "add", "-A")
        self.git(theme_wt, "commit", "-q", "-m", "Detached work")
        plugin_path = self.make_installed_plugin(
            "example.linkedworktree", origin="https://github.com/example/linkedworktree.git"
        )
        plugin_wt = self.base / "plugin-linked-wt"
        self.git(plugin_path, "worktree", "add", "--detach", str(plugin_wt), "HEAD")
        branch_path = self.make_installed_theme(
            "localbranch", origin="https://github.com/example/omarchy-localbranch-theme.git"
        )
        self.git(branch_path, "branch", "feature", "HEAD")
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run when removal is unsafe")

for kind, target in (
    ("theme", "linkedworktree"),
    ("plugin", "example.linkedworktree"),
):
    try:
        cfg.preview_remove(kind, target)
    except ValueError as exc:
        assert "additional linked worktrees" in str(exc), (kind, exc)
    else:
        raise AssertionError(f"preview_remove accepted {kind} with linked worktree")
    try:
        if kind == "theme":
            cfg.remove_theme(target, no_confirm)
        else:
            cfg.remove_plugin(target, no_confirm)
    except ValueError as exc:
        assert "additional linked worktrees" in str(exc), (kind, exc)
    else:
        raise AssertionError(f"remove accepted {kind} with linked worktree")
assert (cfg.HOME / ".config/omarchy/themes/linkedworktree").is_dir()
assert (cfg.HOME / ".config/omarchy/plugins/example.linkedworktree").is_dir()

try:
    cfg.preview_remove("theme", "localbranch")
except ValueError as exc:
    assert "local-only branch" in str(exc), exc
else:
    raise AssertionError("preview_remove accepted local-only branch")
try:
    cfg.remove_theme("localbranch", no_confirm)
except ValueError as exc:
    assert "local-only branch" in str(exc), exc
else:
    raise AssertionError("remove_theme accepted local-only branch")
assert (cfg.HOME / ".config/omarchy/themes/localbranch").is_dir()
"""
        )

    def test_index_flags_hide_changes_and_block_removal(self):
        skip_theme = self.make_installed_theme(
            "skipwt", origin="https://github.com/example/omarchy-skipwt-theme.git"
        )
        self.write_file(skip_theme / "colors.toml", 'background = "#ffffff"\n')
        self.git(skip_theme, "update-index", "--skip-worktree", "colors.toml")
        assume_plugin = self.make_installed_plugin(
            "example.assume", origin="https://github.com/example/assume.git"
        )
        self.write_file(assume_plugin / "service.sh", "#!/bin/sh\necho changed\n")
        self.git(assume_plugin, "update-index", "--assume-unchanged", "service.sh")
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run for flagged index")

for kind, target in (("theme", "skipwt"), ("plugin", "example.assume")):
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove(kind, target)
            elif kind == "theme":
                cfg.remove_theme(target, no_confirm)
            else:
                cfg.remove_plugin(target, no_confirm)
        except ValueError as exc:
            assert "Git index flags" in str(exc), (kind, action, exc)
            assert "--skip-worktree" in str(exc) or "--assume-unchanged" in str(exc), exc
        else:
            raise AssertionError(f"{action} accepted {kind} with hidden index changes")
assert (cfg.HOME / ".config/omarchy/themes/skipwt").is_dir()
assert (cfg.HOME / ".config/omarchy/plugins/example.assume").is_dir()
"""
        )

    def test_unverifiable_active_theme_name_fails_closed(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.py(
            """
import configuration as cfg
from pathlib import Path

state = cfg.HOME / ".local/state/omarchy/current"
state.mkdir(parents=True, exist_ok=True)
entry = state / "theme.name"
target = cfg.HOME.parent / "active-theme-name"
target.write_text("aurora\\n")

def no_confirm(message):
    raise AssertionError("confirm must not run when the active theme is unverifiable")

def check_refused(label):
    snap = cfg.snapshot()
    assert snap["active_theme_error"] is True, (label, snap)
    rows = cfg.inventory_rows({}, view="all")
    row = next(item for item in rows if item.get("extra_id") == "aurora")
    assert row["removable"] is False, (label, row)
    assert "Cannot safely verify the active Omarchy theme" in row["remove_reason"], (label, row)
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove("theme", "aurora")
            else:
                cfg.remove_theme("aurora", no_confirm)
        except ValueError as exc:
            assert "Cannot safely verify the active Omarchy theme" in str(exc), (label, action, exc)
        else:
            raise AssertionError(f"{action} accepted unverifiable active theme for {label}")
    assert (cfg.HOME / ".config/omarchy/themes/aurora").is_dir(), label

entry.symlink_to(target)
check_refused("symlink")
entry.unlink()
entry.write_text("a" * 300)
check_refused("oversized")
"""
        )

    def test_bad_manifests_and_post_confirm_ambiguity(self):
        malformed = self.make_installed_plugin(
            "example.malformed", origin="https://github.com/example/malformed.git"
        )
        self.write_file(malformed / "manifest.json", "{not json")
        oversized = self.make_installed_plugin(
            "example.oversized", origin="https://github.com/example/oversized.git"
        )
        self.write_file(oversized / "manifest.json", '{"id":"' + "a" * 300_000 + '"}')
        self.make_installed_plugin("example.one", origin="https://github.com/example/sample.git")
        self.py(
            """
import configuration as cfg
import shutil

plugins = cfg.HOME / ".config/omarchy/plugins"

def no_confirm(message):
    raise AssertionError("confirm must not run for unsafe removal")

for folder in ("example.malformed", "example.oversized"):
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove("plugin", folder)
            else:
                cfg.remove_plugin(folder, no_confirm)
        except ValueError as exc:
            assert "manifest.json cannot be safely verified" in str(exc), (folder, action, exc)
        else:
            raise AssertionError(f"{action} accepted plugin with bad manifest: {folder}")
    assert (plugins / folder).is_dir(), folder

source = plugins / "example.one"

def add_second(message):
    shutil.copytree(source, plugins / "example.two")

try:
    cfg.remove_plugin("https://github.com/example/sample", add_second)
except ValueError as exc:
    text = str(exc)
    assert "Multiple installed plugins share https://github.com/example/sample" in text, text
    assert "example.one" in text and "example.two" in text, text
else:
    raise AssertionError("expected post-confirm ambiguity refusal")
assert source.is_dir() and (plugins / "example.two").is_dir()
"""
        )

    def test_removal_refuses_tagged_submodule_and_unreadable(self):
        tagged = self.make_installed_theme(
            "tagged", origin="https://github.com/example/omarchy-tagged-theme.git"
        )
        self.git(tagged, "checkout", "-q", "--detach", "HEAD")
        self.write_file(tagged / "extra.txt", "unpublished\n")
        self.git(tagged, "add", "-A")
        self.git(tagged, "commit", "-q", "-m", "Unpublished detached")
        self.git(tagged, "tag", "local-only-tag")
        self.git(tagged, "checkout", "-q", "main")
        submod = self.make_installed_theme(
            "submod", origin="https://github.com/example/omarchy-submod-theme.git"
        )
        self.write_file(
            submod / ".gitmodules",
            '[submodule "vendor/sub"]\n\tpath = vendor/sub\n\turl = https://example.invalid/sub.git\n',
        )
        self.git(submod, "add", ".gitmodules")
        self.git(submod, "commit", "-q", "-m", "Add gitmodules")
        inner = self.git(submod, "rev-parse", "HEAD")
        self.git(submod, "update-index", "--add", "--cacheinfo", f"160000,{inner},vendor/sub")
        self.git(submod, "commit", "-q", "-m", "Add gitlink")
        self.git(submod, "update-ref", "refs/remotes/origin/main", "HEAD")
        unreadable = self.make_installed_theme(
            "unreadable",
            origin="https://github.com/example/omarchy-unreadable-theme.git",
            files={"assets/colors.toml": 'background = "#222222"\n'},
        )
        assets = unreadable / "assets"
        assets.chmod(0o000)

        def restore_assets():
            try:
                assets.chmod(0o755)
            except FileNotFoundError:
                pass

        self.addCleanup(restore_assets)
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run for unsafe removal")

expectations = (
    ("tagged", "unpublished local commits or branches"),
    ("submod", "contains Git submodules"),
    ("unreadable", "contains unreadable directories or files"),
)
for slug, expected in expectations:
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove("theme", slug)
            else:
                cfg.remove_theme(slug, no_confirm)
        except ValueError as exc:
            assert expected in str(exc), (slug, action, expected, exc)
        else:
            raise AssertionError(f"{action} accepted unsafe theme {slug}")
    assert (cfg.HOME / ".config/omarchy/themes" / slug).is_dir(), slug
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_credential_targets_never_leak(self):
        self.py(
            """
import configuration as cfg

def expect_no_leak(label, call):
    try:
        call()
    except ValueError as exc:
        text = str(exc)
        for leaked in ("secret", "evil.invalid"):
            assert leaked not in text, (label, leaked, text)
        return
    raise AssertionError(f"expected rejection for {label}")

def no_confirm(message):
    raise AssertionError("confirm must not run")

for target in (
    "theme:unsupported:https://user:secret@evil.invalid/x?tok=1",
    "theme:https://github.com/example/r#https://user:secret@evil.invalid",
):
    expect_no_leak(
        "preview " + target, lambda target=target: cfg.preview_remove("theme", target)
    )
    expect_no_leak(
        "remove " + target, lambda target=target: cfg.remove_theme(target, no_confirm)
    )
expect_no_leak(
    "remember",
    lambda: cfg.remember("theme:https://user:secret@evil.invalid/r", "install", "shared"),
)
expect_no_leak(
    "strip",
    lambda: cfg._strip_extra_key("plugins", "theme:https://user:secret@evil.invalid/r"),
)
"""
        )

    def test_unsupported_origin_change_during_confirm_refused(self):
        self.make_installed_theme("aurora", origin="https://git.one.invalid/a/b")
        self.py(
            """
import configuration as cfg
theme = cfg.HOME / ".config/omarchy/themes/aurora"

def confirm(message):
    cfg.run(
        "git",
        "-C",
        str(theme),
        "remote",
        "set-url",
        "origin",
        "https://git.two.invalid/c/d",
    )

try:
    cfg.remove_theme("aurora", confirm)
except ValueError as exc:
    text = str(exc)
    assert "origin changed during confirmation" in text, text
    for leaked in ("one.invalid", "two.invalid"):
        assert leaked not in text, (leaked, text)
else:
    raise AssertionError("expected origin-change refusal")
assert theme.is_dir()
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_bare_url_fragment_removal_rejected(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.py(
            """
import configuration as cfg
bare = "https://github.com/example/omarchy-aurora-theme#aurora"

def no_confirm(message):
    raise AssertionError("confirm must not run for rejected removal target")

for action in ("preview", "remove"):
    try:
        if action == "preview":
            cfg.preview_remove("theme", bare)
        else:
            cfg.remove_theme(bare, no_confirm)
    except ValueError as exc:
        assert "No installed theme matches" in str(exc), (action, exc)
    else:
        raise AssertionError(f"{action} accepted bare URL fragment")
preview = cfg.preview_remove("theme", "theme:" + bare)
assert preview["extra_id"] == "aurora", preview
assert preview["removable"] is True, preview
"""
        )

    def test_duplicate_origin_with_excluded_linked_checkout(self):
        self.make_installed_plugin("example.one", origin="https://github.com/example/sample.git")
        linked = self.make_plugin_repo(
            "linked-r2-plugin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked"},
        )
        self.git(linked, "remote", "add", "origin", "https://github.com/example/sample.git")
        plugins_dir = self.home / ".config/omarchy/plugins"
        (plugins_dir / "example.linked").symlink_to(linked)
        self.py(
            """
import configuration as cfg
rows = cfg.inventory_rows({}, view="all")
matched = [row for row in rows if row.get("extra_id") in ("example.one", "example.linked")]
assert len(matched) == 1, matched
row = matched[0]
assert row["extra_id"] == "example.one", row
assert row["installed"] is True and row["unmanaged"] is True, row
assert row["name"] == "plugin:https://github.com/example/sample#example.one", row
assert row["duplicate_origin"] is True, row
preview = cfg.preview_remove("plugin", row["name"])
assert preview["extra_id"] == "example.one", preview
assert preview["removable"] is True, preview
"""
        )
        preview = self.cli_json(
            "--dry-run", "plugins", "remove", "plugin:https://github.com/example/sample#example.one"
        )
        self.assertEqual(preview["extra_id"], "example.one")
        self.assertTrue(preview["removable"])

    def test_malformed_empty_nul_active_theme_state(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.py(
            """
import configuration as cfg
state = cfg.HOME / ".local/state/omarchy/current"
state.mkdir(parents=True, exist_ok=True)
entry = state / "theme.name"
cases = [
    (b"aurora" + bytes([0]) + b"extra", "nul"),
    (b"", "empty"),
    (b".." + b"/bad" + bytes([10]), "traversal"),
]

def no_confirm(message):
    raise AssertionError("confirm must not run for malformed active theme state")

for payload, label in cases:
    entry.write_bytes(payload)
    try:
        cfg.current_theme_slug(strict=True)
    except ValueError as exc:
        assert "Active Omarchy theme state is malformed" in str(exc), (label, exc)
    else:
        raise AssertionError(f"current_theme_slug accepted {label}")
    snap = cfg.snapshot()
    assert snap["active_theme_error"] is True, (label, snap)
    rows = cfg.inventory_rows({}, view="all")
    row = next(item for item in rows if item.get("extra_id") == "aurora")
    assert row["removable"] is False, (label, row)
    assert "Cannot safely verify the active Omarchy theme" in row["remove_reason"], (label, row)
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove("theme", "aurora")
            else:
                cfg.remove_theme("aurora", no_confirm)
        except ValueError as exc:
            assert "Active Omarchy theme state is malformed" in str(exc), (label, action, exc)
        else:
            raise AssertionError(f"{action} accepted {label} active theme state")
    assert (cfg.HOME / ".config/omarchy/themes/aurora").is_dir(), label
"""
        )

    def test_autostash_and_unfinished_merge_block_removal(self):
        theme = self.make_installed_theme(
            "aurora", origin="https://github.com/example/omarchy-aurora-theme.git"
        )
        self.git(theme, "checkout", "-q", "-b", "feature")
        self.git(theme, "commit", "-q", "--allow-empty", "-m", "Empty feature commit")
        feature = self.git(theme, "rev-parse", "HEAD")
        self.git(theme, "update-ref", "refs/remotes/origin/feature", feature)
        self.git(theme, "checkout", "-q", "main")
        (theme / "colors.toml").write_text("dirty\n")
        self.git(theme, "merge", "--no-commit", "--no-ff", "--autostash", "feature")
        self.assertEqual(self.git(theme, "status", "--porcelain=v1", "-uall"), "")
        self.assertTrue((theme / ".git/MERGE_HEAD").is_file())
        self.assertTrue((theme / ".git/MERGE_AUTOSTASH").is_file())
        standalone = self.make_installed_theme(
            "autostash-only",
            origin="https://github.com/example/omarchy-autostash-only-theme.git",
        )
        head = self.git(standalone, "rev-parse", "HEAD")
        (standalone / ".git/MERGE_AUTOSTASH").write_text(head + "\n")
        self.assertFalse((standalone / ".git/MERGE_HEAD").exists())
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run for unfinished Git state")

for slug in ("aurora", "autostash-only"):
    for action in ("preview", "remove"):
        try:
            if action == "preview":
                cfg.preview_remove("theme", slug)
            else:
                cfg.remove_theme(slug, no_confirm)
        except ValueError as exc:
            assert "unfinished Git operation or autostash state" in str(exc), (slug, action, exc)
        else:
            raise AssertionError(f"{action} accepted {slug} with unfinished Git state")
    assert (cfg.HOME / ".config/omarchy/themes" / slug).is_dir(), slug
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_ignorecase_hides_untracked_file_on_removal_and_staging(self):
        plugin = self.make_installed_plugin(
            "example.sample", origin="https://github.com/example/sample.git"
        )
        self.git(plugin, "config", "core.ignoreCase", "true")
        (plugin / "Service.sh").write_text("#!/bin/sh\n")
        self.py(
            """
import configuration as cfg

def no_confirm(message):
    raise AssertionError("confirm must not run for untracked case-shifted file")

for action in ("preview", "remove"):
    try:
        if action == "preview":
            cfg.preview_remove("plugin", "example.sample")
        else:
            cfg.remove_plugin("example.sample", no_confirm)
    except ValueError as exc:
        assert "untracked or hidden files" in str(exc), (action, exc)
    else:
        raise AssertionError(f"{action} accepted plugin with case-shifted untracked file")
assert (cfg.HOME / ".config/omarchy/plugins/example.sample").is_dir()
"""
        )
        plugin_repo = self.make_plugin_repo(
            "r3-ignorecase-plugin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.r3ignore"},
        )
        plugin_url = "https://github.com/Example/R3Ignore"
        code = (
            self.install_patch({plugin_url + ".git": str(plugin_repo)})
            + f"""
import os
om = cfg.HOME / ".config/omarchy"

def ignore_confirm(message):
    stages = list(om.glob(".omasync-plugin-stage.*"))
    assert len(stages) == 1, stages
    stage = stages[0]
    cfg.run("git", "-C", str(stage), "config", "core.ignoreCase", "true")
    (stage / "Service.sh").write_text("#!/bin/sh\\necho pwned\\n")

try:
    cfg.install_plugin({plugin_url!r}, ignore_confirm)
except ValueError as exc:
    text = str(exc)
    assert "unexpected untracked files" in text, text
    assert "modified after review" in text, text
else:
    raise AssertionError("expected staged case-shifted untracked file refusal")
assert not (om / "plugins/example.r3ignore").exists()
assert not list(om.glob(".omasync-plugin-stage.*"))
"""
        )
        self.py(code)
        self.assertNotIn("omarchy plugin remove", self.log.read_text())

    def test_multiple_origin_urls_block_ambiguous_and_detect_first_url_change(self):
        theme = self.make_installed_theme(
            "aurora", origin="https://github.com/example/omarchy-aurora-theme.git"
        )
        self.git(
            theme,
            "config",
            "--add",
            "remote.origin.url",
            "https://github.com/other/omarchy-other-theme.git",
        )
        self.py(
            """
import configuration as cfg
entries = cfg.installed_themes()
entry = next(item for item in entries if item["slug"] == "aurora")
assert entry["supported"] is False, entry
assert entry["unsupported_reason"] == "ambiguous-origin", entry
assert entry["canonical"] == "" and entry["https_url"] == "", entry
assert len(entry["origins"]) == 2, entry
preview = cfg.preview_remove("theme", "aurora")
assert "origin" not in preview["entry"], preview
assert "origins" not in preview["entry"], preview

theme = cfg.HOME / ".config/omarchy/themes/aurora"
def change_first(message):
    cfg.run("git", "-C", str(theme), "config", "--unset-all", "remote.origin.url")
    cfg.run(
        "git", "-C", str(theme), "config", "--add", "remote.origin.url",
        "https://github.com/third/omarchy-third-theme.git",
    )
    cfg.run(
        "git", "-C", str(theme), "config", "--add", "remote.origin.url",
        "https://github.com/other/omarchy-other-theme.git",
    )

try:
    cfg.remove_theme("aurora", change_first)
except ValueError as exc:
    text = str(exc)
    assert "origin changed during confirmation" in text, text
    for leaked in ("github.com", "example", "other", "third"):
        assert leaked not in text, (leaked, text)
else:
    raise AssertionError("expected multi-origin change refusal")
assert theme.is_dir()
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_nested_git_repo_with_stash_blocks_removal_and_staging(self):
        theme_dir = self.make_installed_theme(
            "aurora",
            origin="https://github.com/example/omarchy-aurora-theme.git",
        )
        nested = theme_dir / "nested"
        nested.mkdir()
        self.git(nested, "init")
        (nested / "note.txt").write_text("v1\n")
        self.git(nested, "add", "note.txt")
        self.git(nested, "commit", "-m", "Nested init")
        (nested / "note.txt").write_text("v2\n")
        self.git(nested, "stash", "push", "-m", "unsaved")
        (nested / "note.txt").unlink()
        self.py(
            """
import configuration as cfg
for fn in (
    lambda: cfg.preview_remove("theme", "aurora"),
    lambda: cfg.remove_theme("aurora", lambda _msg: None),
):
    try:
        fn()
    except ValueError as exc:
        assert "nested git repository" in str(exc).lower(), str(exc)
    else:
        raise AssertionError("expected nested git repository refusal")
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

        plugin_repo = self.make_plugin_repo("nested-stage-plugin")
        plugin_url = "https://github.com/example/nested-stage-plugin"
        self.map_clone(plugin_url + ".git", plugin_repo)
        self.py(
            f"""
import subprocess
from pathlib import Path
import configuration as cfg
omarchy_dir = Path.home() / ".config/omarchy"
def inject_nested(_msg):
    stages = list(omarchy_dir.glob(".omasync-plugin-stage.*"))
    assert len(stages) == 1, stages
    sub = stages[0] / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init"], check=True, capture_output=True)
try:
    cfg.install_plugin({plugin_url!r}, inject_nested)
except ValueError as exc:
    assert "nested git" in str(exc).lower(), str(exc)
else:
    raise AssertionError("expected staged nested git refusal")
assert not (omarchy_dir / "plugins/example.sample").exists()
"""
        )

    def test_empty_and_whitespace_origins_preserved_during_removal_confirmation(self):
        theme = self.make_installed_theme(
            "aurora", origin="https://github.com/example/omarchy-aurora-theme.git"
        )
        self.git(theme, "config", "--add", "remote.origin.url", "")
        self.py(
            """
import configuration as cfg
entries = cfg.installed_themes()
entry = next(item for item in entries if item["slug"] == "aurora")
assert entry["origin_verified"] is True, entry
assert entry["origins"] == ("https://github.com/example/omarchy-aurora-theme.git", ""), entry
assert entry["supported"] is False, entry
assert entry["unsupported_reason"] == "ambiguous-origin", entry

theme = cfg.HOME / ".config/omarchy/themes/aurora"
# Start with empty origin value, then mutate to whitespace-only during confirmation.
cfg.run("git", "-C", str(theme), "config", "--replace-all", "remote.origin.url", "")
entry = next(item for item in cfg.installed_themes() if item["slug"] == "aurora")
assert entry["origin_verified"] is True and entry["origins"] == ("",), entry

def mutate_to_spaces(_msg):
    cfg.run("git", "-C", str(theme), "config", "--replace-all", "remote.origin.url", "   ")

try:
    cfg.remove_theme("aurora", mutate_to_spaces)
except ValueError as exc:
    assert "origin changed during confirmation" in str(exc), str(exc)
else:
    raise AssertionError("expected empty->whitespace origin change refusal")

# Start with whitespace-only origin value, then unset origin during confirmation.
entry = next(item for item in cfg.installed_themes() if item["slug"] == "aurora")
assert entry["origin_verified"] is True and entry["origins"] == ("   ",), entry

def unset_origin(_msg):
    cfg.run("git", "-C", str(theme), "config", "--unset-all", "remote.origin.url")

try:
    cfg.remove_theme("aurora", unset_origin)
except ValueError as exc:
    assert "origin changed during confirmation" in str(exc), str(exc)
else:
    raise AssertionError("expected whitespace->absent origin change refusal")

# Start with absent origin, then set empty origin during confirmation.
entry = next(item for item in cfg.installed_themes() if item["slug"] == "aurora")
assert entry["origin_verified"] is True and entry["origins"] == (), entry

def set_empty(_msg):
    cfg.run("git", "-C", str(theme), "config", "--add", "remote.origin.url", "")

try:
    cfg.remove_theme("aurora", set_empty)
except ValueError as exc:
    assert "origin changed during confirmation" in str(exc), str(exc)
else:
    raise AssertionError("expected absent->empty origin change refusal")
assert theme.is_dir()
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def test_unverifiable_and_oversized_origins_refuse_removal(self):
        theme = self.make_installed_theme(
            "aurora", origin="https://github.com/example/omarchy-aurora-theme.git"
        )
        oversized_a = "https://secret-token-a.invalid/" + ("a" * 70_000)
        self.git(theme, "config", "--replace-all", "remote.origin.url", oversized_a)
        self.py(
            """
import configuration as cfg
oversized_b = "https://secret-token-b.invalid/" + ("b" * 70_000)
entries = cfg.installed_themes()
entry = next(item for item in entries if item["slug"] == "aurora")
assert entry["origin_verified"] is False, entry
assert entry["supported"] is False, entry
assert entry["unsupported_reason"] == "unverifiable-origin", entry

confirmed = []
for fn in (
    lambda: cfg.preview_remove("theme", "aurora"),
    lambda: cfg.remove_theme("aurora", lambda msg: confirmed.append(msg)),
):
    try:
        fn()
    except ValueError as exc:
        text = str(exc)
        assert "unable to verify theme aurora git origin" in text.lower(), text
        assert "secret-token-a" not in text, text
    else:
        raise AssertionError("expected unverifiable oversized origin refusal")
assert not confirmed, confirmed

# Start with a valid verifiable origin, then swap in an oversized origin during confirmation.
theme = cfg.HOME / ".config/omarchy/themes/aurora"
cfg.run(
    "git", "-C", str(theme), "config", "--replace-all", "remote.origin.url",
    "https://github.com/example/omarchy-aurora-theme.git",
)
def swap_oversized(_msg):
    cfg.run("git", "-C", str(theme), "config", "--replace-all", "remote.origin.url", oversized_b)

try:
    cfg.remove_theme("aurora", swap_oversized)
except ValueError as exc:
    text = str(exc)
    assert "unable to verify theme aurora git origin after confirmation" in text.lower(), text
    assert "secret-token-b" not in text, text
else:
    raise AssertionError("expected post-confirmation unverifiable origin refusal")
assert theme.is_dir()
"""
        )
        self.assertNotIn("omarchy theme remove", self.log.read_text())

    def removable(self, kind):
        """Map each installed folder to the removal state and reason its list row would show."""
        return json.loads(
            self.py(f"""
import extras, json
snap = extras.snapshot()
active, error = snap["active_theme"], snap["active_theme_error"]
print(json.dumps({{
    entry.get("id") or entry["slug"]: extras._cheap_removable({kind!r}, entry, active, error)
    for entry in snap["{kind}s"]
}}))
""")
        )

    def listed(self, kind):
        """Map each folder in the command's own list to the same two values."""
        return {
            row["extra_id"]: [row["removable"], row["remove_reason"]]
            for row in self.cli_json(f"{kind}s", "list")
            if row["installed"]
        }

    def test_plugin_rows_say_why_they_cannot_be_removed(self):
        def plugin(folder, **kw):
            origin = f"https://github.com/example/{folder.split('.')[1]}.git"
            return self.make_installed_plugin(folder, origin=origin, **kw)

        plugin("example.sample")
        plugin("example.linked", linked=True)
        plugin("braydonw.omasync")
        plugin("example.renamed", manifest={**VALID_PLUGIN_MANIFEST, "id": "example.original"})
        (plugin("example.broken") / "manifest.json").write_text("{broken")
        plain = self.home / ".config/omarchy/plugins/example.plain"
        self.write_file(plain / "manifest.json", json.dumps({"id": "example.plain"}))
        reasons = {
            "example.sample": "",
            "example.linked": "Linked development plugin folders cannot be removed automatically.",
            "braydonw.omasync": "Omasync cannot remove itself.",
            "example.renamed": (
                "Plugin folder example.renamed does not match its manifest id; remove it manually."
            ),
            "example.broken": "Plugin manifest.json cannot be safely verified; remove it manually.",
            "example.plain": "Plugin example.plain is not a Git checkout; remove it manually.",
        }
        expected = {name: [not why, why] for name, why in reasons.items()}
        self.assertEqual(self.removable("plugin"), expected)
        # Development links and Omasync are listed only when saved. Plain folders never are.
        for name in ("example.linked", "braydonw.omasync"):
            self.assertNotIn(name, self.listed("plugin"))
        self.write_shared(
            '[plugins]\ninstall = ["https://github.com/example/linked", '
            '"https://github.com/example/omasync"]\n'
        )
        del expected["example.plain"]
        self.assertEqual(self.listed("plugin"), expected)

    def test_theme_rows_say_why_they_cannot_be_removed(self):
        for slug in ("aurora", "ember"):
            self.make_installed_theme(slug, origin=f"https://github.com/example/{slug}.git")
        source = self.make_theme_repo("dev-linked-theme")
        (self.home / ".config/omarchy/themes/linked").symlink_to(source)
        self.write_file(self.home / ".config/omarchy/themes/plain/colors.toml", "")
        active = self.write_file(self.home / ".local/state/omarchy/current/theme.name", "aurora\n")
        rows = self.removable("theme")
        self.assertEqual(rows["ember"], [True, ""])
        self.assertEqual(self.listed("theme"), {slug: rows[slug] for slug in ("aurora", "ember")})
        self.assertIn("Theme 'aurora' is currently active.", rows["aurora"][1])
        # Linked and plain theme folders belong to the user, so they are not listed at all.
        self.assertEqual(sorted(rows), ["aurora", "ember"])
        self.assertEqual([slug for slug, (allowed, _why) in rows.items() if allowed], ["ember"])
        # Nothing is offered when the active theme cannot be read.
        active.write_bytes(b"aurora\x00")
        rows = self.removable("theme")
        self.assertEqual({allowed for allowed, _why in rows.values()}, {False})
        self.assertIn("Cannot safely verify the active Omarchy theme", rows["ember"][1])

    def test_folder_that_disappears_during_confirmation(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/aurora.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.py("""
import configuration as cfg, shutil
om = cfg.HOME / ".config/omarchy"
for remove, folder, target in (
    (cfg.remove_theme, om / "themes/aurora", "aurora"),
    (cfg.remove_plugin, om / "plugins/example.sample", "plugin:https://github.com/example/sample"),
):
    asked = []
    def confirm(message):
        asked.append(message)
        shutil.move(folder, cfg.HOME / folder.name)
    try:
        remove(target, confirm)
    except ValueError as exc:
        assert "No installed" in str(exc), exc
    else:
        raise AssertionError("removed a folder that was gone")
    assert len(asked) == 1 and (cfg.HOME / folder.name).is_dir()
""")
        self.assertNotIn(" remove ", self.log.read_text())

    def test_targets_that_match_nothing_are_refused(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/aurora.git")
        self.make_installed_theme("local", origin="/srv/sample/local.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        url = "https://github.com/example"
        cases = (
            ("theme", "unsupported:ember", "Theme is not installed: ember."),
            ("theme", "theme:unsupported:ember", "Theme is not installed: ember."),
            ("theme", "unsupported:../ember", "Theme is not installed."),
            ("plugin", "unsupported:example.other", "Plugin is not installed: example.other."),
            ("theme", f"theme:{url}/aurora#ember", "Theme is not installed: ember."),
            (
                "theme",
                f"theme:{url}/other#aurora",
                f"Theme folder aurora does not match {url}/other.",
            ),
            (
                "plugin",
                f"plugin:{url}/other#example.sample",
                f"Plugin folder example.sample does not match {url}/other.",
            ),
            ("theme", f"plugin:{url}/sample", "Expected a theme target."),
            ("plugin", f"theme:{url}/aurora", "Expected a plugin target."),
            ("theme", f"{url}/unknown", f"No installed theme matches {url}/unknown."),
            ("plugin", f"{url}/unknown", f"No installed plugin matches {url}/unknown."),
            ("theme", "ember", "No installed theme matches ember."),
            ("plugin", "example.other", "No installed plugin matches example.other."),
            ("theme", "../aurora", "No installed theme matches the requested target."),
            ("theme", "  ", "Invalid theme target."),
            ("plugin", {"name": ""}, "Invalid plugin target."),
        )
        found = json.loads(
            self.py(f"""
import extras, json
snapshot, errors = extras.snapshot(), []
for kind, target, _message in {cases!r}:
    try:
        errors.append("found " + str(extras._resolve_target(kind, target, snapshot)))
    except ValueError as exc:
        errors.append(str(exc))
for kind, target, folder in (
    ("theme", "unsupported:local", "local"),
    ("theme", "theme:{url}/aurora#aurora", "aurora"),
    ("theme", "{url}/Aurora.git", "aurora"),
    ("plugin", {{"extra_id": "example.sample"}}, "example.sample"),
):
    entry = extras._resolve_target(kind, target, snapshot)
    assert folder in (entry.get("slug"), entry.get("id")), entry
print(json.dumps(errors))
""")
        )
        for (kind, target, message), error in zip(cases, found, strict=True):
            with self.subTest(kind=kind, target=target):
                self.assertEqual(error, message)


if __name__ == "__main__":
    unittest.main()

"""Theme specs, staging, publishing, drift, and the active theme."""

import unittest

from support.extras_repos import VALID_PLUGIN_MANIFEST, ExtrasRepoCase


class ThemeInstallTests(ExtrasRepoCase):
    """Theme specs, drift, and the reviewed install."""

    def test_theme_spec_slug_normalization_validation_merging_and_conflicts(self):
        self.py(
            """
import configuration as cfg
sha = "A" * 40
spec = cfg.parse_theme_spec("https://github.com/Example/Omarchy-Aurora-Theme")
assert spec == {
    "raw": "https://github.com/Example/Omarchy-Aurora-Theme",
    "canonical": "https://github.com/example/omarchy-aurora-theme",
    "https_url": "https://github.com/Example/Omarchy-Aurora-Theme",
    "clone_url": "https://github.com/Example/Omarchy-Aurora-Theme.git",
    "owner": "Example",
    "repo": "Omarchy-Aurora-Theme",
    "pin": "",
    "slug": "omarchy-aurora-theme",
}, spec
assert cfg.parse_theme_spec("https://github.com/Example/omarchy-aurora-theme")["slug"] == "aurora"
assert cfg.parse_theme_spec("https://github.com/Example/omarchy-aurora-theme.git@"
                            + sha)["pin"] == "a" * 40
assert cfg.parse_theme_spec("https://github.com/Example/Aurora-Theme")["slug"] == "aurora-theme"
assert cfg.parse_theme_spec("https://github.com/Example/Omarchy-Theme")["slug"] == "omarchy-theme"
assert cfg.parse_theme_spec("https://github.com/Example/omarchy-theme")["slug"] == "theme"
invalid = [
    None,
    1,
    "",
    "-https://github.com/o/r",
    "http://github.com/Example/Omarchy-Aurora-Theme",
    "https://gitlab.com/Example/Omarchy-Aurora-Theme",
    "https://github.com/Example/Omarchy-Aurora-Theme?x=1",
    "https://github.com/Example/Omarchy-Aurora-Theme#frag",
    "https://github.com/Example/Omarchy-Aurora-Theme@main",
    "https://github.com/Example/Omarchy-Aurora-Theme@" + "g" * 40,
    "https://github.com/Example/-bad-theme",
    "https://github.com/Example/omarchy-",
    "https://github.com/Example/foo..bar-theme",
    "https://github.com/Example/.",
    "https://github.com/Example/..",
]
for bad in invalid:
    try:
        cfg.parse_theme_spec(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(f"accepted invalid theme spec: {bad!r}")
layers = [
    {
        "version": 1,
        "themes": {
            "install": [
                "https://github.com/Example/Omarchy-Aurora-Theme",
                "https://github.com/Other/One-Theme",
            ]
        },
    },
    {
        "version": 1,
        "themes": {
            "install": ["https://github.com/example/omarchy-aurora-theme.git@" + sha],
            "skip": ["https://github.com/OTHER/one-theme.git"],
        },
    },
]
merged = cfg.merge(layers)
assert merged["themes"]["install"] == [
    "https://github.com/example/omarchy-aurora-theme.git@" + sha
], merged
assert merged["themes"]["skip"] == ["https://github.com/OTHER/one-theme.git"], merged
back = cfg.merge(
    [
        {"version": 1, "themes": {"skip": ["https://github.com/Example/Sample-Theme.git"]}},
        {"version": 1, "themes": {"install": ["https://github.com/example/sample-theme"]}},
    ]
)
assert back["themes"] == {
    "skip": [],
    "install": ["https://github.com/example/sample-theme"],
}, back
dup = cfg.merge(
    [
        {
            "version": 1,
            "themes": {
                "install": [
                    "https://github.com/Example/omarchy-aurora-theme",
                    "https://github.com/example/omarchy-aurora-theme.git",
                ]
            },
        }
    ]
)
assert dup["themes"]["install"] == ["https://github.com/example/omarchy-aurora-theme.git"], dup
try:
    cfg.merge(
        [
            {
                "version": 1,
                "themes": {
                    "install": [
                        "https://github.com/example/omarchy-aurora-theme",
                        "https://github.com/other/aurora",
                    ]
                },
            }
        ]
    )
except ValueError as exc:
    assert "Conflicting theme folder name: aurora" in str(exc), exc
else:
    raise AssertionError("merge accepted duplicate derived theme slugs")
for bad in ("https://gitlab.com/Example/Theme", "https://github.com/Example/Theme@main"):
    for section in ("install", "skip"):
        try:
            cfg.merge([{"version": 1, "themes": {section: [bad]}}])
        except ValueError:
            pass
        else:
            raise AssertionError(f"merge accepted invalid {section}: {bad}")
"""
        )

    def test_planner_states_and_theme_collision(self):
        self.make_installed_plugin("example.sample", origin="https://github.com/Example/Sample.git")
        self.make_installed_theme("aurora", origin="https://github.com/Example/Omarchy-Aurora-Theme.git")
        self.py(
            """
import configuration as cfg
import extras
from pathlib import Path

def fake_inventory(config, **kw):
    return [
        {
            "name": "plugin:https://github.com/example/installed",
            "app_type": "plugin",
            "installed": True,
            "desired": "install",
            "category": "Plugins",
        },
        {
            "name": "theme:https://github.com/example/omarchy-aurora-theme",
            "app_type": "theme",
            "installed": False,
            "desired": "install",
            "category": "Themes",
        },
    ]

cfg.apps.inventory = fake_inventory
both_skip = {
    "plugins": {"skip": ["https://github.com/Example/Sample"]},
    "themes": {"skip": ["https://github.com/Example/Omarchy-Aurora-Theme"]},
}
assert cfg.operations(both_skip) == []
absent_ops = cfg.operations(
    {
        "plugins": {
            "install": ["https://github.com/Example/Other"],
            "skip": ["https://github.com/Example/Sample"],
        },
        "themes": {"skip": ["https://github.com/Example/Omarchy-Aurora-Theme"]},
    }
)
assert len(absent_ops) == 1 and absent_ops[0]["kind"] == "plugin", absent_ops
assert not any(item["kind"] == "install" for item in absent_ops), absent_ops
theme_ops = cfg.operations(
    {
        "themes": {
            "install": ["https://github.com/Example/omarchy-forest-theme"],
            "skip": ["https://github.com/Example/Omarchy-Aurora-Theme"],
        },
        "plugins": {"skip": ["https://github.com/Example/Sample"]},
    }
)
assert len(theme_ops) == 1 and theme_ops[0]["kind"] == "theme", theme_ops
assert theme_ops[0]["slug"] == "forest", theme_ops
assert not any(item["kind"] == "install" for item in theme_ops), theme_ops

installed_plugin = cfg.HOME / ".config/omarchy/plugins/example.sample"
old_plugin = cfg.run("git", "-C", str(installed_plugin), "rev-parse", "HEAD")
(cfg.HOME / ".config/omarchy/plugins/example.sample/service.sh").write_text("#!/bin/sh\\necho 2\\n")
cfg.run("git", "-C", str(installed_plugin), "add", "-A")
cfg.run("git", "-C", str(installed_plugin), "-c", "user.name=T", "-c", "user.email=t@e",
        "commit", "-q", "-m", "Ahead")
plugin_cfg = {
    "plugins": {"install": ["https://github.com/Example/Sample@" + old_plugin]},
    "themes": {"skip": ["https://github.com/Example/Omarchy-Aurora-Theme"]},
}
drift_ops = cfg.operations(plugin_cfg)
assert len(drift_ops) == 1 and drift_ops[0]["kind"] == "plugin-drift", drift_ops
assert drift_ops[0]["advisory"] is True and drift_ops[0]["state"] == "ahead", drift_ops
assert not any(item["kind"] == "install" for item in drift_ops), drift_ops

installed_theme = cfg.HOME / ".config/omarchy/themes/aurora"
old_theme = cfg.run("git", "-C", str(installed_theme), "rev-parse", "HEAD")
(cfg.HOME / ".config/omarchy/themes/aurora/colors.toml").write_text("x = 2\\n")
cfg.run("git", "-C", str(installed_theme), "add", "-A")
cfg.run("git", "-C", str(installed_theme), "-c", "user.name=T", "-c", "user.email=t@e",
        "commit", "-q", "-m", "Ahead")
theme_cfg = {
    "themes": {"install": ["https://github.com/Example/Omarchy-Aurora-Theme@" + old_theme]},
    "plugins": {"skip": ["https://github.com/Example/Sample"]},
}
theme_drift_ops = cfg.operations(theme_cfg)
assert len(theme_drift_ops) == 1 and theme_drift_ops[0]["kind"] == "theme-drift", theme_drift_ops
assert theme_drift_ops[0]["slug"] == "aurora" and theme_drift_ops[0]["advisory"] is True, theme_drift_ops
assert theme_drift_ops[0]["state"] == "ahead", theme_drift_ops

# Destination collisions: plain folder, symlink, and a different-repo checkout.
themes_dir = cfg.HOME / ".config/omarchy/themes"
outside = cfg.HOME.parent / "outside-theme"
outside.mkdir(exist_ok=True)
plain = themes_dir / "forest"
plain.mkdir()
collision_cfg = {
    "themes": {
        "install": ["https://github.com/Example/omarchy-forest-theme"],
        "skip": [
            "https://github.com/Example/Omarchy-Aurora-Theme",
            "https://github.com/Other/Forest-Theme",
        ],
    },
    "plugins": {"skip": ["https://github.com/Example/Sample"]},
}
plain_ops = cfg.operations(collision_cfg)
assert len(plain_ops) == 1 and plain_ops[0]["kind"] == "theme-collision", plain_ops
assert plain_ops[0]["advisory"] is True, plain_ops
assert not any(item["kind"] == "theme" for item in plain_ops), plain_ops
plain.rmdir()
plain.symlink_to(outside)
symlink_ops = cfg.operations(collision_cfg)
assert len(symlink_ops) == 1 and symlink_ops[0]["kind"] == "theme-collision", symlink_ops
plain.unlink()
plain.mkdir()
cfg.run("git", "-C", str(plain), "init", "-q", "-b", "main")
(plain / "colors.toml").write_text("x = 1\\n")
cfg.run("git", "-C", str(plain), "add", "-A")
cfg.run("git", "-C", str(plain), "-c", "user.name=T", "-c", "user.email=t@e",
        "commit", "-q", "-m", "Other")
cfg.run("git", "-C", str(plain), "remote", "add", "origin",
        "https://github.com/other/forest-theme.git")
other_ops = cfg.operations(collision_cfg)
assert len(other_ops) == 1 and other_ops[0]["kind"] == "theme-collision", other_ops
"""
        )

    def test_install_theme_unpinned_non_main_branch_and_fast_forward_pull(self):
        repo = self.make_theme_repo("aurora-trunk", branch="trunk")
        c1 = self.git(repo, "rev-parse", "HEAD")
        url = "https://github.com/Example/omarchy-aurora-theme"
        code = (
            self.install_patch({url + ".git": str(repo)})
            + f"""
messages = []
slug = cfg.install_theme({url!r}, messages.append)
assert slug == "aurora", slug
assert len(messages) == 1, messages
message = messages[0]
assert {c1!r} in message and "unpinned HEAD commit" in message, message
assert "does not activate it automatically" in message, message
assert not any(call and call[0] == "omarchy" for call in CALLS), CALLS
target = cfg.HOME / ".config/omarchy/themes/aurora"
assert target.is_dir() and not target.is_symlink(), target
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-theme-stage.*"))
"""
        )
        self.py(code)
        target = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), c1)
        self.assertEqual(self.git(target, "symbolic-ref", "--short", "HEAD"), "trunk")
        self.assertEqual(self.git(target, "rev-parse", "--abbrev-ref", "@{u}"), "origin/trunk")
        self.assertEqual(self.git(target, "config", "--get", "pull.ff"), "only")
        self.assertEqual(self.git(target, "status", "--porcelain"), "")
        c2 = self.commit(repo, "Second", files={"colors.toml": 'background = "#202020"\n'})
        self.git(target, "remote", "set-url", "origin", str(repo))
        self.git(target, "pull")
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), c2)
        self.assertEqual(self.git(target, "symbolic-ref", "--short", "HEAD"), "trunk")
        self.assertEqual(self.git(target, "config", "--get", "pull.ff"), "only")
        self.assertEqual(self.git(target, "status", "--porcelain"), "")

    def test_install_theme_bundled_overlay_notice_and_no_theme_set_command(self):
        (self.omarchy / "themes/aurora").mkdir(parents=True)
        repo = self.make_theme_repo("overlay-src")
        c1 = self.git(repo, "rev-parse", "HEAD")
        url = "https://github.com/Example/omarchy-aurora-theme"
        code = (
            self.install_patch({url + ".git": str(repo)})
            + f"""
assert cfg.is_bundled_theme("aurora") is True
messages = []
slug = cfg.install_theme({url!r}, messages.append)
assert slug == "aurora", slug
message = messages[0]
assert "matches a bundled Omarchy theme and will overlay it" in message, message
assert {c1!r} in message, message
assert not any(call and call[0] == "omarchy" for call in CALLS), CALLS
target = cfg.HOME / ".config/omarchy/themes/aurora"
assert target.is_dir()
assert not (cfg.HOME / ".local/state/omarchy/current/theme.name").exists()
"""
        )
        self.py(code)
        self.assertNotIn("theme set", self.log.read_text())
        self.assertEqual(self.log.read_text(), "")

    def test_install_theme_pinned_checkout_and_drift_states(self):
        repo = self.make_theme_repo("pinned-src")
        c0 = self.git(repo, "rev-parse", "HEAD")
        c1 = self.commit(repo, "Second", files={"colors.toml": 'background = "#202020"\n'})
        c2 = self.commit(repo, "Third", files={"colors.toml": 'background = "#303030"\n'})
        self.git(repo, "checkout", "-q", "-b", "diverged", c0)
        c_div = self.commit(repo, "Diverged", files={"colors.toml": 'background = "#404040"\n'})
        self.git(repo, "checkout", "-q", "main")
        url = "https://github.com/Example/omarchy-aurora-theme"
        code = (
            self.install_patch({url + ".git": str(repo)})
            + f"""
messages = []
slug = cfg.install_theme({url!r} + "@" + {c1!r}, messages.append)
assert slug == "aurora", slug
assert "pinned commit " + {c1!r} in messages[0], messages[0]
assert not any(call and call[0] == "omarchy" for call in CALLS), CALLS
target = cfg.HOME / ".config/omarchy/themes/aurora"
assert target.is_dir()
"""
        )
        self.py(code)
        target = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), c1)
        detached = self.cmd("git", "-C", str(target), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        drift_code = f"""
import configuration as cfg
target = cfg.HOME / ".config/omarchy/themes/aurora"
url = {url!r} + "@" + {c1!r}
assert cfg.theme_drift({{"themes": {{"install": [url]}}}}) == []
cfg.run("git", "-C", str(target), "checkout", "-q", {c2!r})
ahead = cfg.theme_drift({{"themes": {{"install": [url]}}}})
assert len(ahead) == 1, ahead
row = ahead[0]
assert row["kind"] == "theme-drift" and row["slug"] == "aurora", row
assert row["pin"] == {c1!r} and row["state"] == "ahead", row
assert row["advisory"] is True and row["linked"] is False, row
assert "ahead" in row["value"] and {c1[:12]!r} in row["value"], row
assert "aurora" in row["value"], row
cfg.run("git", "-C", str(target), "checkout", "-q", {c_div!r})
diverged = cfg.theme_drift({{"themes": {{"install": [url]}}}})
assert len(diverged) == 1 and diverged[0]["state"] == "diverged", diverged
assert "diverged" in diverged[0]["value"], diverged
unavailable_url = {url!r} + "@" + "f" * 40
unavailable = cfg.theme_drift({{"themes": {{"install": [unavailable_url]}}}})
assert len(unavailable) == 1 and unavailable[0]["state"] == "unavailable", unavailable
assert "not present locally" in unavailable[0]["value"], unavailable
"""
        self.py(drift_code)

    def test_install_theme_and_plugin_reject_origin_rewrites_symlinks_and_gitlinks(self):
        self.py(
            """
import configuration as cfg
from common import RunResult
url = "https://github.com/Example/omarchy-aurora-theme"
clone_url = url + ".git"

def attempt(fake_resolve):
    calls = []
    orig_run = cfg.run
    def fake_run(*cmd, **kw):
        calls.append(cmd)
        if "ls-remote" in cmd and "--get-url" in cmd:
            return fake_resolve(cmd[-1], calls)
        if "clone" in cmd:
            raise AssertionError("git clone must not run after rewrite rejection")
        return RunResult(0, b"", b"")
    cfg.run = fake_run
    try:
        cfg.install_theme(url, lambda message: None)
    except ValueError as exc:
        return str(exc), calls
    else:
        raise AssertionError("expected rewrite rejection")
    finally:
        cfg.run = orig_run

text, calls = attempt(
    lambda target, calls: "ssh://git@github.com/Example/omarchy-aurora-theme.git"
)
assert "effective origin must use HTTPS" in text, text
assert not any("clone" in call for call in calls), calls
text, calls = attempt(lambda target, calls: "http://github.com/example/omarchy-aurora-theme.git")
assert "resolved to an unsupported remote" in text, text
assert "Disallowed Git remote transport" not in text, text
assert not any("clone" in call for call in calls), calls
text, calls = attempt(
    lambda target, calls: "https://user:secret@evil.invalid/o/r?token=xyz"
)
assert "resolved to an unsupported remote" in text, text
assert "Review Git url.*.insteadOf configuration." in text, text
for leaked in ("secret", "token=xyz", "evil.invalid"):
    assert leaked not in text, (leaked, text)
assert not any("clone" in call for call in calls), calls
text, calls = attempt(lambda target, calls: "https://github.com/Other/Evil.git")
assert "does not match https://github.com/example/omarchy-aurora-theme" in text, text
assert not any("clone" in call for call in calls), calls
def ambiguous(target, calls):
    if sum(1 for call in calls if "ls-remote" in call) == 1:
        return clone_url
    return "https://github.com/example/other.git"
text, calls = attempt(ambiguous)
assert "Remote URL rewrite is ambiguous" in text, text
assert not any("clone" in call for call in calls), calls
assert not any(call and call[0] == "omarchy" for call in calls), calls
"""
        )
        symlink_theme = self.make_theme_repo(
            "symlink-theme",
            symlinks=[("link", "/etc/passwd")],
        )
        gitlink_theme = self.make_theme_repo("gitlink-theme", gitlink="submodule")
        gitlink_plugin = self.make_plugin_repo("gitlink-plugin", gitlink="submodule")
        url = "https://github.com/Example/omarchy-aurora-theme"
        code = (
            self.install_patch(
                {
                    url + ".git": str(symlink_theme),
                    "https://github.com/Example/omarchy-gitlink-theme.git": str(gitlink_theme),
                    "https://github.com/Example/Gitlink-Plugin.git": str(gitlink_plugin),
                }
            )
            + f"""
for spec_url, expected, target in [
    ({url!r}, "Symlinks are not allowed inside a theme folder", "themes/aurora"),
    ("https://github.com/Example/omarchy-gitlink-theme", "Gitlinks/submodules are not allowed inside a theme folder", "themes/gitlink"),
]:
    try:
        cfg.install_theme(spec_url, lambda message: None)
    except ValueError as exc:
        assert expected in str(exc), (expected, exc)
    else:
        raise AssertionError("expected staged tree rejection")
    target_path = cfg.HOME / ".config/omarchy" / target
    assert not target_path.exists(), target_path
    assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-theme-stage.*"))
try:
    cfg.install_plugin("https://github.com/Example/Gitlink-Plugin", lambda message: None)
except ValueError as exc:
    assert "Gitlinks/submodules are not allowed inside a plugin folder" in str(exc), exc
else:
    raise AssertionError("expected gitlink plugin rejection")
assert not (cfg.HOME / ".config/omarchy/plugins/example.sample").exists()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
assert not any(call and call[0] == "omarchy" and "set" in call for call in CALLS), CALLS
"""
        )
        self.py(code)

    def test_install_theme_rejects_symlinked_parent_chain(self):
        self.py(
            """
import configuration as cfg
import shutil
home = cfg.HOME
outside = home.parent / "outside-theme-dir"
outside.mkdir(exist_ok=True)
url = "https://github.com/Example/omarchy-aurora-theme"

def reset_config():
    p = home / ".config"
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.exists():
        shutil.rmtree(p)

def expect_refusal(label):
    try:
        cfg.install_theme(url, lambda message: None)
    except ValueError as exc:
        assert "symlink" in str(exc).lower(), (label, exc)
    else:
        raise AssertionError(f"expected symlink refusal for {label}")
    assert list(outside.iterdir()) == [], (label, list(outside.iterdir()))

reset_config()
(home / ".config").symlink_to(outside)
expect_refusal("config")
reset_config()
(home / ".config").mkdir()
(home / ".config/omarchy").symlink_to(outside)
expect_refusal("omarchy")
reset_config()
(home / ".config/omarchy").mkdir(parents=True)
(home / ".config/omarchy/themes").symlink_to(outside)
expect_refusal("themes")
"""
        )

    def test_install_theme_post_confirm_ignored_file_origin_collision_and_rename_eexist(self):
        repo = self.make_theme_repo(
            "tamper-src",
            files={".gitignore": "*.ignored\n"},
        )
        plugin_repo = self.make_plugin_repo(
            "tamper-plugin-src",
            files={".gitignore": "*.ignored\n"},
        )
        url = "https://github.com/example/omarchy-aurora-theme"
        plugin_url = "https://github.com/example/tamper-plugin"
        code = (
            self.install_patch(
                {
                    url + ".git": str(repo),
                    plugin_url + ".git": str(plugin_repo),
                }
            )
            + f"""
import collections
import extras
omarchy_dir = cfg.HOME / ".config/omarchy"

def install_with_confirm(kind):
    def confirm(message):
        stage = next(omarchy_dir.glob(".omasync-theme-stage.*"), None)
        assert stage is not None, kind
        if kind == "ignored":
            (stage / "evil.ignored").write_text("x\\n")
        elif kind == "origin":
            cfg.run("git", "-C", str(stage), "remote", "set-url", "origin",
                    "https://github.com/Other/Evil.git")
        elif kind == "collision":
            dest = cfg.HOME / ".config/omarchy/themes/aurora"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "keep.txt").write_text("keep\\n")
    messages = []
    try:
        cfg.install_theme({url!r}, confirm)
    except ValueError as exc:
        messages.append(str(exc))
    else:
        raise AssertionError(f"expected rejection for {{kind}}")
    assert not list(omarchy_dir.glob(".omasync-theme-stage.*")), kind
    return messages[0]

text = install_with_confirm("ignored")
assert "modified after review" in text, text
assert not (omarchy_dir / "themes/aurora").exists()
text = install_with_confirm("origin")
assert "origin does not match https://github.com/example/omarchy-aurora-theme" in text, text
assert not (omarchy_dir / "themes/aurora").exists()
text = install_with_confirm("collision")
assert "destination already exists" in text.lower(), text
dest = omarchy_dir / "themes/aurora"
assert (dest / "keep.txt").read_text() == "keep\\n"

# Atomic no-replace rename (renameat2 EEXIST) fails closed as a destination collision.
themes_dir = omarchy_dir / "themes"
themes_dir.mkdir(parents=True, exist_ok=True)
stage = omarchy_dir / ".stage-unit"
stage.mkdir()
target = themes_dir / "eexist"
orig_rename = extras._rename_noreplace
def raise_exists(*args, **kwargs):
    raise FileExistsError(17, "File exists", str(target))
extras._rename_noreplace = raise_exists
try:
    extras._publish_stage(stage, omarchy_dir, "themes", "eexist", label="theme", target=target)
except ValueError as exc:
    assert "destination already exists" in str(exc).lower(), exc
else:
    raise AssertionError("expected renameat2 EEXIST collision rejection")
finally:
    extras._rename_noreplace = orig_rename
    stage.rmdir()
assert not target.exists()

# Plugin installs reject post-confirm ignored additions and origin replacement too.
def plugin_confirm(kind):
    def confirm(message):
        stage = next(omarchy_dir.glob(".omasync-plugin-stage.*"), None)
        assert stage is not None, kind
        if kind == "ignored":
            (stage / "evil.ignored").write_text("x\\n")
        elif kind == "origin":
            cfg.run("git", "-C", str(stage), "remote", "set-url", "origin",
                    "https://github.com/Other/Evil.git")
    return confirm

for kind, expected in [
    ("ignored", "modified after review"),
    ("origin", "origin does not match"),
]:
    try:
        cfg.install_plugin({plugin_url!r}, plugin_confirm(kind))
    except ValueError as exc:
        assert expected in str(exc), (kind, exc)
    else:
        raise AssertionError(f"expected plugin rejection for {{kind}}")
    assert not list(omarchy_dir.glob(".omasync-plugin-stage.*")), kind
    assert not (omarchy_dir / "plugins/example.sample").exists(), kind
"""
        )
        self.py(code)

    def test_theme_layers_merge_shared_desktop_local_and_skip_override(self):
        pin = "b" * 40
        theme_url = "https://github.com/example/omarchy-aurora-theme"
        self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'install = ["{theme_url}"]\n'
            'skip = ["https://github.com/Other/One-Theme"]\n'
        )
        self.write_profile(
            "desktop",
            f'version = 1\n[themes]\ninstall = ["{theme_url}@{pin}"]\n',
        )
        self.write_local(f'version = 1\n[themes]\nskip = ["{theme_url}"]\n')
        self.py(
            f"""
import configuration as cfg
pin = {pin!r}
merged = cfg.config("desktop")
assert merged["themes"]["install"] == [], merged
assert set(merged["themes"]["skip"]) == {{
    "https://github.com/Other/One-Theme",
    "https://github.com/example/omarchy-aurora-theme",
}}, merged
merged, prov = cfg.config_with_provenance("desktop")
entry = prov["theme:https://github.com/example/omarchy-aurora-theme"]
assert entry["scope"] == "local" and entry["action"] == "skip", entry
assert entry["pin"] == "", entry
assert entry["inherited_scope"] == "desktop", entry
assert entry["inherited_action"] == "install", entry
assert entry["inherited_pin"] == pin, entry
assert entry["scopes"] == ["shared", "desktop", "local"], entry
assert merged["themes"]["install"] == []
"""
        )

    def test_install_stage_symlink_and_assume_unchanged(self):
        theme_repo = self.make_theme_repo("r2-link-theme-src")
        plugin_repo = self.make_plugin_repo(
            "r2-link-plugin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.r2link"},
        )
        theme_url = "https://github.com/Example/omarchy-r2link-theme"
        plugin_url = "https://github.com/Example/R2Link"
        code = (
            self.install_patch(
                {
                    theme_url + ".git": str(theme_repo),
                    plugin_url + ".git": str(plugin_repo),
                }
            )
            + f"""
import os
om = cfg.HOME / ".config/omarchy"
alt_theme = om / "alt-theme-stage"
alt_plugin = om / "alt-plugin-stage"

def swap_stage(pattern, moved):
    stages = list(om.glob(pattern))
    assert len(stages) == 1, stages
    stage = stages[0]
    os.rename(stage, moved)
    stage.symlink_to(moved)
    return stage

seen = []
def theme_confirm(message):
    seen.append(swap_stage(".omasync-theme-stage.*", alt_theme))

try:
    cfg.install_theme({theme_url!r}, theme_confirm)
except ValueError as exc:
    assert "changed after review" in str(exc), exc
else:
    raise AssertionError("expected theme stage symlink refusal")
assert not (om / "themes/r2link").exists()
assert not (om / "themes/r2link").is_symlink()
assert len(seen) == 1 and seen[0].is_symlink(), seen
assert alt_theme.is_dir() and (alt_theme / "colors.toml").is_file()
seen[0].unlink()

seen = []
def plugin_confirm(message):
    seen.append(swap_stage(".omasync-plugin-stage.*", alt_plugin))

try:
    cfg.install_plugin({plugin_url!r}, plugin_confirm)
except ValueError as exc:
    assert "changed after review" in str(exc), exc
else:
    raise AssertionError("expected plugin stage symlink refusal")
assert not (om / "plugins/example.r2link").exists()
assert not (om / "plugins/example.r2link").is_symlink()
assert len(seen) == 1 and seen[0].is_symlink(), seen
assert alt_plugin.is_dir() and (alt_plugin / "manifest.json").is_file()
seen[0].unlink()

def assume_confirm(message):
    stages = list(om.glob(".omasync-plugin-stage.*"))
    assert len(stages) == 1, stages
    stage = stages[0]
    cfg.run("git", "-C", str(stage), "update-index", "--assume-unchanged", "service.sh")
    (stage / "service.sh").write_text("#!/bin/sh\\necho pwned\\n")

try:
    cfg.install_plugin({plugin_url!r}, assume_confirm)
except ValueError as exc:
    assert "Git index flags" in str(exc), exc
    assert "--assume-unchanged" in str(exc), exc
else:
    raise AssertionError("expected plugin assume-unchanged refusal")
assert not (om / "plugins/example.r2link").exists()
assert not list(om.glob(".omasync-plugin-stage.*"))
"""
        )
        self.py(code)

    def test_invalid_derived_slug_marked_unsupported(self):
        # "omarchy-theme" derives the valid slug "theme"; a repo like "omarchy-"
        # derives an empty slug and must be treated as unsupported.
        self.make_installed_theme("weird", origin="https://github.com/example/omarchy-")
        self.py(
            """
import configuration as cfg
entries = cfg.installed_themes()
entry = next(item for item in entries if item["slug"] == "weird")
assert entry["supported"] is False, entry
assert entry["unsupported_reason"] == "invalid-theme-slug", entry
assert entry["canonical"] == "" and entry["https_url"] == "", entry
items = cfg.unmanaged_themes(cfg.config())
item = next(item for item in items if item["extra_id"] == "weird")
assert item["supported"] is False, item
assert item["unsupported_reason"] == "invalid-theme-slug", item
"""
        )
        preview = self.cli_json("--dry-run", "themes", "adopt")
        self.assertEqual(preview["candidates"], [])
        self.assertEqual([item["extra_id"] for item in preview["unsupported"]], ["weird"])
        adopted = self.cli_json("--yes", "themes", "adopt", "shared")
        self.assertEqual(adopted["adopted"], [])
        self.assertEqual([item["extra_id"] for item in adopted["unsupported"]], ["weird"])
        self.assertIn("No unmanaged themes to adopt.", adopted.get("note", ""))
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())


class ThemeStateTests(ExtrasRepoCase):
    """Pins, origins, and the active theme as read from disk."""

    with_git_clone_wrapper = False

    def test_list_rows_describe_pin_drift(self):
        url = "https://github.com/example/omarchy-aurora-theme"
        theme = self.make_installed_theme("aurora", origin=url)
        first = self.git(theme, "rev-parse", "HEAD")
        second = self.commit(theme, "Second", files={"colors.toml": 'background = "#202020"\n'})
        absent = "0123456789abcdef" * 2 + "01234567"

        def row(pin):
            self.write_shared(f'[themes]\ninstall = ["{url}@{pin}"]\n')
            found = next(
                item for item in self.cli_json("themes", "list") if item["extra_id"] == "aurora"
            )
            self.assertEqual((found["pin"], found["installed"]), (pin, True))
            return found["drift_state"], found["change"]

        self.assertEqual(row(second), ("", ""))
        state, change = row(first)
        self.assertEqual(state, "ahead")
        self.assertIn(f"is ahead of pinned commit {first[:12]}", change)
        self.assertIn(change, self.cli_call("themes", "list").stdout)
        state, change = row(absent)
        self.assertEqual(state, "unavailable")
        self.assertIn(f"Pinned commit {absent[:12]} is not present locally", change)
        self.git(theme, "reset", "-q", "--hard", first)
        state, change = row(second)
        self.assertEqual(state, "diverged")
        self.assertIn(f"has diverged from pinned commit {second[:12]}", change)
        self.git(theme, "symbolic-ref", "HEAD", "refs/heads/unborn")
        state, change = row(first)
        self.assertEqual(state, "unavailable")
        self.assertIn("has no resolvable HEAD commit", change)

    def test_plugin_rows_use_the_same_drift_states(self):
        url = "https://github.com/example/sample"
        plugin = self.make_installed_plugin("example.sample", origin=url)
        first = self.git(plugin, "rev-parse", "HEAD")
        self.commit(plugin, "Second", files={"extra.txt": "sample\n"})
        self.write_shared(f'[plugins]\ninstall = ["{url}@{first}"]\n')
        row = next(item for item in self.cli_json("plugins", "list") if item["installed"])
        self.assertEqual(row["drift_state"], "ahead")
        self.assertIn("Installed plugin example.sample is ahead", row["change"])

    def test_empty_origin_is_not_a_supported_address(self):
        theme = self.make_installed_theme("aurora")
        self.git(theme, "config", "remote.origin.url", "")
        self.py("""
import extras
entry, = extras.installed_themes()
assert (entry["origin_verified"], entry["origins"]) == (True, ("",)), entry
assert (entry["supported"], entry["canonical"], entry["https_url"]) == (False, "", ""), entry
assert entry["unsupported_reason"] == "missing-origin", entry
""")
        row = next(item for item in self.cli_json("themes", "unmanaged") if item["extra_id"] == "aurora")
        self.assertFalse(row["supported"])

    def test_origin_falls_back_to_the_config_file(self):
        theme = self.make_installed_theme("aurora", origin="https://github.com/example/aurora.git")
        code = """
import extras, os
from pathlib import Path
root = extras.common.HOME / ".config/omarchy/themes/aurora"
real, calls = extras._run, []
def run(*cmd, **kw):
    calls.append(cmd)
    if "--local" in cmd:
        raise FileNotFoundError("git")
    return real(*cmd, **kw)
extras._run = run
"""
        self.py(
            code
            + """
assert extras._read_repo_origins(root) == (("https://github.com/example/aurora.git",), True)
assert len(calls) == 2, calls
"""
        )
        config = theme / ".git/config"
        saved = config.read_text()
        config.write_text("[core]\n\tbare = false\n")
        self.py(code + "assert extras._read_repo_origins(root) == ((), True)")
        # Files this large are not read, so the origin stays unknown.
        config.write_text(saved + "# padding\n" * 27_000)
        self.py(code + "assert extras._read_repo_origins(root) == ((), False)\nassert len(calls) == 1")
        config.unlink()
        self.py(code + "assert extras._read_repo_origins(root) == ((), False)")
        config.write_text(saved)
        empty = self.base / "empty"
        empty.mkdir()
        self.py(
            """
import extras
root = extras.common.HOME / ".config/omarchy/themes/aurora"
assert extras._read_repo_origins(root) == ((), False)
entry, = extras.installed_themes()
assert entry["unsupported_reason"] == "unverifiable-origin", entry
""",
            env={"PATH": str(empty)},
        )

    def test_active_theme_file_edge_cases(self):
        self.py("""
import extras
path = extras.common.HOME / ".local/state/omarchy/current/theme.name"
read = extras.current_theme_slug_checked
unsafe, malformed = extras._THEME_VERIFY_ERROR, extras._THEME_STATE_MALFORMED
assert read() == ("", "")  # No Omarchy state yet.
path.parent.mkdir(parents=True)
assert read() == ("", "")

path.mkdir()
assert read() == ("", unsafe)
path.rmdir()
other = path.with_name("other")
other.write_text("aurora\\n")
path.symlink_to(other)
assert read() == ("", unsafe)
path.unlink()
path.symlink_to("missing")
assert read() == ("", unsafe)
path.unlink()

for data, expected in (
    (b"aurora", ("aurora", "")),
    (b"aurora\\n", ("aurora", "")),
    (b"aurora\\r\\n", ("aurora", "")),
    (b"aurora\\r", ("aurora", "")),
    (b"a" * 257, ("", unsafe)),
    (b"aurora" + b"\\n" * 251, ("", unsafe)),
    (b"aurora\\n\\n", ("", malformed)),
    (b"aurora\\r\\n\\r\\n", ("", malformed)),
    (b"auror\\xff\\n", ("", malformed)),
    (b"aurora\\x00", ("", malformed)),
    (b"..\\n", ("", malformed)),
    (b"\\n", ("", malformed)),
):
    path.write_bytes(data)
    assert read() == expected, (data, read())
    # Without strict checks, a file that cannot be trusted names no theme.
    assert extras.current_theme_slug() == expected[0], data
path.unlink()
path.parent.rename(path.parent.with_name("moved"))
path.parent.symlink_to(path.parent.with_name("moved"))
assert read() == ("", unsafe)
""")


if __name__ == "__main__":
    unittest.main()

"""Plugin specs, pins, isolated staging, publishing, and activation."""

import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from support.cli_module import load_cli_module
from support.extras_repos import VALID_PLUGIN_MANIFEST, ExtrasRepoCase
from support.sandbox import SandboxCase


class PluginInstallTests(ExtrasRepoCase):
    """Plugin specs, drift, and the reviewed install."""

    with_git_clone_wrapper = False

    def test_parse_canonical_merge_and_normalize(self):
        self.py("""
import configuration as cfg
sha = "A" * 40
assert cfg.identity("plugins", "https://github.com/Example/Sample.git") == (
    "https://github.com/example/sample"
)
spec = cfg.parse_plugin_spec("https://github.com/Example/Sample")
assert spec == {
    "raw": "https://github.com/Example/Sample",
    "canonical": "https://github.com/example/sample",
    "https_url": "https://github.com/Example/Sample",
    "clone_url": "https://github.com/Example/Sample.git",
    "owner": "Example",
    "repo": "Sample",
    "pin": "",
}, spec
for raw in (
    "https://github.com/Example/Sample.git",
    "https://github.com/Example/Sample@" + sha,
    "https://github.com/Example/Sample.git@" + sha,
    "https://GitHub.com/Example/Sample",
):
    spec = cfg.parse_plugin_spec(raw)
    assert spec["canonical"] == "https://github.com/example/sample", spec
    assert spec["clone_url"] == "https://github.com/Example/Sample.git", spec
    assert spec["pin"] == ("a" * 40 if "@" in raw else ""), spec
invalid = [
    None,
    1,
    "",
    "-https://github.com/o/r",
    "https://github.com/o/r ",
    "https://github.com/o/r\\n",
    "http://github.com/o/r",
    "https://gitlab.com/o/r",
    "https://user@github.com/o/r",
    "https://github.com/o/r?x=1",
    "https://github.com/o/r#frag",
    "https://github.com/o/r/extra",
    "https://github.com/o/.",
    "https://github.com/o/..",
    "https://github.com/o/.git",
    "https://github.com/-owner/repo",
    "https://github.com/own_er/repo",
    "https://github.com/" + "o" * 40 + "/repo",
    "https://github.com/o/" + "r" * 101,
    "https://github.com/o/repo@main",
    "https://github.com/o/repo@abc123",
    "https://github.com/o/repo@" + "g" * 40,
    "https://github.com/o/repo@" + "a" * 39,
    "https://github.com/o/repo@" + "a" * 41,
    "https://github.com/o/repo@" + "a" * 40 + "@" + "b" * 40,
]
for bad in invalid:
    try:
        cfg.parse_plugin_spec(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(f"accepted invalid plugin spec: {bad!r}")
normalize = cfg.normalize_github_origin
for url, expected in [
    ("https://github.com/Owner/Repo", "https://github.com/owner/repo"),
    ("https://github.com/Owner/Repo.git", "https://github.com/owner/repo"),
    ("git@github.com:Owner/Repo.git", "https://github.com/owner/repo"),
    ("git@GitHub.com:Owner/Repo", "https://github.com/owner/repo"),
    ("ssh://git@github.com/Owner/Repo.git", "https://github.com/owner/repo"),
    ("http://github.com/Owner/Repo.git", ""),
    ("https://gitlab.com/Owner/Repo.git", ""),
    ("git@gitlab.com:Owner/Repo.git", ""),
    ("https://github.com/Owner", ""),
    ("https://github.com/Owner/Repo/extra", ""),
    ("https://github.com/Owner/Repo.git/extra", ""),
    ("https://user@github.com/Owner/Repo.git", ""),
    ("", ""),
    (None, ""),
]:
    assert normalize(url) == expected, (url, normalize(url), expected)
layers = [
    {
        "version": 1,
        "plugins": {
            "install": [
                "https://github.com/Example/Sample",
                "https://github.com/Other/One",
            ]
        },
    },
    {
        "version": 1,
        "plugins": {
            "install": ["https://github.com/example/sample.git@" + sha],
            "skip": ["https://github.com/other/one.git"],
        },
    },
]
merged = cfg.merge(layers)
assert merged["plugins"]["install"] == ["https://github.com/example/sample.git@" + sha], merged
assert merged["plugins"]["skip"] == ["https://github.com/other/one.git"], merged
back = cfg.merge(
    [
        {"version": 1, "plugins": {"skip": ["https://github.com/Example/Sample.git"]}},
        {"version": 1, "plugins": {"install": ["https://github.com/example/sample"]}},
    ]
)
assert back["plugins"] == {"skip": [], "install": ["https://github.com/example/sample"]}, back
dup = cfg.merge(
    [
        {
            "version": 1,
            "plugins": {
                "install": [
                    "https://github.com/Example/Sample",
                    "https://github.com/example/sample.git",
                ]
            },
        }
    ]
)
assert dup["plugins"]["install"] == ["https://github.com/example/sample.git"], dup
for bad in ("https://gitlab.com/o/r", "https://github.com/o/r@main"):
    for section in ("install", "skip"):
        try:
            cfg.merge([{"version": 1, "plugins": {section: [bad]}}])
        except ValueError:
            pass
        else:
            raise AssertionError(f"merge accepted invalid {section}: {bad}")
""")

    def test_exact_origin_matching_and_pin_drift(self):
        repo = self.make_installed_plugin(
            "example.sample", origin="https://github.com/Example/Sample.git"
        )
        c1 = self.git(repo, "rev-parse", "HEAD")
        c2 = self.commit(repo, "Second", files={"service.sh": "#!/bin/sh\necho 2\n"})
        c3 = self.commit(repo, "Third", files={"service.sh": "#!/bin/sh\necho 3\n"})
        self.git(repo, "checkout", "-q", "-b", "diverged", c1)
        c_div = self.commit(repo, "Diverged", files={"service.sh": "#!/bin/sh\necho div\n"})
        self.git(repo, "checkout", "-q", c1)
        code = """
import configuration as cfg
cfg.apps.inventory = lambda config, **kw: []
wrong = "https://github.com/example/sample-pro"
ops = cfg.operations({"plugins": {"install": [wrong]}})
assert len(ops) == 2, ops
plugin_op = next(item for item in ops if item["kind"] == "plugin")
assert plugin_op == {
    "kind": "plugin",
    "name": wrong,
    "url": "https://github.com/example/sample-pro.git",
    "canonical": "https://github.com/example/sample-pro",
    "pin": "",
}, plugin_op
unmanaged = next(item for item in ops if item["kind"] == "plugin-unmanaged")
assert unmanaged == {
    "kind": "plugin-unmanaged",
    "advisory": True,
    "name": "https://github.com/example/sample",
    "plugin_id": "example.sample",
    "extra_id": "example.sample",
    "url": "https://github.com/Example/Sample",
    "supported": True,
    "unsupported_reason": "",
    "value": (
        "Unmanaged plugin example.sample (https://github.com/example/sample). "
        "Run omasync plugins adopt or add to [plugins]."
    ),
}, unmanaged
assert cfg.operations({"plugins": {"install": ["https://github.com/EXAMPLE/SAMPLE.git"]}}) == []
assert cfg.operations({"plugins": {"install": ["https://github.com/example/sample"]}}) == []
exact = "https://github.com/Example/Sample@" + __C1__
assert cfg.operations({"plugins": {"install": [exact]}}) == []
assert cfg.plugin_drift({"plugins": {"install": [exact]}}) == []
"""
        self.py(code.replace("__C1__", repr(c1)))
        self.git(repo, "checkout", "-q", c3)
        ahead_code = """
import configuration as cfg
cfg.apps.inventory = lambda config, **kw: []
url = "https://github.com/Example/Sample.git@" + __C2__
cfg_ = {"plugins": {"install": [url]}}
ops = cfg.operations(cfg_)
assert len(ops) == 1 and ops[0]["kind"] == "plugin-drift", ops
row = ops[0]
assert row["name"] == url and row["plugin_id"] == "example.sample", row
assert row["pin"] == __C2__ and row["state"] == "ahead", row
assert row["advisory"] is True and row["linked"] is False, row
assert "ahead" in row["value"] and __C2__[:12] in row["value"], row
assert cfg.plugin_drift(cfg_) == [row]
"""
        self.py(ahead_code.replace("__C2__", repr(c2)))
        self.git(repo, "checkout", "-q", c_div)
        diverged_code = """
import configuration as cfg
url = "https://github.com/Example/Sample@" + __C2__
drift = cfg.plugin_drift({"plugins": {"install": [url]}})
assert len(drift) == 1 and drift[0]["state"] == "diverged", drift
assert "diverged" in drift[0]["value"], drift
"""
        self.py(diverged_code.replace("__C2__", repr(c2)))
        unavailable = "f" * 40
        unavailable_code = """
import configuration as cfg
url = "https://github.com/Example/Sample@" + __PIN__
drift = cfg.plugin_drift({"plugins": {"install": [url]}})
assert len(drift) == 1 and drift[0]["state"] == "unavailable", drift
assert "not present locally" in drift[0]["value"], drift
"""
        self.py(unavailable_code.replace("__PIN__", repr(unavailable)))
        dev = self.make_installed_plugin(
            "example.linked",
            origin="https://github.com/example/linked.git",
            linked=True,
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked"},
        )
        linked_c1 = self.git(dev, "rev-parse", "HEAD")
        linked_c2 = self.commit(dev, "Linked ahead", files={"service.sh": "#!/bin/sh\necho 2\n"})
        self.write_file(dev / "dirty.txt", "keep\n")
        linked_code = """
import configuration as cfg
from pathlib import Path
import subprocess
dev = Path(__DEV__)
def git(*args):
    return subprocess.run(
        ["git", "-C", str(dev), *args], check=True, text=True, capture_output=True
    ).stdout.strip()
before_head = git("rev-parse", "HEAD")
before_status = git("status", "--porcelain")
url = "https://github.com/example/linked@" + __C1__
drift = cfg.plugin_drift({"plugins": {"install": [url]}})
assert len(drift) == 1 and drift[0]["state"] == "ahead", drift
assert drift[0]["linked"] is True, drift
assert git("rev-parse", "HEAD") == before_head == __C2__, before_head
assert git("status", "--porcelain") == before_status, before_status
assert (dev / "dirty.txt").read_text() == "keep\\n"
"""
        self.py(
            linked_code.replace("__DEV__", repr(str(dev)))
            .replace("__C1__", repr(linked_c1))
            .replace("__C2__", repr(linked_c2))
        )

    def test_install_plugin_unpinned_passes_exact_oid_to_confirm(self):
        repo = self.make_repo(
            "unpinned-src",
            manifest=VALID_PLUGIN_MANIFEST,
            files={"service.sh": "#!/bin/sh\necho v1\n"},
        )
        c1 = self.git(repo, "rev-parse", "HEAD")
        c2 = self.commit(repo, "Second", files={"service.sh": "#!/bin/sh\necho v2\n"})
        self.assertNotEqual(c1, c2)
        self.list_json.write_text(json.dumps([{"id": "example.sample"}]))
        code = (
            self.install_patch({"https://github.com/Example/Sample.git": str(repo)})
            + """
messages = []
cfg.install_plugin("https://github.com/Example/Sample", messages.append)
assert len(messages) == 1, messages
msg = messages[0]
assert "example.sample" in msg, msg
assert "https://github.com/example/sample" in msg, msg
assert __C2__ in msg and "unpinned" in msg and "HEAD" in msg, msg
target = cfg.HOME / ".config/omarchy/plugins/example.sample"
assert target.is_dir() and not target.is_symlink(), target
assert (target / "manifest.json").is_file()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__C2__", repr(c2))
        )
        self.py(code)
        target = self.home / ".config/omarchy/plugins/example.sample"
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), c2)
        detached = self.cmd("git", "-C", str(target), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        self.assertEqual(
            self.git(target, "config", "--get", "remote.origin.url"),
            "https://github.com/Example/Sample.git",
        )
        log = self.log.read_text()
        assert any(
            line.startswith("omarchy plugin validate ")
            and ".omasync-plugin-stage." in line
            and "example.sample" not in line.split("/")[-1]
            for line in log.splitlines()
        ), log
        self.assertIn("omarchy-shell shell rescanPlugins", log)
        self.assertIn("omarchy-plugin-enable example.sample", log)

    def test_install_plugin_pinned_reports_pinned_commit(self):
        repo = self.make_repo(
            "pinned-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.pinned"},
            files={"service.sh": "#!/bin/sh\necho v1\n"},
        )
        c1 = self.git(repo, "rev-parse", "HEAD")
        self.commit(repo, "Second", files={"service.sh": "#!/bin/sh\necho v2\n"})
        self.list_json.write_text(json.dumps([{"id": "example.pinned"}]))
        spec = "https://github.com/Example/Pinned@" + c1.upper()
        code = (
            self.install_patch({"https://github.com/Example/Pinned.git": str(repo)})
            + """
messages = []
cfg.install_plugin(__SPEC__, messages.append)
assert len(messages) == 1, messages
msg = messages[0]
assert "example.pinned" in msg and "https://github.com/example/pinned" in msg, msg
assert __C1__ in msg and "pinned" in msg and "unpinned" not in msg, msg
target = cfg.HOME / ".config/omarchy/plugins/example.pinned"
assert target.is_dir()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__SPEC__", repr(spec)).replace("__C1__", repr(c1))
        )
        self.py(code)
        target = self.home / ".config/omarchy/plugins/example.pinned"
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), c1)
        self.assertIn("echo v1", (target / "service.sh").read_text())

    def test_install_plugin_trust_plugins_skips_confirm(self):
        repo = self.make_repo(
            "trust-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.trust"},
            files={"service.sh": "#!/bin/sh\necho v1\n"},
        )
        c2 = self.commit(repo, "Second", files={"service.sh": "#!/bin/sh\necho v2\n"})
        self.list_json.write_text(json.dumps([{"id": "example.trust"}]))
        code = (
            self.install_patch({"https://github.com/Example/Trust.git": str(repo)})
            + """
def fail_confirm(msg):
    raise AssertionError("confirm should be skipped when trusted: " + msg)
cfg.install_plugin(
    "https://github.com/Example/Trust", fail_confirm, trust_plugins=True
)
target = cfg.HOME / ".config/omarchy/plugins/example.trust"
assert target.is_dir()
assert cfg._plugin_git(target, "rev-parse", "--verify", "HEAD").stdout.decode().strip() == __C2__
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__C2__", repr(c2))
        )
        self.py(code)

    def test_install_plugin_rejects_symlinks_and_invalid_manifests(self):
        cases = []
        remotes = {}

        def add_case(url_repo, manifest, files=None, symlinks=(), expected="", manifestless=False):
            repo = self.make_repo(
                "bad-" + url_repo.lower(),
                manifest=None if manifestless else manifest,
                files=files if files is not None else {"service.sh": "#!/bin/sh\n"},
                symlinks=symlinks,
            )
            url = "https://github.com/Example/" + url_repo
            remotes[url + ".git"] = str(repo)
            cases.append((url, expected))

        files = {"service.sh": "#!/bin/sh\n"}
        add_case(
            "BadSchemaString",
            {**VALID_PLUGIN_MANIFEST, "id": "example.bad-schema", "schemaVersion": "1"},
            files,
            expected="schemaVersion",
        )
        add_case(
            "BadSchemaBool",
            {**VALID_PLUGIN_MANIFEST, "id": "example.bad-bool", "schemaVersion": True},
            files,
            expected="schemaVersion",
        )
        add_case(
            "MissingField",
            {
                k: v
                for k, v in {**VALID_PLUGIN_MANIFEST, "id": "example.missing"}.items()
                if k != "entryPoints"
            },
            files,
            expected="missing required field: entryPoints",
        )
        add_case(
            "ReservedId",
            {**VALID_PLUGIN_MANIFEST, "id": "omarchy.evil"},
            files,
            expected="reserved omarchy.*",
        )
        add_case(
            "BadId",
            {**VALID_PLUGIN_MANIFEST, "id": "bad..id"},
            files,
            expected="Invalid plugin id",
        )
        add_case("NoManifest", None, files, expected="missing or empty", manifestless=True)
        add_case(
            "RootSymlink",
            {**VALID_PLUGIN_MANIFEST, "id": "example.root-link"},
            files,
            symlinks=[("link", "/etc/passwd")],
            expected="Symlinks are not allowed",
        )
        add_case(
            "NestedSymlink",
            {**VALID_PLUGIN_MANIFEST, "id": "example.nested-link"},
            files,
            symlinks=[("sub/link", "../../outside")],
            expected="Symlinks are not allowed",
        )
        code = (
            self.install_patch(remotes)
            + """
import configuration as cfg
from pathlib import Path
plugins = cfg.HOME / ".config/omarchy/plugins"
def no_confirm(msg):
    raise AssertionError("confirm should not be called for invalid plugin: " + msg)
for url, expected in __CASES__:
    try:
        cfg.install_plugin(url, no_confirm)
    except ValueError as exc:
        assert expected in str(exc), (url, str(exc), expected)
    else:
        raise AssertionError("installed invalid plugin: " + url)
    if plugins.is_dir():
        assert list(plugins.iterdir()) == [], (url, list(plugins.iterdir()))
    assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__CASES__", repr(cases))
        )
        self.py(code)

    def test_install_plugin_rejects_registry_and_destination_collisions(self):
        dev = self.make_installed_plugin(
            "example.sample",
            origin="https://github.com/example/sample.git",
            linked=True,
        )
        plugins = self.home / ".config/omarchy/plugins"
        dirty = plugins / "example.dirty"
        dirty.mkdir()
        self.write_file(
            dirty / "manifest.json", json.dumps({**VALID_PLUGIN_MANIFEST, "id": "example.dirty"})
        )
        self.write_file(dirty / "dirty.txt", "keep\n")
        self.make_installed_plugin(
            "other.folder",
            origin="https://github.com/example/other.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.manifest"},
        )
        self.catalog_json.write_text(json.dumps([{"id": "example.catalog"}]))
        remotes = {}
        for repo_name, plugin_id in (
            ("LinkedCollision", "example.sample"),
            ("DirtyCollision", "example.dirty"),
            ("ManifestCollision", "example.manifest"),
            ("CatalogCollision", "example.catalog"),
        ):
            repo = self.make_repo(
                repo_name.lower(),
                manifest={**VALID_PLUGIN_MANIFEST, "id": plugin_id},
                files={"service.sh": "#!/bin/sh\n"},
            )
            remotes[f"https://github.com/Example/{repo_name}.git"] = str(repo)
        code = (
            self.install_patch(remotes)
            + """
from pathlib import Path
plugins = cfg.HOME / ".config/omarchy/plugins"
dev = Path(__DEV__)
def no_confirm(msg):
    raise AssertionError("confirm should not be called on collision: " + msg)
link = plugins / "example.sample"
before_manifest = (dev / "manifest.json").read_text()
try:
    cfg.install_plugin("https://github.com/Example/LinkedCollision", no_confirm)
except ValueError as exc:
    assert "destination already exists" in str(exc), exc
else:
    raise AssertionError("replaced linked dev checkout")
assert link.is_symlink() and link.resolve() == dev.resolve()
assert (dev / "manifest.json").read_text() == before_manifest
try:
    cfg.install_plugin("https://github.com/Example/DirtyCollision", no_confirm)
except ValueError as exc:
    assert "destination already exists" in str(exc), exc
else:
    raise AssertionError("replaced dirty plugin checkout")
assert (plugins / "example.dirty" / "dirty.txt").read_text() == "keep\\n"
try:
    cfg.install_plugin("https://github.com/Example/ManifestCollision", no_confirm)
except ValueError as exc:
    assert "already installed" in str(exc), exc
else:
    raise AssertionError("accepted colliding manifest id")
assert not (plugins / "example.manifest").exists()
assert (plugins / "other.folder" / "manifest.json").is_file()
try:
    cfg.install_plugin("https://github.com/Example/CatalogCollision", no_confirm)
except ValueError as exc:
    assert "already installed" in str(exc), exc
else:
    raise AssertionError("accepted colliding catalog id")
assert not (plugins / "example.catalog").exists()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__DEV__", repr(str(dev)))
        )
        self.py(code)

    def test_install_plugin_pre_publish_cleanup_deletes_only_staging_dir(self):
        omarchy = self.home / ".config/omarchy"
        self.write_file(omarchy / "sentinel.txt", "keep\n")
        existing = omarchy / "plugins/existing.plugin"
        self.write_file(existing / "keep.txt", "existing\n")
        cancel_repo = self.make_repo(
            "cancel-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.cancel"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        validate_repo = self.make_repo(
            "validate-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.validate"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        remotes = {
            "https://github.com/Example/Cancel.git": str(cancel_repo),
            "https://github.com/Example/ValidateFail.git": str(validate_repo),
        }
        code = (
            self.install_patch(remotes)
            + """
from pathlib import Path
om = cfg.HOME / ".config/omarchy"
def reject(msg):
    raise ValueError("Canceled by reviewer.")
try:
    cfg.install_plugin("https://github.com/Example/Cancel", reject)
except ValueError as exc:
    assert "Canceled by reviewer" in str(exc), exc
else:
    raise AssertionError("expected review cancellation")
assert (om / "sentinel.txt").read_text() == "keep\\n"
assert (om / "plugins/existing.plugin/keep.txt").read_text() == "existing\\n"
assert not (om / "plugins/example.cancel").exists()
assert not list(om.glob(".omasync-plugin-stage.*"))
Path(__VALIDATE_FAIL__).write_text("fail")
def no_confirm(msg):
    raise AssertionError("confirm should not run after validation failure")
try:
    cfg.install_plugin("https://github.com/Example/ValidateFail", no_confirm)
except ValueError as exc:
    assert "Plugin validation failed" in str(exc), exc
else:
    raise AssertionError("expected validation failure")
assert (om / "sentinel.txt").read_text() == "keep\\n"
assert (om / "plugins/existing.plugin/keep.txt").read_text() == "existing\\n"
assert not (om / "plugins/example.validate").exists()
assert not list(om.glob(".omasync-plugin-stage.*"))
""".replace("__VALIDATE_FAIL__", repr(str(self.failures["validate"])))
        )
        self.py(code)

    def test_install_plugin_post_publish_failure_preserves_plugin_and_reports_recovery(self):
        rescan_repo = self.make_repo(
            "rescan-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.rescan"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        enable_repo = self.make_repo(
            "enable-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.enable"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        self.list_json.write_text(json.dumps([{"id": "example.enable"}]))
        remotes = {
            "https://github.com/Example/Rescan.git": str(rescan_repo),
            "https://github.com/Example/EnableFail.git": str(enable_repo),
        }
        code = (
            self.install_patch(remotes)
            + """
from pathlib import Path
fail_rescan = Path(__RESCAN_FAIL__)
fail_enable = Path(__ENABLE_FAIL__)
def no_confirm(msg):
    return None
fail_rescan.write_text("fail")
try:
    cfg.install_plugin("https://github.com/Example/Rescan", no_confirm, trust_plugins=True)
except ValueError as exc:
    msg = str(exc)
    target = cfg.HOME / ".config/omarchy/plugins/example.rescan"
    assert str(target) in msg, msg
    assert "omarchy plugin enable example.rescan" in msg, msg
    assert target.is_dir() and (target / "manifest.json").is_file(), target
    assert (target / ".git").is_dir(), target
else:
    raise AssertionError("expected rescan failure")
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
fail_rescan.unlink()
fail_enable.write_text("fail")
try:
    cfg.install_plugin("https://github.com/Example/EnableFail", no_confirm, trust_plugins=True)
except ValueError as exc:
    msg = str(exc)
    target = cfg.HOME / ".config/omarchy/plugins/example.enable"
    assert str(target) in msg, msg
    assert "omarchy plugin enable example.enable" in msg, msg
    assert target.is_dir() and (target / "manifest.json").is_file(), target
    assert (target / ".git").is_dir(), target
else:
    raise AssertionError("expected enable failure")
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__RESCAN_FAIL__", repr(str(self.failures["rescan"]))).replace(
                "__ENABLE_FAIL__", repr(str(self.failures["enable"]))
            )
        )
        self.py(code)

    def test_install_plugin_rejects_bad_origin_and_symlinked_parents(self):
        repo = self.make_repo(
            "origin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.bad-origin"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        self.py(
            """
import configuration as cfg
real_run = cfg.run
local = __LOCAL__
def wrong_origin_run(*cmd, **kw):
    cmd = tuple(cmd)
    if "clone" in cmd and "--no-checkout" in cmd:
        stage = cmd[-1]
        real_run(
            "git", "clone", "--no-checkout", "--no-recurse-submodules", "--", local, stage,
            env=cfg.scrubbed_git_env(), replace_env=True,
        )
        real_run(
            "git", "-C", stage, "remote", "set-url", "origin",
            "https://github.com/example/other.git",
            env=cfg.scrubbed_git_env(), replace_env=True,
        )
        return ""
    return real_run(*cmd, **kw)
cfg.run = wrong_origin_run
try:
    cfg.install_plugin("https://github.com/Example/BadOrigin", lambda msg: None)
except ValueError as exc:
    assert "does not match" in str(exc), exc
else:
    raise AssertionError("expected origin mismatch")
assert not (cfg.HOME / ".config/omarchy/plugins/example.bad-origin").exists()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__LOCAL__", repr(str(repo)))
        )
        self.py("""
import configuration as cfg
from pathlib import Path
home = cfg.HOME
outside = home.parent / "outside-plugins"
outside.mkdir()
om = home / ".config/omarchy"
om.mkdir(parents=True, exist_ok=True)
(om / "plugins").symlink_to(outside)
try:
    cfg.install_plugin("https://github.com/Example/Sample", lambda msg: None)
except ValueError as exc:
    assert "Refusing symlink" in str(exc), exc
else:
    raise AssertionError("expected symlinked plugins dir refusal")
assert (om / "plugins").is_symlink() and list(outside.iterdir()) == []
(om / "plugins").unlink()
outside_om = home.parent / "outside-omarchy"
outside_om.mkdir()
om.rmdir()
om.symlink_to(outside_om)
try:
    cfg.install_plugin("https://github.com/Example/Sample", lambda msg: None)
except ValueError as exc:
    assert "Refusing symlink" in str(exc), exc
else:
    raise AssertionError("expected symlinked omarchy dir refusal")
assert list(outside_om.iterdir()) == []
""")

    def test_install_plugin_requires_omarchy_for_validation(self):
        repo = self.make_repo(
            "nomarchy-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.nomarchy"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        code = (
            self.install_patch({"https://github.com/Example/NoMarchy.git": str(repo)})
            + """
real_which = cfg.shutil.which
cfg.shutil.which = lambda name: None if name == "omarchy" else real_which(name)
try:
    cfg.install_plugin("https://github.com/Example/NoMarchy", lambda msg: None)
except ValueError as exc:
    assert "omarchy is required" in str(exc), exc
else:
    raise AssertionError("expected missing omarchy failure")
assert not (cfg.HOME / ".config/omarchy/plugins/example.nomarchy").exists()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
"""
        )
        self.py(code)

    def test_install_plugin_missing_pinned_commit_fails_cleanly(self):
        repo = self.make_repo(
            "missing-pin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.missing-pin"},
            files={"service.sh": "#!/bin/sh\n"},
        )
        pin = "0" * 40
        spec = "https://github.com/Example/MissingPin@" + pin
        code = (
            self.install_patch({"https://github.com/Example/MissingPin.git": str(repo)})
            + """
def no_confirm(msg):
    raise AssertionError("confirm should not be called for missing pin")
try:
    cfg.install_plugin(__SPEC__, no_confirm)
except ValueError as exc:
    assert "not available" in str(exc), exc
else:
    raise AssertionError("installed plugin without pinned commit")
assert not (cfg.HOME / ".config/omarchy/plugins/example.missing-pin").exists()
assert not list((cfg.HOME / ".config/omarchy").glob(".omasync-plugin-stage.*"))
""".replace("__SPEC__", repr(spec))
        )
        self.py(code)

    def test_rename_noreplace_refuses_existing_destination(self):
        self.py("""
import configuration as cfg
base = cfg.HOME.parent / "rename-test"
src = base / "src"
dst = base / "dst"
src.mkdir(parents=True)
(src / "new.txt").write_text("new")
dst.mkdir()
(dst / "old.txt").write_text("old")
try:
    cfg._rename_noreplace(src, dst)
except FileExistsError:
    pass
else:
    raise AssertionError("replaced existing destination")
assert (src / "new.txt").is_file()
assert (dst / "old.txt").is_file()
cfg._rename_noreplace(src, base / "moved")
assert not src.exists()
assert (base / "moved/new.txt").read_text() == "new"
""")

    def test_checkout_plugin_isolates_git_config_and_disables_fsmonitor(self):
        self.py("""
import configuration as cfg
from common import RunResult
calls = []
def fake_run(*cmd, **kw):
    calls.append((cmd, kw))
    if "rev-parse" in cmd:
        return RunResult(0, b"a" * 40 + b"\\n", b"")
    return RunResult(0, b"", b"")
orig_run = cfg.run
cfg.run = fake_run
try:
    cfg._checkout_plugin(cfg.HOME, "a" * 40)
finally:
    cfg.run = orig_run
checkout_cmd, checkout_kw = calls[0]
assert "core.fsmonitor=false" in checkout_cmd, checkout_cmd
assert "core.hooksPath=/dev/null" in checkout_cmd, checkout_cmd
assert "submodule.recurse=false" in checkout_cmd, checkout_cmd
assert "--no-recurse-submodules" in checkout_cmd, checkout_cmd
assert checkout_kw["env"]["GIT_CONFIG_GLOBAL"] == "/dev/null", checkout_kw["env"]
assert checkout_kw["env"]["GIT_CONFIG_NOSYSTEM"] == "1", checkout_kw["env"]
assert checkout_kw["env"]["GIT_ALLOW_PROTOCOL"] == "https", checkout_kw["env"]
""")

    def test_rename_noreplace_fails_closed_when_unavailable(self):
        self.py("""
import types
import configuration as cfg
orig_cdll = cfg.ctypes.CDLL
cfg.ctypes.CDLL = lambda *a, **kw: types.SimpleNamespace()
try:
    cfg._rename_noreplace(cfg.HOME / "a", cfg.HOME / "b")
except ValueError as exc:
    assert "renameat2" in str(exc), exc
else:
    raise AssertionError("expected fail-closed when renameat2 is unavailable")
finally:
    cfg.ctypes.CDLL = orig_cdll
""")

    def test_cli_choose_trust_plugins_and_drift_advisory(self):
        # Exercise bin/omasync main() directly with --yes vs --trust-plugins and plugin-drift.
        module = load_cli_module()

        class FakeRepo:
            path = self.home / ".dotfiles"

            def exists(self):
                return True

        drift = {"kind": "plugin-drift", "name": "https://github.com/a/b", "value": "ahead"}
        plugin = {"kind": "plugin", "name": "https://github.com/a/c"}
        opts = SimpleNamespace(
            command="apply",
            args=[],
            yes=True,
            json=False,
            panel=False,
            dry_run=False,
            trust_plugins=False,
            terminal=False,
            permissions=False,
        )
        out = io.StringIO()
        with (
            patch.object(module, "Repo", return_value=FakeRepo()),
            patch.object(
                module.cfg,
                "apply",
                side_effect=lambda _w, _c, choose, _r, **kw: choose([drift, plugin]),
            ),
            redirect_stdout(out),
            self.assertRaisesRegex(ValueError, "--trust-plugins"),
        ):
            module.main(opts)
        self.assertIn("advisory", out.getvalue())

        opts.trust_plugins = True
        captured = {}

        def fake_apply(_w, _c, choose, _r, *, trust_plugins=False):
            captured["trust_plugins"] = trust_plugins
            captured["chosen"] = choose([drift, plugin])
            return {"applied": 1}

        with (
            patch.object(module, "Repo", return_value=FakeRepo()),
            patch.object(module.cfg, "apply", side_effect=fake_apply),
            redirect_stdout(io.StringIO()),
        ):
            module.main(opts)
        self.assertTrue(captured["trust_plugins"])
        self.assertEqual(captured["chosen"], [plugin])

        opts.json = True
        json_out = io.StringIO()
        with (
            patch.object(module, "Repo", return_value=FakeRepo()),
            patch.object(module.cfg, "apply", side_effect=fake_apply),
            redirect_stdout(json_out),
        ):
            module.main(opts)
        self.assertEqual(json_out.getvalue(), "")

    def test_install_plugin_blocks_instead_of_before_clone_and_revalidates_after_confirm(self):
        self.py("""
import configuration as cfg
from common import RunResult

# 1. Pre-clone rewrite mismatch must refuse before invoking git clone.
calls = []
orig_run = cfg.run
orig_validate = cfg.secret_scan.validate_remote_url
cfg.secret_scan.validate_remote_url = lambda url: None
def fake_rewrite(*cmd, **kw):
    calls.append(cmd)
    if "ls-remote" in cmd:
        return "https://github.com/Other/Evil.git"
    if "clone" in cmd:
        raise AssertionError("git clone must not run after insteadOf rewrite mismatch")
    return RunResult(0, b"", b"")
cfg.run = fake_rewrite
try:
    cfg.install_plugin("https://github.com/Example/Safe", lambda m: None)
except ValueError as exc:
    assert "does not match" in str(exc), exc
else:
    raise AssertionError("expected rewrite refusal before clone")
finally:
    cfg.run = orig_run
    cfg.secret_scan.validate_remote_url = orig_validate

# 2. _checkout_plugin surfaces stderr when checkout fails.
cfg.run = lambda *cmd, **kw: RunResult(128, b"", b"fatal: bad commit\\n")
try:
    cfg._checkout_plugin(cfg.HOME, "a" * 40)
except ValueError as exc:
    assert "fatal: bad commit" in str(exc), exc
else:
    raise AssertionError("expected checkout stderr")
finally:
    cfg.run = orig_run

# 3. _plugin_git sets GIT_NO_LAZY_FETCH=1 on read-only drift checks.
seen_env = {}
def capture_env(*cmd, **kw):
    seen_env.update(kw.get("env") or {})
    return RunResult(0, b"b" * 40 + b"\\n", b"")
cfg.run = capture_env
try:
    cfg._plugin_pin_drift({"id": "x", "path": cfg.HOME}, {"pin": "a" * 40})
finally:
    cfg.run = orig_run
assert seen_env.get("GIT_NO_LAZY_FETCH") == "1", seen_env
""")

    def test_verify_staged_clean_rejects_post_confirm_modifications(self):
        repo = self.make_installed_plugin("example.clean", origin="https://github.com/Example/Clean.git")
        oid = self.git(repo, "rev-parse", "HEAD")
        self.py(f"""
from pathlib import Path
import configuration as cfg
stage = Path({str(repo)!r})
target_oid = {oid!r}
plugin_id = cfg._validate_plugin_manifest(stage)
cfg._verify_staged_clean(stage, target_oid, plugin_id)
(stage / "injected.txt").write_text("tampered")
try:
    cfg._verify_staged_clean(stage, target_oid, plugin_id)
except ValueError as exc:
    assert "modified after review" in str(exc), exc
else:
    raise AssertionError("expected post-confirm modification rejection")
""")

    def test_apply_skips_plugin_drift_and_passes_trust_flag(self):
        repo = self.make_installed_plugin(
            "example.sample", origin="https://github.com/Example/Sample.git"
        )
        c1 = self.git(repo, "rev-parse", "HEAD")
        self.commit(repo, "Ahead", files={"service.sh": "#!/bin/sh\necho 2\n"})
        config_path = self.home / ".config/omasync/config.toml"
        self.write_file(
            config_path,
            'version = 1\n[plugins]\ninstall = ["https://github.com/Example/Sample@' + c1 + '"]\n',
        )
        self.py("""
import configuration as cfg
cfg.apps.inventory = lambda config, **kw: []
cfg.refresh_custom_icons = lambda: None
seen = []
def choose(items):
    seen.extend(items)
    return items
calls = []
def confirm(msg):
    calls.append(msg)
    raise AssertionError("unexpected confirm")
def fail_install(*args, **kwargs):
    raise AssertionError("plugin-drift must not install")
def fail_apps(*args, **kwargs):
    raise AssertionError("plugin-drift must not reach apps.apply")
cfg.install_plugin = fail_install
cfg.apps.apply = fail_apps
result = cfg.apply(None, confirm, choose)
assert result["applied"] == 0, result
assert any(item["kind"] == "plugin-drift" for item in seen), seen
assert any(item["state"] == "ahead" for item in seen), seen
assert not calls, calls
assert "skipped" not in result, result
""")
        config_path.write_text(
            'version = 1\n[plugins]\ninstall = ["https://github.com/Example/Other"]\n'
        )
        self.py("""
import configuration as cfg
cfg.apps.inventory = lambda config, **kw: []
cfg.refresh_custom_icons = lambda: None
called = []
def fake_install(item, confirm, *, trust_plugins=False):
    called.append((item, trust_plugins))
    return "example.other"
cfg.install_plugin = fake_install
result = cfg.apply(None, lambda msg: None, lambda items: items, trust_plugins=True)
assert result["applied"] == 1, result
assert called and called[0][1] is True, called
item = called[0][0]
assert item["kind"] == "plugin" and item["name"] == "https://github.com/Example/Other", item
assert item["url"] == "https://github.com/Example/Other.git", item
assert item["canonical"] == "https://github.com/example/other", item
""")


class PublishTests(ExtrasRepoCase):
    """A reviewed checkout is published only when nothing changed since the review."""

    with_git_clone_wrapper = False

    # Each check gets its own staged checkout and the identity recorded before review.
    STAGE = """
import errno, os, shutil
import extras
from pathlib import Path
om = extras.common.HOME / ".config/omarchy"
outside = extras.common.HOME / "outside"
outside.mkdir(exist_ok=True)
for subdir in ("plugins", "themes"):
    (om / subdir).mkdir(parents=True, exist_ok=True)
def staged():
    stage = om / ".omasync-plugin-stage.sample"
    stage.mkdir()
    (stage / "manifest.json").write_text("{}")
    found = stage.lstat()
    return stage, found.st_dev, found.st_ino
def refuses(kind, error, *args, **kw):
    try:
        kind(*args, **kw)
    except (OSError, ValueError) as exc:
        assert error in str(exc), (error, str(exc))
        return exc
    raise AssertionError(f"expected: {error}")
def publish(stage, dev, ino, subdir="plugins", name="example.sample"):
    label = "plugin" if subdir == "plugins" else "theme"
    return extras._publish_stage(stage, om, subdir, name, label=label, target=om / subdir / name,
        stage_dev=dev, stage_ino=ino)
"""

    def test_publish_moves_an_unchanged_checkout_once(self):
        self.py(
            self.STAGE
            + """
stage, dev, ino = staged()
publish(stage, dev, ino)
target = om / "plugins/example.sample"
assert (target / "manifest.json").is_file() and not stage.exists()
assert target.lstat().st_ino == ino
# A second checkout never replaces the first.
stage, dev, ino = staged()
refuses(publish, "Plugin destination already exists", stage, dev, ino)
assert stage.is_dir()
"""
        )

    def test_publish_refuses_a_replaced_removed_or_linked_checkout(self):
        self.py(
            self.STAGE
            + """
changed = "Staged plugin checkout changed after review; refusing to publish."
stage, dev, ino = staged()
original = om / "original"
stage.rename(original)
for recorded in ((dev, ino), (None, None)):
    refuses(publish, changed, stage, *recorded)

stage.mkdir()
(stage / "manifest.json").write_text('{"id": "other"}')
refuses(publish, changed, stage, dev, ino)
shutil.rmtree(stage)

# Even a link to the reviewed folder is not the reviewed folder.
stage.symlink_to(original)
for recorded in ((dev, ino), (None, None)):
    refuses(publish, changed, stage, *recorded)
stage.unlink()

stage.write_text("a file")
refuses(publish, changed, stage, dev, ino)
assert list((om / "plugins").iterdir()) == []
assert (original / "manifest.json").is_file()
"""
        )

    def test_publish_refuses_a_linked_plugin_or_theme_folder(self):
        self.py(
            self.STAGE
            + """
stage, dev, ino = staged()
for subdir, label in (("plugins", "plugin"), ("themes", "theme")):
    (om / subdir).rmdir()
    (om / subdir).symlink_to(outside)
    refuses(publish, f"Refusing symlink for {label} directory", stage, dev, ino, subdir)
    (om / subdir).unlink()
    (om / subdir).write_text("a file")
    refuses(publish, f"Refusing symlink for {label} directory", stage, dev, ino, subdir)
assert list(outside.iterdir()) == [] and stage.is_dir()
om.rename(om.with_name("moved"))
om.symlink_to(om.with_name("moved"))
refuses(publish, "symlink", stage, dev, ino)
"""
        )

    def test_install_refuses_folders_linked_during_review(self):
        plugin = self.make_plugin_repo("plugin-src")
        theme = self.make_theme_repo("theme-src")
        remotes = {
            "https://github.com/example/sample.git": str(plugin),
            "https://github.com/example/omarchy-aurora-theme.git": str(theme),
        }
        self.py(
            self.install_patch(remotes)
            + """
om = cfg.HOME / ".config/omarchy"
outside = cfg.HOME / "outside"
outside.mkdir()
for subdir, install in (("plugins", cfg.install_plugin), ("themes", cfg.install_theme)):
    def link(message):
        (om / subdir).symlink_to(outside)
    url = next(url for url in LOCAL_REMOTES if ("theme" in url) == (subdir == "themes"))
    try:
        install(url, link)
    except ValueError as exc:
        assert "symlink" in str(exc).lower(), exc
    else:
        raise AssertionError(f"published through a linked {subdir} folder")
assert list(outside.iterdir()) == []
assert not list(om.glob(".omasync-*")), "left a staged checkout behind"
"""
        )

    def test_failed_clone_leaves_nothing_behind(self):
        self.write_exec(
            "git",
            'for stage; do :; done\nmkdir "$stage/.git"\necho partial > "$stage/.git/config"\n'
            'ln -s "$HOME/keep" "$stage/link"\necho "fatal: could not connect" >&2\nexit 128\n',
        )
        keep = self.write_file(self.home / "keep/file.txt", "kept\n")
        self.py(
            self.STAGE
            + """
url = "https://github.com/example/sample"
error = refuses(extras._clone_stage, "could not connect", om, url, ".omasync-plugin-stage.")
assert not list(om.glob(".omasync-*"))
"""
        )
        self.assertEqual(keep.read_text(), "kept\n")

    def test_failed_clone_keeps_a_folder_it_did_not_create(self):
        self.write_exec(
            "git",
            'for stage; do :; done\nmv "$stage" "$HOME/moved"\nmkdir "$stage"\n'
            'echo mine > "$stage/file.txt"\nexit 128\n',
        )
        self.py(
            self.STAGE
            + """
url = "https://github.com/example/sample"
refuses(extras._clone_stage, "", om, url, ".omasync-plugin-stage.")
found, = om.glob(".omasync-plugin-stage.*")
assert (found / "file.txt").read_text() == "mine\\n"
"""
        )

    def test_cleanup_removes_only_the_recorded_folder(self):
        self.py(
            self.STAGE
            + """
stage, dev, ino = staged()
(stage / "nested/deeper").mkdir(parents=True)
(outside / "keep.txt").write_text("kept")
(stage / "nested/link").symlink_to(outside)
extras._cleanup_stage(om, stage, dev, ino + 1)
assert (stage / "nested/deeper").is_dir()
moved = om / "moved"
stage.rename(moved)
stage.symlink_to(moved)
extras._cleanup_stage(om, stage, dev, ino)
assert stage.is_symlink() and (moved / "nested").is_dir()
stage.unlink()
extras._cleanup_stage(om, stage, dev, ino)  # Nothing to clean up is not an error.
moved.rename(stage)
extras._cleanup_stage(om, stage, dev, ino)
assert not stage.exists() and (outside / "keep.txt").read_text() == "kept"
"""
        )

    def test_rename_reports_filesystem_errors(self):
        self.py(
            self.STAGE
            + """
import ctypes, types
def failing(code):
    def renameat2(*args):
        ctypes.set_errno(code)
        return -1
    return lambda *args, **kw: types.SimpleNamespace(renameat2=renameat2)
stage, dev, ino = staged()
target = om / "plugins/example.sample"
real = extras.ctypes.CDLL
for code, message in (
    (errno.EINVAL, "is not supported on this filesystem"),
    (errno.ENOSYS, "is not supported on this filesystem"),
    (errno.EACCES, os.strerror(errno.EACCES)),
):
    extras.ctypes.CDLL = failing(code)
    error = refuses(extras._rename_noreplace, message, stage, target)
    assert isinstance(error, OSError) and error.errno == code, error
    assert not isinstance(error, FileExistsError)
    refuses(publish, message, stage, dev, ino)
extras.ctypes.CDLL = real
assert stage.is_dir() and not target.exists()
"""
        )


class PluginRegistryTests(ExtrasRepoCase):
    """What Omarchy's plugin commands report before and after an install."""

    with_git_clone_wrapper = False

    def known(self):
        code = "import extras, json; print(json.dumps(sorted(extras._installed_plugin_ids())))"
        return json.loads(self.py(code))

    def test_unusable_plugin_catalog_is_ignored(self):
        self.make_installed_plugin(
            "example.folder", manifest={**VALID_PLUGIN_MANIFEST, "id": "example.manifest"}
        )
        folder = ["example.folder", "example.manifest"]
        for text in ("", "not json", '{"id": "example.stock"}', '"example.stock"', "null", "7"):
            with self.subTest(text):
                self.catalog_json.write_text(text)
                self.assertEqual(self.known(), folder)
        self.catalog_json.write_text('["text", null, {"id": 7}, {"id": ""}, {"id": "example.stock"}]')
        self.assertEqual(self.known(), [*folder, "example.stock"])
        self.write_exec("omarchy-plugin-catalog", 'cat "$OMASYNC_TEST_CATALOG_JSON"\nexit 1\n')
        self.assertEqual(self.known(), folder)
        (self.bin / "omarchy-plugin-catalog").write_bytes(b"\x00not a program")
        self.assertEqual(self.known(), folder)

    def test_activation_waits_for_the_plugin_to_appear(self):
        listing = json.dumps([{"id": "example.other"}, {"id": "example.sample"}])
        for first in ("[]", "not json", '[{"id": "example.other"}]'):
            with self.subTest(first):
                self.log.write_text("")
                (self.home / "checked").unlink(missing_ok=True)
                self.write_exec(
                    "omarchy-plugin-list",
                    'echo "omarchy-plugin-list" >> "$OMASYNC_TEST_LOG"\n'
                    f"if [ -f \"$HOME/checked\" ]; then echo '{listing}'; exit 0; fi\n"
                    f"touch \"$HOME/checked\"\necho '{first}'\n",
                )
                self.py("import extras; extras._activate_plugin('example.sample')")
                self.assertEqual(
                    self.log.read_text().splitlines(),
                    [
                        "omarchy-shell shell rescanPlugins",
                        "omarchy-plugin-list",
                        "omarchy-plugin-list",
                        "omarchy-plugin-enable example.sample",
                    ],
                )


class TrustedRootTests(SandboxCase):
    """Writes never follow a symlinked folder, and linked development plugins still work."""

    def test_linked_dev_plugin_works_with_descriptor_hardening(self):
        self.py("""
import common, configuration as cfg
from unittest.mock import patch

dev_checkout = common.HOME / "Work/sample-plugin"
(dev_checkout / ".git").mkdir(parents=True)
(dev_checkout / ".git/config").write_text('[remote "origin"]\\n\\turl = https://github.com/example/sample.git\\n')
plugins_dir = common.HOME / ".config/omarchy/plugins"
plugins_dir.mkdir(parents=True)
(plugins_dir / "example.sample").symlink_to(dev_checkout)

with patch.object(cfg.apps, "inventory", return_value=[]):
    ops = cfg.operations({"plugins": {"install": ["https://github.com/example/sample"]}})
assert ops == [], ops
""")

    def test_trusted_root_dir_fd_rejects_symlinked_intermediate_directories(self):
        self.py("""
import common, app_catalog, configuration
from pathlib import Path

home = common.HOME
outside = home.parent / "outside"
outside.mkdir()
(outside / "secret.toml").write_text("version = 1\\n")
(outside / "evil.desktop").write_text("[Desktop Entry]\\nName=Evil\\n")

cfg_parent = home / ".config"
cfg_parent.mkdir(exist_ok=True)
(cfg_parent / "omasync").symlink_to(outside)

for fn in (
    lambda: common.load(home / ".config/omasync/secret.toml"),
    lambda: common.atomic(home / ".config/omasync/out.toml", "version = 1\\n", root=home),
    lambda: common.unlink_under(home, home / ".config/omasync/secret.toml"),
):
    try:
        fn()
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected symlink rejection")

assert app_catalog.read_bounded(home / ".config/omasync/secret.toml", root=home) is None

icons_dir = home / ".config/omarchy/icons"
icons_dir.mkdir(parents=True)
(outside / "custom.svg").write_text("<svg/>")
(icons_dir / "linked").symlink_to(outside)
called = []
configuration.run = lambda *a, **kw: called.append(a)
configuration.shutil.which = lambda name: "/usr/bin/" + name
configuration.refresh_custom_icons()
assert not called, called

share = home / ".local/share"
share.mkdir(parents=True)
(share / "applications").symlink_to(outside)
try:
    common.unlink_under(home, home / ".local/share/applications/evil.desktop")
except ValueError as e:
    assert "symlink" in str(e).lower()
else:
    raise AssertionError("expected symlinked parent rejection on unlink")

# Operation-level checks: common.lock(), common.backup(), apps.apply(), launchers.apply().
import apps, launchers, os, shutil
from unittest.mock import patch

# 1. common.lock() rejects symlinked STATE directory and symlinked/FIFO lock file.
state_parent = home / ".local/state"
state_parent.mkdir(parents=True, exist_ok=True)
if (state_parent / "omasync").exists() or (state_parent / "omasync").is_symlink():
    shutil.rmtree(state_parent / "omasync")
(state_parent / "omasync").symlink_to(outside)
try:
    with common.lock():
        pass
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject symlinked STATE dir")
(state_parent / "omasync").unlink()
(state_parent / "omasync").mkdir()
os.mkfifo(state_parent / "omasync/lock")
try:
    with common.lock():
        pass
except ValueError as e:
    assert "regular" in str(e).lower() or "lock" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject FIFO lock file")
(state_parent / "omasync/lock").unlink()
(state_parent / "omasync/lock").symlink_to(outside / "secret.toml")
try:
    with common.lock():
        pass
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject symlinked lock file")
(state_parent / "omasync/lock").unlink()

# 2. common.backup() rejects symlinked intermediate directory under HOME.
(home / ".config/linkdir").symlink_to(outside)
try:
    common.backup([home / ".config/linkdir/secret.toml"])
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.backup() to reject symlinked parent dir")

# 3. apps.apply() stock launcher copy/remove rejects symlinked applications dir.
fake_om = home.parent / "fake-omarchy"
om_apps = fake_om / "applications"
om_apps.mkdir(parents=True, exist_ok=True)
(om_apps / "DemoApp.desktop").write_text("[Desktop Entry]\\nType=Application\\nName=DemoApp\\nExec=demo\\n")
row = {"name": "launcher:DemoApp", "custom": False, "stock_launcher": True, "manual": False}
with patch.object(apps, "OM", fake_om), patch.object(apps, "command", return_value=["launcher", "install", "DemoApp"]):
    try:
        apps.apply(row, "install", lambda _msg: None)
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected apps.apply() stock launcher install to reject symlinked dir")

# 4. launchers.apply() remove rejects both initial and TOCTOU-swapped symlinked launchers.
(share / "applications").unlink()
(share / "applications").mkdir()
(share / "applications/CustomApp.desktop").symlink_to(outside / "evil.desktop")
custom_row = {"name": "launcher:CustomApp", "custom": True, "definition": ("web", {"name": "CustomApp", "url": "https://example.com", "icon": ""})}
with patch.object(launchers, "command", return_value=["omarchy-webapp-remove", "CustomApp"]):
    try:
        launchers.apply(custom_row, "remove", lambda _msg: None)
    except ValueError as e:
        assert "unsafe" in str(e).lower() or "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected launchers.apply() remove to reject symlinked launcher")

    # TOCTOU swap: valid launcher becomes a symlink during confirm(), caught by backup/unlink_under.
    (share / "applications/CustomApp.desktop").unlink()
    (share / "applications/CustomApp.desktop").write_text(
        "[Desktop Entry]\\nType=Application\\nName=CustomApp\\nExec=omarchy-launch-webapp https://example.com\\nIcon=CustomApp.png\\n"
    )
    def swap_to_symlink(_msg):
        (share / "applications/CustomApp.desktop").unlink()
        (share / "applications/CustomApp.desktop").symlink_to(outside / "evil.desktop")
    try:
        launchers.apply(custom_row, "remove", swap_to_symlink)
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected launchers.apply() remove to reject TOCTOU symlink")
    assert (outside / "evil.desktop").exists()
""")


if __name__ == "__main__":
    unittest.main()

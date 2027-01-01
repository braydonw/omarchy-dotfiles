"""Phase 4 theme/plugin schema, staging, removal, provenance, CLI, and panel protocol tests."""

import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
CLI = ROOT / "bin/omasync"

VALID_PLUGIN_MANIFEST = {
    "schemaVersion": 1,
    "id": "example.sample",
    "name": "Sample",
    "version": "1.0.0",
    "kinds": ["service"],
    "entryPoints": {"service": "service.sh"},
}


class Phase4ThemesExtrasTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.log = self.base / "calls.log"
        self.log.write_text("")
        self.list_json = self.base / "plugin-list.json"
        self.list_json.write_text("[]")
        self.catalog_json = self.base / "catalog.json"
        self.catalog_json.write_text("[]")
        self.clone_map_path = self.base / "clone-map.json"
        self.clone_map_path.write_text("{}")
        self.extra_pkgs = self.base / "extra-pkgs"
        self.failures = {
            "validate": self.base / "validate.fail",
            "rescan": self.base / "rescan.fail",
            "list": self.base / "list.fail",
            "enable": self.base / "enable.fail",
            "remove": self.base / "remove.fail",
            "remove_delete": self.base / "remove.delete",
        }
        self.omarchy = self.base / "omarchy"
        (self.omarchy / "themes").mkdir(parents=True)
        (self.omarchy / "applications").mkdir(parents=True)
        (self.omarchy / "default/regions/global").mkdir(parents=True)
        (self.omarchy / "default/regions/global/applications").write_text("")
        self.real_git = shutil.which("git")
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
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "OMARCHY_PATH": str(self.omarchy),
            "OMASYNC_TEST_LOG": str(self.log),
            "OMASYNC_TEST_LIST_JSON": str(self.list_json),
            "OMASYNC_TEST_CATALOG_JSON": str(self.catalog_json),
            "OMASYNC_TEST_VALIDATE_FAIL": str(self.failures["validate"]),
            "OMASYNC_TEST_RESCAN_FAIL": str(self.failures["rescan"]),
            "OMASYNC_TEST_LIST_FAIL": str(self.failures["list"]),
            "OMASYNC_TEST_ENABLE_FAIL": str(self.failures["enable"]),
            "OMASYNC_TEST_REMOVE_FAIL": str(self.failures["remove"]),
            "OMASYNC_TEST_REMOVE_DELETE": str(self.failures["remove_delete"]),
            "OMASYNC_TEST_REMOVE_MSG": "remove failed",
            "OMASYNC_TEST_CLONE_MAP": str(self.clone_map_path),
            "OMASYNC_TEST_EXTRA_PKGS": str(self.extra_pkgs),
        }
        self.write_exec(
            "omarchy",
            'printf \'omarchy %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'case "$1 $2" in\n'
            '  "pkg defaults") exit 0 ;;\n'
            '  "plugin validate") exit 0 ;;\n'
            '  "plugin remove")\n'
            '    if [ -f "$OMASYNC_TEST_REMOVE_FAIL" ]; then\n'
            '      if [ -f "$OMASYNC_TEST_REMOVE_DELETE" ]; then\n'
            '        rm -rf "$HOME/.config/omarchy/plugins/$3"\n'
            "      fi\n"
            '      echo "$OMASYNC_TEST_REMOVE_MSG" >&2\n'
            "      exit 1\n"
            "    fi\n"
            '    rm -rf "$HOME/.config/omarchy/plugins/$3"\n'
            "    exit 0 ;;\n"
            '  "theme remove")\n'
            '    if [ -f "$OMASYNC_TEST_REMOVE_FAIL" ]; then\n'
            '      if [ -f "$OMASYNC_TEST_REMOVE_DELETE" ]; then\n'
            '        rm -rf "$HOME/.config/omarchy/themes/$3"\n'
            "      fi\n"
            '      echo "$OMASYNC_TEST_REMOVE_MSG" >&2\n'
            "      exit 1\n"
            "    fi\n"
            '    rm -rf "$HOME/.config/omarchy/themes/$3"\n'
            "    exit 0 ;;\n"
            "esac\n"
            'if [ "$1" = "commands" ] && [ "$2" = "--json" ]; then\n'
            "  printf '%s\\n' '{\"commands\":[]}'\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "region" ]; then echo global; exit 0; fi\n'
            "exit 0\n",
        )
        self.write_exec(
            "omarchy-shell",
            'printf \'omarchy-shell %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'if [ -f "$OMASYNC_TEST_RESCAN_FAIL" ]; then\n'
            '  echo "rescan failed" >&2\n'
            "  exit 1\n"
            "fi\n",
        )
        self.write_exec(
            "omarchy-plugin-list",
            'printf \'omarchy-plugin-list %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'if [ -f "$OMASYNC_TEST_LIST_FAIL" ]; then\n'
            '  echo "list failed" >&2\n'
            "  exit 1\n"
            "fi\n"
            'cat "$OMASYNC_TEST_LIST_JSON"\n',
        )
        self.write_exec(
            "omarchy-plugin-enable",
            'printf \'omarchy-plugin-enable %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'if [ -f "$OMASYNC_TEST_ENABLE_FAIL" ]; then\n'
            '  echo "enable failed" >&2\n'
            "  exit 1\n"
            "fi\n",
        )
        self.write_exec("omarchy-plugin-catalog", 'cat "$OMASYNC_TEST_CATALOG_JSON"\n')
        self.write_exec(
            "pacman",
            'printf \'pacman %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'if [ -f "$OMASYNC_TEST_EXTRA_PKGS" ]; then\n'
            '  case "$1" in\n'
            '    -Q) echo "custompkg 1.0" ;;\n'
            '    -Qqe) echo "custompkg" ;;\n'
            "  esac\n"
            "fi\n"
            "exit 0\n",
        )
        self.write_exec(
            "git",
            f"#!{sys.executable}\n"
            "import json\n"
            "import os\n"
            "import subprocess\n"
            "import sys\n"
            "args = sys.argv[1:]\n"
            "mapping = {}\n"
            "map_path = os.environ.get('OMASYNC_TEST_CLONE_MAP')\n"
            "if map_path and os.path.exists(map_path):\n"
            "    try:\n"
            "        with open(map_path) as f:\n"
            "            mapping = json.load(f)\n"
            "    except (OSError, ValueError):\n"
            "        mapping = {}\n"
            "if 'clone' in args and '--no-checkout' in args:\n"
            "    sep = args.index('--') if '--' in args else None\n"
            "    if sep is not None and sep + 1 < len(args):\n"
            "        url = args[sep + 1]\n"
            "        dest = args[-1]\n"
            "        if url in mapping:\n"
            "            env = dict(os.environ)\n"
            "            env.pop('GIT_ALLOW_PROTOCOL', None)\n"
            "            first = subprocess.run(\n"
            f"                [{self.real_git!r}, 'clone', '--no-checkout', "
            "'--no-recurse-submodules', '--', mapping[url], dest],\n"
            "                env=env,\n"
            "            )\n"
            "            if first.returncode:\n"
            "                sys.exit(first.returncode)\n"
            "            second = subprocess.run(\n"
            f"                [{self.real_git!r}, '-C', dest, 'remote', 'set-url', 'origin', url],\n"
            "                env=env,\n"
            "            )\n"
            "            sys.exit(second.returncode)\n"
            f"result = subprocess.run([{self.real_git!r}, *args])\n"
            "sys.exit(result.returncode)\n",
        )

    def write_exec(self, name, body):
        path = self.bin / name
        content = body if body.startswith("#!") else "#!/bin/sh\n" + body
        path.write_text(content)
        path.chmod(0o755)
        return path

    def cmd(self, *cmd, cwd=None, check=True, timeout=60, env=None):
        result = subprocess.run(
            [str(c) for c in cmd],
            check=False,
            cwd=cwd or self.base,
            env=env or self.env,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        if check and result.returncode:
            raise AssertionError(f"{cmd} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
        return result

    def git(self, cwd, *args, check=True):
        return self.cmd("git", "-C", str(cwd), *args, check=check).stdout.strip()

    def py(self, code, env=None):
        merged = {**self.env, **(env or {})}
        result = self.cmd(
            sys.executable,
            "-c",
            f"import sys;sys.path.insert(0,{str(LIB)!r});" + code,
            env=merged,
        )
        return result.stdout.strip()

    def write_file(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def write_bytes(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def cli_call(self, *args, check=True, env=None, timeout=60):
        result = self.cmd(str(CLI), *args, check=check, timeout=timeout, env=env)
        return result

    def cli_json(self, *args, check=True, env=None, timeout=60):
        result = self.cli_call("--json", *args, check=check, env=env, timeout=timeout)
        return json.loads(result.stdout)

    def panel_call(self, *args, check=False, timeout=60, env=None):
        result = self.cli_call("--panel", *args, check=check, timeout=timeout, env=env)
        result.stdout.encode("ascii")
        data = json.loads(result.stdout)
        self.assertEqual(data.get("v"), 1)
        return result.returncode, data

    def map_clone(self, url, local):
        mapping = json.loads(self.clone_map_path.read_text())
        mapping[url] = str(local)
        self.clone_map_path.write_text(json.dumps(mapping))

    def make_repo(self, name, *, branch="main", files=None, symlinks=(), manifest=None, gitlink=None):
        repo = self.base / name
        repo.mkdir(parents=True)
        self.git(repo, "init", "-q", "-b", branch)
        if manifest is not None:
            self.write_file(repo / "manifest.json", json.dumps(manifest))
        for rel, content in (files or {}).items():
            self.write_file(repo / rel, content)
        for rel, target in symlinks:
            link = repo / rel
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "Initial commit")
        if gitlink:
            head = self.git(repo, "rev-parse", "HEAD")
            self.git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},{gitlink}")
            self.git(repo, "commit", "-q", "-m", "Add gitlink")
        return repo

    def commit(self, repo, message, *, files=None, symlinks=(), deletes=()):
        for rel, content in (files or {}).items():
            self.write_file(repo / rel, content)
        for rel, target in symlinks:
            link = repo / rel
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        for rel in deletes:
            (repo / rel).unlink()
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def make_theme_repo(self, name, *, branch="main", files=None, symlinks=(), gitlink=None):
        base_files = {"colors.toml": 'background = "#101010"\n'}
        base_files.update(files or {})
        return self.make_repo(name, branch=branch, files=base_files, symlinks=symlinks, gitlink=gitlink)

    def make_plugin_repo(
        self, name, *, branch="main", files=None, symlinks=(), manifest=None, gitlink=None
    ):
        data = manifest or VALID_PLUGIN_MANIFEST
        base_files = {"service.sh": "#!/bin/sh\n"}
        base_files.update(files or {})
        return self.make_repo(
            name,
            branch=branch,
            files=base_files,
            symlinks=symlinks,
            manifest=data,
            gitlink=gitlink,
        )

    def make_installed_theme(
        self,
        slug,
        *,
        origin="https://github.com/example/omarchy-aurora-theme.git",
        remote_refs=True,
        files=None,
    ):
        path = self.home / ".config/omarchy/themes" / slug
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        initial = {"colors.toml": 'background = "#101010"\n'}
        initial.update(files or {})
        for rel, content in initial.items():
            self.write_file(path / rel, content)
        self.git(path, "add", "-A")
        self.git(path, "commit", "-q", "-m", "Initial commit")
        self.git(path, "remote", "add", "origin", origin)
        if remote_refs:
            self.git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
        return path

    def make_installed_plugin(
        self,
        folder,
        *,
        origin="https://github.com/example/sample.git",
        manifest=None,
        remote_refs=True,
    ):
        path = self.home / ".config/omarchy/plugins" / folder
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        data = manifest or {**VALID_PLUGIN_MANIFEST, "id": folder}
        self.write_file(path / "manifest.json", json.dumps(data))
        self.write_file(path / "service.sh", "#!/bin/sh\n")
        self.git(path, "add", "-A")
        self.git(path, "commit", "-q", "-m", "Initial commit")
        self.git(path, "remote", "add", "origin", origin)
        if remote_refs:
            self.git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
        return path

    def write_shared(self, text):
        return self.write_file(self.home / ".config/omasync/config.toml", text)

    def write_local(self, text):
        return self.write_file(self.home / ".config/omasync/local.toml", text)

    def write_profile(self, profile, text):
        return self.write_file(self.home / f".config/omasync/profiles/{profile}.toml", text)

    def install_patch(self, remotes):
        return f"""
import configuration as cfg
real_run = cfg.run
LOCAL_REMOTES = {remotes!r}
CALLS = []
def patched_run(*cmd, **kw):
    cmd = tuple(cmd)
    CALLS.append(cmd)
    if "clone" in cmd and "--no-checkout" in cmd:
        assert "protocol.allow=never" in cmd and "protocol.https.allow=always" in cmd
        assert "core.hooksPath=/dev/null" in cmd
        assert "--no-recurse-submodules" in cmd
        url = cmd[cmd.index("--") + 1]
        stage = cmd[-1]
        local = LOCAL_REMOTES[url]
        real_run(
            "git", "clone", "--no-checkout", "--no-recurse-submodules", "--", local, stage,
            env=cfg.scrubbed_git_env(), replace_env=True,
        )
        real_run(
            "git", "-C", stage, "-c", "core.hooksPath=/dev/null",
            "remote", "set-url", "origin", url,
            env=cfg.scrubbed_git_env(), replace_env=True,
        )
        return ""
    if "fetch" in cmd:
        return ""
    return real_run(*cmd, **kw)
cfg.run = patched_run
"""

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

    def test_apply_filters_advisories_legacy_drift_dispatches_theme_and_rejects_unknown(self):
        self.py(
            """
import configuration as cfg
calls = []
def forbidden(*args, **kwargs):
    raise AssertionError("unexpected apps.apply call")
cfg.apps.apply = forbidden
def fake_theme(item, confirm, snapshot=None):
    calls.append(("theme", item["name"]))
    return "aurora"
def forbidden_plugin(*args, **kwargs):
    raise AssertionError("unexpected plugin install")
cfg.install_theme = fake_theme
cfg.install_plugin = forbidden_plugin
cfg.refresh_custom_icons = lambda: None
cfg.operations = lambda cfg_, provenance=None: [
    {"kind": "plugin-unmanaged", "advisory": True, "name": "a", "value": "x"},
    {"kind": "plugin-drift", "advisory": True, "name": "b", "value": "y"},
    {"kind": "plugin-drift", "name": "legacy", "value": "ahead"},
    {"kind": "theme-collision", "advisory": True, "name": "c", "value": "z"},
    {"kind": "theme", "name": "https://github.com/Example/Omarchy-Aurora-Theme"},
]
result = cfg.apply(None, lambda message: None, lambda items: items)
assert result["applied"] == 1, result
assert calls == [("theme", "https://github.com/Example/Omarchy-Aurora-Theme")], calls
cfg.operations = lambda cfg_, provenance=None: [{"kind": "bogus", "name": "x", "value": ""}]
try:
    cfg.apply(None, lambda message: None, lambda items: items)
except ValueError as exc:
    assert "Unsupported plan operation: bogus" in str(exc), exc
else:
    raise AssertionError("unknown operation did not raise")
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

    def test_native_detection_ignores_plain_symlinks_self_and_bad_manifests(self):
        themes_dir = self.home / ".config/omarchy/themes"
        plain = themes_dir / "aether"
        plain.mkdir(parents=True)
        (plain / "colors.toml").write_text("x = 1\n")
        dev_theme = self.make_theme_repo("theme-dev")
        (themes_dir / "linked").symlink_to(dev_theme)
        hidden = themes_dir / ".hidden"
        hidden.mkdir()
        self.write_file(hidden / ".git/config", "")
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        plugins_dir = self.home / ".config/omarchy/plugins"
        dev_plugin = self.make_plugin_repo(
            "plugin-dev",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked"},
        )
        plugins_dir.mkdir(parents=True, exist_ok=True)
        (plugins_dir / "example.linked").symlink_to(dev_plugin)
        self.make_installed_plugin(
            "braydonw.omasync",
            origin="https://github.com/example/omasync.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "braydonw.omasync"},
        )
        self.make_installed_plugin("example.valid", origin="https://github.com/Example/Valid.git")
        malformed = self.make_installed_plugin(
            "example.malformed", origin="https://github.com/Example/Malformed.git"
        )
        (malformed / "manifest.json").write_text("{not json")
        oversized = self.make_installed_plugin(
            "example.oversized", origin="https://github.com/Example/Oversized.git"
        )
        (oversized / "manifest.json").write_text('{"id":"' + "a" * 300_000 + '"}')
        invalid_utf8 = self.make_installed_plugin(
            "example.invalidutf8", origin="https://github.com/Example/InvalidUtf8.git"
        )
        (invalid_utf8 / "manifest.json").write_bytes(b'\xff\xfe{"id":"bad"}')
        self.py(
            """
import configuration as cfg
snapshot = cfg.snapshot()
theme_slugs = [entry["slug"] for entry in snapshot["themes"]]
assert theme_slugs == ["aurora"], theme_slugs
plugins = {entry["id"]: entry for entry in snapshot["plugins"]}
assert "example.linked" in plugins and plugins["example.linked"]["linked"] is True
assert plugins["example.linked"]["eligible_adopt"] is False
assert plugins["braydonw.omasync"]["is_self"] is True
for folder in ("example.malformed", "example.oversized", "example.invalidutf8"):
    entry = plugins[folder]
    assert entry["manifest_id"] == "" and entry["manifest_name"] == "", (folder, entry)
    assert entry["manifest_version"] == "" and entry["manifest_description"] == "", (folder, entry)
unmanaged_plugins = cfg.unmanaged_plugins({})
unmanaged_ids = {item["extra_id"] for item in unmanaged_plugins}
assert "example.linked" not in unmanaged_ids, unmanaged_ids
assert "braydonw.omasync" not in unmanaged_ids, unmanaged_ids
assert "example.valid" in unmanaged_ids, unmanaged_ids
assert {"example.malformed", "example.oversized", "example.invalidutf8"} <= unmanaged_ids
unmanaged_themes = cfg.unmanaged_themes({})
assert [item["extra_id"] for item in unmanaged_themes] == ["aurora"], unmanaged_themes
assert unmanaged_themes[0]["supported"] is True
assert unmanaged_themes[0]["url"] == "https://github.com/example/omarchy-aurora-theme"
rows = cfg.inventory_rows({}, view="all")
row_names = {row["name"] for row in rows}
assert "plugin:unsupported:example.linked" not in row_names, row_names
assert not any("braydonw.omasync" in name for name in row_names), row_names
assert "theme:https://github.com/example/omarchy-aurora-theme" in row_names, row_names
assert "plugin:https://github.com/example/valid" in row_names, row_names
malformed_row = next(row for row in rows if row.get("extra_id") == "example.malformed")
assert malformed_row["display_name"] == "example.malformed", malformed_row
assert malformed_row["unmanaged"] is True and malformed_row["supported"] is True
assert snapshot["themes"][0]["linked"] is False
"""
        )

    def test_credential_private_local_and_ssh_origins_never_leak(self):
        for folder, origin in (
            ("p_cred", "https://user:secret@gitlab.example/o/r?token=abc"),
            ("p_path", "/home/user/private-repo"),
            ("p_ssh", "git@gitlab.example:Example/Private.git"),
        ):
            self.make_installed_plugin(folder, origin=origin)
        for slug, origin in (
            ("t_cred", "https://user:secret@gitlab.example/o/r?token=xyz"),
            ("t_path", "/home/user/private-theme"),
            ("t_ssh", "git@gitlab.example:Example/Private-Theme.git"),
        ):
            self.make_installed_theme(slug, origin=origin)
        self.make_installed_plugin(
            "p_dirty",
            origin="https://user:secret@gitlab.example/o/r?token=dirty",
        )
        dirty = self.home / ".config/omarchy/plugins/p_dirty/service.sh"
        dirty.write_text("#!/bin/sh\necho dirty\n")
        secrets = [
            "user:secret",
            "token=abc",
            "token=xyz",
            "token=dirty",
            "/home/user/private",
            "gitlab.example",
            "git@gitlab",
        ]

        def assert_clean(value, label):
            text = value if isinstance(value, str) else json.dumps(value)
            for secret in secrets:
                self.assertNotIn(secret, text, f"{label}: {secret}")

        self.py(
            """
import configuration as cfg
import json
secrets = ["user:secret", "token=abc", "token=xyz", "token=dirty",
           "/home/user/private", "gitlab.example", "git@gitlab"]
def check(value, label):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    for secret in secrets:
        assert secret not in text, (label, secret, text)
    return value
rows = check(cfg.inventory_rows({}, view="all"), "inventory")
assert any(row["extra_id"] == "p_cred" and row["supported"] is False for row in rows)
assert any(row["extra_id"] == "t_cred" and row["supported"] is False for row in rows)
assert all(row["url"] == "" for row in rows if row["extra_id"] in ("p_cred", "t_cred"))
check(cfg.inventory_rows({}, view="unmanaged"), "inventory-unmanaged")
check(cfg.unmanaged_plugins({}), "unmanaged-plugins")
check(cfg.unmanaged_themes({}), "unmanaged-themes")
check(cfg.plan_items({}), "plan-items")
for target in ("p_cred", "p_path", "p_ssh"):
    preview = check(cfg.preview_remove("plugin", target), "preview-plugin-" + target)
    assert preview["entry"].get("origin") is None, preview
    assert "unsupported Git origin" in preview["message"], preview
for target in ("t_cred", "t_path", "t_ssh"):
    preview = check(cfg.preview_remove("theme", target), "preview-theme-" + target)
    assert preview["entry"].get("origin") is None, preview
    assert "unsupported Git origin" in preview["message"], preview
try:
    cfg.preview_remove("plugin", "p_dirty")
except ValueError as exc:
    check(str(exc), "preview-error")
    assert "dirty plugin p_dirty" in str(exc), exc
else:
    raise AssertionError("expected dirty plugin removal preview refusal")
"""
        )
        doctor = self.cli_call("--json", "doctor")
        assert_clean(doctor.stdout, "doctor")
        doctor_data = json.loads(doctor.stdout)
        assert_clean(doctor_data, "doctor-json")
        self.assertTrue(any("Unmanaged plugin p_cred" in finding for finding in doctor_data["findings"]))
        plan = self.cli_call("--json", "plan")
        assert_clean(plan.stdout, "plan")
        for command in (
            ("themes", "list"),
            ("themes", "unmanaged"),
            ("plugins", "list"),
            ("plugins", "unmanaged"),
        ):
            result = self.cli_call("--json", *command)
            assert_clean(result.stdout, "cli-" + "-".join(command))
            data = json.loads(result.stdout)
            assert data, (command, data)
        for command in (
            ("themes", "remove", "t_cred", "--dry-run"),
            ("plugins", "remove", "p_cred", "--dry-run"),
        ):
            result = self.cli_call("--json", *command)
            assert_clean(result.stdout, "preview-" + command[0])
        for command in (
            ("themes", "install", "t_cred"),
            ("plugins", "install", "p_cred"),
            ("themes", "keep", "t_cred"),
            ("plugins", "keep", "p_cred"),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            assert_clean(result.stdout, "error-" + command[0])
            payload = json.loads(result.stdout)
            self.assertIn("failure", payload)

    def test_pin_preservation_layer_isolation_and_skip_forget_provenance(self):
        pin = "a" * 40
        theme_url = "https://github.com/example/omarchy-aurora-theme"
        plugin_url = "https://github.com/example/sample"
        pinned_theme = theme_url + "@" + pin
        pinned_plugin = plugin_url + "@" + pin
        self.py(
            f"""
import configuration as cfg
import tomllib
from pathlib import Path
pin = {pin!r}
theme_url = {theme_url!r}
plugin_url = {plugin_url!r}
pinned_theme = {pinned_theme!r}
pinned_plugin = {pinned_plugin!r}
shared = cfg.SHARED
local = cfg.LOCAL
shared.parent.mkdir(parents=True, exist_ok=True)
shared.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
    "[plugins]\\n"
    'install = ["' + pinned_plugin + '"]\\n'
)
result = cfg.remember_extra("themes", theme_url, "install", "shared")
assert result == {{"name": theme_url, "scope": "shared", "preference": "install"}}, result
data = tomllib.loads(shared.read_text())
assert data["themes"]["install"] == [pinned_theme], data
result = cfg.remember_extra("plugins", plugin_url, "install", "shared")
assert result["preference"] == "install"
data = tomllib.loads(shared.read_text())
assert data["plugins"]["install"] == [pinned_plugin], data

# Shared edits never promote a local pin.
local.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
    "[plugins]\\n"
    'install = ["' + pinned_plugin + '"]\\n'
)
local_before = local.read_text()
shared.write_text("version = 1\\n")
cfg.remember_extra("themes", theme_url, "install", "shared")
cfg.remember_extra("plugins", plugin_url, "install", "shared")
shared_data = tomllib.loads(shared.read_text())
assert shared_data["themes"]["install"] == [theme_url], shared_data
assert shared_data["plugins"]["install"] == [plugin_url], shared_data
assert local.read_text() == local_before
merged = cfg.config()
assert merged["themes"]["install"] == [pinned_theme], merged
assert merged["plugins"]["install"] == [pinned_plugin], merged

# Skip owns provenance; forget reveals the inherited pinned layer.
shared.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
)
local.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'skip = ["' + theme_url + '"]\\n'
)
cfg_merged, prov = cfg.config_with_provenance()
key = "theme:" + theme_url
entry = prov[key]
assert entry["scope"] == "local" and entry["action"] == "skip", entry
assert entry["pin"] == "" and entry["inherited_scope"] == "shared", entry
assert entry["inherited_action"] == "install" and entry["inherited_pin"] == pin, entry
assert entry["scopes"] == ["shared", "local"], entry
assert cfg_merged["themes"]["install"] == [] and cfg_merged["themes"]["skip"] == [theme_url]
cfg.remember_extra("themes", theme_url, "forget", "local")
cfg_merged, prov = cfg.config_with_provenance()
entry = prov[key]
assert entry["scope"] == "shared" and entry["action"] == "install", entry
assert entry["pin"] == pin and entry["inherited_pin"] == "", entry
assert cfg_merged["themes"]["install"] == [pinned_theme], cfg_merged
assert cfg_merged["themes"].get("skip", []) == [], cfg_merged
"""
        )
        shared_path = self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'install = ["{pinned_theme}"]\n'
            "[plugins]\n"
            f'install = ["{pinned_plugin}"]\n'
        )
        local_path = self.write_local(f'version = 1\n[plugins]\ninstall = ["{pinned_plugin}"]\n')
        preview_plugin = self.cli_json(
            "apps",
            "install",
            "plugin:" + plugin_url,
            "--dry-run",
        )
        self.assertEqual(preview_plugin["action"], "plugin-install")
        self.assertEqual(preview_plugin["pin"], pin)
        self.assertEqual(preview_plugin["url"], plugin_url)
        preview_theme = self.cli_json("themes", "install", "aurora", "--dry-run")
        self.assertEqual(preview_theme["action"], "theme-install")
        self.assertEqual(preview_theme["pin"], pin)
        self.assertEqual(preview_theme["slug"], "aurora")
        self.cli_json("themes", "keep", theme_url, "shared")
        self.assertIn(pinned_theme, shared_path.read_text())
        self.cli_json("plugins", "keep", plugin_url, "local")
        self.assertIn(pinned_plugin, local_path.read_text())

    def test_prewrite_collision_bulk_adopt_cancel_and_section_insertion(self):
        self.write_profile(
            "desktop",
            'version = 1\n[themes]\ninstall = ["https://github.com/example/omarchy-aurora-theme"]\n',
        )
        shared = self.write_shared("version = 1\n")
        before = shared.read_text()
        self.py(
            """
import configuration as cfg
shared = cfg.SHARED
before = shared.read_text()
try:
    cfg.remember_extra("themes", "https://github.com/other/aurora", "install", "shared")
except ValueError as exc:
    assert "Conflicting theme folder name: aurora" in str(exc), exc
else:
    raise AssertionError("shared theme slug collision did not fail before writing")
assert shared.read_text() == before, shared.read_text()
assert not (cfg.CONFIG / "profiles/desktop.toml").read_text().count("other/aurora")

# New [plugins]/[themes] sections are inserted before [[launchers.web]].
shared.write_text(
    "version = 1\\n"
    "[defaults]\\n"
    'browser = "firefox"\\n'
    "\\n"
    "[[launchers.web]]\\n"
    'name = "Demo"\\n'
    'url = "https://example.com"\\n'
    'icon = "web-browser"\\n'
)
cfg.remember_extra("themes", "https://github.com/example/omarchy-forest-theme", "install", "shared")
cfg.remember_extra("plugins", "https://github.com/example/other", "install", "shared")
text = shared.read_text()
assert text.index("[themes]") < text.index("[[launchers.web]]"), text
assert text.index("[plugins]") < text.index("[[launchers.web]]"), text
import tomllib
parsed = tomllib.loads(text)
assert parsed["themes"]["install"] == ["https://github.com/example/omarchy-forest-theme"], parsed
assert parsed["plugins"]["install"] == ["https://github.com/example/other"], parsed
assert parsed["defaults"]["browser"] == "firefox"
assert parsed["launchers"]["web"][0]["name"] == "Demo"
assert (cfg.CONFIG / "profiles/desktop.toml").is_file()
"""
        )
        self.assertEqual(before, "version = 1\n")

        # Bulk adopt cancellation must leave all config files untouched.
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_theme("forest", origin="https://github.com/example/omarchy-forest-theme.git")
        shared.write_text("version = 1\n")
        local = self.home / ".config/omasync/local.toml"
        shared_before = shared.read_text()
        local_before = local.read_text() if local.exists() else None
        master, slave = pty.openpty()
        try:
            os.write(master, b"y\nq\n")
            proc = subprocess.run(
                [str(CLI), "themes", "adopt", "shared"],
                cwd=self.base,
                env=self.env,
                stdin=slave,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("No changes saved.", proc.stdout)
        self.assertEqual(shared.read_text(), shared_before)
        self.assertEqual(local.read_text() if local.exists() else None, local_before)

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

    def test_cli_inventory_preferences_and_adopt_for_themes_and_plugins(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        listed = self.cli_json("themes", "list")
        self.assertTrue(listed)
        row = next(item for item in listed if item.get("extra_id") == "aurora")
        self.assertTrue(row["unmanaged"])
        self.assertTrue(row["supported"])
        self.assertEqual(row["url"], "https://github.com/example/omarchy-aurora-theme")
        unmanaged = self.cli_json("themes", "unmanaged")
        self.assertEqual([item["extra_id"] for item in unmanaged], ["aurora"])
        plugins_unmanaged = self.cli_json("plugins", "unmanaged")
        self.assertEqual([item["extra_id"] for item in plugins_unmanaged], ["example.sample"])

        keep = self.cli_json("themes", "keep", "aurora", "shared")
        self.assertEqual(keep["preference"], "install")
        self.assertEqual(keep["scope"], "shared")
        shared = self.home / ".config/omasync/config.toml"
        self.assertIn("https://github.com/example/omarchy-aurora-theme", shared.read_text())
        skip = self.cli_json("themes", "skip", "aurora", "shared")
        self.assertEqual(skip["preference"], "skip")
        self.assertIn("skip", shared.read_text())
        forget = self.cli_json("themes", "forget", "aurora", "shared")
        self.assertEqual(forget["preference"], "forget")
        import tomllib

        theme_data = tomllib.loads(shared.read_text())
        self.assertEqual(theme_data.get("themes", {}).get("install", []), [])
        self.assertEqual(theme_data.get("themes", {}).get("skip", []), [])

        plugin_keep = self.cli_json("plugins", "keep", "example.sample", "local")
        self.assertEqual(plugin_keep["preference"], "install")
        self.assertEqual(plugin_keep["scope"], "local")
        local = self.home / ".config/omasync/local.toml"
        self.assertIn("https://github.com/example/sample", local.read_text())
        plugin_skip = self.cli_json("plugins", "skip", "example.sample", "local")
        self.assertEqual(plugin_skip["preference"], "skip")
        plugin_forget = self.cli_json("plugins", "forget", "example.sample", "local")
        self.assertEqual(plugin_forget["preference"], "forget")
        local_data = tomllib.loads(local.read_text())
        self.assertEqual(local_data.get("plugins", {}).get("install", []), [])
        self.assertEqual(local_data.get("plugins", {}).get("skip", []), [])

        preview = self.cli_json("themes", "adopt", "--dry-run")
        self.assertEqual(preview["action"], "theme-adopt")
        self.assertEqual([item["extra_id"] for item in preview["candidates"]], ["aurora"])
        self.assertEqual(preview["unsupported"], [])
        self.assertEqual(tomllib.loads(shared.read_text()).get("themes", {}).get("install", []), [])
        adopted = self.cli_json("--yes", "themes", "adopt", "shared")
        self.assertEqual(adopted["action"], "adopt")
        self.assertEqual(adopted["kind"], "theme")
        self.assertEqual(
            [item["name"] for item in adopted["adopted"]],
            ["https://github.com/example/omarchy-aurora-theme"],
        )
        self.assertIn("https://github.com/example/omarchy-aurora-theme", shared.read_text())
        plugins_preview = self.cli_json("plugins", "adopt", "--dry-run")
        self.assertEqual(
            [item["extra_id"] for item in plugins_preview["candidates"]],
            ["example.sample"],
        )
        plugin_adopted = self.cli_json("--yes", "plugins", "adopt", "local")
        self.assertEqual(plugin_adopted["kind"], "plugin")
        self.assertEqual(
            [item["name"] for item in plugin_adopted["adopted"]],
            ["https://github.com/example/sample"],
        )
        self.assertIn("https://github.com/example/sample", local.read_text())

    def test_cli_trust_gates_pin_honoring_apps_extra_install_remove_and_remember(self):
        theme_repo = self.make_theme_repo("omarchy-aurora-theme")
        theme_c0 = self.git(theme_repo, "rev-parse", "HEAD")
        self.commit(theme_repo, "Theme second", files={"colors.toml": 'background = "#222222"\n'})
        theme_url = "https://github.com/Example/omarchy-aurora-theme"
        self.map_clone(theme_url + ".git", theme_repo)
        plugin_repo = self.make_plugin_repo("sample-plugin")
        plugin_p0 = self.git(plugin_repo, "rev-parse", "HEAD")
        self.commit(plugin_repo, "Plugin second", files={"service.sh": "#!/bin/sh\necho 2\n"})
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        other_repo = self.make_plugin_repo(
            "other-plugin",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.other"},
        )
        other_url = "https://github.com/Example/Other"
        self.map_clone(other_url + ".git", other_repo)
        self.map_clone("https://github.com/example/other.git", other_repo)
        forest_repo = self.make_theme_repo("omarchy-forest-theme")
        forest_url = "https://github.com/Example/omarchy-forest-theme"
        self.map_clone(forest_url + ".git", forest_repo)
        self.map_clone("https://github.com/example/omarchy-forest-theme.git", forest_repo)
        shared = self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'install = ["{theme_url}@{theme_c0}"]\n'
            "[plugins]\n"
            f'install = ["{plugin_url}@{plugin_p0}"]\n'
        )

        for command in (
            ("--yes", "plugins", "install", plugin_url),
            ("--yes", "apps", "install", "plugin:" + plugin_url),
            ("--yes", "apply"),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            payload = json.loads(result.stdout)
            self.assertIn("--trust-plugins", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omarchy/plugins/example.sample").exists())
        self.assertFalse((self.home / ".config/omarchy/themes/aurora").exists())

        theme_install = self.cli_json("--yes", "themes", "install", "aurora")
        self.assertEqual(theme_install["action"], "install")
        self.assertEqual(theme_install["name"], "aurora")
        self.assertEqual(theme_install["url"], theme_url)
        theme_path = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(theme_path, "rev-parse", "HEAD"), theme_c0)
        detached = self.cmd("git", "-C", str(theme_path), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        self.assertNotIn("omarchy theme set", self.log.read_text())

        self.list_json.write_text(json.dumps([{"id": "example.sample"}, {"id": "example.other"}]))
        apps_plugin = self.cli_json(
            "--yes", "--trust-plugins", "apps", "install", "plugin:" + plugin_url
        )
        self.assertEqual(apps_plugin["action"], "install")
        self.assertEqual(apps_plugin["name"], "example.sample")
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        self.assertEqual(self.git(plugin_path, "rev-parse", "HEAD"), plugin_p0)
        detached = self.cmd("git", "-C", str(plugin_path), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        log = self.log.read_text()
        self.assertIn("omarchy plugin validate", log)
        self.assertIn("omarchy-shell shell rescanPlugins", log)
        self.assertIn("omarchy-plugin-enable example.sample", log)

        plugins_install = self.cli_json("--yes", "--trust-plugins", "plugins", "install", other_url)
        self.assertEqual(plugins_install["action"], "install")
        self.assertEqual(plugins_install["name"], "example.other")
        self.assertEqual(plugins_install["url"], "https://github.com/Example/Other")
        plugins_remove = self.cli_json("--yes", "plugins", "remove", "example.other")
        self.assertTrue(plugins_remove["removed"])
        self.assertEqual(plugins_remove["kind"], "plugin")
        self.assertEqual(plugins_remove["id"], "example.other")
        self.assertFalse((self.home / ".config/omarchy/plugins/example.other").exists())

        app_theme = self.cli_json("--yes", "apps", "install", "theme:" + forest_url)
        self.assertEqual(app_theme["action"], "install")
        self.assertEqual(app_theme["name"], "forest")
        self.assertTrue((self.home / ".config/omarchy/themes/forest").is_dir())
        app_theme_remove = self.cli_json("--yes", "apps", "remove", "theme:forest")
        self.assertTrue(app_theme_remove["removed"])
        self.assertEqual(app_theme_remove["slug"], "forest")
        self.assertFalse((self.home / ".config/omarchy/themes/forest").exists())

        theme_remove = self.cli_json("--yes", "themes", "remove", "aurora")
        self.assertTrue(theme_remove["removed"])
        self.assertEqual(theme_remove["slug"], "aurora")
        self.assertFalse(theme_path.exists())
        log = self.log.read_text()
        self.assertIn("omarchy theme remove aurora", log)
        self.assertIn("omarchy plugin remove example.other --yes", log)

        app_plugin_remove = self.cli_json("--yes", "apps", "remove", "plugin:example.sample")
        self.assertTrue(app_plugin_remove["removed"])
        self.assertEqual(app_plugin_remove["id"], "example.sample")
        self.assertFalse(plugin_path.exists())

        remembered_plugin = self.cli_json("apps", "remember", "plugin:" + other_url, "install", "local")
        self.assertEqual(remembered_plugin["preference"], "install")
        self.assertEqual(remembered_plugin["name"], "https://github.com/Example/Other")
        remembered_theme = self.cli_json("apps", "remember", "theme:" + forest_url, "skip", "local")
        self.assertEqual(remembered_theme["preference"], "skip")
        self.assertEqual(remembered_theme["name"], "https://github.com/Example/omarchy-forest-theme")
        local = self.home / ".config/omasync/local.toml"
        self.assertIn("https://github.com/Example/Other", local.read_text())
        self.assertIn("https://github.com/Example/omarchy-forest-theme", local.read_text())
        self.assertEqual(shared.read_text().count(theme_url), 1)

    def test_cli_panel_protocol_envelopes_and_live_mutation_rejections(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        for args in (
            ("themes", "list"),
            ("themes", "unmanaged"),
            ("plugins", "list"),
            ("plugins", "unmanaged"),
        ):
            code, env = self.panel_call(*args)
            self.assertEqual(code, 0, (args, env))
            self.assertTrue(env["ok"], (args, env))
            self.assertTrue(env["data"], args)
        code, env = self.panel_call("--dry-run", "themes", "adopt")
        self.assertEqual(code, 0, env)
        self.assertEqual([item["extra_id"] for item in env["data"]["candidates"]], ["aurora"])
        code, env = self.panel_call("--dry-run", "plugins", "adopt")
        self.assertEqual([item["extra_id"] for item in env["data"]["candidates"]], ["example.sample"])
        code, env = self.panel_call(
            "--dry-run", "themes", "install", "https://github.com/Example/omarchy-forest-theme"
        )
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["action"], "theme-install")
        self.assertEqual(env["data"]["slug"], "forest")
        code, env = self.panel_call("--dry-run", "themes", "remove", "aurora")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["kind"], "theme")
        self.assertTrue(env["data"]["removable"])
        code, env = self.panel_call("--dry-run", "plugins", "remove", "example.sample")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["extra_id"], "example.sample")
        self.assertTrue((self.home / ".config/omarchy/themes/aurora").is_dir())
        self.assertTrue((self.home / ".config/omarchy/plugins/example.sample").is_dir())

        code, env = self.panel_call("themes", "keep", "aurora", "shared")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["preference"], "install")
        code, env = self.panel_call("themes", "skip", "aurora", "shared")
        self.assertEqual(env["data"]["preference"], "skip")
        code, env = self.panel_call("themes", "forget", "aurora", "shared")
        self.assertEqual(env["data"]["preference"], "forget")
        code, env = self.panel_call("plugins", "keep", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "install")
        code, env = self.panel_call("plugins", "skip", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "skip")
        code, env = self.panel_call("plugins", "forget", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "forget")

        rejected = (
            ("themes", "adopt"),
            ("themes", "install", "https://github.com/Example/omarchy-forest-theme"),
            ("themes", "remove", "aurora", "--yes"),
            ("plugins", "adopt"),
            ("plugins", "install", "https://github.com/Example/Other"),
            ("plugins", "remove", "example.sample", "--yes"),
        )
        for args in rejected:
            code, env = self.panel_call(*args)
            self.assertEqual(code, 1, (args, env))
            self.assertFalse(env["ok"], (args, env))
            text = " ".join(
                str(env.get(key, "")) for key in ("what", "todo", "details", "failure")
            ).lower()
            self.assertIn("terminal", text, (args, env))
        self.assertTrue((self.home / ".config/omarchy/themes/aurora").is_dir())
        self.assertTrue((self.home / ".config/omarchy/plugins/example.sample").is_dir())
        self.assertFalse((self.home / ".config/omarchy/themes/forest").exists())
        self.assertFalse((self.home / ".config/omarchy/plugins/example.other").exists())

    def test_cli_apps_user_ranks_extras_in_group_zero_and_doctor_plan_report_them(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.extra_pkgs.write_text("1")
        rows = self.cli_json("apps", "user")
        names = [row["name"] for row in rows]
        self.assertIn("custompkg", names)
        plugin_name = "plugin:https://github.com/example/sample"
        theme_name = "theme:https://github.com/example/omarchy-aurora-theme"
        self.assertIn(plugin_name, names)
        self.assertIn(theme_name, names)
        custom_index = names.index("custompkg")
        self.assertLess(names.index(plugin_name), custom_index)
        self.assertLess(names.index(theme_name), custom_index)
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name[plugin_name]["category_path"], ["plugins"])
        self.assertEqual(by_name[theme_name]["category_path"], ["themes"])

        doctor = self.cli_json("doctor")
        findings = "\n".join(doctor["findings"])
        self.assertIn("Unmanaged plugin example.sample", findings)
        self.assertIn("Unmanaged theme aurora", findings)

        self.write_shared(
            'version = 1\n[themes]\ninstall = ["https://github.com/Example/omarchy-forest-theme"]\n'
        )
        plan = self.cli_json("plan")
        by_kind = {}
        for item in plan:
            by_kind.setdefault(item["kind"], []).append(item)
        self.assertIn("theme", by_kind)
        theme_op = by_kind["theme"][0]
        self.assertEqual(theme_op["slug"], "forest")
        self.assertEqual(theme_op["canonical"], "https://github.com/example/omarchy-forest-theme")
        self.assertIn("plugin-unmanaged", by_kind)
        self.assertIn("theme-unmanaged", by_kind)
        self.assertFalse(any(item["kind"] == "install" for item in plan))

    def test_cli_list_apps_and_extras_split_inventory_and_panel_envelopes(self):
        (self.omarchy / "applications/Maps.desktop").write_text(
            "[Desktop Entry]\nName=Maps\nType=Application\n"
            "Exec=omarchy-launch-webapp https://maps.example/\n"
        )
        (self.omarchy / "default/regions/global/applications").write_text("Maps\n")
        self.write_file(
            self.home / ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\n"
            "Exec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write_shared(
            "version = 1\n"
            '[launchers.omarchy]\ninstall = ["Maps"]\n'
            '[[launchers.web]]\nname = "Custom Web"\nurl = "https://custom.example/"\n'
            '[[launchers.tui]]\nname = "Custom TUI"\ncommand = "top"\n'
        )
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.write_exec(
            "pacman",
            'case "$1" in\n'
            '  -Q) printf "btop 1.0\\nneovim 1.0\\n" ;;\n'
            '  -Qqe) printf "btop\\nneovim\\n" ;;\n'
            "  -Qqm) true ;;\n"
            "esac\nexit 0\n",
        )

        plugin_name = "plugin:https://github.com/example/sample"
        theme_name = "theme:https://github.com/example/omarchy-aurora-theme"
        apps_rows = self.cli_json("list", "apps", "all")
        app_names = {row["name"] for row in apps_rows}
        self.assertIn("btop", app_names)
        self.assertIn("neovim", app_names)
        for name in (
            "launcher:Maps",
            "launcher:Docs",
            "launcher:Custom Web",
            "launcher:Custom TUI",
            plugin_name,
            theme_name,
        ):
            self.assertNotIn(name, app_names)
        self.assertTrue(all((row.get("category_path") or [])[:1] != ["launchers"] for row in apps_rows))
        self.assertTrue(all(row.get("app_type") not in ("plugin", "theme") for row in apps_rows))
        self.assertTrue(any(row["app_type"] == "tui" for row in apps_rows))

        launchers = self.cli_json("list", "extras", "launchers")
        launcher_names = {row["name"] for row in launchers}
        self.assertEqual(
            launcher_names,
            {"launcher:Maps", "launcher:Docs", "launcher:Custom Web", "launcher:Custom TUI"},
        )
        self.assertTrue(all((row.get("category_path") or [])[:1] == ["launchers"] for row in launchers))
        by_name = {row["name"]: row for row in launchers}
        self.assertTrue(by_name["launcher:Maps"]["stock_launcher"])
        self.assertFalse(by_name["launcher:Docs"]["stock_launcher"])
        self.assertEqual(by_name["launcher:Custom TUI"]["category_path"], ["launchers", "tui"])
        plugins = self.cli_json("list", "extras", "plugins")
        self.assertEqual([row["name"] for row in plugins], [plugin_name])
        self.assertEqual(plugins[0]["category_path"], ["plugins"])
        themes = self.cli_json("list", "extras", "themes")
        self.assertEqual([row["name"] for row in themes], [theme_name])
        self.assertEqual(themes[0]["category_path"], ["themes"])
        all_extras = self.cli_json("list", "extras", "all")
        self.assertEqual(
            {row["name"] for row in all_extras},
            launcher_names | {plugin_name, theme_name},
        )
        self.assertNotIn("btop", {row["name"] for row in all_extras})
        self.assertNotIn("neovim", {row["name"] for row in all_extras})

        # Existing combined `omasync apps user` CLI behavior stays intact.
        legacy_names = {row["name"] for row in self.cli_json("apps", "user")}
        self.assertIn(plugin_name, legacy_names)
        self.assertIn(theme_name, legacy_names)
        self.assertIn("launcher:Custom Web", legacy_names)

        code, env = self.panel_call("list", "extras", "all")
        self.assertEqual(code, 0, env)
        self.assertTrue(env["ok"], env)
        self.assertEqual(
            {row["name"] for row in env["data"]},
            launcher_names | {plugin_name, theme_name},
        )
        panel_by_name = {row["name"]: row for row in env["data"]}
        self.assertEqual(panel_by_name["launcher:Maps"]["launch_target"], "https://maps.example/")
        self.assertEqual(
            panel_by_name["launcher:Custom Web"]["launch_target"], "https://custom.example/"
        )
        self.assertEqual(panel_by_name["launcher:Custom TUI"]["launch_target"], "top")
        self.assertIn("launch_found", panel_by_name["launcher:Custom TUI"])
        code, env = self.panel_call("list", "apps", "user")
        self.assertEqual(code, 0, env)
        self.assertTrue(env["ok"], env)
        self.assertTrue(all(row.get("app_type") not in ("plugin", "theme") for row in env["data"]))
        code, env = self.panel_call("list", "extras", "invalid")
        self.assertEqual(code, 1, env)
        self.assertFalse(env["ok"], env)
        self.assertIn("extras view", env["what"])

    def test_review_finding_1_worktrees_and_local_only_branches_block_removal(self):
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

    def test_review_finding_2_index_flags_hide_changes_and_block_removal(self):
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

    def test_review_finding_3_unverifiable_active_theme_name_fails_closed(self):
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

    def test_review_finding_4_rewrite_and_credential_dry_run_errors_never_leak(self):
        secret_url = "https://user:secret@evil.invalid/o/r?token=xyz"
        secret_owner_url = "https://github.com/user:secret/repo"
        commands = (
            ("--dry-run", "apps", "remember", "theme:" + secret_url, "skip", "shared"),
            ("--dry-run", "apps", "remember", "plugin:" + secret_url, "skip", "shared"),
            ("--dry-run", "apps", "remember", secret_url, "install", "shared"),
            ("--dry-run", "apps", "remember", secret_owner_url, "install", "shared"),
            ("--dry-run", "themes", "keep", secret_url, "shared"),
            ("--dry-run", "plugins", "keep", secret_url, "shared"),
            ("--dry-run", "themes", "keep", secret_owner_url, "shared"),
            ("--dry-run", "themes", "install", secret_url),
            ("--dry-run", "plugins", "install", secret_url),
        )
        secrets = ("secret", "token=xyz", "evil.invalid")
        for command in commands:
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            for leaked in secrets:
                self.assertNotIn(leaked, result.stdout, command)
            payload = json.loads(result.stdout)
            self.assertIn("failure", payload, command)
            code, env = self.panel_call(*command)
            self.assertEqual(code, 1, (command, env))
            self.assertFalse(env["ok"], (command, env))
            dumped = json.dumps(env)
            for leaked in secrets:
                self.assertNotIn(leaked, dumped, command)

        self.write_exec(
            "git",
            f"#!{sys.executable}\n"
            "import os\n"
            "import subprocess\n"
            "import sys\n"
            "args = sys.argv[1:]\n"
            "if 'ls-remote' in args and '--get-url' in args:\n"
            "    print(os.environ['OMASYNC_TEST_REWRITE_URL'])\n"
            "    sys.exit(0)\n"
            f"result = subprocess.run([{self.real_git!r}, *args])\n"
            "sys.exit(result.returncode)\n",
        )
        env = {**self.env, "OMASYNC_TEST_REWRITE_URL": secret_url}
        result = self.cli_call(
            "--json",
            "themes",
            "install",
            "https://github.com/Example/omarchy-aurora-theme",
            check=False,
            env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        for leaked in secrets:
            self.assertNotIn(leaked, result.stdout)
        payload = json.loads(result.stdout)
        self.assertIn("resolved to an unsupported remote", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omarchy/themes/aurora").exists())

    def test_review_finding_5_skip_pin_lookup_and_no_local_pin_promotion(self):
        theme_repo = self.make_theme_repo("skip-pin-theme-src")
        theme_pin = self.git(theme_repo, "rev-parse", "HEAD")
        self.commit(theme_repo, "Second", files={"colors.toml": 'background = "#222222"\n'})
        theme_url = "https://github.com/Example/omarchy-aurora-theme"
        self.map_clone(theme_url + ".git", theme_repo)
        plugin_repo = self.make_plugin_repo(
            "skip-pin-plugin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.sample"},
        )
        plugin_pin = self.git(plugin_repo, "rev-parse", "HEAD")
        self.commit(plugin_repo, "Second", files={"service.sh": "#!/bin/sh\necho 2\n"})
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        self.list_json.write_text(json.dumps([{"id": "example.sample"}]))
        self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'skip = ["{theme_url}@{theme_pin}"]\n'
            "[plugins]\n"
            f'skip = ["{plugin_url}@{plugin_pin}"]\n'
        )
        preview_theme = self.cli_json("themes", "install", theme_url, "--dry-run")
        self.assertEqual(preview_theme["pin"], theme_pin)
        self.assertEqual(preview_theme["slug"], "aurora")
        self.assertEqual(preview_theme["url"], theme_url)
        preview_plugin = self.cli_json("plugins", "install", plugin_url, "--dry-run")
        self.assertEqual(preview_plugin["pin"], plugin_pin)
        self.assertEqual(preview_plugin["url"], plugin_url)
        installed_theme = self.cli_json("--yes", "themes", "install", theme_url)
        self.assertEqual(installed_theme["name"], "aurora")
        self.assertEqual(installed_theme["url"], theme_url)
        theme_path = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(theme_path, "rev-parse", "HEAD"), theme_pin)
        installed_plugin = self.cli_json("--yes", "--trust-plugins", "plugins", "install", plugin_url)
        self.assertEqual(installed_plugin["name"], "example.sample")
        self.assertEqual(installed_plugin["url"], plugin_url)
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        self.assertEqual(self.git(plugin_path, "rev-parse", "HEAD"), plugin_pin)

        self.write_shared("version = 1\n")
        local_text = f'version = 1\n[themes]\ninstall = ["{theme_url}@{theme_pin}"]\n'
        local_path = self.write_local(local_text)
        kept = self.cli_json("themes", "keep", "aurora", "shared")
        self.assertEqual(kept["preference"], "install")
        shared_text = (self.home / ".config/omasync/config.toml").read_text()
        self.assertIn(theme_url, shared_text)
        self.assertNotIn(theme_pin, shared_text)
        self.assertEqual(local_path.read_text(), local_text)

    def test_review_finding_6_local_preference_conflicts_with_inactive_profile(self):
        self.write_profile(
            "desktop",
            'version = 1\n[themes]\ninstall = ["https://github.com/example/omarchy-aurora-theme"]\n',
        )
        local = self.write_local("version = 1\n")
        for args in (
            ("--json", "themes", "keep", "https://github.com/other/aurora", "local"),
            ("--json", "--dry-run", "themes", "keep", "https://github.com/other/aurora", "local"),
        ):
            result = self.cli_call(*args, check=False)
            self.assertNotEqual(result.returncode, 0, args)
            payload = json.loads(result.stdout)
            self.assertIn("Conflicting theme folder name: aurora", payload.get("failure", ""), payload)
            self.assertEqual(local.read_text(), "version = 1\n", args)

    def test_review_finding_7_bulk_adopt_render_failure_and_write_rollback(self):
        self.write_shared("version = 1\n")
        self.write_profile(
            "desktop",
            'version = 1\nthemes.install = ["https://github.com/other/nonconflict-theme"]\n',
        )
        self.py(
            """
import configuration as cfg
from pathlib import Path

shared = cfg.SHARED
desktop = cfg.CONFIG / "profiles/desktop.toml"
assignments = [
    ("https://github.com/example/omarchy-aurora-theme", "install", "shared"),
    ("https://github.com/example/omarchy-forest-theme", "install", "desktop"),
]
shared_before = shared.read_text()
desktop_before = desktop.read_text()
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError:
    pass
else:
    raise AssertionError("expected dotted-key TOML render failure")
assert shared.read_text() == shared_before
assert desktop.read_text() == desktop_before

shared.write_text("version = 1\\n")
desktop.write_text("version = 1\\n")
shared_before = shared.read_text()
desktop_before = desktop.read_text()
orig_atomic = cfg.atomic
failed = {"desktop": False}

def flaky_atomic(path, text, **kw):
    if Path(path) == desktop and not failed["desktop"]:
        failed["desktop"] = True
        raise OSError("simulated write failure")
    return orig_atomic(path, text, **kw)

cfg.atomic = flaky_atomic
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError as exc:
    assert "Rolled back changes to 1 configuration file(s)." in str(exc), exc
else:
    raise AssertionError("expected write failure rollback")
finally:
    cfg.atomic = orig_atomic
assert failed["desktop"] is True
assert shared.read_text() == shared_before
assert desktop.read_text() == desktop_before
"""
        )

    def test_review_finding_8_trust_plugins_alone_does_not_bypass_yes(self):
        plugin_repo = self.make_plugin_repo("twoflag-plugin-src")
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        self.list_json.write_text(json.dumps([{"id": "example.sample"}]))
        self.write_shared(f'version = 1\n[plugins]\ninstall = ["{plugin_url}"]\n')
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        result = self.cli_call(
            "--json", "--trust-plugins", "plugins", "install", plugin_url, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        payload = json.loads(result.stdout)
        failure = payload.get("failure", "")
        self.assertTrue("--yes" in failure or "Canceled" in failure, payload)
        self.assertFalse(plugin_path.exists())
        self.assertFalse(list((self.home / ".config/omarchy").glob(".omasync-plugin-stage.*")))

        apply_result = self.cli_call("--json", "--trust-plugins", "apply", check=False)
        self.assertNotEqual(apply_result.returncode, 0)
        apply_payload = json.loads(apply_result.stdout)
        self.assertTrue(apply_payload.get("failure"), apply_payload)
        self.assertFalse(plugin_path.exists())

        applied = self.cli_json("--yes", "--trust-plugins", "apply")
        self.assertGreaterEqual(applied["applied"], 1)
        self.assertTrue(plugin_path.is_dir())

    def test_review_finding_9_bad_manifests_and_post_confirm_ambiguity(self):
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

    def test_review_finding_10_mixed_case_repo_casing_and_derived_slug(self):
        rose_repo = self.make_theme_repo("rose-theme-src")
        rose_url = "https://github.com/Example/Omarchy-Rose-Theme"
        self.map_clone(rose_url + ".git", rose_repo)
        shared = self.write_shared("version = 1\n")
        preview = self.cli_json("themes", "install", rose_url, "--dry-run")
        self.assertEqual(preview["slug"], "omarchy-rose-theme")
        self.assertEqual(preview["url"], rose_url)
        installed = self.cli_json("--yes", "themes", "install", rose_url)
        self.assertEqual(installed["name"], "omarchy-rose-theme")
        self.assertEqual(installed["url"], rose_url)
        theme_path = self.home / ".config/omarchy/themes/omarchy-rose-theme"
        self.assertTrue(theme_path.is_dir())
        kept = self.cli_json("themes", "keep", "omarchy-rose-theme", "shared")
        self.assertEqual(kept["preference"], "install")
        shared_text = shared.read_text()
        self.assertIn(rose_url, shared_text)
        self.assertNotIn("https://github.com/example/omarchy-rose-theme", shared_text)

        shared.write_text("version = 1\n")
        adopt_preview = self.cli_json("themes", "adopt", "--dry-run")
        candidate = next(
            item for item in adopt_preview["candidates"] if item.get("extra_id") == "omarchy-rose-theme"
        )
        self.assertEqual(candidate["url"], rose_url)
        self.assertEqual(candidate["extra_id"], "omarchy-rose-theme")
        adopted = self.cli_json("--yes", "themes", "adopt", "shared")
        self.assertEqual(adopted["adopted"][0]["name"], rose_url)
        shared_text = shared.read_text()
        self.assertIn(rose_url, shared_text)
        self.assertNotIn("https://github.com/example/omarchy-rose-theme", shared_text)

    def test_review_finding_11_cleanup_stage_leaves_replaced_directory_untouched(self):
        repo = self.make_theme_repo("stage-swap-src")
        url = "https://github.com/Example/omarchy-swap-theme"
        code = (
            self.install_patch({url + ".git": str(repo)})
            + """
import os
from pathlib import Path

om = cfg.HOME / ".config/omarchy"

def confirm(message):
    stages = list(om.glob(".omasync-theme-stage.*"))
    assert len(stages) == 1, stages
    stage = stages[0]
    moved = om / "moved-stage"
    os.rename(stage, moved)
    stage.mkdir()
    (stage / "keep.txt").write_text("replacement\\\\n")
    raise ValueError("Canceled by reviewer.")

try:
    cfg.install_theme("https://github.com/Example/omarchy-swap-theme", confirm)
except ValueError as exc:
    assert "Canceled by reviewer" in str(exc), exc
else:
    raise AssertionError("expected cancellation")
replacement = next(om.glob(".omasync-theme-stage.*"))
assert replacement.is_dir(), replacement
assert (replacement / "keep.txt").read_text() == "replacement\\\\n"
moved = om / "moved-stage"
assert moved.is_dir() and (moved / "colors.toml").is_file(), list(moved.iterdir())
assert not (om / "themes/swap").exists()
"""
        )
        self.py(code)

    def test_review_finding_12_duplicate_origin_names_and_expected_slug(self):
        self.make_installed_plugin("example.one", origin="https://github.com/example/sample.git")
        self.make_installed_plugin("example.two", origin="https://github.com/example/sample.git")
        self.make_installed_theme(
            "rose-custom", origin="https://github.com/Example/Omarchy-Rose-Theme.git"
        )
        expected_names = {
            "example.one": "plugin:https://github.com/example/sample#example.one",
            "example.two": "plugin:https://github.com/example/sample#example.two",
        }

        def check_duplicate_rows(rows):
            by_id = {
                row["extra_id"]: row["name"] for row in rows if row.get("extra_id") in expected_names
            }
            self.assertEqual(by_id, expected_names)

        rows = self.cli_json("plugins", "list")
        check_duplicate_rows(rows)
        for name in expected_names.values():
            preview = self.cli_json("plugins", "remove", name, "--dry-run")
            self.assertIn(preview["extra_id"], ("example.one", "example.two"))
            self.assertTrue(preview["removable"])

        self.write_shared('version = 1\n[plugins]\ninstall = ["https://github.com/example/sample"]\n')
        configured_rows = self.cli_json("plugins", "list")
        check_duplicate_rows(configured_rows)

        theme_rows = self.cli_json("themes", "list")
        row = next(item for item in theme_rows if item.get("extra_id") == "rose-custom")
        self.assertEqual(row["expected_slug"], "omarchy-rose-theme")
        self.assertEqual(row["url"], "https://github.com/Example/Omarchy-Rose-Theme")

    def test_review_finding_13_bare_url_fragments_rejected_and_row_suffix_stripped(self):
        bad_theme = "https://github.com/example/omarchy-aurora-theme#branch"
        bad_plugin = "https://github.com/example/sample#branch"
        for command in (
            ("--dry-run", "themes", "keep", bad_theme, "shared"),
            ("--dry-run", "plugins", "keep", bad_plugin, "shared"),
            ("--dry-run", "themes", "install", bad_theme),
            ("--dry-run", "plugins", "install", bad_plugin),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            payload = json.loads(result.stdout)
            self.assertIn("GitHub HTTPS", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        valid = self.cli_json(
            "--dry-run", "plugins", "keep", "plugin:https://github.com/example/sample#dir1", "shared"
        )
        self.assertEqual(valid["name"], "https://github.com/example/sample")
        self.assertEqual(valid["action"], "plugin-keep")
        self.assertEqual(valid["scope"], "shared")
        remembered = self.cli_json(
            "--dry-run",
            "apps",
            "remember",
            "plugin:https://github.com/example/sample#dir1",
            "install",
            "shared",
        )
        self.assertEqual(remembered["name"], "https://github.com/example/sample")
        self.assertEqual(remembered["preference"], "install")
        self.assertEqual(remembered["scope"], "shared")

    def test_round2_finding_1_removal_refuses_tagged_submodule_and_unreadable(self):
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

    def test_round2_finding_2_install_stage_symlink_and_assume_unchanged(self):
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

    def test_round2_finding_3_credential_targets_never_leak(self):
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

    def test_round2_finding_4_absent_row_preserves_url_case(self):
        self.write_shared(
            'version = 1\n[themes]\ninstall = ["https://github.com/Example/Omarchy-Rose-Theme"]\n'
        )
        self.py(
            """
import configuration as cfg
rows = cfg.inventory_rows(cfg.config(), view="all")
row = next(item for item in rows if item.get("extra_id") == "omarchy-rose-theme")
assert row["installed"] is False, row
assert row["name"] == "theme:https://github.com/example/omarchy-rose-theme", row
assert row["url"] == "https://github.com/Example/Omarchy-Rose-Theme", row
"""
        )
        listed = self.cli_json("themes", "list")
        row = next(item for item in listed if item.get("extra_id") == "omarchy-rose-theme")
        self.assertEqual(row["url"], "https://github.com/Example/Omarchy-Rose-Theme")

    def test_round2_finding_5_post_replace_atomic_failure_rolls_back_all_files(self):
        self.py(
            """
import configuration as cfg
from pathlib import Path

shared = cfg.SHARED
desktop = cfg.CONFIG / "profiles/desktop.toml"
shared.parent.mkdir(parents=True, exist_ok=True)
desktop.parent.mkdir(parents=True, exist_ok=True)
shared.write_text("version = 1\\n")
desktop.write_text("version = 1\\n")
assignments = [
    ("https://github.com/example/omarchy-aurora-theme", "install", "shared"),
    ("https://github.com/example/omarchy-forest-theme", "install", "desktop"),
]
orig_atomic = cfg.atomic
failed = [False]

def failing_atomic(path, text, **kw):
    if Path(path) == desktop and not failed[0]:
        failed[0] = True
        orig_atomic(path, text, **kw)
        raise OSError("fsync failed")
    return orig_atomic(path, text, **kw)

cfg.atomic = failing_atomic
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError as exc:
    assert "fsync failed" in str(exc), exc
else:
    raise AssertionError("expected post-replace atomic failure rollback")
finally:
    cfg.atomic = orig_atomic
assert failed[0] is True
assert shared.read_text() == "version = 1\\n", shared.read_text()
assert desktop.read_text() == "version = 1\\n", desktop.read_text()
"""
        )

    def test_round2_finding_6_unsupported_origin_change_during_confirm_refused(self):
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

    def test_round2_finding_7_bare_url_fragment_removal_rejected(self):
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

    def test_round2_finding_8_config_size_limit_enforced_before_write(self):
        self.py(
            """
import configuration as cfg
shared = cfg.SHARED
shared.parent.mkdir(parents=True, exist_ok=True)
header = "version = 1\\n"
pad_line = "#" + "x" * 98 + "\\n"
target_size = 511_980
count, remainder = divmod(target_size - len(header), len(pad_line))
text = header + pad_line * count
if remainder:
    text += "#" + "y" * (remainder - 2) + "\\n"
assert len(text.encode("utf-8")) == target_size
shared.write_text(text)
before = shared.read_text()
try:
    cfg.remember_extra(
        "themes", "https://github.com/example/omarchy-aurora-theme", "install", "shared"
    )
except ValueError as exc:
    assert "exceeds the maximum supported file size" in str(exc), exc
else:
    raise AssertionError("expected config size limit refusal")
assert shared.read_text() == before
assert cfg.load(shared) == {"version": 1}
"""
        )

    def test_round2_finding_9_duplicate_origin_with_excluded_linked_checkout(self):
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

    def test_round2_finding_10_malformed_empty_nul_active_theme_state(self):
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

    def test_round2_finding_11_invalid_derived_slug_marked_unsupported(self):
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

    def test_round2_finding_12_apps_remember_terminal_preview_complete(self):
        result = self.cli_call(
            "apps",
            "remember",
            "theme:https://github.com/Example/Omarchy-Rose-Theme",
            "install",
            "shared",
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Preview theme-remember:", result.stdout)
        self.assertIn("https://github.com/Example/Omarchy-Rose-Theme", result.stdout)
        self.assertIn("install", result.stdout)
        self.assertIn("shared", result.stdout)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())

    def test_r3_finding_1_autostash_and_unfinished_merge_block_removal(self):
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

    def test_r3_finding_2_ignorecase_hides_untracked_file_on_removal_and_staging(self):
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

    def test_r3_finding_3_multiple_origin_urls_block_ambiguous_and_detect_first_url_change(self):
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

    def test_r3_finding_4_same_layer_keep_preserves_last_effective_pin(self):
        pin = "b" * 40
        unpinned = "https://github.com/example/omarchy-aurora-theme"
        pinned = unpinned + "@" + pin
        self.write_shared('version = 1\n[themes]\ninstall = ["' + unpinned + '", "' + pinned + '"]\n')
        self.py(
            f"""
import configuration as cfg
import tomllib
pin = {pin!r}
unpinned = {unpinned!r}
pinned = {pinned!r}
result = cfg.remember_extra("themes", unpinned, "install", "shared")
assert result == {{"name": unpinned, "scope": "shared", "preference": "install"}}, result
data = tomllib.loads(cfg.SHARED.read_text())
assert data["themes"]["install"] == [pinned], data
"""
        )

    def test_r3_finding_5_valid_name_containing_dot_bak_dot_is_discovered(self):
        self.make_installed_theme(
            "sky.bak.blue",
            origin="https://github.com/example/omarchy-sky.bak.blue-theme.git",
        )
        self.make_installed_theme(
            ".sky.bak.blue.bak.20260101000000",
            origin="https://github.com/example/omarchy-sky.bak.blue-theme.git",
        )
        self.write_shared(
            "version = 1\n[themes]\n"
            'install = ["https://github.com/example/omarchy-sky.bak.blue-theme"]\n'
        )
        self.py(
            """
import configuration as cfg
entries = cfg.installed_themes()
matching = [item for item in entries if item["slug"] == "sky.bak.blue"]
assert len(matching) == 1, entries
entry = matching[0]
assert entry["supported"] is True, entry
assert entry["canonical"] == "https://github.com/example/omarchy-sky.bak.blue-theme", entry
assert all(not item["slug"].startswith(".") for item in entries), entries
config = cfg.config()
rows = cfg.inventory_rows(config, view="all")
row = next((item for item in rows if item.get("extra_id") == "sky.bak.blue"), None)
assert row is not None, rows
assert row["installed"] is True, row
assert row["desired"] == "install", row
assert row["supported"] is True and row["unsupported_reason"] == "", row
unmanaged_rows = cfg.inventory_rows({}, view="all")
unmanaged = next(
    (item for item in unmanaged_rows if item.get("extra_id") == "sky.bak.blue"), None
)
assert unmanaged is not None and unmanaged["installed"] is True, unmanaged_rows
ops = cfg.operations(config)
assert not [op for op in ops if op.get("slug") == "sky.bak.blue"], ops
assert not [op for op in ops if op.get("kind") in ("theme", "theme-collision")], ops
"""
        )

    def test_r4_nested_git_repo_with_stash_blocks_removal_and_staging(self):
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

    def test_r4_saving_one_theme_preserves_other_themes_effective_pin(self):
        pin = "c" * 40
        other = "https://github.com/example/omarchy-other-theme"
        other_pinned = other + "@" + pin
        aurora = "https://github.com/example/omarchy-aurora-theme"
        self.write_shared(f'version = 1\n[themes]\ninstall = ["{other_pinned}", "{other}"]\n')
        self.py(
            f"""
import tomllib
import configuration as cfg
other = {other!r}
other_pinned = {other_pinned!r}
aurora = {aurora!r}
cfg.remember_extra("themes", aurora, "install", "shared")
data = tomllib.loads(cfg.SHARED.read_text())
entries = data["themes"]["install"]
assert entries.index(other_pinned) < entries.index(other), entries
merged = cfg.config()
assert other in merged["themes"]["install"] and other_pinned not in merged["themes"]["install"], merged
"""
        )
        self.write_shared(f'version = 1\n[themes]\ninstall = ["{other}", "{other_pinned}"]\n')
        self.py(
            f"""
import tomllib
import configuration as cfg
other = {other!r}
other_pinned = {other_pinned!r}
aurora = {aurora!r}
cfg.remember_extra("themes", aurora, "install", "shared")
data = tomllib.loads(cfg.SHARED.read_text())
entries = data["themes"]["install"]
assert entries.index(other) < entries.index(other_pinned), entries
merged = cfg.config()
assert other_pinned in merged["themes"]["install"], merged
"""
        )

    def test_r5_empty_and_whitespace_origins_preserved_during_removal_confirmation(self):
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

    def test_r5_unverifiable_and_oversized_origins_refuse_removal(self):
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


if __name__ == "__main__":
    unittest.main()

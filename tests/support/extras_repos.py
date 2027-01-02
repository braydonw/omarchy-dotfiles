"""Shared fixtures for plugin and theme repository, installation, and removal tests."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support.paths import CLI, LIB
from support.sandbox import isolated_env

VALID_PLUGIN_MANIFEST = {
    "schemaVersion": 1,
    "id": "example.sample",
    "name": "Sample",
    "version": "1.0.0",
    "kinds": ["service"],
    "entryPoints": {"service": "service.sh"},
}

_GIT_CLONE_INTERCEPT_PY = (
    "import json, os, subprocess, sys\n"
    "real_git = sys.argv[1]\n"
    "args = sys.argv[2:]\n"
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
    "                [real_git, 'clone', '--no-checkout', '--no-recurse-submodules', '--', mapping[url], dest],\n"
    "                env=env,\n"
    "            )\n"
    "            if first.returncode:\n"
    "                sys.exit(first.returncode)\n"
    "            second = subprocess.run(\n"
    "                [real_git, '-C', dest, 'remote', 'set-url', 'origin', url],\n"
    "                env=env,\n"
    "            )\n"
    "            sys.exit(second.returncode)\n"
    "sys.exit(subprocess.run([real_git, *args]).returncode)\n"
)


class ExtrasRepoCase(unittest.TestCase):
    """Base test case for plugin and theme repo, install, removal, and CLI tests."""

    with_git_clone_wrapper = True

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
        self.env = isolated_env(
            self.home,
            runtime_dir=self.base / "runtime",
            extra={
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
            },
        )
        self.write_exec(
            "omarchy",
            'printf \'omarchy %s\\n\' "$*" >> "$OMASYNC_TEST_LOG"\n'
            'case "$1 $2" in\n'
            '  "pkg defaults") exit 0 ;;\n'
            '  "plugin validate")\n'
            '    if [ -f "$OMASYNC_TEST_VALIDATE_FAIL" ]; then\n'
            '      echo "validation failed" >&2\n'
            "      exit 1\n"
            "    fi\n"
            "    exit 0 ;;\n"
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
            'if [ -f "$OMASYNC_TEST_VALIDATE_FAIL" ]; then\n'
            '  echo "validation failed" >&2\n'
            "  exit 1\n"
            "fi\n"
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
        if self.with_git_clone_wrapper and self.real_git:
            # Fast /bin/sh dispatch: exec real git directly unless `clone` + `--no-checkout` is used.
            self.write_exec(
                "git",
                'case " $* " in\n'
                '  *" clone "*"--no-checkout "*|*" --no-checkout "*"clone "*)\n'
                f"    exec {shlex.quote(sys.executable)} -B -c {shlex.quote(_GIT_CLONE_INTERCEPT_PY)} "
                f'{shlex.quote(self.real_git)} "$@"\n'
                "    ;;\n"
                "  *)\n"
                f'    exec {shlex.quote(self.real_git)} "$@"\n'
                "    ;;\n"
                "esac\n",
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
            stdin=subprocess.DEVNULL,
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
            "-B",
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
        return self.cmd(sys.executable, "-B", str(CLI), *args, check=check, timeout=timeout, env=env)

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
        linked=False,
    ):
        plugins = self.home / ".config/omarchy/plugins"
        plugins.mkdir(parents=True, exist_ok=True)
        data = manifest or {**VALID_PLUGIN_MANIFEST, "id": folder}
        if linked:
            repo = self.make_repo(
                f"dev-{folder}",
                manifest=data,
                files={"service.sh": "#!/bin/sh\n"},
            )
            self.git(repo, "remote", "add", "origin", origin)
            (plugins / folder).symlink_to(repo)
            return repo
        path = plugins / folder
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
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

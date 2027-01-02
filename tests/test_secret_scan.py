"""Credential patterns, icon checks, incoming path warnings, and remote URL rules in lib/secret_scan.py."""

import json
import os
import statistics
import subprocess
import sys
import time
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

from support.images import make_png
from support.paths import LIB
from support.sandbox import SandboxCase

sys.path.insert(0, str(LIB))
import secret_scan

A = "A" * 40
# Every value is invented, and split so that no scanner mistakes this file for a leak.
TOKENS = {
    "private-key": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
    "putty-private-key": "PuTTY-User-" + "Key-File-3: ssh-ed25519",
    "age-secret-key": "AGE-SECRET-" + "KEY-1" + "Q" * 58,
    "github-pat": "github_" + "pat_" + A,
    "github-token": "gh" + "p_" + A[:36],
    "gitlab-token": "gl" + "pat-" + A[:20],
    "aws-access-key": "AK" + "IA" + A[:16],
    "anthropic-key": "sk-" + "ant-" + A,
    "openai-key": "sk-" + "proj-" + A,
    "openrouter-key": "sk-" + "or-v1-" + A,
    "stripe-live-key": "sk_" + "live_" + A[:24],
    "api-secret-key": "sk" + "-" + A,
    "xai-key": "xa" + "i-" + A,
    "huggingface-token": "h" + "f_" + A,
    "slack-token": "xo" + "xb-" + "1234567890-" + A,
    "google-api-key": "AI" + "za" + A[:35],
    "google-oauth-secret": "GOC" + "SPX-" + A[:28],
    "digitalocean-token": "dop" + "_v1_" + "0a" * 32,
    "pypi-token": "pypi-" + "AgEIcHlwaS5vcmc" + A,
    "webhook-url": "https://example.webhook." + "office.com/webhookb2/" + A,
    "sentry-dsn": "https://" + "0a" * 16 + "@o1.ingest." + "sentry.io/123",
    "jwt": "ey" + "J" + A[:12] + ".ey" + "J" + A[:12] + "." + A[:20],
}


class TokenPatternTests(unittest.TestCase):
    def test_every_token_family_is_found_with_its_line_and_kind(self):
        # A new pattern needs a sample here.
        self.assertEqual(
            set(TOKENS), {name.replace("_", "-") for name in secret_scan.TOKEN_PATTERN.groupindex}
        )
        for kind, token in TOKENS.items():
            with self.subTest(kind=kind):
                data = f"first line\nvalue {token} end\n".encode()
                self.assertIn((2, kind), secret_scan.scan_raw_tokens(data))
                self.assertIn((2, kind), secret_scan.scan_text_bytes(data))
                found = secret_scan.inspect_blob(".config/app", data)
                self.assertEqual(found["status"], "secret")
                self.assertIn(f".config/app:2 ({kind})", found["findings"])
                self.assertNotIn(token, json.dumps(found))

    def test_token_variants(self):
        for kind, token in (
            ("age-secret-key", "AGE-SECRET-" + "KEY-PQ-1" + "Q" * 20),
            ("github-token", "gh" + "s_" + A),
            ("slack-token", "xo" + "xp-" + A),
            ("private-key", "-----BEGIN " + "PRIVATE KEY-----"),
            ("private-key", "-----BEGIN " + "RSA PRIVATE KEY-----"),
            ("webhook-url", "https://discord." + "com/api/webhooks/123/" + A),
            ("webhook-url", "https://hooks.slack." + "com/services/T0AB/B0CD/" + A),
        ):
            with self.subTest(token=kind):
                self.assertEqual(secret_scan.scan_raw_tokens(token.encode()), [(1, kind)])

    def test_lookalikes_are_not_tokens(self):
        for text in (
            "-----BEGIN PUBLIC KEY-----",
            "-----BEGIN CERTIFICATE-----",
            "gh" + "p_short",
            "task-force-and-risk-management",
            "XAK" + "IA" + A[:16],
            "AK" + "IA" + A[:10],
            "https://example.com/api/webhooks/123/abc",
            "ey" + "Jhello.world",
            "age1" + "q" * 58,
        ):
            with self.subTest(text=text):
                self.assertEqual(secret_scan.scan_raw_tokens(text.encode()), [])

    def test_long_text_is_scanned_in_linear_time(self):
        self.assertEqual(secret_scan.scan_text_bytes(b"a" * 16384), [])

        def cost(data: bytes) -> float:
            started = time.process_time()
            secret_scan.scan_text_bytes(data)
            return time.process_time() - started

        small, large = b"a" * 4096, b"a" * 16384
        pairs = [(cost(small), cost(large)) for _ in range(5)]
        self.assertTrue(all(before > 0 for before, _ in pairs), "The input is too small to time")
        ratio = statistics.median(after / before for before, after in pairs)
        self.assertLess(ratio, 8, f"4x the input took {ratio:.1f}x the CPU time")


class AssignmentTests(unittest.TestCase):
    def findings(self, text):
        return secret_scan.scan_text_bytes(text.encode())

    def test_secret_assignments_are_found(self):
        for text in (
            "STRIPE_KEY = live_invented_value_1234",
            "password = abcd",
            'password = "s3cr3t" # org.freedesktop.secrets',
            'password = "a#bcdef"',
            "password = 'a;bcdef'",
            "token=$ENV_VAR password=realpass",
            '{"token": "$ENV_VAR", "api_key": "a#secret"}',
            'export API_TOKEN="invented value"',
            "db-passphrase: invented",
            "secret = `invented`",
            "password = a#bcdef",
            "password = my-real-pass9",
            "password = $123456",
            "password=${PASSWORD:-fallback123}",
            "password=${TOKEN}suffix123",
            'password="${TOKEN}"suffix123',
            'password=${TOKEN}"suffix123"',
            'password=$(pass show x)"suffix123"',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.findings("plain = 1\n" + text), [(2, "secret-assignment")])

    def test_placeholders_and_references_are_not_findings(self):
        values = ["abc", "****", "xxxxXXXX", "....", "----"]
        values += ["YOUR_API_KEY", "your-token-here", "REPLACE_ME", "insert-key-here"]
        values += ["<your password>", "[redacted value]", "$ENV_VAR", "${ENV_VAR}", "$(pass show x)"]
        values += ["op://vault/item/field", "bw:item", "env:API_KEY", "file:/run/key", "{{ key }}"]
        values += ["%{key}", "EXAMPLE", "Changeme", *secret_scan.PLACEHOLDER_VALUES]
        for value in values:
            for text in (f'api_key = "{value}"', f"API_TOKEN='{value}'"):
                with self.subTest(text=text):
                    self.assertEqual(self.findings(text), [])

    def test_ordinary_configuration_is_not_a_finding(self):
        for text in (
            "service = org.freedesktop.secrets",
            "primary_key = identifier",
            "modifier-key: SUPER_LONG",
            "ssh_public_key = AAAAinventedvalue",
            "token = pass show work/api",
            "secret = secret-tool lookup app demo",
            "password = $MY_PASS\ntoken = ${API_TOKEN}\nsecret = $(pass show x)",
            "# password = commented-out",
            "// token: commented-out",
            "-- secret = commented-out",
            "the password is not written here",
            "keyboard = us",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.findings(text), [])


class CredentialedUrlTests(unittest.TestCase):
    def test_urls_with_passwords_are_found(self):
        for scheme in ("https", "ssh", "ftp", "postgresql", "mysql", "redis", "amqp", "mongodb+srv"):
            for user in ("user", ""):
                url = f"{scheme}://{user}:" + "invented-pass@db.example.invalid:5432/app"
                with self.subTest(url=url):
                    self.assertEqual(
                        secret_scan.scan_raw_tokens(f"url {url}".encode()), [(1, "credentialed-url")]
                    )
        self.assertTrue(secret_scan.scan_raw_tokens(b"redis://:" + b"$123456@localhost:6379"))

    def test_urls_without_a_real_password_are_not(self):
        for url in (
            "https://example.com/path",
            "https://user@example.com/path",
            "ssh://git@github.com/example/dots.git",
            "https://user:password@example.com",
            "https://user:****@example.com",
            "https://user:xxxx@example.com",
            "https://user:<password>@example.com",
            "redis://:$REDIS_PW@localhost:6379",
            "redis://:${REDIS_PW}@localhost:6379",
            "contact: someone@example.com",
        ):
            with self.subTest(url=url):
                self.assertEqual(secret_scan.scan_raw_tokens(url.encode()), [])
        # A URL that cannot be parsed is reported, because its password cannot be checked.
        broken = b"https://[broken:" + b"password@example.com"
        self.assertEqual(secret_scan.scan_raw_tokens(broken), [(1, "credentialed-url")])

    def test_redaction_removes_user_details_and_control_characters(self):
        for url, shown in (
            ("https://user:invented@example.com/x", "https://***@example.com/x"),
            ("ssh://git@example.com/x", "ssh://***@example.com/x"),
            ("https://example.com/a@b", "https://example.com/a@b"),
            ("https://example.com/\x1b[31m\u202e", "https://example.com/?[31m?"),
        ):
            self.assertEqual(secret_scan.redact_url(url), shown)


class BlobInspectionTests(unittest.TestCase):
    TOKEN = TOKENS["github-token"].encode()

    def status(self, data, path=".config/app", mode="100644"):
        return secret_scan.inspect_blob(path, data, mode=mode)["status"]

    def test_text_binary_and_oversized_files(self):
        for data, status in (
            (b"", "ok"),
            ("plain ünïcode\n".encode(), "ok"),
            (b"nul\x00byte", "binary"),
            (b"caf\xe9\n", "binary"),
            (b"nul\x00" + self.TOKEN, "secret_and_binary"),
            (b"caf\xe9 " + self.TOKEN, "secret_and_binary"),
            (b'password = "s3cr3t"\x00', "secret_and_binary"),
            (b"a" * secret_scan.MAX_OBJECT_BYTES, "ok"),
            (b"a" * (secret_scan.MAX_OBJECT_BYTES + 1), "oversized"),
        ):
            with self.subTest(size=len(data), status=status):
                self.assertEqual(self.status(data), status)
        self.assertEqual(self.status(b"", mode="160000"), "gitlink")

    def test_symlink_targets_are_scanned(self):
        for target, status, reason in (
            (b"../plain/target", "ok", None),
            (b"/run/" + self.TOKEN, "secret", None),
            (b"https://user:" + b"invented@example.com/x", "secret", None),
            (b"bad\x00target", "binary", "(binary symlink target)"),
            (b"caf\xe9", "binary", "(non-UTF-8 symlink target)"),
            (b"bad\x00" + self.TOKEN, "secret_and_binary", "(binary symlink target)"),
            (b"caf\xe9/" + self.TOKEN, "secret_and_binary", "(non-UTF-8 symlink target)"),
        ):
            with self.subTest(target=target):
                found = secret_scan.inspect_blob(".config/link", target, mode="120000")
                self.assertEqual(found["status"], status)
                self.assertEqual("findings" in found, "secret" in status)
                if reason:
                    self.assertEqual(found["reason"], f".config/link {reason}")

    def test_only_checked_launcher_icons_skip_the_binary_block(self):
        icon = ".config/omasync/icons/app.png"
        png = make_png()
        self.assertEqual(
            secret_scan.inspect_blob(icon, png),
            {"status": "icon", "note": f"{icon}: unscanned binary icon"},
        )
        self.assertEqual(self.status(png, icon, "100755"), "binary")
        self.assertEqual(self.status(make_png(extra_chunks=[(b"tEXt", b"a\x00b")]), icon), "binary")
        for path in (
            ".config/app.png",
            ".config/omasync/icons/app.jpg",
            ".config/omasync/icons/deep/app.png",
            ".config/omasync/icons/../app.png",
            "x/.config/omasync/icons/app.png",
            ".config/omasync/icons/app.png\n",
        ):
            with self.subTest(path=path):
                self.assertFalse(secret_scan.is_safe_launcher_icon_path(path))
                self.assertEqual(self.status(png, path), "binary")


def chunk(kind, payload=b"", crc=None):
    crc = zlib.crc32(kind + payload) if crc is None else crc
    return len(payload).to_bytes(4, "big") + kind + payload + crc.to_bytes(4, "big")


def header(width=2, height=2):
    return width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00"


class PngIconTests(unittest.TestCase):
    SIG = secret_scan.PNG_SIGNATURE
    IHDR = chunk(b"IHDR", header())
    IDAT = chunk(b"IDAT", zlib.compress(b"\x00" * 14))
    IEND = chunk(b"IEND")

    def test_valid_icons(self):
        base = len(self.SIG + self.IHDR + chunk(b"IDAT") + self.IEND)
        largest = chunk(b"IDAT", b"\x00" * (secret_scan.MAX_ICON_BYTES - base))
        for name, data in {
            "minimal": make_png(),
            "gamma chunk": make_png(extra_chunks=[(b"gAMA", b"\x00\x00\xb1\x8f")]),
            "largest dimensions": self.SIG + chunk(b"IHDR", header(4096, 4096)) + self.IDAT + self.IEND,
            "largest file": self.SIG + self.IHDR + largest + self.IEND,
        }.items():
            with self.subTest(name):
                self.assertEqual(secret_scan.validate_png_icon(data), (True, ""))

    def test_rejected_icons(self):
        start = self.SIG + self.IHDR
        rest = self.IDAT + self.IEND
        cases = [
            ("PNG exceeds 512 KiB", self.SIG + b"\x00" * secret_scan.MAX_ICON_BYTES),
            ("Invalid PNG signature", b""),
            ("Invalid PNG signature", self.SIG),
            ("Invalid PNG signature", b"GIF89a" + b"\x00" * 64),
            ("Truncated PNG chunk", start + self.IDAT[:7]),
            ("Truncated PNG payload", start + self.IDAT[:-1]),
            ("Truncated PNG payload", start + b"\xff\xff\xff\xff" + self.IDAT[4:]),
            ("Invalid PNG chunk type", start + chunk(b"ID1T") + rest),
            ("Invalid PNG chunk CRC", start + chunk(b"IDAT", b"data", crc=0) + self.IEND),
            ("Missing PNG IHDR", self.SIG + rest),
            ("Missing PNG IHDR", self.SIG + chunk(b"IHDR", header()[:-1]) + rest),
            ("Invalid PNG IEND", start + self.IDAT + chunk(b"IEND", b"x")),
            ("Trailing or missing PNG IEND", start + self.IDAT),
            ("Trailing or missing PNG IEND", start + rest + b"extra"),
        ]
        cases += [
            ("Invalid PNG dimensions", self.SIG + chunk(b"IHDR", header(*size)) + rest)
            for size in ((0, 2), (2, 0), (4097, 2), (2, 4097))
        ]
        cases += [
            (f"Disallowed PNG metadata chunk: {kind.decode()}", start + chunk(kind, b"a\x00b") + rest)
            for kind in (b"tEXt", b"iTXt", b"zTXt", b"eXIf")
        ]
        for reason, data in cases:
            with self.subTest(reason=reason, size=len(data)):
                self.assertEqual(secret_scan.validate_png_icon(data), (False, reason))


class IncomingWarningTests(unittest.TestCase):
    def test_each_high_risk_category_is_named(self):
        for path, mode, reason in (
            (".config/link", "120000", "symlink"),
            (".config/module", "160000", "gitlink"),
            (".config/run", "100755", "executable"),
            *((path, "100644", "shell startup") for path in secret_scan.SHELL_STARTUP_PATHS),
            (".gitconfig", "100644", "Git config"),
            (".gitattributes", "100644", "Git config"),
            (".config/git/ignore", "100644", "Git config"),
            (".config/omarchy/hooks/theme-set", "100644", "hook/script"),
            (".local/bin/tool", "100644", "hook/script"),
            (".claude/settings.json", "100644", "AI-agent instruction/config"),
            (".config/app/.cursor/rules", "100644", "AI-agent instruction/config"),
            ("Work/AGENTS.md", "100644", "AI-agent instruction/config"),
            (".config/app/SKILL.md", "100644", "AI-agent instruction/config"),
            (".config/app/MCP-servers.json", "100644", "AI-agent instruction/config"),
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    secret_scan.high_risk_incoming_warnings([(path, mode)]),
                    [f"High-risk incoming path ({reason}): {path}"],
                )

    def test_ordinary_files_reasons_and_deletions(self):
        ordinary = [
            (".config/foo", "100644"),
            (".config/claude.conf", "100644"),
            (".bashrc.d", "100644"),
        ]
        self.assertEqual(secret_scan.high_risk_incoming_warnings(ordinary), [])
        self.assertEqual(
            secret_scan.high_risk_incoming_warnings(
                [
                    (".local/bin/evil\x1b\u202e", "100755", False),
                    (".bashrc", "100644", True),
                    (".config/foo", "100644", True),
                ]
            ),
            [
                "High-risk incoming path (executable, hook/script): .local/bin/evil??",
                "High-risk incoming deletion (shell startup): .bashrc",
            ],
        )

    def test_bar_layout_must_keep_the_widget(self):
        def check(layout):
            return secret_scan.check_shell_json_widget(json.dumps(layout).encode())

        for section in secret_scan.BAR_SECTIONS:
            for entry in ("braydonw.omasync", {"id": "braydonw.omasync"}):
                layout = {"bar": {"layout": {"left": None, section: ["omarchy.clock", entry]}}}
                self.assertIsNone(check(layout), layout)
        for layout in (
            {},
            {"bar": []},
            {"bar": {"layout": {"right": ["omarchy.clock"]}}},
            {"bar": {"layout": {"invented": ["braydonw.omasync"]}}},
        ):
            self.assertIn("does not include braydonw.omasync", check(layout))
        self.assertIn("unexpected structure", check(["braydonw.omasync"]))
        for broken in (b"{broken", b"\xff"):
            self.assertIn("not valid JSON", secret_scan.check_shell_json_widget(broken))
        self.assertIn("deletes", secret_scan.check_shell_json_widget(None))


class RemoteUrlTests(SandboxCase):
    def test_supported_urls_share_one_identity(self):
        for url, kind in (
            ("https://github.com/Example/Dots.git", "https"),
            ("https://www.github.com/example/dots/", "https"),
            ("https://github.com./example/dots", "https"),
            ("git@github.com:example/dots.git", "ssh"),
            ("ssh://git@github.com/example/dots.git", "ssh"),
            ("ssh://git@ssh.github.com:443/Example/Dots.git", "ssh"),
        ):
            with self.subTest(url=url):
                info = secret_scan.validate_remote_url(url)
                self.assertEqual((info["kind"], info["url"]), (kind, url))
                self.assertEqual(info["identity"], ("github.com", "example/dots"))
                self.assertEqual(info["github_slug"].lower(), "example/dots")
        other = secret_scan.validate_remote_url("git@Git.Example.com:Team/dots.git")
        self.assertEqual(other["identity"], ("git.example.com", "Team/dots"))
        self.assertEqual(other["github_slug"], "")

    def test_local_remotes_must_be_bare_repositories(self):
        bare = self.base / "bare.git"
        self.cmd("git", "init", "--bare", bare)
        link = self.base / "link.git"
        link.symlink_to(bare)
        for path in (bare, link):
            info = secret_scan.validate_remote_url(str(path))
            self.assertEqual((info["kind"], info["identity"]), ("local", ("local", str(bare))))
        work = self.base / "work"
        self.cmd("git", "init", work)
        fake = self.base / "fake"
        fake.mkdir()
        (fake / "HEAD").write_text("ref: refs/heads/main\n")
        for path in (work, work / ".git", fake, self.base / "absent"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "bare Git repository"):
                secret_scan.validate_remote_url(str(path))

    def test_other_urls_are_refused_without_showing_credentials(self):
        secret = "invented" + "pass"
        for url, reason in (
            ("", "empty"),
            (None, "empty"),
            ("-oProxyCommand=evil", "option-like"),
            ("https://example.com/a b", "Unsupported characters"),
            ("https://example.com/a\nb", "Unsupported characters"),
            ("ext::sh -c id", "Unsupported characters"),
            ("ext::sh", "remote helper"),
            ("fd::1", "remote helper"),
            ("http://github.com/example/dots.git", "Disallowed Git remote transport"),
            ("ftp://example.com/repo.git", "Disallowed Git remote transport"),
            ("git://example.com/repo.git", "Disallowed Git remote transport"),
            ("file:///tmp/repo", "Disallowed Git remote transport"),
            (f"https://user:{secret}@github.com/example/dots.git", "without embedded credentials"),
            (f"https://{secret}@github.com/example/dots.git", "without embedded credentials"),
            ("https://github.com", "without embedded credentials"),
            ("https://example.com/repo.git?ref=main", "without embedded credentials"),
            ("https://example.com/repo.git#main", "without embedded credentials"),
            (f"ssh://git:{secret}@example.com/repo.git", "Invalid SSH remote URL"),
            ("ssh://-oProxyCommand=evil/repo.git", "Invalid SSH remote URL"),
            ("ssh://git@example.com/", "Invalid SSH remote URL"),
            ("git@example.com:/absolute/repo.git", "Unsupported Git remote URL"),
            ("git@example.com:-option", "Unsupported Git remote URL"),
            ("git@-example.com:repo.git", "Unsupported Git remote URL"),
            ("relative/repo.git", "Unsupported Git remote URL"),
            ("https://example.com/team/../repo.git", "Invalid remote path"),
            ("https://github.com/example", "Invalid GitHub repository URL"),
            ("git@github.com:example/dots/extra.git", "Invalid GitHub repository URL"),
        ):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, reason) as caught:
                    secret_scan.validate_remote_url(url)
                self.assertNotIn(secret, str(caught.exception))


class GitHubVisibilityTests(unittest.TestCase):
    """gh answers first, then an anonymous curl request. Anything unclear is unknown."""

    def check(self, gh=None, curl=None):
        """Run the check with canned replies. None means the program is not installed."""
        replies = {"gh": gh, "curl": curl}
        self.calls = []

        def run(*cmd, **options):
            self.calls.append((cmd, options))
            reply = replies[cmd[0]]
            if isinstance(reply, BaseException):
                raise reply
            return SimpleNamespace(returncode=reply[0], stdout=reply[1], stderr=b"")

        def which(name):
            return None if replies[name] is None else f"/usr/bin/{name}"

        with (
            patch.object(secret_scan.shutil, "which", side_effect=which),
            patch.object(secret_scan, "run", side_effect=run),
        ):
            result = secret_scan.check_github_visibility("example/dots")
        self.assertEqual(result["slug"], "example/dots")
        self.assertTrue(result["detail"])
        return result["state"]

    def test_gh_answers_without_trusting_gh_host(self):
        with patch.dict(os.environ, {"GH_HOST": "evil.example"}):
            for reply, state in (
                (b"PUBLIC\n", "public"),
                (b"private\n", "private"),
                (b"INTERNAL\n", "internal"),
            ):
                self.assertEqual(self.check(gh=(0, reply), curl=(0, b"")), state)
                (cmd, options), *others = self.calls
                self.assertEqual(others, [])
                self.assertIn("github.com/example/dots", cmd)
                self.assertNotIn("GH_HOST", options["env"])
                self.assertTrue(options["replace_env"])

    def test_curl_is_used_when_gh_cannot_answer(self):
        private = (0, b'{"private": true}\n200')
        for gh in (
            None,
            (1, b""),
            (0, b"SOMETHING\n"),
            OSError("missing"),
            ValueError("gh output exceeded limit."),
            subprocess.TimeoutExpired("gh", 5),
        ):
            with self.subTest(gh=gh):
                self.assertEqual(self.check(gh=gh, curl=private), "private")
                cmd = self.calls[-1][0]
                self.assertEqual(cmd[cmd.index("--max-redirs") + 1], "0")
                self.assertEqual(cmd[cmd.index("--proto") + 1], "=https")
                self.assertEqual(cmd[-1], "https://api.github.com/repos/example/dots")
        self.assertEqual(self.check(curl=(0, b'{"private": false}\n200')), "public")

    def test_unclear_answers_are_unknown(self):
        for curl in (
            None,
            (28, b""),
            (0, b""),
            (0, b'{"message": "Not Found"}\n404'),
            (0, b'{"private": true}\n403'),
            (0, b"\n302"),
            (0, b"not json\n200"),
            (0, b"[]\n200"),
            (0, b'{"private": "false"}\n200'),
            OSError("missing"),
            subprocess.TimeoutExpired("curl", 7),
        ):
            with self.subTest(curl=curl):
                self.assertEqual(self.check(gh=(1, b""), curl=curl), "unknown")

    def test_invalid_identifiers_never_reach_a_program(self):
        with patch.object(secret_scan, "run") as run:
            for slug in ("", None, "example", "a/b/c", "-o/x", "example/do ts", "../x"):
                with (
                    self.subTest(slug=slug),
                    self.assertRaisesRegex(ValueError, "Invalid GitHub repository identifier"),
                ):
                    secret_scan.check_github_visibility(slug)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

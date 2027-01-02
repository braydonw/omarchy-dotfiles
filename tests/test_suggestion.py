"""Online commit suggestions: isolation, free-model selection, privacy filters, and grouping."""

import unittest

from support.sandbox import ASSERT_LINEAR, DotfilesCase


class SuggestionModelTests(DotfilesCase):
    def test_free_model_isolation_and_response(self):
        self.py("""
import json, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
def run(*cmd, **options):
    assert cmd[cmd.index("--model")+1] == "opencode/deepseek-v4.1-flash-free"
    assert "--standalone" in cmd and "--archived" in cmd
    assert cmd[-1] == s.PROMPT
    assert options["data"] == b"<<< BEGIN UNTRUSTED DIFF\\n+test\\n<<< END UNTRUSTED DIFF\\n"
    assert "+test" not in cmd
    assert set(options["env"]) == {"PATH","HOME","LANG"}
    assert options.get("replace_env") is True
    config = Path(cmd[cmd.index("/tmp/home/.config/opencode/opencode.json")-1])
    settings = json.loads(config.read_text())
    assert settings["policies"] == [{"action":"tool.use", "resource":"*", "effect":"deny"}]
    agent = settings["agents"]["subject"]
    assert agent == {"mode":"primary", "steps":1, "system":s.SYSTEM}
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=b"")
with patch.object(s,"models",return_value={s.MODEL:"Free"}), patch.object(Path,"is_file",return_value=True):
    s.run = run
    rc = 0
    for text, expected in [
        ("Use dark theme", "Use dark theme"),
        ("```\\nUse dark theme\\n```", "Use dark theme"),
        ("```gitcommit\\nUse dark theme\\n\\nExplain why.\\n```", "Use dark theme"),
        ("Use dark theme\\n\\nExtra body line.", "Use dark theme"),
        ("Update token handling", "Update token handling"),
        ('"Update users\\' defaults"', "Update users' defaults"),
    ]:
        stdout = (chr(10) + json.dumps({"type":"text","part":{"text":text}}) + chr(10)).encode()
        assert s.generate("+test") == expected

    stdout = json.dumps({"type":"error","error":{"type":"provider.free-limit","status":429,"retryAfterMs":61000}}).encode()
    try: s.generate("+test")
    except ValueError as e: assert "Retry in 2 min." in str(e)
    else: raise AssertionError("expected rate limit")

    stdout = json.dumps({
        "type":"error",
        "error":{
            "type":"provider.free-limit",
            "status":429,
            "message":"Free usage limit reached. Subscribe to OpenCode Go.",
            "response":{"body":'{"url":"https://opencode.ai?utm_medium=refusal"}'},
        },
    }).encode()
    try: s.generate("+test")
    except ValueError as e: assert "refused" in str(e).lower()
    else: raise AssertionError("expected refusal")

    for bad_delay in [True, -5, 0, "60000"]:
        stdout = json.dumps({"type":"error","error":{"status":429,"retryAfterMs":bad_delay}}).encode()
        try: s.generate("+test")
        except ValueError as e: assert "Try again later." in str(e)
        else: raise AssertionError("expected fallback rate limit hint")

    stdout = (
        "not json\\n"
        + json.dumps({"type":"text","part":{"text":"Ignored"}}) + "\\n"
        + json.dumps({"type":"error","error":{"status":404}})
    ).encode()
    try: s.generate("+test")
    except ValueError as e: assert "Model unavailable" in str(e)
    else: raise AssertionError("expected 404 error")

    stdout = json.dumps({"type":"error","error":{"status":500,"message":"raw secret trace"}}).encode()
    try: s.generate("+test")
    except ValueError as e: assert "raw secret trace" not in str(e) and "request failed" in str(e).lower()
    else: raise AssertionError("expected generic provider error")

    stdout = b"not json at all\\n"
    try: s.generate("+test")
    except ValueError as e: assert "parse" in str(e).lower()
    else: raise AssertionError("expected parse error")

    rc = 1
    stdout = b""
    try: s.generate("+test")
    except ValueError as e: assert "exited with an error" in str(e).lower()
    else: raise AssertionError("expected exit error")

    rc = 0
    for bad_text, needle in [
        ("bad" + chr(10) + "reply", "multiline"),
        ("```\\n\\nUse dark theme", "invalid"),
        ("   ", "empty"),
        ("a" * 73, "72"),
        ("Use\\x07bell", "unsupported"),
        ("Set password = hunter2", "sensitive"),
        ("Update alice@example.com", "sensitive"),
    ]:
        stdout = json.dumps({"type":"text","part":{"text":bad_text}}).encode()
        try: s.generate("+test")
        except ValueError as e: assert needle in str(e).lower(), (bad_text, str(e))
        else: raise AssertionError(f"expected failure for {bad_text!r}")

    def fail_os(*a, **kw): raise OSError("missing")
    s.run = fail_os
    try: s.generate("+test")
    except ValueError as e: assert "start opencode" in str(e).lower()
    else: raise AssertionError("expected start error")
""")

    def test_model_list_handles_cold_start(self):
        self.py("""
import json, suggestion as s
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
def response(data):
    return SimpleNamespace(returncode=0, stdout=json.dumps({"data":data}).encode(), stderr=b"")
with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep") as sleep, \
     patch.object(s,"run",side_effect=[response([]),response(["sample"])]) as run, \
     patch.object(s,"free_models",return_value={"opencode/sample":"Sample"}) as free:
    assert s.models()=={"opencode/sample":"Sample"}
    free.assert_called_once_with(["sample"])
    assert run.call_count==2
    assert sleep.call_count==1
    assert all(call.args[-1]=="/api/model" for call in run.call_args_list)

with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep") as sleep, \
     patch.object(s,"run",return_value=response([])) as run:
    try: s.models()
    except ValueError as e: assert "did not load" in str(e).lower()
    else: raise AssertionError("expected catalog startup failure")
    assert run.call_count == len(s.CATALOG_DELAYS)
    assert sleep.call_count == len(s.CATALOG_DELAYS) - 1

paid = [{"id":"paid","modelID":"paid","providerID":"opencode","type":"chat","name":"Paid",
         "enabled":True,"status":"active","cost":[{"input":1,"output":1,"cache":{"read":0,"write":0}}]}]
with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep"), \
     patch.object(s,"run",return_value=response(paid)):
    try: s.models()
    except ValueError as e: assert "no free opencode models" in str(e).lower()
    else: raise AssertionError("expected no free models error")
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

    def test_model_list_separates_startup_failures_from_an_empty_free_catalog(self):
        self.py("""
import json, subprocess, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

def failure(reply, installed=True):
    with patch.object(Path, "is_file", return_value=installed), patch.object(s.time, "sleep") as sleep, \\
         patch.object(s, "run", side_effect=reply) as run:
        try:
            s.models()
        except ValueError as exc:
            return str(exc), run.call_count
    raise AssertionError("expected a failure")

def reply(payload):
    return lambda *a, **kw: SimpleNamespace(returncode=0, stdout=payload, stderr=b"")

def broken(error):
    def run(*a, **kw):
        raise error
    return run

assert failure(reply(b""), installed=False) == ("Install OpenCode to generate commit messages.", 0)
unreadable = "Unable to read the free model list from OpenCode."
for bad in (reply(b"not json"), reply(b"[]"), reply(b'{"data": {}}'), broken(OSError("missing")),
            broken(ValueError("exited with 1")), broken(subprocess.TimeoutExpired("opencode", 5))):
    assert failure(bad) == (unreadable, 1)
# An empty catalog is retried while providers load; one without free models is a final answer.
message, calls = failure(reply(b'{"data": []}'))
assert "did not load" in message and calls == len(s.CATALOG_DELAYS), (message, calls)
message, calls = failure(reply(b'{"data": ["junk", {"id": "paid"}]}'))
assert message == "No free OpenCode models available." and calls == 1, (message, calls)
""")

    def test_generation_timeout_and_oversized_output_are_explained(self):
        self.py("""
import subprocess, suggestion as s
from pathlib import Path
from unittest.mock import patch

def failure(error, grouping):
    with patch.object(s, "models", return_value={s.MODEL: "Free"}), \\
         patch.object(Path, "is_file", return_value=True), patch.object(s, "run", side_effect=error):
        try:
            s.generate_groups("diff", [".config/a", ".config/b"]) if grouping else s.generate("+a")
        except ValueError as exc:
            assert exc.__suppress_context__, "the command line must stay out of the error"
            return str(exc)
    raise AssertionError("expected a failure")

timeout = subprocess.TimeoutExpired(["bwrap"], 45)
assert failure(timeout, False) == "Generation timed out. Enter a message or leave it blank."
assert failure(timeout, True) == "Grouping timed out. Select fewer files or pick manually."
big = ValueError("bwrap output exceeded limit.")
assert failure(big, False) == "Unable to start OpenCode. Enter a message or leave it blank."
assert failure(big, True) == "OpenCode output too large. Pick files manually."
assert failure(OSError("missing"), True) == "Unable to start OpenCode. Pick files manually."
""")

    def test_subjects_are_unwrapped_and_validated(self):
        self.py("""
import suggestion as s
for raw, subject in (
    ("```Use dark theme```", "Use dark theme"),
    ("``` Use dark theme ```", "Use dark theme"),
    ("```text\\r\\nUse dark theme\\r\\n```", "Use dark theme"),
    ("`Use dark theme`", "Use dark theme"),
    ("\\"'Use dark theme'\\"", "Use dark theme"),
    ("  Use dark theme \\n", "Use dark theme"),
    ("x" * 72, "x" * 72),
):
    assert s._clean_subject(raw) == subject, (raw, s._clean_subject(raw))
for raw, reason in (
    ("``````", "invalid"),
    ("```   ```", "empty"),
    ("``", "empty"),
    ("```Use dark theme", "invalid"),
    ("one\\ntwo", "multiline"),
    ("Ab1" * 22, "sensitive"),
):
    try:
        s._clean_subject(raw)
    except ValueError as exc:
        assert reason in str(exc), (raw, str(exc))
    else:
        raise AssertionError(f"expected {raw!r} to be rejected")
""")

    def test_chosen_model_round_trip_keeps_other_settings(self):
        path = self.write(
            ".config/omasync/local.toml",
            '# My notes\nversion = 1\n\n[machine]\nprofile = "laptop"\n\n[checkpoints]\nsample = true\n',
        )
        original = path.read_text()
        self.py("""
import suggestion as s
s.models = lambda: {s.MODEL: "Default", "opencode/sample": "Sample"}
assert s.chosen_model() == s.MODEL
assert s.set_model("opencode/sample") == {"model": "opencode/sample"}
assert s.chosen_model() == "opencode/sample"
text = s.LOCAL.read_text()
assert 'model = "opencode/sample"' in text and "sample = true" in text and "# My notes" in text, text
s.set_model("opencode/sample")
assert s.LOCAL.read_text() == text
try:
    s.set_model("opencode/other")
except ValueError as exc:
    assert str(exc) == "Select an available free OpenCode model."
else:
    raise AssertionError("expected an unavailable model to be refused")
assert s.chosen_model() == "opencode/sample"
# The default model is never written down, so a later default applies.
assert s.set_model(s.MODEL) == {"model": s.MODEL}
assert s.chosen_model() == s.MODEL
""")
        self.assertEqual(path.read_text(), original)


class SuggestionPrivacyTests(DotfilesCase):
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

    def test_suggestion_inter_hunk_privacy_and_secret_scanning(self):
        self.write(".config/foo", "alpha\nunchanged-between-hunks\nbeta\n")
        self.cli("checkpoint", "baseline")
        long_path = (
            ".config/omarchy/themes/catppuccin-mocha-lavender/"
            "backgrounds/custom-wallpaper-configuration/settings.conf"
        )
        self.write(
            long_path,
            "exec = /home/alice/config/omarchy/themes/catppuccin-mocha/backgrounds/wallpaper-preset\n"
            "token\n"
            "ok\n",
        )
        self.cli("add", long_path)
        self.write(".config/foo", "alpha-new\nunchanged-between-hunks\nbeta-new\n")
        self.py(f"""
import repository, suggestion
repo = repository.Repo()
repo.git("config", "--local", "diff.interHunkContext", "10")
suggestion.generate = lambda diff: diff
diff = suggestion.suggest(repo, [".config/foo"])
assert "+alpha-new" in diff and "+beta-new" in diff
assert "unchanged-between-hunks" not in diff

long_diff = suggestion.suggest(repo, [{long_path!r}])
assert "wallpaper-preset" in long_diff
assert "+token" in long_diff
""")
        for secret_line in [
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90",
            "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA7v8/9x+2kLmN3pQrStUvWxYz==",
            "token example-secret-value",
            "email = alice@example.com",
        ]:
            self.write(".config/foo", secret_line + "\n")
            self.assertIn("sensitive", self.cli("suggest", ".config/foo", fail=True)["failure"])

    def test_online_suggestion_rejects_deleted_gitlab_token_and_passes_no_replace(self):
        # Commit a file with a synthetic GitLab token (including after an embedded CR) using --allow-secrets,
        # then remove those lines and confirm neither reaches OpenCode.
        gitlab_tok = "glpat-" + "AbCdEf1234567890_xyz"
        (self.home / ".config/notes").write_bytes(f"prefix\rold = {gitlab_tok}\nkeep = 1\n".encode())
        self.cli("add", "--allow-secrets", ".config/notes")
        self.cli("checkpoint", "--allow-secrets", "Seed token")
        self.write(".config/notes", "keep = 1\n")
        self.py("""
import repository, suggestion
from unittest.mock import patch

repo = repository.Repo()
calls = []
real_git = repo.git
def spy_git(*args, **kw):
    if args and args[0] == "diff":
        calls.append((args, kw.get("no_replace")))
    return real_git(*args, **kw)

with patch.object(repo, "git", side_effect=spy_git), \
     patch.object(suggestion, "generate", side_effect=AssertionError("must not call generate")):
    try:
        suggestion.suggest(repo, [".config/notes"])
    except ValueError as e:
        assert "sensitive" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected deleted GitLab token after CR to be blocked from online suggestion")
assert len(calls) >= 2 and all(nr is True for _, nr in calls), calls
# Both diff --cached calls must bind the exact local_head OID.
head = real_git("rev-parse", "--verify", "HEAD")
assert all(head in args for args, _ in calls), calls

# Direct check on changed_lines() preserving embedded carriage returns and unicode line separators.
tok = "glpat" + "-AbCdEf1234567890_xyz"
lines = suggestion.changed_lines(f"diff --git a/x b/x\\n@@ -1 +1 @@\\n-safe\\r{tok}\\u2028more\\n+ok\\n")
assert any(tok in ln for ln in lines), lines
""")

    def test_suggestion_blocks_a_deleted_password_only_url(self):
        self.write(".config/cache.conf", "url = redis://:password-value@localhost:6379\nkeep = 1\n")
        self.cli("add", "--allow-secrets", ".config/cache.conf")
        self.cli("checkpoint", "--allow-secrets", "Seed redis url")
        # Delete the line -> online suggestion still blocks it without calling generate().
        self.write(".config/cache.conf", "keep = 1\n")
        self.py("""
import repository, suggestion
from unittest.mock import patch

repo = repository.Repo()
with patch.object(suggestion, "generate", side_effect=AssertionError("must not call generate")):
    try:
        suggestion.suggest(repo, [".config/cache.conf"])
    except ValueError as e:
        assert "sensitive" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected deleted password-only redis URL to be blocked from suggestion")
""")

    def test_suggestion_blocks_a_metadata_deletion(self):
        self.write(".dotfiles/legacy", "metadata\n")
        self.git("add", "-f", ".dotfiles/legacy")
        self.git("commit", "-m", "Track metadata")
        self.git("rm", "--cached", ".dotfiles/legacy")
        self.py("""
import repository, suggestion
from unittest.mock import patch
with patch.object(suggestion, "generate") as generate:
    try:
        suggestion.suggest(repository.Repo(), [".dotfiles/legacy"])
    except ValueError as error:
        assert "sensitive" in str(error).lower()
    else:
        raise AssertionError("expected refusal")
assert not generate.called
""")

    def test_suggestions_work_before_the_first_checkpoint(self):
        fresh = self.base / "fresh.git"
        self.cmd("git", "init", "--bare", "-b", "main", fresh)
        self.write(".config/omasync/local.toml", f'version = 1\n[repository]\npath = "{fresh}"\n')
        self.write(".config/bar", "two\n")
        self.cli("add", ".config/foo", ".config/bar")
        self.py("""
import json, repository, suggestion as s
repo = repository.Repo()
assert repo.head_oid() == ""
s.generate = lambda diff: diff
diff = s.suggest(repo, [".config/foo"])
assert "new file mode 100644" in diff and "+one" in diff and "+two" not in diff, diff

def respond(payload, **options):
    assert "[1] .config/foo (A, +1/-0)" in payload and "+two" in payload, payload
    return json.dumps({"groups": [{"subject": "Track configs", "files": [1, 2]}]}), s.MODEL
s._run_opencode = respond
out = s.suggest_groups(repo, [".config/foo", ".config/bar"])
assert out["groups"] == [{"subject": "Track configs", "files": [".config/foo", ".config/bar"]}], out
assert out["not_sent"] == [] and set(out["digests"]) == {".config/foo", ".config/bar"}
""")

    def test_large_selection_is_refused_before_anything_is_sent(self):
        self.write(".config/foo", "".join(f"setting-{n} = on\n" for n in range(2000)))
        self.py("""
import repository, suggestion as s
s._run_opencode = None
try:
    s.suggest(repository.Repo(), [".config/foo"])
except ValueError as exc:
    assert str(exc) == "Select fewer changes for a suggestion."
else:
    raise AssertionError("expected refusal")
""")


class GroupedSuggestionTests(DotfilesCase):
    def test_suggest_groups_isolation_budget_validation_and_hints(self):
        self.write(".config/hypr/bindings.lua", 'bind("SUPER", "B", "exec", "browser")\n')
        self.write(".config/waybar/style.css", "window { margin: 8px; }\n")
        self.write(".config/nvim/init.lua", "vim.opt.number = true\n")
        self.write(".config/app/notes.conf", "clean = true\n")
        self.write(".config/app/partial.conf", "base\n")
        self.cli(
            "add",
            ".config/hypr/bindings.lua",
            ".config/waybar/style.css",
            ".config/nvim/init.lua",
            ".config/app/notes.conf",
            ".config/app/partial.conf",
        )
        self.cli("checkpoint", "Baseline for grouped suggestions")

        # Create clean changes + sensitive diff + binary file + private filename + partial staged file.
        self.write(".config/hypr/bindings.lua", 'bind("SUPER", "F", "exec", "focus-toggle")\n')
        self.write(".config/waybar/style.css", "window { margin: 4px; }\n")
        self.write(".config/nvim/init.lua", "vim.opt.number = false\n")
        self.write(".config/app/notes.conf", 'token = "ghp_1234567890abcdefghij1234567890abcdef"\n')
        self.write(".config/app/partial.conf", "v1\n")
        self.cli("stage", ".config/app/partial.conf")
        self.write(".config/app/partial.conf", "v2\n")
        (self.home / ".config/app/icon.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
        self.git("add", "-f", "--", ".config/app/icon.bin")
        self.write(".config/app/.env", "APP_MODE=demo\n")
        self.git("add", "-f", "--", ".config/app/.env")

        # Dry-run preview and flag misuse guard.
        dry = self.cli(
            "suggest",
            "--groups",
            "--dry-run",
            "--",
            ".config/hypr/bindings.lua",
            ".config/nvim/init.lua",
        )
        self.assertEqual(
            dry["preview"],
            ["suggest", "--groups", ".config/hypr/bindings.lua", ".config/nvim/init.lua"],
        )
        self.assertIn("--groups", self.cli("status", "--groups", fail=True)["failure"])
        self.assertIn("--groups", self.cli("plugins", "list", "--groups", fail=True)["failure"])
        self.assertIn(
            "at least two",
            self.cli("suggest", "--groups", "--", ".config/hypr/bindings.lua", fail=True)["failure"],
        )

        # Full backend test: bwrap isolation, exclusion of sensitive/binary/partial files, ID mapping,
        # ungrouped fallback, bad subject blanking, strict error rejection, and non-DeepSeek hints.
        self.py("""
import json, subprocess, repository, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

repo = repository.Repo()
all_paths = [
    ".config/hypr/bindings.lua",
    ".config/waybar/style.css",
    ".config/nvim/init.lua",
    ".config/app/notes.conf",
    ".config/app/partial.conf",
    ".config/app/icon.bin",
    ".config/app/.env",
]

captured = {}
def fake_run(*cmd, **options):
    captured["cmd"] = cmd
    captured["data"] = options["data"].decode()
    assert "--unshare-all" in cmd and "--share-net" in cmd
    agent = cmd[cmd.index("--agent") + 1]
    assert agent in ("group", "subject"), agent
    assert cmd[-1] == (s.GROUP_PROMPT if agent == "group" else s.PROMPT)
    assert options.get("replace_env") is True
    assert set(options["env"]) == {"PATH", "HOME", "LANG"}
    cfg_path = Path(cmd[cmd.index("/tmp/home/.config/opencode/opencode.json") - 1])
    cfg_data = json.loads(cfg_path.read_text())
    assert cfg_data["policies"] == [{"action": "tool.use", "resource": "*", "effect": "deny"}]
    expected_sys = s.GROUP_SYSTEM if agent == "group" else s.SYSTEM
    assert cfg_data["agents"][agent] == {"mode": "primary", "steps": 1, "system": expected_sys}
    # Excluded paths/secrets must never appear in the online payload.
    for forbidden in ("notes.conf", "ghp_1234567890", "partial.conf", "icon.bin", ".env"):
        assert forbidden not in captured["data"], f"leaked {forbidden}"
    if captured.get("timeout"):
        raise subprocess.TimeoutExpired(cmd, 45)
    return SimpleNamespace(returncode=captured.get("rc", 0), stdout=captured["stdout"], stderr=b"")

models_map = {
    s.MODEL: "DeepSeek V4.1 Flash Free",
    "opencode/nemotron-3.5-lightning-free": "Nemotron 3.5 Lightning Free",
}
with patch.object(s, "models", return_value=models_map), patch.object(Path, "is_file", return_value=True):
    s.run = fake_run

    # Valid grouped response with fenced JSON, one overlong subject (blanked), and one omitted file (Ungrouped).
    resp = {"groups": [
        {"subject": "Update Hyprland focus binding", "files": [1]},
        {"subject": "x" * 90, "files": [2]},
    ]}
    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "```json\\n" + json.dumps(resp) + "\\n```"}}).encode()
    out = s.suggest_groups(repo, all_paths)
    assert out["model"] == s.MODEL
    assert len(out["groups"]) == 3
    assert out["groups"][0] == {"subject": "Update Hyprland focus binding", "files": [".config/hypr/bindings.lua"]}
    assert out["groups"][1] == {"subject": "", "files": [".config/waybar/style.css"]}
    assert out["groups"][2] == {"subject": "", "files": [".config/nvim/init.lua"], "ungrouped": True}
    ns = {item["path"]: item["reason"] for item in out["not_sent"]}
    assert ns == {
        ".config/app/notes.conf": "sensitive",
        ".config/app/partial.conf": "partial",
        ".config/app/icon.bin": "binary",
        ".config/app/.env": "sensitive",
    }
    assert set(out["digests"]) == {
        ".config/hypr/bindings.lua",
        ".config/waybar/style.css",
        ".config/nvim/init.lua",
    }

    # Reject invalid JSON, duplicate IDs, unknown IDs, and bool IDs.
    for bad_text in [
        "not json",
        json.dumps({"groups": []}),
        json.dumps({"groups": [{"subject": "Dup", "files": [1, 1]}]}),
        json.dumps({"groups": [{"subject": "Bad", "files": [99]}]}),
        json.dumps({"groups": [{"subject": "Bool", "files": [True]}]}),
    ]:
        captured["stdout"] = json.dumps({"type": "text", "part": {"text": bad_text}}).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert "Pick files manually." in str(exc)
            assert "DeepSeek" not in str(exc)
        else:
            raise AssertionError(f"Expected rejection for {bad_text}")

    # Non-DeepSeek model failure includes the friendly Settings model name and recommends DeepSeek V4.1 Flash.
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        captured["timeout"] = True
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert (
                str(exc)
                == "Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected timeout error")
        captured["timeout"] = False

        captured["stdout"] = json.dumps({"type": "text", "part": {"text": "{bad"}}).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected invalid JSON hint")

        captured["stdout"] = json.dumps(
            {"type": "error", "error": {"status": 429, "retryAfterMs": 120000, "message": "limit"}}
        ).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert (
                str(exc)
                == "OpenCode rate limit with Nemotron 3.5 Lightning Free. Retry in 2 min. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected rate-limit hint with friendly model name and retry interval")

    # Only 1 eligible file after excluding binary/sensitive uses grouped error/subject rules (blanking bad subjects).
    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "Update Hyprland focus binding"}}).encode()
    one = s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
    assert one["groups"] == [{"subject": "Update Hyprland focus binding", "files": [".config/hypr/bindings.lua"]}]
    assert one["not_sent"] == [{"path": ".config/app/icon.bin", "reason": "binary"}]

    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "x" * 90}}).encode()
    one_blank = s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
    assert one_blank["groups"] == [{"subject": "", "files": [".config/hypr/bindings.lua"]}]

    # All files excluded raises clear error without calling OpenCode.
    try:
        s.suggest_groups(repo, [".config/app/icon.bin", ".config/app/.env"])
    except ValueError as exc:
        assert "No eligible files" in str(exc)
    else:
        raise AssertionError("Expected error when no eligible files remain")

    # Water-filling 24 KiB budget keeps small diffs intact and truncates large diffs within cap.
    small_item = {"path": ".config/small.conf", "status": "M", "diff": "@@ -1 +1 @@\\n+tiny = 1\\n"}
    huge_lines = "\\n".join(f"+line_{i} = {'x' * 60}" for i in range(500))
    big_items = [
        {"path": f".config/big-{n}.conf", "status": "M", "diff": f"@@ -1 +1 @@\\n{huge_lines}\\n"}
        for n in range(4)
    ]
    packed = s._build_group_payload([small_item, *big_items])
    assert len(packed.encode("utf-8")) <= s.MAX_DIFF_BYTES
    assert "+tiny = 1" in packed
    assert "... [truncated]" in packed

    # Over MAX_GROUP_FILES is rejected clearly.
    too_many = [{"path": f".config/f{i}", "status": "M", "diff": "@@ -1 +1 @@\\n+x\\n"} for i in range(s.MAX_GROUP_FILES + 1)]
    try:
        s._build_group_payload(too_many)
    except ValueError as exc:
        assert str(s.MAX_GROUP_FILES) in str(exc)
    else:
        raise AssertionError("Expected max files error")

    # Deeply nested JSON triggers RecursionError -> caught cleanly with hint.
    deep_json = "[" * 2000 + "]" * 2000
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        try:
            s._parse_group_response(deep_json, [".config/a", ".config/b"], "opencode/nemotron-3.5-lightning-free")
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected invalid JSON error on deep nesting")

    # Missing model from catalog & single-file fallback failure still recommend DeepSeek.
    with patch.object(s, "chosen_model", return_value="opencode/removed-free-model"):
        try:
            s.generate_groups("payload", [".config/a", ".config/b"])
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected missing model hint")
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        captured["timeout"] = True
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
        except ValueError as exc:
            assert (
                str(exc)
                == "Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected single-file fallback grouped timeout hint")
        captured["timeout"] = False

    # Typechange diff with two diff --git headers resets in_hunk and counts accurately.
    tc_diff = (
        "diff --git a/.config/link b/.config/link\\n"
        "deleted file mode 120000\\n"
        "--- a/.config/link\\n+++ /dev/null\\n"
        "@@ -1 +0,0 @@\\n-target\\n"
        "diff --git a/.config/link b/.config/link\\n"
        "new file mode 100644\\n"
        "--- /dev/null\\n+++ b/.config/link\\n"
        "@@ -0,0 +1,2 @@\\n+line1\\n+line2\\n"
    )
    packed_tc = s._build_group_payload([
        {"path": ".config/link", "status": "T", "diff": tc_diff},
        {"path": ".config/other", "status": "M", "diff": "@@ -1 +1 @@\\n+ok\\n"},
    ])
    assert "[1] .config/link (T, +2/-1)" in packed_tc
    assert "--- /dev/null" not in packed_tc and "+++ b/.config/link" not in packed_tc
""")

    def test_suggest_groups_df_conflict_rename_privacy_and_deleted_digest(self):
        # Baseline: a folder with a secret-like file, a file to be replaced by a folder, a private .npmrc, and a file to delete.
        self.write(".config/df-dir/token", "mfa-recovery zebra-quartz-77\n")
        self.write(".config/df-file", "original file\n")
        self.write(".config/stay.conf", "v1\n")
        self.write(".config/remove-me.conf", "bye\n")
        self.write(".npmrc", "registry=https://example.invalid\n")
        self.git(
            "add",
            "-f",
            "--",
            ".config/df-dir/token",
            ".config/df-file",
            ".config/stay.conf",
            ".config/remove-me.conf",
            ".npmrc",
        )
        self.git("commit", "-qm", "Baseline for D/F and rename tests")

        # replace folder df-dir with file df-dir (git add -N); selecting only df-dir and stay must fail closed.
        (self.home / ".config/df-dir/token").unlink()
        (self.home / ".config/df-dir").rmdir()
        self.write(".config/df-dir", "new file\n")
        self.git("add", "-N", "--", ".config/df-dir")
        self.write(".config/stay.conf", "v2-updated\n")
        self.py("""
import repository, suggestion as s
repo = repository.Repo()
try:
    repo.group_candidates([".config/df-dir", ".config/stay.conf"])
except ValueError as exc:
    assert "conflict" in str(exc).lower() or "changed" in str(exc).lower()
else:
    raise AssertionError("Expected D/F conflict to fail closed instead of leaking df-dir/token")
""")
        # Restore df-dir cleanly.
        (self.home / ".config/df-dir").unlink()
        self.git("reset", "-q", "--", ".config/df-dir", ".config/df-dir/token")
        self.git("checkout", "--", ".config/df-dir/token")

        # delete file df-file and add binary df-file/big.bin -> big.bin must NEVER leak under df-file.
        (self.home / ".config/df-file").unlink()
        (self.home / ".config/df-file/big.bin").parent.mkdir(parents=True, exist_ok=True)
        (self.home / ".config/df-file/big.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00secret-payload")
        self.git("add", "-f", "--", ".config/df-file/big.bin")

        # rename from private .npmrc -> npm-settings must be excluded as sensitive.
        self.git("mv", ".npmrc", ".config/npm-settings")

        # unstaged deletion ( D) must have identical "deleted" digest in suggest_groups and preview_checkpoint.
        (self.home / ".config/remove-me.conf").unlink()

        self.py("""
import json, repository, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

repo = repository.Repo()
captured = {}
def fake_run(*cmd, **options):
    captured["data"] = options["data"].decode()
    for forbidden in ("big.bin", "secret-payload", "npmrc", "npm-settings", "registry="):
        assert forbidden not in captured["data"], f"leaked {forbidden}"
    resp = {"groups": [{"subject": "Clean up configs", "files": [1, 2, 3]}]}
    return SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"type": "text", "part": {"text": json.dumps(resp)}}).encode(),
        stderr=b"",
    )

with patch.object(s, "models", return_value={s.MODEL: "Free"}), patch.object(Path, "is_file", return_value=True):
    s.run = fake_run
    out = s.suggest_groups(
        repo,
        [".config/df-file", ".config/df-file/big.bin", ".config/npm-settings", ".config/remove-me.conf", ".config/stay.conf"],
    )
    ns = {item["path"]: item["reason"] for item in out["not_sent"]}
    assert ns[".config/df-file/big.bin"] == "binary"
    assert ns[".config/npm-settings"] == "sensitive"
    assert out["not_sent_count"] == 2
    assert out["digests"][".config/remove-me.conf"] == "deleted"

    prev = repo.preview_checkpoint([".config/remove-me.conf"], "Remove old file", action="checkpoint-files")
    assert prev["file_oids"][".config/remove-me.conf"] == "deleted"
""")

    def test_suggest_groups_security_hardening_tilde_midscan_deleted_oversized_quotes_and_renames(self):
        # Baseline setup: literal ~/example vs example, oversized tracked file, .npmrc, quote/backslash files, clean files.
        self.write("~/example", "literal-tilde-v1\n")
        self.write("example", "home-example-v1\n")
        self.write(".config/big-old.txt", ("a" * 100 + "\n") * 22000)  # > 2 MiB
        self.write(".npmrc", "registry=https://example.invalid\n")
        self.write('.config/quote"file.conf', "q1\n")
        self.write(".config/back\\slash.conf", "b1\n")
        self.write(".config/clean1.conf", "c1\n")
        self.write(".config/clean2.conf", "c2\n")
        self.write(".config/longline.conf", "short\n")
        self.git(
            "add",
            "-f",
            "--",
            "~/example",
            "example",
            ".config/big-old.txt",
            ".npmrc",
            '.config/quote"file.conf',
            ".config/back\\slash.conf",
            ".config/clean1.conf",
            ".config/clean2.conf",
            ".config/longline.conf",
        )
        self.git("commit", "-m", "Hardening baseline")

        # Literal ~/example must NEVER alias to example during grouping or commit_files.
        self.write("~/example", "literal-tilde-v2 edited\n")
        self.write("example", "home-example-SECRET-UNSELECTED\n")
        self.write(".config/clean1.conf", "c1-v2\n")
        self.write(".config/clean2.conf", "c2-v2\n")
        # Deleted oversized tracked file must be excluded into not_sent (binary), never sent.
        (self.home / ".config/big-old.txt").unlink()
        # Credential-shaped filename (GitLab token detector) must be excluded.
        gl_path = ".config/glpat-1234567890abcdefghij.conf"
        self.write(gl_path, "harmless = true\n")
        self.git("add", "-f", "--", gl_path)
        # With status.renames=false, renaming .npmrc -> .config/renamed-settings must still exclude destination.
        self.git("config", "status.renames", "false")
        self.git("mv", ".npmrc", ".config/renamed-settings")
        # Quotes and backslashes in filenames must group cleanly.
        self.write('.config/quote"file.conf', "q2 edited\n")
        self.write(".config/back\\slash.conf", "b2 edited\n")
        # Very long single line must be excluded before any regex runs on it.
        self.write(".config/longline.conf", "a" * 16000 + "\n")
        # Binary file alongside clean1/clean2 to trigger safe-index rebuild.
        (self.home / ".config/bin.dat").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00bin")
        self.git("add", "-f", "--", ".config/bin.dat")

        self.py("""
import repository, suggestion as s
from pathlib import Path
from unittest.mock import patch

repo = repository.Repo()
# Mutate clean1.conf right after read_blobs returns while bin.dat is excluded.
orig_read_blobs = repo.read_blobs
mutated = {"done": False}
def wrapped_read_blobs(oids):
    res = orig_read_blobs(oids)
    if not mutated["done"]:
        mutated["done"] = True
        (repository.HOME / ".config/clean1.conf").write_text("MUTATED-AFTER-SCAN\\n")
    return res

with patch.object(repo, "read_blobs", side_effect=wrapped_read_blobs):
    res = repo.group_candidates(
        [
            "~/example",
            ".config/clean1.conf",
            ".config/clean2.conf",
            ".config/big-old.txt",
            ".config/glpat-1234567890abcdefghij.conf",
            ".config/renamed-settings",
            '.config/quote"file.conf',
            ".config/back\\\\slash.conf",
            ".config/longline.conf",
            ".config/bin.dat",
        ],
        is_sensitive_path=lambda p: s._is_sensitive_path(repo, p),
    )

# ~/example sent literal-tilde-v2, never home-example-SECRET-UNSELECTED.
by_path = {c["path"]: c for c in res["candidates"]}
assert "~/example" in by_path
assert "literal-tilde-v2" in by_path["~/example"]["diff"]
assert "home-example-SECRET-UNSELECTED" not in by_path["~/example"]["diff"]
# clean1 diff must still reflect scanned c1-v2, NEVER MUTATED-AFTER-SCAN.
assert "c1-v2" in by_path[".config/clean1.conf"]["diff"]
assert "MUTATED-AFTER-SCAN" not in by_path[".config/clean1.conf"]["diff"]
# quoted and backslash paths parsed cleanly.
assert "q2" in by_path['.config/quote"file.conf']["diff"]
assert "b2" in by_path[".config/back\\\\slash.conf"]["diff"]
# H3, H4, M1 exclusions in not_sent.
ns = {item["path"]: item["reason"] for item in res["not_sent"]}
assert ns[".config/big-old.txt"] == "binary", ns
assert ns[".config/glpat-1234567890abcdefghij.conf"] == "sensitive", ns
assert ns[".config/renamed-settings"] == "sensitive", ns
assert ns[".config/bin.dat"] == "binary", ns
# long single-line diff excluded by _diff_issue on length alone, without scanning it.
with (
    patch.object(s.secret_scan, "scan_text_bytes", side_effect=AssertionError("scanned a long line")),
    patch.object(s, "DIFF_SECRET") as diff_secret,
    patch.object(s, "HIGH_ENTROPY") as high_entropy,
):
    assert s._diff_issue(by_path[".config/longline.conf"]["diff"]) == "binary"
    assert s._diff_issue("@@ -1 +1 @@\\n+" + "a" * 16000 + "\\n") == "binary"
    assert not diff_secret.mock_calls and not high_entropy.mock_calls
# ordinary suggest() also rejects credential-shaped filename.
try:
    s.suggest(repo, [".config/glpat-1234567890abcdefghij.conf"])
except ValueError as exc:
    assert "Sensitive path" in str(exc)
else:
    raise AssertionError("Expected suggest() to reject credential-shaped filename")
""")

    def test_suggest_groups_ignores_empty_sensitive_blobs_and_blocks_copies_of_private_files(self):
        self.write(".env", "")
        self.write(".config/empty-clean.conf", "was-nonempty\n")
        self.write(
            ".config/unchanged/.npmrc",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\n",
        )
        self.write(
            ".config/plain-dup.conf",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\n",
        )
        self.write(".config/df-parent", "old-parent\n")
        self.git(
            "add",
            "-f",
            "--",
            ".env",
            ".config/empty-clean.conf",
            ".config/unchanged/.npmrc",
            ".config/plain-dup.conf",
            ".config/df-parent",
        )
        self.git("commit", "-m", "Baseline")

        self.git("config", "status.renames", "false")
        self.git("config", "diff.renameLimit", "1")
        self.write(".config/empty-clean.conf", "")
        self.write(".config/new-empty.conf", "")
        self.git("add", "-f", "--", ".config/new-empty.conf")
        (self.home / ".config/plain-dup.conf").unlink()
        self.write(
            ".config/copied-settings.conf",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\nline5=tweak\n",
        )
        self.git("add", "-N", "--", ".config/copied-settings.conf")
        # D/F with quoted child: delete .config/df-parent and add .config/df-parent/child"q.conf.
        (self.home / ".config/df-parent").unlink()
        self.write('.config/df-parent/child"q.conf', "child-content\n")
        self.git("add", "-f", "--", '.config/df-parent/child"q.conf')

        self.py(
            ASSERT_LINEAR
            + """
import repository, suggestion as s

repo = repository.Repo()
res = repo.group_candidates(
    [
        ".config/empty-clean.conf",
        ".config/new-empty.conf",
        ".config/plain-dup.conf",
        ".config/copied-settings.conf",
        ".config/df-parent",
        '.config/df-parent/child"q.conf',
    ],
    is_sensitive_path=lambda p: s._is_sensitive_path(repo, p),
)
by_path = {c["path"]: c for c in res["candidates"]}
ns = {item["path"]: item["reason"] for item in res["not_sent"]}
# Empty .env in HEAD must not mark modified OR newly added empty files sensitive (--no-rename-empty).
assert ".config/empty-clean.conf" in by_path, (by_path.keys(), ns)
assert ".config/new-empty.conf" in by_path, (by_path.keys(), ns)
# Deleted plain-dup.conf whose HEAD blob matched .npmrc is excluded as sensitive.
assert ns.get(".config/plain-dup.conf") == "sensitive", ns
# Modified copy of unchanged sensitive .config/unchanged/.npmrc must be excluded as sensitive.
assert ns.get(".config/copied-settings.conf") == "sensitive", ns
# D/F deleted parent + quoted child diffs must stay strictly separated.
assert "old-parent" in by_path[".config/df-parent"]["diff"]
assert "child-content" not in by_path[".config/df-parent"]["diff"]
assert "child-content" in by_path['.config/df-parent/child"q.conf']["diff"]
assert "old-parent" not in by_path['.config/df-parent/child"q.conf']["diff"]

# Ordinary suggest() also blocks modified copy AND deleted sensitive-OID copy.
for blocked_path in (".config/copied-settings.conf", ".config/plain-dup.conf"):
    try:
        s.suggest(repo, [blocked_path])
    except ValueError as exc:
        assert "Sensitive path" in str(exc), (blocked_path, exc)
    else:
        raise AssertionError(f"Expected suggest() to reject {blocked_path}")

# Long URL userinfo (>300 chars) and Unicode email domains detected; long runs of spaces are linear-time.
long_url_diff = "@@ -1 +1 @@\\n+https://" + ("u" * 300) + ":pass@example.invalid/repo\\n"
assert s._diff_issue(long_url_diff) == "sensitive"
idn_email_diff = "@@ -1 +1 @@\\n+contact = user@münchen.de\\n"
assert s._diff_issue(idn_email_diff) == "sensitive"
def spaces_diff(width):
    return "@@ -1 +1 @@\\n" + "\\n".join("+token" + " " * width for _ in range(20)) + "\\n"
assert s._diff_issue(spaces_diff(4085)) is None
assert_linear(s._diff_issue, spaces_diff, 256)

# Default model whose friendly name contains DeepSeek V4.1 Flash still gets Pick files manually.
hint = s._group_error_hint("Grouping failed with DeepSeek V4.1 Flash 1214 Free.", s.MODEL)
assert hint.endswith("Pick files manually."), hint
"""
        )


if __name__ == "__main__":
    unittest.main()

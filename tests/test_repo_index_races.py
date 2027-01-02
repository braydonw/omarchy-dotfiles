"""Races between reviewed Omasync operations and other processes that edit files, refs, or the index."""

import os
import subprocess
import time
import unittest

from support.sandbox import DotfilesCase


class CheckpointRaceTests(DotfilesCase):
    """Checkpoints are built from a private copy of the index, so newer staging is never lost."""

    def test_staging_during_the_blob_scan_aborts_the_commit(self):
        self.write(".config/foo", "v2\n")
        self.cli("add", ".config/foo")
        # Staging a newer blob during _scan_blob_entries() is detected before commit and preserved.
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_scan = repo._scan_blob_entries
def stage_during_scan(entries, **kw):
    res = real_scan(entries, **kw)
    (repository.HOME / ".config/foo").write_text("v2-during-scan\\n")
    repo.git("add", "--", ".config/foo")
    return res
repo._scan_blob_entries = stage_during_scan
try:
    repo.commit("Should abort on scan-time staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected commit to reject concurrent staging during _scan_blob_entries")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "v2-during-scan"
""")

    def test_staging_during_checkpoint_push_is_preserved(self):
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "v2\n")
        self.cli("add", ".config/foo")
        # Staging a newer blob during destination_tip() aborts checkpoint_push without losing it,
        # and staging during ls-tree in locked reconciliation also preserves the newer staged blob.
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_dest_tip = repo.destination_tip
def stage_newer_during_probe(branch, push_info):
    res = real_dest_tip(branch, push_info)
    (repository.HOME / ".config/foo").write_text("v3-newer\\n")
    repo.git("add", "--", ".config/foo")
    return res
repo.destination_tip = stage_newer_during_probe
try:
    repo.checkpoint_push([".config/foo"], "Should abort on newer staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected checkpoint_push to reject concurrent staging during destination probe")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "v3-newer", repo.git("show", ":.config/foo")

# Reconciliation holds index.lock: staging a newer blob during ls-tree is detected under lock and preserved.
expected_snap = repo._real_index_snapshot([".config/foo"])
real_git = repo.git
staged_during_ls_tree = [False]
def stage_during_ls_tree(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "ls-tree" and not staged_during_ls_tree[0]:
        staged_during_ls_tree[0] = True
        (repository.HOME / ".config/foo").write_text("v4-during-ls-tree\\n")
        real_git("add", "--", ".config/foo")
    return res
repo.git = stage_during_ls_tree
repo._reconcile_real_index_to_commit(head_before, [".config/foo"], expected_real_index=expected_snap)
repo.git = real_git
assert repo.git("show", ":.config/foo") == "v4-during-ls-tree", repo.git("show", ":.config/foo")
""")

    def test_staging_after_the_status_read_aborts_the_commit(self):
        # Staging a newer blob immediately after files() returns in _candidate_index() is caught
        # before commit and preserved untouched because status + snapshot use one frozen index copy.
        self.write(".config/foo", "v2-worktree\n")
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_files = repo.files
injected = [False]
def stage_after_files(*args, **kw):
    res = real_files(*args, **kw)
    if not injected[0] and kw.get("index") is not None:
        injected[0] = True
        bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"concurrent-staged-v3\\n")
        repo.git("update-index", "--cacheinfo", f"100644,{bad_oid},.config/foo")
    return res
repo.files = stage_after_files
try:
    repo.commit("Should reject post-files staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected commit to reject staging injected after files()")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "concurrent-staged-v3"
repo.git("restore", "--staged", "--", ".config/foo")
""")


class StageRaceTests(DotfilesCase):
    def test_restaging_a_deleted_file_during_the_scan_is_preserved(self):
        # stage/add publishes atomically under index.lock: an AD file recreated and staged
        # externally during _scan_blob_entries() is NOT overwritten or removed.
        self.write(".config/race-ad", "v1\n")
        self.cli("add", ".config/race-ad")
        (self.home / ".config/race-ad").unlink()
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def recreate_during_scan(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        (repository.HOME / ".config/race-ad").write_text("v2-recreated\\n")
        repo.git("add", "--", ".config/race-ad")
    return res
repo._scan_blob_entries = recreate_during_scan
try:
    repo.file_action("stage", [".config/race-ad"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage to reject concurrent restaging of AD file during scan")
assert repo.git("show", ":.config/race-ad") == "v2-recreated"
""")

    def test_staging_a_file_rejects_a_concurrent_descendant(self):
        # Staging file `a` while another process stages `a/b` during scan rejects and preserves `a/b`.
        self.write(".config/df1", "file-a\n")
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def stage_descendant(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        oid = repo.git("hash-object", "-w", "--stdin", data=b"descendant-blob\\n")
        repo.git("update-index", "--add", "--cacheinfo", f"100644,{oid},.config/df1/child")
    return res
repo._scan_blob_entries = stage_descendant
try:
    repo.file_action("stage", [".config/df1"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage(a) to reject concurrent descendant a/b")
assert repo.git("show", ":.config/df1/child") == "descendant-blob"
repo.git("update-index", "--force-remove", "--", ".config/df1/child")
""")

    def test_staging_a_file_rejects_a_concurrent_ancestor(self):
        # Staging `a/b` while another process stages ancestor file `a` during scan rejects and preserves `a`.
        self.write(".config/df2/child", "child-b\n")
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def stage_ancestor(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        oid = repo.git("hash-object", "-w", "--stdin", data=b"ancestor-blob\\n")
        repo.git("update-index", "--add", "--cacheinfo", f"100644,{oid},.config/df2")
    return res
repo._scan_blob_entries = stage_ancestor
try:
    repo.file_action("stage", [".config/df2/child"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage(a/b) to reject concurrent ancestor a")
assert repo.git("show", ":.config/df2") == "ancestor-blob"
repo.git("update-index", "--force-remove", "--", ".config/df2")
""")


class UntrackRaceTests(DotfilesCase):
    def test_untrack_rejects_an_edit_and_restage_after_validation(self):
        # Plain untrack rejects edit+restage injected immediately after token validation.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("untrack", [".config/foo"])
real_prev = repo._preview_file_action_internal
tampered = [False]
def tamper_after_validate(action, paths):
    res = real_prev(action, paths)
    if not tampered[0]:
        tampered[0] = True
        (repository.HOME / ".config/foo").write_text("restaged-after-untrack-preview\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = tamper_after_validate
try:
    repo.file_action("untrack", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected plain untrack to reject concurrent edit+restage")
assert repo.git("show", ":.config/foo") == "restaged-after-untrack-preview"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

    def test_untrack_ignore_rejects_staging_during_the_gitignore_write(self):
        # untrack-ignore revalidates targets before atomic index removal and preserves concurrent staging.
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_atomic = repository.atomic
staged = [False]
def stage_during_gitignore_write(path, data, *args, **kw):
    res = real_atomic(path, data, *args, **kw)
    if not staged[0] and path.name == ".gitignore":
        staged[0] = True
        (repository.HOME / ".config/foo").write_text("edited-during-untrack\\n")
        repo.git("add", "--", ".config/foo")
    return res
repository.atomic = stage_during_gitignore_write
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject concurrent edit/staging")
assert repo.git("show", ":.config/foo") == "edited-during-untrack"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

    def test_untrack_ignore_binds_the_rechecked_snapshot(self):
        self.write(".gitignore", "/.existing\n")
        # untrack-ignore with expect_review derives expected index/worktree from the exact
        # snapshot that passed token validation, catching an edit+restage right after recheck.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("untrack-ignore", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def tamper_right_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    # Call 1: initial file_action check; Call 2: post-backup recheck in ignore_files()
    if calls[0] == 2:
        (repository.HOME / ".config/foo").write_text("post-recheck-edit\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = tamper_right_after_recheck
try:
    repo.file_action("untrack-ignore", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject edit+restage immediately after recheck")
assert repo.git("show", ":.config/foo") == "post-recheck-edit"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

    def test_untrack_ignore_rejects_an_edit_under_the_index_lock(self):
        # untrack-ignore revalidates worktree inside index.lock (catches edit during git rm --cached).
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
edited = [False]
def edit_during_rm_cached(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[:2] == ("rm", "--cached") and not edited[0]:
        edited[0] = True
        (repository.HOME / ".config/foo").write_text("edited-under-lock\\n")
    return res
repo.git = edit_during_rm_cached
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert "changed during untrack-ignore" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject edit during locked rm --cached")
assert repo.git("ls-files", "--", ".config/foo") == ".config/foo"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
""")

    def test_untrack_ignore_rejects_a_gitignore_edit_under_the_index_lock(self):
        # untrack-ignore verifies .gitignore digest and effective ignore rules inside index.lock,
        # preserving external .gitignore edits and keeping the file tracked on failure.
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
tampered = [False]
def edit_gitignore_during_rm_cached(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[:2] == ("rm", "--cached") and not tampered[0]:
        tampered[0] = True
        (repository.HOME / ".gitignore").write_text("/.existing\\n# external edit removed rule\\n")
    return res
repo.git = edit_gitignore_during_rm_cached
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert ".gitignore changed" in str(e).lower() or "ignore rules" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject .gitignore edit during locked rm --cached")
assert repo.git("ls-files", "--", ".config/foo") == ".config/foo"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n# external edit removed rule\\n"
""")


class DiscardRaceTests(DotfilesCase):
    def test_discard_rejects_a_moved_head_and_restage(self):
        # discard binds immutable reviewed OID and rejects HEAD move + restage after post-backup recheck.
        self.write(".config/foo", "dirty-before-discard\n")
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("discard", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def move_head_and_restage_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    # Call 1: initial token check; Call 2: post-backup recheck
    if calls[0] == 2:
        (repository.HOME / ".config/other").write_text("advance-head\\n")
        repo.git("add", "--", ".config/other")
        repo.git("commit", "-m", "Advance HEAD during discard", "--", ".config/other")
        (repository.HOME / ".config/foo").write_text("newer-edit-after-recheck\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = move_head_and_restage_after_recheck
try:
    repo.file_action("discard", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to reject HEAD move + restage after recheck")
assert repo.git("show", ":.config/foo") == "newer-edit-after-recheck"
assert (repository.HOME / ".config/foo").read_text() == "newer-edit-after-recheck\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

    def test_discard_rejects_a_conflicting_staged_ancestor(self):
        # Discard of deleted a/b rejects conflicting staged ancestor a (and token binds df_conflicts).
        self.write(".config/dfdisc/sub", "sub-v1\n")
        self.cli("add", ".config/dfdisc/sub")
        self.cli("checkpoint", "Add dfdisc/sub")
        self.git("rm", "--", ".config/dfdisc/sub")
        tok_before = self.cli("discard", "--dry-run", ".config/dfdisc/sub")["review_token"]
        anc_file = self.base / "anc-blob.txt"
        anc_file.write_text("ancestor-staged\n")
        anc_oid = self.git("hash-object", "-w", str(anc_file)).strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{anc_oid},.config/dfdisc")
        err_df = self.cli(
            "discard", "--yes", "--expect-review", tok_before, ".config/dfdisc/sub", fail=True
        )["failure"]
        self.assertIn("conflicting", err_df.lower())
        self.assertEqual(self.git("show", ":.config/dfdisc").strip(), "ancestor-staged")
        self.git("rm", "--cached", "-f", "--", ".config/dfdisc")
        self.git("checkout", "HEAD", "--", ".config/dfdisc/sub")

    def test_discard_aborts_when_an_editor_saves_before_checkout(self):
        # Discard aborts before publish/checkout when an editor saves during update-index.
        self.write(".config/foo", "dirty-v1\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
edited = [False]
def save_during_update_index(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "update-index" and not edited[0]:
        edited[0] = True
        (repository.HOME / ".config/foo").write_text("saved-during-update-index\\n")
    return res
repo.git = save_during_update_index
try:
    repo.file_action("discard", [".config/foo"])
except ValueError as e:
    assert "changed before discard" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to abort on save during update-index")
assert (repository.HOME / ".config/foo").read_text() == "saved-during-update-index\\n"
""")

    def test_branch_switch_aborts_discard_untrack_and_untrack_ignore(self):
        # Switching to another branch at the same commit aborts discard, untrack, and untrack-ignore.
        self.git("branch", "other-branch")
        self.write(".config/foo", "dirty-branch-test\n")
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("discard", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def switch_branch_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    if calls[0] == 2:
        repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
    return res
repo._preview_file_action_internal = switch_branch_after_recheck
try:
    repo.file_action("discard", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "branch or head changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to reject same-commit branch switch")
repo.git("symbolic-ref", "HEAD", "refs/heads/main")
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")

# Same check for plain untrack and untrack-ignore.
for act in ("untrack", "untrack-ignore"):
    prev = repo.preview_file_action(act, [".config/foo"])
    swapped = [False]
    def swap_branch(action, paths):
        res = real_prev(action, paths)
        if not swapped[0]:
            swapped[0] = True
            repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
        return res
    repo._preview_file_action_internal = swap_branch
    try:
        repo.file_action(act, [".config/foo"], expect_review=prev["review_token"])
    except ValueError as e:
        assert "branch or head changed" in str(e).lower() or "changed" in str(e).lower(), str(e)
    else:
        raise AssertionError(f"expected {act} to reject same-commit branch switch")
    repo.git("symbolic-ref", "HEAD", "refs/heads/main")
""")


class IgnoreRaceTests(DotfilesCase):
    def test_ignore_files_rejects_concurrent_gitignore_edits_without_clobbering(self):
        self.write(".gitignore", "/.existing\n")
        self.write(".config/to-ignore", "cache\n")
        # Concurrent edit during backup aborts before writing and preserves external edit.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("ignore", [".config/to-ignore"])
real_backup = repository.backup
def edit_during_backup(paths):
    res = real_backup(paths)
    (repository.HOME / ".gitignore").write_text("/.existing\\n/.external_rule\\n")
    return res
repository.backup = edit_during_backup
try:
    repo.file_action("ignore", [".config/to-ignore"], expect_review=preview["review_token"])
except ValueError as e:
    assert ".gitignore changed" in str(e), str(e)
else:
    raise AssertionError("expected .gitignore backup race rejection")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n/.external_rule\\n"
""")
        # Concurrent edit mid-operation is rejected and rollback does NOT clobber the external edit.
        self.py("""
import repository
repo = repository.Repo()
real_atomic = repository.atomic
injected = [False]
def race_on_second_write(path, data, *args, **kwargs):
    res = real_atomic(path, data, *args, **kwargs)
    if not injected[0] and path.name == ".gitignore":
        injected[0] = True
        # Simulate another process editing .gitignore right after our first write.
        path.write_text("/.existing\\n/.external_mid\\n")
    return res
repository.atomic = race_on_second_write
# Trigger a multi-write unignore path (directory + rule) or format_gitignore second write.
(repository.HOME / ".gitignore").write_text("/.existing\\n")
(repository.HOME / ".config/to-ignore2").write_text("cache2\\n")
try:
    repo.file_action("ignore", [".config/to-ignore2"])
except ValueError as e:
    assert "concurrently" in str(e).lower() or "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected concurrent .gitignore write rejection")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n/.external_mid\\n"
""")

    def test_branch_switch_aborts_ignore_and_unignore(self):
        self.git("branch", "other-branch")
        # Reviewed ignore and unignore also reject same-commit branch drift before writing .gitignore.
        self.write(".config/branch-ign", "x\n")
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_prev = repo._preview_file_action_internal
for act, target_file in (("ignore", ".config/branch-ign"), ("unignore", ".existing")):
    if act == "unignore":
        (repository.HOME / ".existing").write_text("y\\n")
    prev = repo.preview_file_action(act, [target_file])
    calls = [0]
    def switch_after_recheck(action, paths):
        res = real_prev(action, paths)
        calls[0] += 1
        if calls[0] == 2:
            repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
        return res
    repo._preview_file_action_internal = switch_after_recheck
    try:
        repo.file_action(act, [target_file], expect_review=prev["review_token"])
    except ValueError as e:
        assert "branch or head changed" in str(e).lower(), str(e)
    else:
        raise AssertionError(f"expected {act} to reject branch drift before writing .gitignore")
    repo.git("symbolic-ref", "HEAD", "refs/heads/main")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
""")


class RestoreRaceTests(DotfilesCase):
    def test_restore_aborts_when_a_file_changes_during_backup(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        # Backup-time modification aborts restore before overwriting the newer edit.
        self.py(f"""
import repository
repo = repository.Repo()
real_backup = repository.backup
def mutate_during_backup(paths):
    res = real_backup(paths)
    (repository.HOME / ".config/foo").write_text("edited during backup\\n")
    return res
repository.backup = mutate_during_backup
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert any(w in str(e).lower() for w in ("backup", "changed", "checkpoint")), str(e)
else:
    raise AssertionError("expected post-backup revalidation failure")
assert (repository.HOME / ".config/foo").read_text() == "edited during backup\\n"
""")

    def test_restore_commit_ignores_concurrent_index_changes(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        # Tampering with the real index after revalidation (both an unrelated staged file and a
        # tampered blob for the restored path) cannot leak into the restore commit because restore
        # builds its candidate directly from immutable local_head + reviewed target OIDs.
        self.py(f"""
import repository
repo = repository.Repo()
real_commit = repo._commit_verified
injected_oid = [None]
def inject_real_index(cand, *args, **kwargs):
    (repository.HOME / ".config/unrelated").write_text("unrelated staged\\n")
    repo.git("add", "--", ".config/unrelated")
    # Also stage a newer blob for the restored path itself!
    bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"tampered blob\\n")
    injected_oid[0] = bad_oid
    repo.git("update-index", "--cacheinfo", f"100644,{{bad_oid}},.config/foo")
    return real_commit(cand, *args, **kwargs)
repo._commit_verified = inject_real_index
saved = repo.restore({self.initial!r})
tree_files = set(repo.git("ls-tree", "-r", "--name-only", saved["id"]).splitlines())
assert ".config/unrelated" not in tree_files, tree_files
assert repo.git("show", f"{{saved['id']}}:.config/foo") == "one", repo.git("show", f"{{saved['id']}}:.config/foo")
# BOTH unrelated staging AND concurrent staging on the restored path were preserved in real index!
assert ".config/unrelated" in repo.git("diff", "--cached", "--name-only").splitlines()
assert repo.git("rev-parse", ":.config/foo") == injected_oid[0], repo.git("rev-parse", ":.config/foo")
repo.git("rm", "--cached", "-f", "--", ".config/unrelated")
(repository.HOME / ".config/unrelated").unlink()
repo.git("restore", "--staged", "--", ".config/foo")
""")

    def test_restore_never_overwrites_a_file_created_meanwhile(self):
        # Concurrent file created during write-tree is NOT overwritten by restore.
        self.write(".config/later-created", "from old commit\n")
        self.cli("add", ".config/later-created")
        c_with_file = self.cli("checkpoint", "Add later-created")["id"]
        (self.home / ".config/later-created").unlink()
        self.cli("checkpoint", "Remove later-created")
        self.py(f"""
import repository
repo = repository.Repo()
real_git = repo.git
created = [False]
def create_during_write_tree(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "write-tree" and not created[0]:
        created[0] = True
        (repository.HOME / ".config/later-created").write_text("concurrent user edit\\n")
    return res
repo.git = create_during_write_tree
try:
    repo.restore({c_with_file!r})
except ValueError as e:
    assert "changed" in str(e).lower() or "overwritten" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when absent path appears during write-tree")
assert (repository.HOME / ".config/later-created").read_text() == "concurrent user edit\\n"
""")

    def test_staging_after_the_restore_recheck_is_preserved(self):
        self.write(".config/foo", "v2-worktree\n")
        self.cli("checkpoint", "Second")
        # Staging immediately after restore's clean-status recheck is caught against immutable HEAD
        # BEFORE mutating the worktree, preserving the newly staged blob.
        self.py(f"""
import repository
repo = repository.Repo()
real_files = repo.files
calls = [0]
def stage_after_recheck(*args, **kw):
    res = real_files(*args, **kw)
    calls[0] += 1
    # Call 1: initial preview_restore; Call 2: recheck preview_restore; Call 3: restore's not self.files()
    if calls[0] == 3:
        bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"post-recheck-staged\\n")
        repo.git("update-index", "--cacheinfo", f"100644,{{bad_oid}},.config/foo")
    return res
repo.files = stage_after_recheck
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert "staged index changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to reject staging injected after recheck")
assert repo.git("show", ":.config/foo") == "post-recheck-staged"
assert (repository.HOME / ".config/foo").read_text() == "v2-worktree\\n"
repo.git("restore", "--staged", "--", ".config/foo")
""")

    def test_restore_rechecks_existing_files_before_each_batch(self):
        # Restore revalidates each destructive batch: an edit during absent checkout aborts
        # before force-checking out existing files.
        self.write(".config/foo", "foo-v1\n")
        self.write(".config/absent-f", "absent-v1\n")
        self.cli("add", ".config/foo", ".config/absent-f")
        c1 = self.cli("checkpoint", "C1 foo and absent-f")["id"]
        self.write(".config/foo", "foo-v2 edited\n")
        (self.home / ".config/absent-f").unlink()
        self.cli("checkpoint", "C2 edit foo and delete absent-f")
        self.py(f"""
import repository
repo = repository.Repo()
real_git = repo.git
saved = [False]
def edit_existing_during_absent_batch(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "checkout-index" and "-f" not in args and not saved[0]:
        saved[0] = True
        (repository.HOME / ".config/foo").write_text("intervening-editor-save\\n")
    return res
repo.git = edit_existing_during_absent_batch
try:
    repo.restore({c1!r})
except ValueError as e:
    assert "changed during restore" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when existing file changes during earlier batch")
assert (repository.HOME / ".config/foo").read_text() == "intervening-editor-save\\n"
""")

    def test_restore_aborts_when_head_moves_before_the_checkout(self):
        # Restore revalidates branch/HEAD before every destructive batch (aborts before overwriting worktree).
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        self.py(f"""
import repository
repo = repository.Repo()
real_snap = repo._real_index_snapshot
advanced = [False]
def advance_head_after_snap(paths, **kw):
    res = real_snap(paths, **kw)
    if not advanced[0]:
        advanced[0] = True
        (repository.HOME / ".config/other-head").write_text("move-head\\n")
        repo.git("add", "--", ".config/other-head")
        repo.git("commit", "-m", "Advance HEAD right before checkout", "--", ".config/other-head")
    return res
repo._real_index_snapshot = advance_head_after_snap
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert "head changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when HEAD advances before worktree mutation")
assert (repository.HOME / ".config/foo").read_text() == "v2\\n"
""")


class RacyGitAndUnsafeIndexTests(DotfilesCase):
    """Racy same-second edits and symlink/FIFO index safety."""

    def _setup_same_second_edit(self, rel_path, committed_text, edited_text):
        """Commit a file, rewrite it with the same size in the same second, then cross to the next second."""
        self.assertEqual(len(committed_text.encode()), len(edited_text.encode()))
        target = self.home / rel_path
        target.parent.mkdir(exist_ok=True, parents=True)
        index_path = self.repo / "index"
        for _ in range(10):
            while (time.time() % 1.0) > 0.65:
                time.sleep(0.02)
            target.write_text(committed_text)
            committed_st = os.lstat(target)
            self.git("add", "--", rel_path)
            self.git("commit", "--allow-empty", "-m", f"Set {rel_path}")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(edited_text)
            idx_st = os.lstat(index_path)
            edited_st = os.lstat(target)
            if int(committed_st.st_mtime) == int(idx_st.st_mtime) == int(edited_st.st_mtime):
                idx_sec = int(idx_st.st_mtime)
                while int(time.time()) <= idx_sec:
                    time.sleep(0.02)
                return idx_st
        self.fail("Could not land commit and edit in the same second")

    def test_same_second_edit_detected_by_previews_and_checkpoints(self):
        idx_st = self._setup_same_second_edit(".config/foo", "remote\n", "edited\n")
        plain_copy = self.base / "plain-index"
        plain_copy.write_bytes((self.repo / "index").read_bytes())
        plain_env = {**self.env, "GIT_INDEX_FILE": str(plain_copy), "GIT_OPTIONAL_LOCKS": "0"}
        plain_status = subprocess.run(
            [
                "git",
                "--git-dir",
                str(self.repo),
                "--work-tree",
                str(self.home),
                "status",
                "--porcelain=v1",
                "-uno",
            ],
            env=plain_env,
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        if plain_status:
            self.skipTest("Git compares subsecond index timestamps on this build")

        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": " M"}])
        cp_preview = self.cli("checkpoint", "--dry-run")
        self.assertEqual(cp_preview["files"], [".config/foo"])
        files_preview = self.cli("checkpoint-files", "--dry-run", "--", "", ".config/foo")
        self.assertEqual(files_preview["files"], [".config/foo"])
        discard_preview = self.cli("discard", "--dry-run", ".config/foo")
        self.assertEqual(discard_preview["files"], [".config/foo"])
        self.py(f"""
import os, tempfile
from pathlib import Path
import repository
repo = repository.Repo()
with tempfile.TemporaryDirectory(dir=repo.path) as tmp:
    copied = Path(tmp) / "index"
    repo._copy_real_index(copied)
    assert os.lstat(copied).st_mtime_ns == {idx_st.st_mtime_ns}
grouped = repo.group_candidates([".config/foo"])
assert [c["path"] for c in grouped["candidates"]] == [".config/foo"], grouped
""")
        self.cli("checkpoint", "Same second edit")
        self.assertEqual(self.cli("status")["files"], [])
        committed = self.cmd("git", "--git-dir", self.repo, "show", "HEAD:.config/foo")
        self.assertEqual(committed, "edited\n")

    def test_atomic_index_update_preserves_same_second_edit_on_other_file(self):
        self.write(".config/other", "alpha\n")
        self.cli("add", ".config/other")
        self.cli("checkpoint", "Track other")
        self._setup_same_second_edit(".config/foo", "remote\n", "edited\n")

        self.write(".config/other", "beta-updated\n")
        self.cli("stage", ".config/other")
        self.assertEqual(
            self.cli("status")["files"],
            [{"name": ".config/foo", "code": " M"}, {"name": ".config/other", "code": "M "}],
        )
        self.cli("checkpoint-files", "--", "Update other", ".config/other")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": " M"}])
        self.assertEqual(self.cli("checkpoint", "--dry-run")["files"], [".config/foo"])
        self.cli("checkpoint", "Keep foo edit")
        self.assertEqual(
            self.cmd("git", "--git-dir", self.repo, "show", "HEAD:.config/foo"),
            "edited\n",
        )

    def test_index_helpers_reject_symlink_and_fifo_index(self):
        self.py("""
import os, tempfile
from pathlib import Path
import repository
repo = repository.Repo()
index_path = repo.path / "index"
orig_sha = repo.index_sha256()
real_copy = repo.path / "real-index-backup"
real_copy.write_bytes(index_path.read_bytes())

def expect_unsafe(fn, label):
    try:
        fn()
    except ValueError as exc:
        assert "Unsafe Git index" in str(exc), f"{label}: {exc}"
    else:
        raise AssertionError(f"expected Unsafe Git index for {label}")

with tempfile.TemporaryDirectory(dir=repo.path) as tmp:
    tmp_dir = Path(tmp)
    tmp_index = tmp_dir / "index"
    bad_link = tmp_dir / "bad-link"
    bad_link.symlink_to(real_copy)
    bad_fifo = tmp_dir / "bad-fifo"
    os.mkfifo(bad_fifo)

    expect_unsafe(
        lambda: repo.replace_real_index_if_unchanged(bad_link, expected_sha256=orig_sha),
        "replace symlink source",
    )
    expect_unsafe(
        lambda: repo.replace_real_index_if_unchanged(bad_fifo, expected_sha256=orig_sha),
        "replace fifo source",
    )

    for kind, make_bad in (
        ("symlink", lambda: index_path.symlink_to(real_copy)),
        ("fifo", lambda: os.mkfifo(index_path)),
    ):
        index_path.unlink()
        make_bad()
        try:
            expect_unsafe(lambda: repo._copy_real_index(tmp_index), f"_copy_real_index {kind}")
            expect_unsafe(repo.index_sha256, f"index_sha256 {kind}")
            expect_unsafe(
                lambda: repo.replace_real_index_if_unchanged(real_copy, expected_sha256=orig_sha),
                f"replace_real_index_if_unchanged {kind}",
            )
        finally:
            index_path.unlink()
            real_copy.replace(index_path)
            real_copy.write_bytes(index_path.read_bytes())
real_copy.unlink()
""")


if __name__ == "__main__":
    unittest.main()

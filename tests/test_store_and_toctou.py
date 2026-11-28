import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import approved, publish
from researchos.daemon import ResearchDaemon
from researchos.io_utils import digest, git, head, read_json, write_json
from researchos.store import ApprovalError, DigestMismatch, StaleBaseError


def test_apply_and_revert(writer, card):
    base = head(writer.repo)
    pid = approved(writer, "claim_revision", card, "原始记录")
    result = writer.apply_proposal(pid)
    applied = head(writer.repo)
    assert applied != base and result["approval"]["base_commit"] == base
    assert writer.apply_proposal(pid) == result
    path = writer.repo / "accepted/beliefs/claim_A/r1.md"
    assert path.read_text(encoding="utf-8") == "原始记录"
    receipt = writer.revert_apply(pid, "复核后撤回")
    assert receipt["reverts"] == result["apply_id"]
    assert read_json(writer.repo / "control/drafts" / (pid + ".json"))["status"] == "REVERTED"
    assert git(writer.repo, "rev-parse", "HEAD^").stdout.decode().strip() == applied
    assert path.exists()
    assert writer.index.replay_belief("claim_A")["status"] == "refuted_or_scoped_out"
    assert len(list((writer.repo / "accepted/receipts").glob("*.json"))) == 2


def test_base_advanced_by_other_apply(writer, card):
    pid = approved(writer, "claim_revision", card)
    publish(writer, "skill_patch", {"skill_id":"qc"}, "Review inputs")
    with pytest.raises(StaleBaseError):
        writer.apply_proposal(pid)
    assert read_json(writer.repo / f"control/drafts/{pid}.json")["status"] == "STALE"
    assert not (writer.repo / "accepted/beliefs/claim_A/r1.json").exists()


@pytest.mark.parametrize("field", ["payload", "markdown", "kind"])
def test_digest_tamper(writer, card, field):
    pid = approved(writer, "claim_revision", card)
    path = writer.repo / f"control/drafts/{pid}.json"
    draft = read_json(path)
    draft[field] = {"statement": "changed"} if field == "payload" else "skill_patch"
    path.write_text(json.dumps(draft), encoding="utf-8")
    with pytest.raises(DigestMismatch):
        writer.apply_proposal(pid)


def test_expiration_and_gates(writer, card):
    pid = approved(writer, "claim_revision", card, expires_at="2000-01-01T00:00:00Z")
    with pytest.raises(ApprovalError, match="expired"):
        writer.apply_proposal(pid)
    pid = writer.submit_proposal("claim_revision", card)["proposal_id"]
    with pytest.raises(ValueError):
        writer.issue_l3_approval(pid, "operator")
    writer.record_l1_check(pid)
    writer.record_red_review(pid, False, "Missing evidence")
    with pytest.raises(ValueError):
        writer.issue_l3_approval(pid, "operator")


def test_source_approval_pins_live_bytes(writer):
    root = writer.config.knowledge_hub_dir
    root.mkdir()
    f = root / "source.md"
    f.write_bytes(b"first")
    pid = approved(writer, "source_pointer", {"source_id":"s1","rel_path":f.name})
    f.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Source changed"):
        writer.apply_proposal(pid)
    p = writer.register_source_pointer("paper", uri="doi:10.1000/sample", locator="Fig 1")
    assert p["external_only"] and p["sha256"] is None


def test_concurrent_apply_and_exclusive_owner(daemon, card):
    with pytest.raises(RuntimeError, match="owns"):
        ResearchDaemon(daemon.config)
    w = daemon.writer
    pid = approved(w, "claim_revision", card)
    with ThreadPoolExecutor(2) as pool:
        a,b = list(pool.map(w.apply_proposal, [pid,pid]))
    assert a == b and len(w.records("receipts")) == 1


def test_head_aba_oscillation_rejected(writer, card):
    pid = approved(writer, "claim_revision", card)
    base = head(writer.repo)
    watermark = read_json(writer.repo / "control/hwm.json")
    git(writer.repo, "commit", "--allow-empty", "-qm", "Other work")
    git(writer.repo, "reset", "--hard", base)
    assert head(writer.repo) == base
    assert int(git(writer.repo, "rev-list", "--count", "HEAD").stdout) == watermark["rev_count"]
    with pytest.raises(StaleBaseError):
        writer.apply_proposal(pid)
    assert read_json(writer.repo / f"control/drafts/{pid}.json")["status"] == "STALE"
    assert read_json(writer.repo / "control/hwm.json") == watermark
    assert git(writer.repo, "rev-parse", "refs/researchos/hwm").stdout.decode().strip() == base
    assert not writer.records("receipts")
    assert not (writer.repo / "accepted/beliefs/claim_A/r1.json").exists()


@pytest.mark.parametrize("oscillate", [False, True])
def test_git_ref_cas_race(writer, card, monkeypatch, oscillate):
    pid = approved(writer, "claim_revision", card)
    real = writer._commit_refs

    def competing_git(base, commit, approval):
        git(writer.repo, "commit", "--allow-empty", "-qm", "Competing commit")
        if oscillate:
            git(writer.repo, "reset", "--hard", base)
        return real(base, commit, approval)

    monkeypatch.setattr(writer, "_commit_refs", competing_git)
    with pytest.raises(StaleBaseError):
        writer.apply_proposal(pid)
    assert read_json(writer.repo / f"control/drafts/{pid}.json")["status"] == "STALE"
    assert not writer.records("receipts")
    assert not (writer.repo / "accepted/beliefs/claim_A/r1.md").exists()


def test_peer_branch_delete_recreate_isolated(writer, card, tmp_path):
    repo = writer.repo
    base = head(repo)
    assert git(repo, "symbolic-ref", "-q", "HEAD", check=False).returncode == 1
    assert not git(repo, "for-each-ref", "refs/heads/").stdout
    pid = approved(writer, "claim_revision", card)
    local_log = git(repo, "reflog", "show", "--format=%H", "HEAD").stdout
    peer = tmp_path / "linked"
    git(repo, "worktree", "add", "--quiet", "-b", "peer", str(peer), base)
    git(peer, "commit", "--allow-empty", "-qm", "Peer commit")
    assert head(peer) != base
    git(peer, "checkout", "--detach", "--quiet", "HEAD")
    git(peer, "branch", "-D", "peer")
    git(peer, "branch", "peer", base)
    assert git(peer, "reflog", "show", "--format=%H", "refs/heads/peer").stdout.splitlines() == [base.encode()]
    assert head(repo) == base
    assert git(repo, "reflog", "show", "--format=%H", "HEAD").stdout == local_log
    assert writer.apply_proposal(pid)["accepted_seq"] == 1
    assert head(repo) != base and writer._attached_branch() is None
    assert git(repo, "rev-parse", "refs/heads/peer").stdout.decode().strip() == base


@pytest.mark.parametrize("during_publication", [False, True])
def test_attached_head_rejected(writer, card, monkeypatch, during_publication):
    repo = writer.repo
    base = head(repo)
    pid = approved(writer, "claim_revision", card)
    checkpoint = read_json(repo / "control/hwm.json")
    git(repo, "branch", "side", base)

    def attach():
        git(repo, "symbolic-ref", "HEAD", "refs/heads/side")

    if during_publication:
        # Attach just after the pre-prepare observation. The locked check must
        # abort even though the attached branch resolves to the approved OID.
        original = writer._commit_refs
        resolve = writer._attached_branch
        def commit_refs(*args):
            def resolve_once():
                monkeypatch.setattr(writer, "_attached_branch", resolve)
                observed = resolve()
                attach()
                return observed
            monkeypatch.setattr(writer, "_attached_branch", resolve_once)
            return original(*args)
        monkeypatch.setattr(writer, "_commit_refs", commit_refs)
    else:
        attach()
    with pytest.raises(StaleBaseError, match="Ledger HEAD must remain detached"):
        writer.apply_proposal(pid)
    assert head(repo) == base and writer._attached_branch() == "refs/heads/side"
    with pytest.raises(StaleBaseError, match="Ledger HEAD must remain detached"):
        writer.refresh(repair=True)
    assert read_json(repo / f"control/drafts/{pid}.json")["status"] == "STALE"
    assert read_json(repo / "control/hwm.json") == checkpoint
    assert git(repo, "rev-parse", "refs/researchos/hwm").stdout.decode().strip() == base
    assert not list((repo / "accepted/receipts").glob("*.json"))
    assert not (repo / "accepted/beliefs/claim_A").exists()


@pytest.mark.parametrize("checkpoint_format", ["legacy", "round2"])
def test_upgrade_head_only_watermark(config, card, checkpoint_format):
    initial = ResearchDaemon(config)
    try:
        writer = initial.writer
        pid = approved(writer, "claim_revision", card)
        repo = writer.repo
        mark = read_json(repo / "control/hwm.json")
        git(repo, "checkout", "--quiet", "-b", "legacy")
        branch = "refs/heads/legacy"
        def old_stamp(ref):
            stamp = ""
            for oid in reversed(git(repo, "reflog", "show", "--format=%H", ref).stdout.splitlines()):
                stamp = digest(stamp.encode("ascii") + oid)
            return stamp
        if checkpoint_format == "legacy":
            del mark["reflog_hashes"]
            mark["reflog_hash"] = old_stamp("HEAD")
        else:
            mark["reflog_hashes"] = {ref: old_stamp(ref) for ref in ("HEAD", branch)}
        write_json(repo / "control/hwm.json", mark, repo)
        git(repo, "config", "--local", "core.logAllRefUpdates", "true")
    finally:
        initial.close()
    migrated = ResearchDaemon(config)
    try:
        assert read_json(repo / f"control/drafts/{pid}.json")["status"] == "STALE"
        assert migrated.writer._attached_branch() is None
        assert read_json(repo / "control/hwm.json")["reflog_hashes"] == {"HEAD": old_stamp("HEAD")}
        publish(migrated.writer, "claim_revision", card)
        logs = read_json(repo / "control/hwm.json")["reflog_hashes"]
        assert logs == migrated.writer._generation()
        assert set(logs) == {"HEAD"}
        for name, value in (("core.logAllRefUpdates","always"), ("gc.reflogExpire","never"),
                            ("gc.reflogExpireUnreachable","never")):
            assert git(repo, "config", "--local", "--get", name).stdout.decode().strip() == value
    finally:
        migrated.close()


@pytest.mark.parametrize("interrupt_watermark", [False, True])
def test_repair_after_cas_before_checkout(daemon, card, monkeypatch, interrupt_watermark):
    import researchos.store as store
    w = daemon.writer
    pid = approved(w, "claim_revision", card)
    original = store.write_bytes
    original_json = store.write_json
    previous_mark = read_json(w.repo / "control/hwm.json")

    def interruption(path, data, root, **kwargs):
        if not interrupt_watermark and root == w.repo and "accepted" in path.parts:
            raise OSError("simulated checkout interruption")
        return original(path, data, root, **kwargs)

    def checkpoint_interruption(path, data, root):
        if interrupt_watermark and path == w.repo / "control/hwm.json":
            raise OSError("simulated checkpoint interruption")
        return original_json(path, data, root)

    with monkeypatch.context() as patch:
        patch.setattr(store, "write_bytes", interruption)
        patch.setattr(store, "write_json", checkpoint_interruption)
        with pytest.raises(OSError):
            w.apply_proposal(pid)
    daemon.close()
    restored = ResearchDaemon(daemon.config)
    try:
        assert restored.writer.apply_proposal(pid)["accepted_seq"] == 1
        assert restored.index.replay_belief("claim_A")["rev_id"] == "r1"
        mark = read_json(w.repo / "control/hwm.json")
        assert mark["last_commit"] == head(w.repo) == git(w.repo, "rev-parse", "refs/researchos/hwm").stdout.decode().strip()
        assert mark["last_seq"] == previous_mark["last_seq"] + 1
        assert mark["rev_count"] == previous_mark["rev_count"] + 1
        assert mark["reflog_hashes"] == restored.writer._generation()
        assert all(stamp != previous_mark["reflog_hashes"][ref] for ref, stamp in mark["reflog_hashes"].items())
        assert read_json(w.repo / f"control/drafts/{pid}.json")["status"] == "APPLIED"
    finally:
        restored.close()

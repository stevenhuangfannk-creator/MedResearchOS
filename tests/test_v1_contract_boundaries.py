import json
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from conftest import approved
from researchos.io_utils import git, head, read_json, snapshot, validate
from researchos.server import create_app
from researchos.store import StaleBaseError


def ledger_position(writer):
    tip, hwm = git(writer.repo, "rev-parse", "HEAD", "refs/researchos/hwm").stdout.decode().splitlines()
    checkpoint = read_json(writer.repo / "control/hwm.json")
    assert tip == hwm == writer.commit == checkpoint["last_commit"]
    assert checkpoint["last_seq"] == writer.seq
    return tip, writer.seq


def assert_publication(writer, previous, action):
    parent, previous_seq = previous
    tip, seq = ledger_position(writer)
    assert git(writer.repo, "rev-parse", f"{tip}^").stdout.decode().strip() == parent
    assert seq == previous_seq + 1
    receipts = [r for r in writer.records("receipts") if r["accepted_seq"] == seq]
    assert [(r["action"], r["base_commit"]) for r in receipts] == [(action, parent)]
    return tip, seq


def assert_stale_approval(writer, pid):
    position = ledger_position(writer)
    with pytest.raises(StaleBaseError):
        writer.apply_proposal(pid)
    assert read_json(writer.repo / "control/drafts" / f"{pid}.json")["status"] == "STALE"
    assert ledger_position(writer) == position


def test_control_ops_preserve_head_while_publish_ops_advance_head(writer, card):
    position = ledger_position(writer)
    edge = dict(upstream_id="input", upstream_hash="v1", downstream_id="table", downstream_kind="table")
    draft = writer.submit_proposal("lineage_link", edge)
    pid = draft["proposal_id"]
    assert ledger_position(writer) == position
    writer.record_l1_check(pid)
    assert ledger_position(writer) == position
    writer.record_red_review(pid, True, "Checked lineage")
    assert ledger_position(writer) == position
    token = writer.issue_l3_approval(pid, "reviewer")
    assert token["base_commit"] == draft["base_commit"] == position[0]
    assert ledger_position(writer) == position

    writer.apply_proposal(pid)
    position = assert_publication(writer, position, "apply")
    pending = approved(writer, "claim_revision", card)
    run = dict(run_id="run1", dataset_id="dataset", claim_id="other_claim")
    writer.pre_register_run(**run, hypothesis_id="h1", pre_registered_threshold=0.05, covariates=[])
    position = assert_publication(writer, position, "preregister")
    assert_stale_approval(writer, pending)
    writer.record_run_receipt(**run, mode="confirmatory", outcome="null")
    position = assert_publication(writer, position, "record_run")
    writer.register_source_pointer("source", uri="doi:10.1234/example")
    position = assert_publication(writer, position, "register_source")

    pending = approved(writer, "claim_revision", card)
    assert writer.mark_stale("input", "v1") == []
    assert ledger_position(writer) == position
    assert writer.mark_stale("input", "v2") == ["table"]
    position = assert_publication(writer, position, "invalidate")
    assert_stale_approval(writer, pending)

    receipt = writer.revert_apply(pid, "Withdraw the lineage edge")
    position = assert_publication(writer, position, "revert")
    assert writer.revert_apply(pid, "Retry withdrawal") == receipt
    assert ledger_position(writer) == position


def test_pinned_commit_snapshot_remains_readable_after_head_advances(writer):
    repo = writer.repo
    for setting, value in (("core.logAllRefUpdates", "always"), ("gc.reflogExpire", "never"),
                           ("gc.reflogExpireUnreachable", "never")):
        assert git(repo, "config", "--local", "--get", setting).stdout.decode().strip() == value

    writer.register_source_pointer("A", uri="doi:10.1234/A")
    pinned = head(repo)
    original = snapshot(repo, pinned)
    assert json.loads(original["accepted/sources/A.json"])["source_id"] == "A"
    commits = [pinned]
    for source in ("B", "C"):
        writer.register_source_pointer(source, uri=f"doi:10.1234/{source}")
        tip, _ = ledger_position(writer)
        commits.append(tip)
        path = f"accepted/sources/{source}.json"
        assert path in snapshot(repo, tip) and path not in original
        assert snapshot(repo, pinned) == original

    assert git(repo, "rev-list", "--first-parent", "--max-count=3", "HEAD").stdout.decode().splitlines() == commits[::-1]
    for ref in ("HEAD", "refs/researchos/hwm"):
        assert git(repo, "reflog", "show", "-3", "--format=%H", ref).stdout.decode().splitlines() == commits[::-1]
    assert git(repo, "symbolic-ref", "-q", "HEAD", check=False).returncode == 1
    assert (repo / "accepted/sources/C.json").is_file()
    assert not writer.config.worktrees_dir.exists()


def test_submit_not_idempotent_while_apply_is_idempotent(writer, card):
    position = ledger_position(writer)
    first, second = [writer.submit_proposal("claim_revision", card, "Same notes") for _ in range(2)]
    pid, other = first["proposal_id"], second["proposal_id"]
    assert UUID(pid).version == UUID(other).version == 4
    assert pid != other
    assert first["proposal_digest"] == second["proposal_digest"]
    assert first["base_commit"] == second["base_commit"] == position[0]
    assert ledger_position(writer) == position

    writer.record_l1_check(pid)
    writer.record_red_review(pid, True, "Checked evidence")
    writer.issue_l3_approval(pid, "reviewer")
    receipt = writer.apply_proposal(pid)
    position = assert_publication(writer, position, "apply")
    assert writer.apply_proposal(pid) == receipt
    assert ledger_position(writer) == position
    assert writer.records("receipts") == [receipt]
    assert read_json(writer.repo / "control/drafts" / f"{other}.json") == second

    writer.revert_apply(pid, "Withdraw the claim")
    position = assert_publication(writer, position, "revert")
    assert writer.apply_proposal(pid) == receipt
    assert read_json(writer.repo / "control/drafts" / f"{pid}.json")["status"] == "REVERTED"
    assert ledger_position(writer) == position


def test_v1_events_once_has_no_cursor_replay(daemon):
    def read_state(client, **params):
        response = client.get("/events", params={"once": "true", **params})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        event, data, boundary = response.text.splitlines()
        assert (event, boundary) == ("event: state", "")
        assert data.startswith("data: ")
        return json.loads(data.removeprefix("data: "))

    writer = daemon.writer
    with TestClient(create_app(daemon)) as client:
        first_seq = writer.seq
        assert read_state(client) == {"commit": head(writer.repo), "tasks": []}
        for source in ("B", "C"):
            writer.register_source_pointer(source, uri=f"doi:10.1234/{source}")
        tip = head(writer.repo)
        assert writer.seq == first_seq + 2
        assert read_state(client) == {"commit": tip, "tasks": []}
        daemon.runner.submit_task("queued")
        tasks = daemon.index.tasks()
        assert [task["task_id"] for task in tasks] == ["queued"]
        for after in (first_seq, writer.seq, writer.seq + 1):
            assert read_state(client, after=after) == {"commit": tip, "tasks": tasks}


def test_schemas_reject_extra_v15_fields(writer, card):
    edge = dict(source_id="source", evidence_hash="a" * 64, locator="Fig. 1", relation="supports")
    proposal = writer.submit_proposal("claim_revision", dict(card, evidence=[edge]))
    pid = proposal["proposal_id"]
    writer.record_l1_check(pid)
    writer.record_red_review(pid, True, "Checked scope")
    token = writer.issue_l3_approval(pid, "reviewer")
    writer.apply_proposal(pid)
    claim = json.loads(writer.files[f"accepted/beliefs/{card['claim_id']}/{card['rev_id']}.json"])
    run = writer.record_run_receipt(run_id="run", dataset_id="ds", claim_id=card["claim_id"],
                                    mode="exploratory", outcome="null")

    for schema, record in (("proposal", proposal), ("claim_card", claim), ("approval_token", token),
                           ("run_receipt", run)):
        validate(schema, record)
        for field in ("project_id", "branch_id"):
            with pytest.raises(ValueError, match=rf"Additional properties.*'{field}'"):
                validate(schema, {**record, field: "extra"})

    with pytest.raises(ValueError, match=r"\$\.scope: Additional properties.*'project_id'"):
        validate("claim_card", dict(claim, scope=dict(claim["scope"], project_id="p")))
    with pytest.raises(ValueError, match=r"\$\.evidence\[0\]: Additional properties.*'branch_id'"):
        validate("claim_card", dict(claim, evidence=[dict(edge, branch_id="b")]))

    # The proposal schema accepts an object payload. Claim-specific checks run at L1.
    extra = writer.submit_proposal("claim_revision", dict(card, branch_id="b"))
    validate("proposal", extra)
    with pytest.raises(ValueError, match="Unknown claim fields"):
        writer.record_l1_check(extra["proposal_id"])

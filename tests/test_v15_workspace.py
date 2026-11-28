import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from conftest import publish
from researchos.blobs import MAX_BLOB_BYTES
from researchos.config import PathViolation
from researchos.daemon import ResearchDaemon
from researchos.io_utils import canonical, head
from researchos.server import create_app


@pytest.fixture
def client(daemon):
    with TestClient(create_app(daemon)) as client:
        yield client


def checked(response, status=200):
    assert response.status_code == status, response.text[:2000]
    return response.json()


def project(client, name="healing"):
    data = checked(client.post("/v15/projects", json={"project_id": name, "title": name}), 201)
    return data["default_branch"]["branch_id"]


def snapshot(client, branch):
    return checked(client.get(f"/v15/branches/{branch}/snapshot"))


def command(client, branch, seq, kind, payload, *, key=None):
    return client.post(f"/v15/branches/{branch}/commands", headers={"Idempotency-Key": key or f"{seq}-{kind}"},
                       json={"expected_seq": seq, "command_type": kind, "payload": payload})


def test_storage_paths_and_sqlite(config, daemon, tmp_path, monkeypatch):
    assert config.workspace_db_path == config.data_dir / "workspace.sqlite"
    assert config.blobs_dir == config.data_dir / "blobs"
    with daemon.workspace.connection() as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    for bad in (config.repo_dir / "state", config.worktrees_dir, config.db_path, config.cortex_dir,
                config.blobs_dir / "main", config.knowledge_hub_dir / "db", str(config.db_path) + "-wal"):
        with pytest.raises(PathViolation):
            replace(config, workspace_db_path=bad)
    with pytest.raises(PathViolation):
        replace(config, blobs_dir=config.workspace_db_path.parent)
    for name in ("workspace_db_path", "blobs_dir"):
        monkeypatch.setenv("RESEARCHOS_" + name.upper(), str(tmp_path / name))
    changed = replace(config, workspace_db_path=None, blobs_dir=None)
    assert changed.workspace_db_path == tmp_path / "workspace_db_path"
    assert changed.blobs_dir == tmp_path / "blobs_dir"


def test_project_and_fork_are_logical_and_isolated(client, daemon):
    repo = daemon.writer.repo
    hwm = repo / "control/hwm.json"
    before = (head(repo), hwm.read_bytes())
    headers = {"Idempotency-Key": "create"}
    body = dict(project_id="p", title="Bone", entry_hint="dual_track", description="Pilot")
    result = checked(client.post("/v15/projects", json=body, headers=headers), 201)
    assert checked(client.post("/v15/projects", json=body, headers=headers)) == result
    assert client.post("/v15/projects", json=dict(body, title="other"), headers=headers).status_code == 409
    parent = result["default_branch"]
    assert parent["title"] == "main" and parent["seq"] == parent["forked_from_seq"] == 0
    assert parent["parent_branch_id"] is None and parent["pinned_ledger_commit"] == before[0]
    main = parent["branch_id"]
    for seq in range(2):
        checked(command(client, main, seq, "add_note", {"text": f"parent {seq}"}))
    spec = dict(branch_id="fork", title="Track II", forked_from_seq=1, parent_branch_id=main)
    url = "/v15/projects/p/branches"
    for seq in (-1, 3):
        assert client.post(url, json=dict(spec, forked_from_seq=seq)).status_code == 422
    assert client.post(url, json=dict(spec, parent_branch_id="missing")).status_code == 404
    project(client, "other")
    assert client.post("/v15/projects/other/branches", json=spec).status_code == 404
    assert client.post("/v15/projects/missing/branches", json=spec).status_code == 404
    branch = checked(client.post(url, json=spec, headers=headers), 201)["branch"]
    assert checked(client.post(url, json=spec, headers=headers))["branch"] == branch
    assert branch["forked_from_seq"] == 1 and branch["pinned_ledger_commit"] == before[0]
    checked(command(client, "fork", branch["seq"], "add_note", {"text": "child"}))
    state = snapshot(client, main)
    assert [e["payload"]["text"] for e in state["events"]] == ["parent 0", "parent 1"]
    assert not state["ledger_drifted"] and state["seq"] == 2
    projects = checked(client.get("/v15/projects"))["projects"]
    assert {b["branch_id"] for b in projects[0]["branches"]} == {main, "fork"}
    assert client.get("/v15/branches/missing/snapshot").status_code == 404
    assert (head(repo), hwm.read_bytes()) == before


def test_command_cas_idempotency_and_concurrent_writers(client):
    branch = project(client)
    payload = {"text": "one", "source_locators": ["Fig 1"]}
    body = dict(command_type="add_note", payload=payload, expected_seq=0)
    url = f"/v15/branches/{branch}/commands"
    for headers in ({}, {"Idempotency-Key": "  "}):
        assert client.post(url, json=body, headers=headers).status_code == 422
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: command(client, branch, 0, "add_note", payload), range(2)))
    original = checked(results[0])
    assert results[0].content == results[1].content and results[1].status_code == 200
    assert original["seq"] == original["event"]["seq"] == 1
    assert command(client, branch, 0, "add_note", {"text": "changed"}).status_code == 409
    assert command(client, branch, 0, "add_note", payload, key="stale").status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda key: command(client, branch, 1, "add_note", payload, key=key),
                                  ["race-a", "race-b"]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert command(client, branch, 0, "add_note", payload).content == results[0].content
    assert snapshot(client, branch)["seq"] == 2


def encoded(data, mime="text/plain", name="note.txt"):
    return dict(filename=name, content_type=mime, content_base64=base64.b64encode(data).decode())


def test_blobs_upload_download_integrity_and_artifacts(client, config):
    branch = project(client)
    data = "原始记录".encode()
    sha = hashlib.sha256(data).hexdigest()
    meta = checked(client.post("/v15/blobs", json=encoded(data)), 201)
    assert (meta["sha256"], meta["content_type"], meta["size_bytes"]) == (sha, "text/plain", len(data))
    assert (config.blobs_dir / sha).read_bytes() == data
    assert checked(client.post("/v15/blobs", files={"file": ("again.txt", data, "text/plain")}), 201) == meta
    downloaded = client.get("/v15/blobs/" + sha)
    assert downloaded.content == data and downloaded.headers["content-type"].startswith("text/plain")
    for bad in ["application/octet-stream", "text/html"]:
        assert client.post("/v15/blobs", files={"file": ("x", b"abc", bad)}).status_code == 415
        assert client.post("/v15/blobs", json=encoded(data, bad)).status_code == 415
    assert client.post("/v15/blobs", json=dict(encoded(data), content_base64="???")).status_code == 422
    assert client.get("/v15/blobs/not-a-hash").status_code == 422
    assert client.get("/v15/blobs/" + "a" * 64).status_code == 404
    limit = b"x" * MAX_BLOB_BYTES
    accepted = checked(client.post("/v15/blobs", files={"file": ("limit.csv", limit, "text/csv")}), 201)
    assert accepted["size_bytes"] == MAX_BLOB_BYTES
    assert client.post("/v15/blobs", files={"file": ("too-big", limit + b"x", "text/csv")}).status_code == 413
    assert client.post("/v15/blobs", json=encoded(limit + b"x")).status_code == 413
    artifact = dict(artifact_id="table", title="Raw table", kind="table", table_data=[{"n": 1}],
                    provenance={"source_locators": ["raw.csv#L2"]}, blob_sha256=sha)
    assert command(client, branch, 0, "attach_artifact", dict(artifact, blob_sha256="a"*64)).status_code == 422
    checked(command(client, branch, 0, "attach_artifact", artifact))
    child = dict(artifact, artifact_id="derived", parent_artifact_id="table")
    state = checked(command(client, branch, 1, "attach_artifact", child))["snapshot"]
    assert state["artifacts"][1]["parent_artifact_id"] == "table"
    assert state["handoff_bundle"]["source_locators"] == ["raw.csv#L2"]
    other = project(client, "other")
    assert command(client, other, 0, "attach_artifact", child).status_code == 422
    (config.blobs_dir / sha).write_bytes(b"x" * len(data))
    assert client.get("/v15/blobs/" + sha).status_code == 500


def test_qc_axes_and_v1_acceptance_gates(client, daemon):
    branch = project(client)
    qc = dict(qc_id="q4", target_ref="Step04A", run_outcome="completed", tech_qc="fail", bio_judgment="refutes")
    for tech in ("fail", "inconclusive"):
        assert command(client, branch, 0, "record_qc_assessment", dict(qc, tech_qc=tech)).status_code == 422
    state = checked(command(client, branch, 0, "record_qc_assessment", dict(qc, bio_judgment="uninterpretable")))["snapshot"]
    assert state["handoff_bundle"]["failed_or_inconclusive_attempts"] == state["qc_assessments"]
    intent = dict(kind="negative_result", payload=dict(run_id="pilot", dataset_id="data", claim_id="claim",
                  mode="exploratory", outcome="negative"))
    for extra in ({}, {"source_qc_assessment_id": "q4"}, {"source_qc_assessment_id": "missing"}):
        assert command(client, branch, 1, "prepare_proposal", intent | extra).status_code == 422
    checked(command(client, branch, 1, "record_qc_assessment", dict(qc, qc_id="q3", target_ref="Step03A", tech_qc="pass")))
    intent["source_qc_assessment_id"] = "q3"
    prior = snapshot(client, branch)
    prepared = checked(command(client, branch, 2, "prepare_proposal", intent))
    link = prepared["result"]
    assert link["status"] == "SUBMITTED" and link["v1_status"] == "DRAFT"
    assert link["snapshot_digest"] == hashlib.sha256(canonical(prior)).hexdigest()
    assert link["pinned_base_commit"] == prior["current_ledger_head"]
    assert checked(command(client, branch, 2, "prepare_proposal", intent)) == prepared
    url = "/proposals/" + link["v1_proposal_id"]
    for kind in ("approve", "apply"):
        assert command(client, branch, 3, kind, {}).status_code == 422
    assert client.post(url + "/apply").status_code == 422
    assert checked(client.post(url + "/l1-check"))["status"] == "L1_CHECKED"
    assert checked(client.post(url + "/red-review", json=dict(passed=True, review="Reviewed Step03A")))["status"] == "REVIEWED"
    assert client.post(url + "/approve", json={"approver": "human"}).status_code == 403
    checked(client.post(url + "/approve", json={"approver": "human"}, headers={"X-ResearchOS-L3": daemon.config.l3_secret}))
    assert checked(client.post(url + "/apply"))["proposal_id"] == link["v1_proposal_id"]
    current = snapshot(client, branch)
    assert current["ledger_drifted"] and current["proposal_links"][0]["base_drifted"]
    assert current["proposal_links"][0]["v1_status"] == "APPLIED"
    assert checked(command(client, branch, 2, "prepare_proposal", intent)) == prepared
    assert (daemon.writer.repo / "accepted/episodes/negative_vault/pilot.json").is_file()


def test_wet_breakpoint_restart_and_handoff(config):
    point = dict(breakpoint_id="wet1", question="Is the readout stable?", expected_readout="Replicate counts",
                 qc_criteria=["three replicates"], sample_aliases=["A", "B"])
    first = ResearchDaemon(config)
    try:
        with TestClient(create_app(first)) as c:
            branch = project(c)
            opened = checked(command(c, branch, 0, "open_wet_breakpoint", point))
            checked(command(c, branch, 1, "add_note", {"text": "Wet follow-up", "source_locators": ["lab#1"]}))
            dispute = dict(title="Counts disagree", worker_claim="stable", reviewer_objection="batch",
                           evidence_locators=["lab#2"])
            checked(command(c, branch, 2, "record_contradiction", dispute))
            checked(command(c, branch, 3, "record_contradiction", dict(dispute, status="resolved")))
    finally:
        first.close()
    second = ResearchDaemon(config)
    try:
        with TestClient(create_app(second)) as c:
            state = snapshot(c, branch)
            bundle = state["handoff_bundle"]
            assert bundle["open_wet_breakpoints"] == opened["snapshot"]["wet_breakpoints"]
            assert len(bundle["open_contradictions"]) == 1 and bundle["source_locators"] == ["lab#1", "lab#2"]
            assert checked(command(c, branch, 0, "open_wet_breakpoint", point)) == opened
            readout = dict(breakpoint_id="wet1", summary="Insufficient replicates", raw_values={"A": 2})
            assert command(c, branch, 4, "record_readout", dict(readout, blob_sha256="a"*64)).status_code == 422
            response = checked(command(c, branch, 4, "record_readout", readout))
            closed = response["snapshot"]["wet_breakpoints"][0]
            assert closed["opened_seq"] == 1 and closed["closed_seq"] == 5
            assert closed["readout"]["raw_values"] == {"A": 2}
            assert response["snapshot"]["handoff_bundle"]["open_wet_breakpoints"] == []
            assert command(c, branch, 5, "record_readout", readout).status_code == 409
            qc = dict(target_ref="wet1", run_outcome="aborted", tech_qc="inconclusive", bio_judgment="uninterpretable")
            state = checked(command(c, branch, 5, "record_qc_assessment", qc))["snapshot"]
            assert state["handoff_bundle"]["failed_or_inconclusive_attempts"] == state["qc_assessments"]
            resolved = dict(dispute, status="resolved", contradiction_id=bundle["open_contradictions"][0]["contradiction_id"])
            state = checked(command(c, branch, 6, "record_contradiction", resolved))["snapshot"]
            assert not state["handoff_bundle"]["open_contradictions"]
            assert len(state["contradictions"]) == 2
    finally:
        second.close()


@pytest.mark.parametrize("action", ["attach", "cancel"])
def test_interrupted_submission_reconciles_without_resubmit(config, monkeypatch, action):
    intent = dict(kind="skill_patch", payload={"skill_id": "review"}, markdown="Check source locators")
    first = ResearchDaemon(config)
    try:
        submit = first.writer.submit_proposal
        drafts = []

        def interrupt(**kwargs):
            # A second connection must already see all phase-one records at the moment v1 is called.
            with first.workspace.connection("read") as db:
                link = dict(db.execute("SELECT * FROM proposal_links").fetchone())
                assert link["status"] == "PENDING_SUBMIT" and link["v1_proposal_id"] is None
                assert db.execute("SELECT command_type FROM branch_events").fetchone()[0] == "prepare_proposal"
                assert db.execute("SELECT response FROM idempotency_records WHERE key='prepare'").fetchone()[0] is None
            if action == "attach":
                drafts.append(submit(**kwargs))
            raise RuntimeError("simulated interruption")

        with TestClient(create_app(first)) as c:
            branch = project(c)
            if action == "cancel":
                unrelated = checked(c.post("/proposals", json=dict(intent, markdown="Another experiment")), 201)
            monkeypatch.setattr(first.writer, "submit_proposal", interrupt)
            original = snapshot(c, branch)
            with pytest.raises(RuntimeError, match="simulated interruption"):
                command(c, branch, 0, "prepare_proposal", intent, key="prepare")
            if action == "cancel":
                assert snapshot(c, branch)["proposal_links"][0]["status"] == "RECONCILE_REQUIRED"
    finally:
        first.close()

    second = ResearchDaemon(config)
    try:
        files = list((second.writer.repo / "control/drafts").glob("*.json"))
        assert len(files) == 1
        with TestClient(create_app(second)) as c:
            state = snapshot(c, branch)
            link, = state["proposal_links"]
            assert state["seq"] == 1 and link["status"] == "RECONCILE_REQUIRED"
            assert link["snapshot_digest"] == hashlib.sha256(canonical(original)).hexdigest()
            assert command(c, branch, 0, "prepare_proposal", intent, key="prepare").status_code == 409
            assert command(c, branch, 1, "prepare_proposal", intent, key="new-key").status_code == 409
            reconcile = dict(link_id=link["link_id"], action=action)
            if action == "attach":
                assert command(c, branch, 1, "reconcile_proposal", reconcile).status_code == 422
                assert command(c, branch, 1, "reconcile_proposal", dict(reconcile, v1_proposal_id="missing")).status_code == 404
                reconcile["v1_proposal_id"] = drafts[0]["proposal_id"]
            else:
                mismatch = dict(reconcile, action="attach", v1_proposal_id=unrelated["proposal_id"])
                assert command(c, branch, 1, "reconcile_proposal", mismatch).status_code == 422
            done = checked(command(c, branch, 1, "reconcile_proposal", reconcile))
            assert checked(command(c, branch, 1, "reconcile_proposal", reconcile)) == done
            resolved = done["snapshot"]["proposal_links"][0]
            if action == "attach":
                assert resolved["v1_proposal_id"] == drafts[0]["proposal_id"]
                assert resolved["status"] == "SUBMITTED" and resolved["v1_status"] == "DRAFT"
            else:
                assert resolved["status"] == "CANCELLED" and resolved["v1_proposal_id"] is None
            assert resolved["snapshot_digest"] == link["snapshot_digest"]
            assert command(c, branch, 2, "reconcile_proposal", reconcile).status_code == 409
            assert set((second.writer.repo / "control/drafts").glob("*.json")) == set(files)
    finally:
        second.close()


def test_pin_tracks_only_its_scope_until_adoption(client, writer, card):
    evidence = dict(source_id="atlas", evidence_hash="a"*64, locator="Fig 2a", relation="supports")
    publish(writer, "claim_revision", dict(card, evidence=[evidence]))
    branch = project(client)
    pin = {"claim_id": card["claim_id"], "rev_id": "r1"}
    checked(command(client, branch, 0, "pin_claim_ref", pin))
    second = dict(card, rev_id="r2", supersedes="r1", statement="Updated within pilot")
    publish(writer, "claim_revision", second)
    publish(writer, "claim_revision", dict(card, rev_id="external", supersedes="r1", scope=dict(card["scope"], cohort="external")))
    state = snapshot(client, branch)
    ref, = state["claim_refs"]
    assert (ref["pinned_rev_id"], ref["latest_rev_id"], ref["upstream_changed"]) == ("r1", "r2", True)
    assert ref["pinned_statement"] == card["statement"] and ref["adopted_seq"] is None
    assert state["handoff_bundle"]["pinned_claims"] == [ref]
    assert state["handoff_bundle"]["scopes"] == [card["scope"]]
    assert state["handoff_bundle"]["source_locators"] == ["Fig 2a"]
    adopt = dict(claim_id=card["claim_id"], new_rev_id="external")
    assert command(client, branch, 1, "adopt_claim_update", adopt).status_code == 422
    state = checked(command(client, branch, 1, "adopt_claim_update", dict(adopt, new_rev_id="r2")))["snapshot"]
    adopted, = state["claim_refs"]
    assert (adopted["pinned_rev_id"], adopted["latest_rev_id"], adopted["upstream_changed"]) == ("r2", "r2", False)
    assert adopted["pinned_statement"] == second["statement"]
    assert adopted["ref_id"] == ref["ref_id"] and (adopted["pinned_seq"], adopted["adopted_seq"]) == (1, 2)


def test_sse_cursor_and_vite_preflight(client):
    branch = project(client)
    for i in range(4):
        checked(command(client, branch, i, "add_note", {"text": f"第 {i} 条\n附行"}))
    url = f"/v15/branches/{branch}/events"
    response = client.get(url, params={"after": 1, "once": "true"})
    events = snapshot(client, branch)["events"][1:]
    expected = "".join(f"id: {e['seq']}\nevent: branch_event\ndata: {canonical(e).decode()}\n\n" for e in events)
    assert [e["seq"] for e in events] == [2, 3, 4]
    assert response.content == expected.encode() and response.headers["cache-control"] == "no-cache"
    assert response.headers["content-type"].startswith("text/event-stream")
    assert client.get(url + "?after=4&once=true").content == b""
    assert client.get("/v15/branches/missing/events?once=true").status_code == 404
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        response = client.options(f"/v15/branches/{branch}/commands", headers={"Origin": origin,
                                  "Access-Control-Request-Method": "POST",
                                  "Access-Control-Request-Headers": "Idempotency-Key,Content-Type"})
        assert response.status_code == 200 and response.headers["access-control-allow-origin"] == origin

"""Stage 2A HTTP acceptance, including real workers, broker writes and event replay."""
import hashlib
import json
import os
import stat
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from researchos.config import ResearchOSConfig
from researchos.daemon import ResearchDaemon
from researchos.server import create_app
from researchos.v3_memory import DAY
from researchos.v3_runtime import verify_report_claims


@pytest.fixture
def live():
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as root:
        config = ResearchOSConfig(data_dir=Path(root)/"data", cortex_dir=Path(root)/"ref",
                                  knowledge_hub_dir=Path(root)/"library")
        d = ResearchDaemon(config)
        try:
            with TestClient(create_app(d)) as c:
                project = c.post("/v15/projects", json={"title": "pilot"})
                yield c, d, project.json()["default_branch"]["branch_id"]
        finally:
            d.close()


def preset(c, name="bone_early_healing_d3"):
    result = c.post("/v15/vault/ingest", json={"preset_id": name})
    assert result.status_code == 201, result.text
    return result.json()


def start(c, branch, sha, **kw):
    response = c.post(f"/v15/branches/{branch}/runs", json=dict(
        dataset_digest=sha, base_seq=0, request_id="start") | kw)
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def await_state(c, rid, state="AWAITING_DECISION"):
    for _ in range(200):
        run = c.get("/v15/runs/"+rid).json()
        if run["state"] == state:
            return run
        if run["state"] == "FAILED":
            pytest.fail(str(run["diagnostic_pack"]))
        time.sleep(.025)
    pytest.fail(f"Run did not reach {state}: {run}")


def decide(c, rid, action, sha=None):
    return c.post(f"/v15/runs/{rid}/decision", json=dict(action=action, bundle_sha256=sha, request_id="d-"+action))


def test_vault_stream_secret_write_and_warm_verify(live, monkeypatch):
    c, d, branch = live
    source = d.config.data_dir.parent / "matrix.tsv"
    raw = b"donor\tbatch\tcount\nA\tb1\t5\nB\tb2\t6\n"
    source.write_bytes(raw)
    item = c.post("/v15/vault/ingest", json={"source_path": str(source)}).json()
    sha = item["dataset_digest"]
    assert sha == hashlib.sha256(raw).hexdigest()
    path = d.vault.verify_ready(sha)
    source.write_bytes(b"changed")
    assert path.read_bytes() == raw and not (path.stat().st_mode & stat.S_IWRITE)
    assert item["blind_profile"]["target_reads"] == 0
    assert set(item["blind_profile"]) == {"target_reads", "format", "row_count", "col_count", "n_donors",
                                         "n_batches", "batch_confounded", "rank_deficient", "count_domain", "blind_token"}
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", lambda *a, **k: pytest.fail("warm verification opened payload"))
        assert d.vault.verify_ready(sha) == path
    monkeypatch.setenv("RESEARCHOS_L3_SECRET", "not-for-worker")
    monkeypatch.setenv("ARBITRARY_HOST_VARIABLE", "also-private")
    code = ("import os\nprint(os.environ.get('RESEARCHOS_L3_SECRET'), os.getenv('ARBITRARY_HOST_VARIABLE'), flush=True)\n"
            "open(dataset_path, 'wb').write(b'changed')")
    rid = start(c, branch, sha, custom_code=code)
    pack = await_state(c, rid, "FAILED")["diagnostic_pack"]
    assert "None None" in pack["excerpt"] and "PermissionError" in pack["excerpt"]
    assert len(json.dumps(pack, ensure_ascii=False, separators=(",", ":")).encode()) <= 8800
    # Blind technical crash must charge ZERO exploratory exposures!
    assert c.get("/v15/exposure", params=dict(cohort_lineage=sha, hypothesis_family="custom_script")).json()["count"] == 0
    # Internal storage and outside paths must be rejected by authorize_ingest_path:
    assert c.post("/v15/vault/ingest", json={"source_path": str(d.config.repo_dir / ".researchd.lock")}).status_code == 422
    # Missing batch on injury row marks rank_deficient without false complete-data confounding:
    inc = c.post("/v15/vault/ingest", json={"content_text": "donor,condition,batch,count\nA,sham,b1,5\nB,sham,b2,6\nC,injury,,9\n"}).json()
    assert inc["blind_profile"]["rank_deficient"] is True and inc["blind_profile"]["n_batches"] == 2
    assert path.read_bytes() == raw
    path.chmod(0o600)
    path.write_bytes(b"drift")
    with pytest.raises(ValueError, match="VAULT_INTEGRITY_VIOLATION"):
        d.vault.verify_ready(sha)


def test_cancel_timeout_and_process_cleanup(live):
    c, d, branch = live
    sha = preset(c)["dataset_digest"]
    code = "import os, time\nprint(os.getpid(), flush=True)\ntime.sleep(60)"
    rid = start(c, branch, sha, custom_code=code)
    await_state(c, rid, "RUNNING")
    proc, job = d.v3_runtime.processes[rid]
    assert proc.poll() is None
    log = d.v3_runtime.scratch / (rid+"_custom_script") / "worker.log"
    for _ in range(80):
        if log.exists() and log.stat().st_size:
            break
        time.sleep(.025)
    assert int(log.read_text().strip()) == proc.pid
    if os.name == "nt":
        assert job.handle
    assert decide(c, rid, "cancel").json()["state"] == "CANCELLED"
    assert proc.poll() is not None and not job.handle and not list(d.v3_runtime.scratch.iterdir())
    assert decide(c, rid, "approve").status_code == 409
    rid = start(c, branch, sha, custom_code=code, timeout_s=.25, request_id="timeout")
    run = await_state(c, rid, "FAILED")
    assert "timeout" in run["diagnostic_pack"]["excerpt"].lower()
    assert not d.workspace.events(branch, 0) and not list(d.v3_runtime.scratch.iterdir())


def test_stale_idempotent_decisions_and_sse(live):
    c, d, branch = live
    sha = preset(c)["dataset_digest"]
    rid = start(c, branch, sha)
    assert start(c, branch, sha) == rid
    url = "/v15/branches/"+branch
    conflict = c.post(url+"/runs", json=dict(request_id="start", dataset_digest=sha, base_seq=0, query="other"))
    assert conflict.status_code == 409
    run = await_state(c, rid)
    bundle = run["decision_bundle"]["bundle_sha256"]
    assert decide(c, rid, "approve", "bad").status_code == 409
    c.post(url+"/commands", headers={"Idempotency-Key":"advance"}, json=dict(
        command_type="add_note", expected_seq=0, payload={"text":"advance"})).raise_for_status()
    assert decide(c, rid, "approve", bundle).status_code == 409
    assert c.get("/v15/runs/"+rid).json()["state"] == "STALE"
    assert len(d.workspace.events(branch, 0)) == 1
    rid = start(c, branch, sha, base_seq=1, request_id="retry")
    b = await_state(c, rid)["decision_bundle"]
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: decide(c, rid, "approve", b["bundle_sha256"]), range(2)))
    assert all(r.status_code == 200 for r in responses)
    assert len(d.workspace.events(branch, 1)) == 1
    assert decide(c, rid, "cancel").status_code == 409
    for query, headers in (("?after=1&once=true", {}), ("?once=true", {"Last-Event-ID":"1"})):
        lines = c.get(f"/v15/runs/{rid}/stream"+query, headers=headers).text.splitlines()
        seqs = [int(line[3:]) for line in lines if line.startswith("id:")]
        assert seqs == list(range(2, len(c.get("/v15/runs/"+rid).json()["events"])+1))
    with d.v3_runtime.spool.transaction() as db:
        db.execute("UPDATE runs SET created_at=? WHERE run_id=?", (time.time()-DAY-1, rid))
    assert c.get(f"/v15/runs/{rid}/stream?once=true").status_code == 410


def test_pilots_tiers_and_clean_context_auditor(live, monkeypatch):
    c, d, branch = live
    url = f"/v15/branches/{branch}"
    data = preset(c)
    assert data["blind_profile"]["n_donors"] == 6
    monkeypatch.delenv("RESEARCHOS_OCI_IMAGE", raising=False)
    tier2 = c.post(url+"/runs", json=dict(request_id="cert", base_seq=0, tier_floor="TIER_2"))
    assert tier2.status_code == 422 and "refusing silent downgrade" in tier2.text
    rid = start(c, branch, data["dataset_digest"], workflow="ambient_decont_sensitivity")
    b = await_state(c, rid)["decision_bundle"]
    assert b["five_way_state"] == "HYPOTHESIS_PIVOT" and b["level"] == "observation"
    assert len(b["sentinel_witness"]) == 2 and all(w["tech_qc_pass"] for w in b["sentinel_witness"].values())
    assert not d.workspace.events(branch, 0)
    snap = decide(c, rid, "approve", b["bundle_sha256"]).json()["snapshot"]
    art, qc = snap["artifacts"][0], snap["qc_assessments"][0]
    assert (qc["tech_qc"], qc["bio_judgment"]) == ("pass", "refutes")
    m = art["provenance"]["metrics"]["n_donors"]
    assert json.loads(d.blobs.get(m["source_artifact_sha256"])[0])["rows"][0]["value"] == 6
    promote = c.post(url+"/commands", headers={"Idempotency-Key":"promote"}, json=dict(
        command_type="prepare_proposal", expected_seq=1, payload=dict(kind="claim_revision",
        target_artifact_id=art["artifact_id"], payload={"status":"validated_finding", "tier2_certified":True})))
    assert promote.status_code == 422 and "receipt" in promote.text
    fibro = preset(c, "fibroblast_collinear_grn")
    rid = start(c, branch, fibro["dataset_digest"], request_id="fibro", base_seq=1, workflow="collinear_grn_audit")
    b = await_state(c, rid)["decision_bundle"]
    assert b["five_way_state"] == "STOP_WET_BREAKPOINT"
    snap = decide(c, rid, "approve", b["bundle_sha256"]).json()["snapshot"]
    assert snap["wet_breakpoints"][0]["status"] == "open"
    assert not c.post(url+"/red-team").json()["contradictions"]
    payload = dict(kind="draft", title="Draft", content_text="Significant across donors, n=1200 cells. effect = +0.8.",
                   provenance=dict(observation_unit="cell", independent_unit="cell", n_donors=2,
                                   metrics={"effect":dict(value=-0.8, unit="logFC")}))
    c.post(url+"/commands", headers={"Idempotency-Key":"draft"}, json=dict(
        command_type="attach_artifact", expected_seq=2, payload=payload)).raise_for_status()
    audit = c.post(url+"/red-team").json()
    assert {x["title"] for x in audit["contradictions"]} >= {"报告方向与来源不符", "供者重复数与推断单位不符"}
    assert all(x["status"] == "open" and x["evidence_locators"] for x in audit["snapshot"]["contradictions"])
    assert c.post(url+"/red-team").json()["snapshot"]["seq"] == audit["snapshot"]["seq"]


def test_registry_exposure_and_explicit_steps(live):
    c, d, branch = live
    groups = c.get("/v15/registry/cards").json()
    assert groups["registry_epoch"] > 0 and not groups["in_development"] and not groups["retired_or_probation"]
    assert {x["card_id"] for x in groups["routable"]} == {
        "card_hto_clr_snr_v1", "card_ambient_decontx_v1", "card_ambient_soupx_v1",
        "card_donor_pseudobulk_de_v1", "card_collinear_grn_audit_v1"}
    assert next(x for x in groups["routable"] if x["status"]=="SCOPED")["scope"] == ["d2"]
    item = c.post("/v15/vault/ingest", json=dict(filename="counts.json", content_text=json.dumps(
        [dict(donor=d, hto_a=2, hto_b=10) for d in ("a","b","c")]))).json()
    assert item in c.get("/v15/vault").json()["datasets"]
    for i in range(3):
        rid = start(c, branch, item["dataset_digest"], request_id=f"exp-{i}", steps=[
            {"step_id":"first", "mode":"hto_rescue"}, {"step_id":"second", "mode":"hto_rescue","depends_on":["first"]}])
        run = await_state(c, rid)
        assert len(run["decision_bundle"]["producer_receipts"]) == 2
        assert decide(c, rid, "reject").json()["state"] == "REJECTED"
    assert c.get("/v15/exposure", params=dict(cohort_lineage=item["dataset_digest"], hypothesis_family="hto_rescue")
                 ).json() == dict(count=3, multiple_testing_warning=True)
    assert not d.workspace.events(branch, 0)
    assert ("check_units","N") in verify_report_claims("N = 1200 independent donors", {"N":dict(value=1200,unit="cells")})


def test_locked_manifest_dependency_results_and_scratch_quota(live):
    c, d, branch = live
    from researchos.v3_contracts import Claim, Execution, Fanout, Join, SealedPlanManifest, canonical_json
    sha = preset(c)["dataset_digest"]
    plan = SealedPlanManifest("explicit", sha, d.v3_runtime.registry.registry_epoch, "cohort", "family",
        (Claim("h", "pilot", "cell", "donor", "mean", (-.2,.2), (.5,10)),),
        Fanout("SENSITIVITY", ("primary",), {"primary":"h"}, {"h":.05}),
        Join("ALL_PASS"), Execution("TIER_1", 0), {"count":(), "report":("count",)})
    steps = [dict(step_id="count",code="metrics={'N':{'value': 6,'unit':'donors','ci_lo':None,'ci_hi':None}}"),
             dict(step_id="report",depends_on=["count"],code="metrics={'paired':upstream_metrics['count']['N']}\n"
                  "metrics['paired']={'value':metrics['paired']['value'], 'unit':'donors','ci_lo':None,'ci_hi':None}")]
    rid = start(c, branch, sha, manifest=json.loads(canonical_json(plan)), steps=steps)
    b = await_state(c, rid)["decision_bundle"]
    assert b["metrics"]["paired"]["value"] == 6 and b["spec_hash"] == plan.spec_hash
    assert b["level"] == "observation" and not b["tier2_certified"]
    bad = json.loads(canonical_json(plan))
    bad["spec_hash"] = "0"*64
    assert c.post(f"/v15/branches/{branch}/runs", json=dict(base_seq=0,request_id="bad",steps=steps,
                  manifest=bad)).status_code == 422
    rid = start(c, branch, sha, request_id="quota", custom_code="print('x' * (33*1024*1024))")
    assert "quota" in await_state(c, rid, "FAILED")["diagnostic_pack"]["excerpt"]
    assert not list(d.v3_runtime.scratch.iterdir())


def test_restart_reconciles_single_approval_and_discards_partial_projection(live, monkeypatch):
    c, d, branch = live
    rid = start(c, branch, preset(c)["dataset_digest"])
    b = await_state(c, rid)["decision_bundle"]
    import researchos.v3_runtime as runtime
    apply = runtime._apply_command
    def fault(db, branch_id, seq, stamp, model, writer):
        if type(model).__name__ == "Assessment":
            raise ValueError("interrupted projection")
        return apply(db, branch_id, seq, stamp, model, writer)
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "_apply_command", fault)
        assert decide(c, rid, "approve", b["bundle_sha256"]).status_code == 422
    snap = d.workspace.snapshot(branch, d.writer)
    assert (snap["seq"], snap["artifacts"], snap["qc_assessments"]) == (0, [], [])
    assert decide(c, rid, "approve", b["bundle_sha256"]).status_code == 200
    # Reproduce the durable state immediately after the workspace transaction.
    with d.v3_runtime.spool.transaction() as db:
        db.execute("UPDATE runs SET state='AWAITING_DECISION',decision_key=NULL,decision_hash=NULL WHERE run_id=?", (rid,))
        db.execute("DELETE FROM run_events WHERE run_id=? AND state='COMMITTED'", (rid,))
    d.close()
    reopened = ResearchDaemon(d.config)
    try:
        with TestClient(create_app(reopened)) as recovered:
            assert decide(recovered, rid, "cancel").status_code == 409
            assert decide(recovered, rid, "approve", b["bundle_sha256"]).json()["snapshot"]["seq"] == 1
    finally:
        reopened.close()


def test_audit_design_assurance_and_exposure_from_durable_ledger(live):
    c, d, branch = live
    item = c.post("/v15/vault/ingest", json={"content_text":
        "donor,condition,batch,tf_a,tf_b\nA,x,1,1,3\nB,y,1,2,6\nC,x,1,3,9\n"}).json()
    assert item["blind_profile"]["rank_deficient"] and not item["blind_profile"]["batch_confounded"]
    sha = item["dataset_digest"]
    for i in range(3):
        rid = start(c, branch, sha, workflow="collinear_grn_audit", request_id=f"r{i}")
        await_state(c, rid)
        decide(c, rid, "reject").raise_for_status()
    url = f"/v15/branches/{branch}"
    c.post(url+"/commands", headers={"Idempotency-Key":"draft"}, json=dict(command_type="attach_artifact",
        expected_seq=0, payload=dict(title="TF draft",kind="draft",content_text="validated_finding",provenance=dict(
        tier="TIER_1", rank_deficient=True, cohort_lineage=sha,hypothesis_family="collinear_grn_audit")))).raise_for_status()
    report = c.post(url+"/red-team").json()
    assert {c["title"] for c in report["contradictions"]} == {
        "本地探索产物被表述为确证发现", "多次探索缺少校正或阴性结果披露", "批次或设计混杂"}

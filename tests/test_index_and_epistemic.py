from time import perf_counter

import pytest

from conftest import publish
from researchos.index_db import IndexDB


def test_rebuild_and_replay(writer, card):
    card["evidence"] = [dict(source_id="atlas", evidence_hash="a"*64, locator="Fig. 1", relation="supports")]
    seq = publish(writer, "claim_revision", card)["accepted_seq"]
    ts = writer.index.replay_belief("claim_A")["recorded_at"]
    second = dict(card, rev_id="r2", supersedes="r1", status="validated_finding")
    publish(writer, "claim_revision", second)
    publish(writer, "claim_revision", dict(card, rev_id="r3", supersedes="r1",
            status="refuted_or_scoped_out", scope=dict(card["scope"], cohort="external")))
    def rows(index):
        with index.connection() as db:
            return {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("claims","claim_edges","lineage_deps","artifacts","fts_docs","projection_meta")}
    before = rows(writer.index)
    (writer.repo / "accepted/beliefs/claim_A/r1.json").write_text("unpublished changes", encoding="utf-8")
    writer.index.path.unlink()
    db = IndexDB(writer.index.path)
    db.rebuild_from_ssot(writer.repo)
    assert rows(db) == before
    assert db.replay_belief("claim_A", as_of_seq=seq)["status"] == "hypothesis"
    assert db.replay_belief("claim_A", as_of_time=ts)["rev_id"] == "r1"
    assert db.replay_belief("claim_A", scope=card["scope"])["rev_id"] == "r2"
    assert db.replay_belief("claim_A")["rev_id"] == "r3"
    assert db.search("候选队列信号")


def test_blast_radius_cycle_and_persisted_invalidation(writer, card):
    publish(writer, "claim_revision", card)
    for up, down, kind in [("qc_params_v1","deg_table","table"), ("deg_table","claim_A","claim"),
                           ("deg_table","fig_1","figure"), ("fig_1","deg_table","table")]:
        publish(writer, "lineage_link", dict(upstream_id=up, upstream_hash="v1", downstream_id=down, downstream_kind=kind))
    assert writer.index.blast_radius("qc_params_v1", new_hash="v1") == []
    t = perf_counter()
    assert writer.index.blast_radius("qc_params_v1", "v2") == ["claim_A", "deg_table", "fig_1"]
    assert perf_counter() - t < 1
    assert writer.index.replay_belief("claim_A")["stale"] == 0
    assert writer.mark_stale("qc_params_v1", "v2") == ["claim_A", "deg_table", "fig_1"]
    def projection_rows():
        with writer.index.connection() as db:
            return {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}")]
                    for table, order in (("invalidations", "node_id,accepted_seq"),
                                         ("artifacts", "node_id"), ("claims", "rev_id"))}
    before = projection_rows()
    assert len(before["invalidations"]) == 3
    writer.index.rebuild_from_ssot(writer.repo)
    assert projection_rows() == before
    assert writer.index.replay_belief("claim_A")["stale"] == 1
    assert writer.index.replay_belief("claim_A", as_of_seq=1)["stale"] == 0
    with writer.index.connection() as db:
        assert db.execute("SELECT stale FROM artifacts WHERE node_id='fig_1'").fetchone()[0] == 1


def test_negative_vault_and_preregistration(writer):
    meta = dict(claim_id="claim_A", dataset_id="pilot")
    design = dict(hypothesis_id="h1", pre_registered_threshold=0.05, covariates=["age"])
    for outcome in ("positive", "negative"):
        run = dict(run_id=outcome, **meta, mode="confirmatory", outcome=outcome)
        with pytest.raises(ValueError, match="prior registration"):
            writer.record_run_receipt(**run)
        writer.pre_register_run(outcome, **meta, **design)
        with pytest.raises(ValueError, match="registration"):
            writer.record_run_receipt(**run, pre_registered_threshold=0.9)
        result = writer.record_run_receipt(**run)
        assert result["pre_registered_threshold"] == 0.05
        assert (writer.repo / f"accepted/episodes/negative_vault/{outcome}.json").is_file()
    for count in range(1,4):
        result = writer.record_run_receipt(**meta, run_id=f"ex{count}", mode="exploratory", outcome="null")
        assert result["exploratory_count"] == count
        assert result["multiple_testing_warning"] == (count >= 3)

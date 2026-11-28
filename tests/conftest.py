import pytest

from researchos.config import ResearchOSConfig
from researchos.daemon import ResearchDaemon


@pytest.fixture
def config(tmp_path):
    return ResearchOSConfig(data_dir=tmp_path / "data", repo_dir=tmp_path / "repo",
                            db_path=tmp_path / "db" / "index.sqlite", worktrees_dir=tmp_path / "boxes",
                            cortex_dir=tmp_path / "cortex", knowledge_hub_dir=tmp_path / "knowledge",
                            l3_secret="local-operator-test")


@pytest.fixture
def daemon(config):
    d = ResearchDaemon(config)
    yield d
    d.close()


@pytest.fixture
def writer(daemon):
    return daemon.writer


@pytest.fixture
def card():
    return dict(claim_id="claim_A", rev_id="r1", statement="候选队列信号", status="hypothesis",
                scope=dict(species="human", disease="OSCC", modality="RNA", cohort="pilot"))


def approved(w, kind, payload, markdown="", expires_at=None):
    pid = w.submit_proposal(kind, payload, markdown)["proposal_id"]
    w.record_l1_check(pid)
    w.record_red_review(pid, True, "Reviewed cohort and source")
    w.issue_l3_approval(pid, "operator", expires_at)
    return pid


def publish(w, kind, payload, markdown=""):
    return w.apply_proposal(approved(w, kind, payload, markdown))

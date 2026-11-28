import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from researchos.mcp_server import mcp
from researchos.io_utils import git
from researchos.server import create_app


def test_doctor_readiness(tmp_path):
    cortex, knowledge = tmp_path / "cortex", tmp_path / "knowledge"
    cortex.mkdir()
    knowledge.mkdir()
    git(cortex, "init", "-q")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESEARCHOS_")}
    env.update(RESEARCHOS_DATA_DIR=str(tmp_path / "state"), RESEARCHOS_CORTEX_DIR=str(cortex),
               RESEARCHOS_KNOWLEDGE_HUB_DIR=str(knowledge), PYTHONDONTWRITEBYTECODE="1")
    def doctor(*args):
        result = subprocess.run([sys.executable, "-X", "utf8", "-m", "researchos.cli", "doctor", *args],
                                cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, encoding="utf-8")
        return result.returncode, json.loads(result.stdout)

    code, report = doctor("--ready")
    assert code == 0 and report["ready"] and report["sqlite"] == "ok"
    assert report["cortex_clean"] and report["cortex_dirty_reason"] is None
    (cortex / "untracked").touch()
    code, report = doctor()
    assert code == 0 and not report["cortex_clean"] and report["cortex_dirty_reason"]
    code, report = doctor("--ready")
    assert code == 1 and not report["ready"] and not report["cortex_clean"]
    (cortex / "untracked").unlink()
    knowledge.rmdir()
    code, report = doctor("--ready")
    assert code == 1 and not report["ready"] and report["cortex_clean"] and not report["knowledge_available"]
    knowledge.mkdir()
    (tmp_path / "state/index.sqlite").write_bytes(b"invalid SQLite fixture")
    code, report = doctor("--ready")
    assert code == 1 and not report["ready"] and report["sqlite"] != "ok" and report["cortex_clean"]


def test_context_cache_and_source_verification(daemon):
    root = daemon.config.knowledge_hub_dir
    root.mkdir()
    f = root/"00_HOME_总导航.md"
    f.write_bytes("---\ntitle: 目录\n---\n# 证据\n第一行\n第二行\n".encode())
    uri = daemon.writer.register_source_pointer("s1", f.name, locator="lines 5-6")["uri"]
    c = daemon.context
    tree = c.get_l0_tree()
    assert tree == c.get_l0_tree() and tree.splitlines() == sorted(tree.splitlines()) and len(tree)<=5500
    assert "证据" in c.read_uri(uri)["text"]
    assert c.read_uri(uri,"L2", start_line=5, end_line=5)["text"] == "第一行\n"
    assert not c.read_uri(uri,"L2")["stale"]
    f.write_text("# Updated\nnew body", encoding="utf-8")
    for level in ("L1","L2"):
        read = c.read_uri(uri,level)
        assert read["stale"] and read["stale_sources"] == ["s1"] and "Updated" in read["text"]
    assert "new body" not in (daemon.config.repo_dir/"accepted/sources/s1.json").read_text(encoding="utf-8")
    for bad in ["ros://os/../control", "ros://cortex/.git/config", "ros://knowledge/secret.pdf",
                "ros://knowledge/%2e%2e/escape", "file:///anything"]:
        with pytest.raises((ValueError,FileNotFoundError)):
            c.read_uri(bad,"L2")


def test_registered_tools():
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names == {"ros_l0_tree","ros_read_uri","ros_search","ros_blast_radius","ros_replay_belief",
                     "ros_list_negative_vault","ros_submit_proposal","ros_record_negative_result"}


def test_shared_http_mcp_lifecycle_and_sse(daemon, card):
    app = create_app(daemon)
    mcp_headers = {"Accept":"application/json, text/event-stream"}
    human = {"X-ResearchOS-L3":daemon.config.l3_secret}
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/health").json()["status"] == "ok"
        tree = client.get("/l0-tree").json()["text"]
        submitted = client.post("/proposals",json={"kind":"claim_revision","payload":card,"markdown":"材料"})
        assert submitted.status_code == 201
        # Actual JSON-RPC transport shares this REST application's writer and DB.
        def tool(name, arguments):
            response = client.post("/mcp", headers=mcp_headers, json={
                "jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":arguments}})
            assert response.status_code == 200, response.text
            assert "error" not in response.json(), response.text
            return response.json()["result"]
        assert tree in tool("ros_l0_tree",{})["content"][0]["text"]
        draft = tool("ros_submit_proposal", {"kind":"claim_revision","payload":card})
        pid = json.loads(draft["content"][0]["text"])["proposal_id"]
        base = "/proposals/"+pid
        assert client.post(base+"/l1-check").json()["status"] == "L1_CHECKED"
        assert client.post(base+"/red-review",json={"passed":True,"review":"Checked"}).json()["status"] == "REVIEWED"
        assert client.post(base+"/approve",json={"approver":"human"}).status_code == 403
        token = client.post(base+"/approve",json={"approver":"human"},headers=human).json()
        assert token["proposal_id"] == pid
        result = client.post(base+"/apply").json()
        assert client.get("/claims/claim_A/replay",params={"as_of_seq":result["accepted_seq"]}).json()["rev_id"] == "r1"
        assert client.get("/search",params={"q":"候选"}).json()
        assert client.post("/blast-radius",json={"upstream_id":"missing"}).json() == []
        assert client.get("/tasks").json() == client.post("/tasks/recover").json() == []
        with client.stream("GET","/events?once=true") as response:
            assert response.headers["content-type"].startswith("text/event-stream")
            assert "event: state" in list(response.iter_lines())
        assert client.post(base+"/revert",json={"reason":"审核后撤回"},headers=human).json()["action"] == "revert"

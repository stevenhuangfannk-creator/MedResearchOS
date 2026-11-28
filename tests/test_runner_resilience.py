import asyncio
import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from researchos.config import MOUNTS, PathViolation, assert_safe_write_path
from researchos.daemon import ResearchDaemon
from researchos.io_utils import git, write_json
from researchos.runner import CortexIntegrityViolation, StaleEpochError, subprocess_call, verify_cortex_clean


@pytest.mark.parametrize("receipt,expected", [("missing","OUTCOME_UNKNOWN"), ("valid","ArtifactReady"),
                                              ("wrong_key","OUTCOME_UNKNOWN"), ("corrupt","OUTCOME_UNKNOWN")])
def test_wal_restart(daemon, receipt, expected):
    r = daemon.runner
    r.submit_task("a")
    wal = r.begin_attempt("a", "分析")
    box = Path(wal["sandbox_dir"])
    assert (r.journal / (wal["call_id"] + ".json")).exists()
    if receipt != "missing":
        artifact = r.artifact(wal, {"answer":4})
        if receipt == "wrong_key":
            artifact["idempotency_key"] = "other"
        if receipt == "corrupt":
            artifact["result"]["answer"] = 5
        write_json(box / "receipt.json", artifact, box)
    daemon.close()
    daemon.config.db_path.unlink()
    restarted = ResearchDaemon(daemon.config)
    try:
        assert restarted.index.tasks()[0]["status"] == expected
        with pytest.raises(StaleEpochError):
            restarted.runner.submit_artifact("a", 1, {})
        assert restarted.runner.recover_inflight() == []
        assert len(list(restarted.config.worktrees_dir.iterdir())) == 1
    finally:
        restarted.close()


def test_epoch_fencing(daemon):
    r = daemon.runner
    r.submit_task("one")
    first, second = [r.begin_attempt("one", "repeat") for _ in range(2)]
    assert (first["epoch"],second["epoch"]) == (1,2)
    assert (Path(second["sandbox_dir"]) / ".git").is_dir()
    assert git(Path(second["sandbox_dir"]), "remote").stdout.strip() == b""
    with pytest.raises(StaleEpochError):
        r.submit_artifact("one", 1, {"bad":True})
    assert not (Path(second["sandbox_dir"]) / "receipt.json").exists()
    r.submit_artifact("one", 2, {"ok":True})
    r.decide("one", "Reviewed")
    assert r.decide("one", "QCDecided")["status"] == "QCDecided"


def test_pool_preflight_and_fuse(daemon, monkeypatch):
    r = daemon.runner
    box = daemon.config.cortex_dir
    box.mkdir()
    git(box, "init", "-q")
    verify_cortex_clean(box)
    calls = []
    async def invoke(op, wal, prompt):
        assert (r.journal / (wal["call_id"] + ".json")).is_file()
        calls.append(op)
        assert r.recover_inflight() == []
        return {"text":prompt}
    monkeypatch.setattr(r.adapter, "invoke", invoke)
    async def scenario():
        try:
            r.submit_task("a")
            assert (await r.run("a","hello","doctor"))["status"] == "ArtifactReady"
            (box / "dirty").write_text("dirty", encoding="utf-8")
            r.submit_task("b")
            with pytest.raises(CortexIntegrityViolation):
                await r.run("b","blocked")
            assert r._task("b")["status"] == "Failed"
        finally:
            await r.stop()
    asyncio.run(scenario())
    assert calls == ["doctor"]


def test_real_local_subprocess(tmp_path):
    result = asyncio.run(subprocess_call([sys.executable, "-X", "utf8", "-c", "print('42')"],
                                         tmp_path, dict(os.environ)))
    assert result == 42


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object")
def test_windows_job_closes_descendant(tmp_path):
    import ctypes
    import subprocess
    from ctypes import wintypes
    from researchos.windows_job import WindowsJob
    # Start the parent behind a gate, just as the production launcher does.
    code = ("import subprocess,sys;sys.stdin.buffer.read(1);"
            "p=subprocess.Popen([sys.executable,'-X','utf8','-c','import time;time.sleep(8)']);"
            "print(p.pid,flush=True);p.wait()")
    p = subprocess.Popen([sys.executable,"-X","utf8","-c",code], cwd=tmp_path,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    job = WindowsJob(p.pid)
    child_handle = None
    try:
        if not job.handle:
            pytest.skip("Host policy restricts job nesting")
        p.stdin.write(b"1")
        p.stdin.close()
        pid = int(p.stdout.readline())
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE,wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        child_handle = kernel.OpenProcess(0x00100000, False, pid)
        assert child_handle
        assert kernel.WaitForSingleObject(child_handle,0) == 258
        job.close()
        assert kernel.WaitForSingleObject(child_handle,2000) == 0
    finally:
        job.close()
        if child_handle:
            kernel.CloseHandle(child_handle)
        p.kill()
        p.wait()
        p.stdin.close()
        p.stdout.close()


def test_path_boundaries(tmp_path):
    for target in [MOUNTS[0] / "foo", MOUNTS[1] / "bar", tmp_path/"../outside", tmp_path/"x:stream"]:
        with pytest.raises(PathViolation):
            assert_safe_write_path(target, tmp_path)
    if os.name == "nt":
        for mount in MOUNTS:
            with pytest.raises(PathViolation):
                assert_safe_write_path(mount / "foo", mount)
    target = tmp_path/"outside"
    target.mkdir()
    root = tmp_path/"inside"
    root.mkdir()
    link = root/"link"
    if os.name == "nt":
        from _winapi import CreateJunction
        CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    with pytest.raises(PathViolation):
        assert_safe_write_path(link/"escaped", root)


def test_hub_adapter_isolated_dispatch(daemon, monkeypatch):
    r = daemon.runner
    hub = daemon.config.cortex_dir / "local_extensions/cross_agent_hub"
    hub.mkdir(parents=True)
    (hub / "__init__.py").write_text("from pathlib import Path\nRUNS_DIR = Path(__file__).parent / 'runs'", encoding="utf-8")
    (hub / "cli.py").write_text(
        "import sys,json,os\nfrom cross_agent_hub import RUNS_DIR\n"
        "from pathlib import Path\nhome=Path(os.environ['CODEX_HOME'])\nhome.mkdir()\nRUNS_DIR.mkdir()\n"
        "print(json.dumps(dict(args=sys.argv[1:],runs=str(RUNS_DIR),home=str(home),"
        "secret_present='RESEARCHOS_L3_SECRET' in os.environ)))", encoding="utf-8")
    import researchos.runner as mod
    call = mod.subprocess_call
    monkeypatch.setenv("RESEARCHOS_L3_SECRET", "parent-only-test-value")
    async def local_python(argv, box, env):
        assert "RESEARCHOS_L3_SECRET" not in env
        return await call([sys.executable, *argv[1:]], box, env)
    monkeypatch.setattr(mod, "subprocess_call", local_python)
    r.submit_task("unit")
    wal = r.begin_attempt("unit", "hello")
    result = asyncio.run(r.adapter.invoke("dispatch", wal, "hello"))
    args = result["args"]
    assert args[0] == "dispatch"
    assert args.count("--sandbox") == 1 and args[args.index("--sandbox")+1] == "read-only"
    assert "--lean" in args and "--ephemeral" in args
    assert not result["secret_present"]
    box = Path(wal["sandbox_dir"])
    for path, expected in [(result["home"], box / "codex-home"), (result["runs"], box / "runs" / wal["idempotency_key"])]:
        assert Path(path).resolve(strict=True) == expected
    assert not (hub/"runs").exists()


def test_descendant_change_trips_cortex_fuse(tmp_path):
    cortex = tmp_path / "cortex"
    cortex.mkdir()
    git(cortex, "init", "-q")
    verify_cortex_clean(cortex)
    child = "from pathlib import Path;import sys;Path(sys.argv[1]).write_bytes(b'fixture')"
    worker = ("import subprocess,sys;subprocess.run([sys.executable,'-X','utf8','-c',*sys.argv[1:]],"
              "check=True);print('true')")
    target = cortex / "untracked"
    assert asyncio.run(subprocess_call([sys.executable, "-X", "utf8", "-c", worker, child, target],
                                       tmp_path, dict(os.environ)))
    assert target.exists()
    with pytest.raises(CortexIntegrityViolation):
        verify_cortex_clean(cortex)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL")
def test_acl_denies_worker_and_descendant(tmp_path):
    mount = tmp_path / "ro_mount"
    mount.mkdir()
    icacls = shutil.which("icacls")
    if not icacls:
        pytest.skip("icacls unavailable")
    who = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True)
    sid = "*" + next(csv.reader([who.stdout.decode("ascii", "replace").strip()]))[-1]
    probe = ("import json,sys\nfrom pathlib import Path\ntry:\n Path(sys.argv[1]).write_bytes(b'test')\n"
             "except PermissionError:\n print('true')\nelse:\n print('false')")
    worker = ("import json,subprocess,sys\nfrom pathlib import Path\nmount=Path(sys.argv[1])\n"
              "try:\n (mount/'worker').write_bytes(b'test')\nexcept PermissionError:\n denied=True\nelse:\n denied=False\n"
              "child=subprocess.check_output([sys.executable,'-X','utf8','-c',sys.argv[2],str(mount/'child')])\n"
              "print(json.dumps([denied,json.loads(child)]))")
    applied = False
    try:
        result = subprocess.run([icacls, str(mount), "/deny", sid + ":(OI)(CI)(WD,AD)"], capture_output=True)
        if result.returncode:
            pytest.skip("icacls could not set the temporary deny ACE")
        applied = True
        assert asyncio.run(subprocess_call([sys.executable, "-X", "utf8", "-c", worker, mount, probe],
                                           tmp_path, dict(os.environ))) == [True, True]
        assert not list(mount.iterdir())
    finally:
        if applied:
            removal = subprocess.run([icacls, str(mount), "/remove:d", sid], capture_output=True)
            if removal.returncode:
                subprocess.run([icacls, str(mount), "/reset"], capture_output=True, check=True)


def test_recover_completed_hub_before_stdout_handoff(daemon):
    r = daemon.runner
    r.submit_task("paid")
    wal = r.begin_attempt("paid", "query")
    box = Path(wal["sandbox_dir"])
    run = box / "runs" / wal["idempotency_key"] / "hub-run"
    run.mkdir(parents=True)
    (run / "prompt.md").write_bytes(b"query")
    write_json(run / "last_message.md", {"status": "ok"}, box)
    write_json(run / "meta.json", dict(exit_code=0, action="dispatch", task_id="paid", workdir=str(box)), box)
    # A local fixture stands in for the independent Hub receipt contract.
    cortex = daemon.config.cortex_dir
    write_json(cortex / "local_extensions/cross_agent_hub/schemas/worker_receipt.schema.json",
               {"type":"object","required":["status"]}, cortex)
    assert r.recover_inflight()[0]["status"] == "ArtifactReady"
    assert (box / "receipt.json").exists()


def test_adapter_rejects_shell_checks(daemon):
    r = daemon.runner
    r.submit_task("qc")
    wal = r.begin_attempt("qc", "check")
    with pytest.raises(ValueError, match="declarative"):
        asyncio.run(r.adapter.invoke("qc-contract", wal, '{"l1_checks":["arbitrary command"]}'))

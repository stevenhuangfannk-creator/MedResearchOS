"""Durable leases, fenced artifact handoff and bounded external worker pool."""
import asyncio
import json
import os
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import assert_safe_write_path, guarded_path
from .io_utils import canonical, digest, git, ident, now, read_json, write_bytes, write_json
from .store import key, serialized
from .windows_job import WindowsJob


class StaleEpochError(ValueError):
    pass


class CortexIntegrityViolation(RuntimeError):
    pass


def verify_cortex_clean(cortex_dir):
    if not cortex_dir.exists():
        return
    try:
        result = git(cortex_dir, "status", "--porcelain", "--untracked-files=normal", check=False)
    except OSError as exc:
        raise CortexIntegrityViolation(f"Cortex Git status could not run: {exc}") from exc
    if result.returncode:
        raise CortexIntegrityViolation("Cortex Git status is unavailable")
    if result.stdout.strip():
        raise CortexIntegrityViolation(f"Cortex has {len(result.stdout.splitlines())} changed Git status entries")


async def subprocess_call(argv, cwd, env):
    # The launcher waits for a byte so descendants cannot outrun Job assignment.
    gate = ("import subprocess,sys; "
            "sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL) "
            "if sys.stdin.buffer.read(1)==b'1' else 125)")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-X", "utf8", "-I", "-B", "-c", gate, *map(str, argv), cwd=cwd, env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    job = WindowsJob(proc.pid)
    try:
        stdout, stderr = await proc.communicate(b"1")
        if proc.returncode:
            raise RuntimeError(stderr.decode("utf-8", "replace")[-2000:] or f"Worker exit {proc.returncode}")
        return json.loads(stdout.decode("utf-8"))
    finally:
        job.close()
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()


class CrossAgentHub:
    def __init__(self, config):
        self.config = config

    async def invoke(self, operation, wal, prompt):
        if operation not in {"doctor", "dispatch", "qc-contract"}:
            raise ValueError("Unknown Hub operation")
        box = assert_safe_write_path(wal["sandbox_dir"], self.config.worktrees_dir)
        cortex = self.config.cortex_dir
        cli = guarded_path(cortex / "local_extensions/cross_agent_hub/cli.py", cortex)
        python = guarded_path(cortex / ".venv/Scripts/python.exe", cortex)
        args = [python, "-X", "utf8", "-B"]
        if operation == "dispatch":
            # The stock CLI hardcodes package-relative runs/. Redirect its constants
            # in the child before cli.py imports its consumers. Cortex stays read-only.
            bootstrap = ("import os,runpy,sys;from pathlib import Path;"
                         "sys.argv=sys.argv[1:];sys.path.insert(0,str(Path(sys.argv[0]).parents[1]));"
                         "import cross_agent_hub as h;h.RUNS_DIR=Path.cwd()/'runs'/os.environ['RESEARCHOS_ATTEMPT_KEY'];"
                         "h.PROJECTS_DIR=h.RUNS_DIR/'projects';runpy.run_path(sys.argv[0],run_name='__main__')")
            args += ["-I", "-c", bootstrap]
        args += [cli, operation]
        if operation == "dispatch":
            file = box / "prompt.md"
            write_bytes(file, prompt.encode("utf-8"), box)
            assert_safe_write_path(box / "runs", box).mkdir(exist_ok=True)
            args += ["--workdir", box, "--prompt-file", file, "--task-id", wal["task_id"],
                     "--sandbox", "read-only", "--lean", "--ephemeral"]
        elif operation == "qc-contract":
            contract = box / "contract.json"
            spec = json.loads(prompt)
            if not isinstance(spec, dict) or spec.get("l1_checks"):
                raise ValueError("Hub qc-contract accepts declarative path checks only; l1_checks runs shell commands")
            write_json(contract, spec, box)
            args += ["--repo", box, "--contract", contract]
        env = dict(os.environ)
        env.pop("RESEARCHOS_L3_SECRET", None)
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", RESEARCHOS_ATTEMPT_KEY=wal["idempotency_key"],
                   CODEX_HOME=str(box / "codex-home"),
                   TEMP=str(box), TMP=str(box), GIT_OPTIONAL_LOCKS="0")
        return await subprocess_call(args, box, env)

    def completed_dispatch(self, wal, box):
        """Recover a completed Hub call if researchd died before wrapping stdout."""
        runs = guarded_path(box / "runs" / ident(wal["idempotency_key"]), box)
        metas = list(runs.glob("*/meta.json"))
        if len(metas) != 1:
            return None
        path = guarded_path(metas[0], box)
        meta = read_json(path)
        if (meta.get("exit_code") != 0 or meta.get("action") != "dispatch"
                or meta.get("task_id") != wal["task_id"] or Path(meta["workdir"]) != box):
            return None
        prompt = guarded_path(path.parent / "prompt.md", box).read_bytes()
        if wal["prompt_sha256"] not in {digest(prompt), digest(prompt.replace(b"\r\n", b"\n"))}:
            return None
        last = guarded_path(path.parent / "last_message.md", box).read_text(encoding="utf-8")
        receipt = json.loads(last)
        cortex = self.config.cortex_dir
        schema = guarded_path(cortex / "local_extensions/cross_agent_hub/schemas/worker_receipt.schema.json", cortex)
        if not Draft202012Validator(read_json(schema)).is_valid(receipt):
            return None
        return ResearchRunner.artifact(wal, dict(meta, receipt=receipt, last_message=last))


class ResearchRunner:
    def __init__(self, config, writer, index):
        self.config, self.writer, self.index = config, writer, index
        self.lock = writer.lock
        self.journal = config.repo_dir / "control/inflight"
        self.adapter = CrossAgentHub(config)
        self.queue = asyncio.Queue()
        self.workers = []
        self.active = set()

    def _task_path(self, tid):
        return assert_safe_write_path(self.journal / "tasks" / (ident(tid) + ".json"), self.config.repo_dir)

    def _task(self, tid):
        return read_json(self._task_path(tid))

    def _project_task(self, task):
        with self.index.connection() as db:
            db.execute("INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?)", (
                task["task_id"], task["status"], task["current_epoch"], canonical(task["payload"]).decode(),
                task["events"][-1]["at"]))
            db.execute("DELETE FROM task_events WHERE task_id=?", (task["task_id"],))
            db.executemany("INSERT INTO task_events(task_id,epoch,event_type,payload_json,created_at) VALUES(?,?,?,?,?)",
                           [(task["task_id"], e["epoch"], e["status"], canonical(e["detail"]).decode(), e["at"])
                            for e in task["events"]])

    def _event(self, task, status, detail=None):
        task["events"].append(dict(status=status, epoch=task["current_epoch"], at=now(), detail=detail or {}))
        task["status"] = status
        write_json(self._task_path(task["task_id"]), task, self.config.repo_dir)
        self._project_task(task)
        return task

    @serialized
    def submit_task(self, task_id, payload=None):
        path = self._task_path(task_id)
        if path.exists():
            raise ValueError("Duplicate task")
        return self._event(dict(task_id=task_id, payload=payload or {}, current_epoch=0, events=[]), "Submitted")

    @serialized
    def begin_attempt(self, task_id, prompt):
        task = self._task(task_id)
        if task["status"] in {"QCDecided", "Rejected", "ArtifactReady", "Reviewed"}:
            raise ValueError("Task already produced a result")
        epoch = task["current_epoch"] + 1
        box = assert_safe_write_path(self.config.worktrees_dir / f"{ident(task_id)}_e{epoch}", self.config.worktrees_dir)
        call = key()
        wal = dict(call_id=call, task_id=task_id, epoch=epoch, prompt_sha256=digest(prompt.encode("utf-8")),
                   idempotency_key=key(), sandbox_dir=str(box), started_at=now(), status="INFLIGHT")
        path = self.journal / (call + ".json")
        # Persist intent first. Recovery can reconstruct a lease even before mkdir.
        write_json(path, wal, self.config.repo_dir)
        task.update(current_epoch=epoch, call_id=call)
        self._event(task, "Leased")
        try:
            box.parent.mkdir(parents=True, exist_ok=True)
            # Independent refs and objects keep a worker's local Git writes fenced.
            if box.exists():
                raise ValueError("Attempt directory already exists")
            git(self.config.repo_dir, "clone", "--quiet", "--no-hardlinks", "--", str(self.config.repo_dir), str(box))
            git(box, "remote", "remove", "origin")
        except Exception as exc:
            self._close_attempt(task, wal, "Failed", {"error": str(exc)})
            raise
        return wal

    def _lease(self, task_id, epoch):
        task = self._task(task_id)
        if task["current_epoch"] != epoch or task["status"] != "Leased":
            raise StaleEpochError("Lease expired or attempt already closed")
        path = assert_safe_write_path(self.journal / (ident(task["call_id"]) + ".json"), self.config.repo_dir)
        wal = read_json(path)
        if (wal["task_id"], wal["epoch"], wal["status"]) != (task_id, epoch, "INFLIGHT"):
            raise StaleEpochError("Attempt is no longer active")
        return task, wal

    def _box(self, wal):
        box = self.config.worktrees_dir / f"{ident(wal['task_id'])}_e{int(wal['epoch'])}"
        if Path(wal["sandbox_dir"]) != box:
            raise ValueError("Sandbox identity mismatch")
        return assert_safe_write_path(box, self.config.worktrees_dir)

    @staticmethod
    def artifact(wal, result):
        bindings = {k: wal[k] for k in ("task_id", "epoch", "call_id", "idempotency_key", "prompt_sha256")}
        return dict(bindings, status="COMPLETE", result=result, result_sha256=digest(canonical(result)))

    def _close_attempt(self, task, wal, state, detail=None):
        self._event(task, state, detail)
        wal = dict(wal, status=state)
        write_json(self.journal / (ident(wal["call_id"]) + ".json"), wal, self.config.repo_dir)
        return task

    @serialized
    def submit_artifact(self, task_id, epoch, result):
        task, wal = self._lease(task_id, epoch)
        box = self._box(wal)
        receipt = self.artifact(wal, result)
        write_json(box / "receipt.json", receipt, box)
        return self._close_attempt(task, wal, "ArtifactReady", {"result_sha256": receipt["result_sha256"]})

    @serialized
    def recover_inflight(self):
        recovered = []
        for p in guarded_path(self.journal / "tasks", self.config.repo_dir).glob("*.json"):
            self._project_task(read_json(guarded_path(p, self.journal)))
        records = [read_json(guarded_path(p, self.journal)) for p in self.journal.glob("*.json")]
        for wal in sorted(records, key=lambda w: (w["task_id"], -w["epoch"])):
            if wal["status"] != "INFLIGHT" or wal["call_id"] in self.active:
                continue
            task = self._task(wal["task_id"])
            epoch = wal["epoch"]
            if epoch < task["current_epoch"] or (epoch == task["current_epoch"] and task["status"] != "Leased"):
                wal["status"] = "SUPERSEDED" if epoch < task["current_epoch"] else task["status"]
                write_json(self.journal / (ident(wal["call_id"]) + ".json"), wal, self.config.repo_dir)
                continue
            task.update(current_epoch=epoch, call_id=wal["call_id"])
            state, detail = "OUTCOME_UNKNOWN", {}
            try:
                box = self._box(wal)
                path = guarded_path(box / "receipt.json", box)
                artifact = read_json(path) if path.exists() else self.adapter.completed_dispatch(wal, box)
                if artifact and artifact == self.artifact(wal, artifact["result"]):
                    if not path.exists():
                        write_json(path, artifact, box)
                    state, detail = "ArtifactReady", {"result_sha256": artifact["result_sha256"]}
            except (OSError, KeyError, ValueError, TypeError):
                pass
            recovered.append(self._close_attempt(task, wal, state, detail))
        return recovered

    @serialized
    def decide(self, task_id, status, reason=""):
        task = self._task(task_id)
        if (task["status"], status) not in {("ArtifactReady","Reviewed"), ("Reviewed","QCDecided"),
                                            ("ArtifactReady","Rejected"), ("Reviewed","Rejected")}:
            raise ValueError("Invalid review transition")
        return self._event(task, status, {"reason": reason})

    async def start(self, size=2):
        if not self.workers:
            self.workers = [asyncio.create_task(self._worker()) for _ in range(size)]

    async def stop(self):
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        await self.writer.queue.join()
        self.active.clear()
        while not self.queue.empty():
            *_, future = self.queue.get_nowait()
            future.cancel()
            self.queue.task_done()
        self.workers.clear()

    async def run(self, task_id, prompt, operation="dispatch"):
        await self.start()
        result = asyncio.get_running_loop().create_future()
        await self.queue.put((task_id, prompt, operation, result))
        return await asyncio.shield(result)

    @serialized
    def _activate(self, task_id, prompt):
        wal = self.begin_attempt(task_id, prompt)
        self.active.add(wal["call_id"])
        return wal

    @serialized
    def _fail(self, task_id, epoch, state, message):
        task, wal = self._lease(task_id, epoch)
        return self._close_attempt(task, wal, state, {"error": message})

    async def _worker(self):
        while True:
            tid, prompt, operation, future = await self.queue.get()
            wal = None
            invoked = False
            try:
                wal = await self.writer.execute(self._activate, tid, prompt)
                await asyncio.to_thread(verify_cortex_clean, self.config.cortex_dir)
                invoked = True
                try:
                    result = await self.adapter.invoke(operation, wal, prompt)
                finally:
                    await asyncio.to_thread(verify_cortex_clean, self.config.cortex_dir)
                task = await self.writer.execute(self.submit_artifact, tid, wal["epoch"], result)
                future.set_result(task)
            except asyncio.CancelledError:
                future.cancel()
                raise
            except Exception as exc:
                if wal:
                    state = "OUTCOME_UNKNOWN" if invoked else "Failed"
                    try:
                        await self.writer.execute(self._fail, tid, wal["epoch"], state, str(exc))
                    except StaleEpochError:
                        pass
                future.set_exception(exc)
            finally:
                if wal:
                    self.active.discard(wal["call_id"])
                self.queue.task_done()

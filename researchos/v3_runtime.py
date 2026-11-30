"""Isolated pilot worker and researchd's durable decision broker.

The worker entry point uses only the standard library, including inside a locked OCI image.
"""
import ast
import ctypes
import csv
import hashlib
import json
import math
import os
import re
import statistics as stats
import sys
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace


OUTPUT_LIMIT = 32 * 1024 * 1024


def _write_result(name, data):
    # The trusted worker is the sole writer. Check before any write, including large JSON products.
    if sum(p.stat().st_size for p in Path.cwd().iterdir()) + len(data) > OUTPUT_LIMIT:
        raise ValueError("Scratch output quota exceeded")
    Path(name).write_bytes(data)


def _custom(code, dataset, upstream):
    """Small Python analysis surface. Host modules and arbitrary native calls are never exposed."""
    used = 0
    def reserve(size):
        nonlocal used
        used += size
        if used > 8 * 1024 * 1024:
            raise ValueError("Scratch output quota exceeded")

    class Output:
        def __init__(self, name, mode):
            self.file = open(name, mode, encoding=None if "b" in mode else "utf8")
        def write(self, data):
            reserve(len(data.encode("utf8") if isinstance(data, str) else data))
            return self.file.write(data)
        def close(self):
            self.file.close()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.close()

    def step_open(path, mode="r", **kwargs):
        if Path(path).absolute() == dataset:
            if mode not in ("r", "rt", "rb"):
                raise PermissionError("The declared vault dataset is read-only")
            if set(kwargs) - {"encoding", "newline"}:
                raise ValueError("Unsupported open options")
            return open(dataset, mode, **kwargs)
        # Scratch products must be flat, named analysis files. No device names, aliases or traversal.
        if (not re.fullmatch(r"result_[a-zA-Z0-9_-]{1,48}\.(?:txt|csv|json)", str(path)) or
                mode not in {"w", "wb", "r", "rb"}):
            raise PermissionError("Path outside the declared input and scratch outputs")
        reserve(512)
        return Output(path, mode) if "w" in mode else open(path, mode)

    def emit(*args, sep=" ", end="\n", flush=False):
        line = (sep.join(map(str, args)) + end).encode("utf8")
        reserve(len(line))
        sys.stdout.buffer.write(line)
        if flush:
            sys.stdout.buffer.flush()

    class InputPath:
        def __init__(self, path):
            self.value = str(path)
        def read_text(self, encoding="utf8"):
            with step_open(self.value, "r", encoding=encoding) as stream:
                return stream.read()
        def read_bytes(self):
            with step_open(self.value, "rb") as stream:
                return stream.read()
        def write_text(self, data, encoding="utf8"):
            with step_open(self.value, "w", encoding=encoding) as stream:
                return stream.write(data)
        def write_bytes(self, data):
            with step_open(self.value, "wb") as stream:
                return stream.write(data)

    modules = {"pathlib": SimpleNamespace(Path=InputPath), "os": SimpleNamespace(environ=dict(os.environ), getenv=os.getenv, getpid=os.getpid),
               "time": SimpleNamespace(sleep=time.sleep), "sys": SimpleNamespace(argv=["worker", str(dataset)]),
               "json": SimpleNamespace(loads=json.loads, dumps=json.dumps),
               "csv": SimpleNamespace(DictReader=csv.DictReader)}
    def importer(name, *args):
        if name not in modules:
            raise PermissionError("Module unavailable in local worker")
        return modules[name]

    allowed_attrs = {"Path", "read_text", "read_bytes", "write_text", "write_bytes", "environ", "get", "getenv", "getpid", "sleep", "argv", "loads", "dumps", "DictReader",
                     "read", "readline", "write", "close", "append", "items", "keys", "values", "strip", "split"}
    nodes = (ast.Module, ast.Import, ast.ImportFrom, ast.alias, ast.Expr, ast.Constant, ast.Name, ast.Load,
             ast.Store, ast.Attribute, ast.Call, ast.keyword, ast.Assign, ast.Subscript, ast.Compare, ast.cmpop,
             ast.Assert, ast.If, ast.While, ast.For, ast.Break, ast.Continue, ast.Pass, ast.With, ast.withitem,
             ast.List, ast.Tuple, ast.Dict, ast.BinOp, ast.operator, ast.UnaryOp, ast.unaryop, ast.BoolOp,
             ast.boolop, ast.Try, ast.ExceptHandler, ast.Raise, ast.ListComp, ast.comprehension, ast.AugAssign, ast.JoinedStr, ast.FormattedValue)
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if not isinstance(node, nodes) or (isinstance(node, ast.Attribute) and
                (node.attr not in allowed_attrs or not isinstance(node.ctx, ast.Load))):
            raise PermissionError("Unsupported operation in local analysis script")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise PermissionError("Private names are unavailable")
        if isinstance(node, ast.ImportFrom) and (node.level or any(a.name not in allowed_attrs for a in node.names)):
            raise PermissionError("Unsupported import")
    env = {"__builtins__": dict(__import__=importer, print=emit, open=step_open, len=len, sum=sum, min=min,
                                max=max, float=float, int=int, str=str, abs=abs, range=range, list=list,
                                PermissionError=PermissionError, ValueError=ValueError, RuntimeError=RuntimeError,
                                dict=dict, enumerate=enumerate, round=round, sorted=sorted),
           "dataset_path": str(dataset), "INPUT_PATH": str(dataset), "upstream_metrics": upstream, "metrics": {}}
    exec(compile(tree, "<analysis>", "exec"), env)
    return env["metrics"]


def _pilot(config, path):
    mode = config["mode"]
    metrics, witnesses, arms = {}, {}, {}
    design, contrast = [[1]], [1]

    def metric(key, value, unit, bounds=None):
        lo, hi = bounds if bounds else (None, None)
        metrics[key] = dict(value=value, unit=unit, ci_lo=lo, ci_hi=hi)

    if mode == "custom_script":
        metrics = _custom(config["custom_code"], path, config["upstream_metrics"])
    else:
        with path.open(encoding="utf-8-sig", newline="") as source:
            fmt = config["format"]
            if fmt == "json":
                obj = json.load(source)
                rows = obj["rows"] if isinstance(obj, dict) else obj
            elif fmt in {"csv", "tsv"}:
                rows = list(csv.DictReader(source, delimiter="\t" if fmt == "tsv" else ","))
            else:
                raise ValueError("This starter card needs a CSV, TSV or tabular JSON matrix")
        donors = {r["donor"] for r in rows}
        metric("n_donors", len(donors), "donors")
        if mode == "ambient_decont_sensitivity":
            samples = defaultdict(list)
            for r in rows:
                samples[r["donor"], r["condition"]].append(r)
            for arm in ("tracer", "empty_droplet"):
                positive, reference, negative, target = defaultdict(list), defaultdict(list), [], {}
                for (donor, condition), sample in samples.items():
                    empty = [float(r["col1a1"]) for r in sample if r["cell_type"] == "empty"]
                    background = stats.mean(empty)
                    corrected = defaultdict(list)
                    for r in sample:
                        correction = float(r["ambient_tracer"]) if arm == "tracer" else background
                        corrected[r["cell_type"]].append(float(r["col1a1"]) - correction)
                    positive[donor].append(stats.mean(corrected["fibroblast"]))
                    reference[donor].append(stats.mean(float(r["fibro_reference"]) for r in sample))
                    negative.append(abs(stats.mean(corrected["empty"])))
                    target[donor, condition] = stats.mean(corrected["myeloid"])
                pos, ref = ([stats.mean(v) for v in group.values()] for group in (positive, reference))
                witnesses[arm] = dict(negative=max(negative), estimated=stats.mean(pos), reference=stats.mean(ref),
                                      estimated_var=stats.variance(pos), reference_var=stats.variance(ref))
                if not evaluate_sentinel_witness(exec_ok=True, schema_ok=True, **witnesses[arm]).tech_qc_pass:
                    continue
                diffs = [target[d, "injury"] - target[d, "sham"] for d in sorted(donors)]
                # Conservative two-sided Student 95% critical values (round df down above 10).
                critical = [12.707, 4.303, 3.183, 2.777, 2.571, 2.447, 2.365, 2.307, 2.263, 2.229]
                half = critical[min(len(diffs)-2, 9)] * stats.stdev(diffs) / math.sqrt(len(diffs))
                mean = stats.mean(diffs)
                arms[arm] = [mean-half, mean+half]
                metric("paired_effect_" + arm, mean, "counts", arms[arm])
            if set(arms) != set(witnesses):
                arms.clear()
                metrics = {"n_donors": metrics["n_donors"]}
        elif mode == "collinear_grn_audit":
            design = [[1, float(r["tf_a"]), float(r["tf_b"])] for r in rows]
            contrast = [0, 1, -1]
            if config["batch_confounded"]:
                # Test the actual condition coefficient conditional on batch.
                conditions = sorted({r["condition"] for r in rows})
                batches = sorted({r["batch"] for r in rows})[1:]
                design = [[1, int(r["condition"] == conditions[-1]),
                           *(int(r["batch"] == b) for b in batches)] for r in rows]
                contrast = [0, 1, *([0]*len(batches))]
        elif mode == "hto_rescue":
            tags = [h for h in rows[0] if h.lower().startswith("hto_")]
            if len(tags) < 2:
                raise ValueError("HTO rescue requires at least two hto_ count columns")
            gaps = []
            for r in rows:
                logs = sorted(math.log1p(float(r[h])) for h in tags)
                gaps.append(logs[-1] - logs[-2])
            metric("median_hto_log_gap", stats.median(gaps), "log ratio")
    # Each metric references the immutable row from which its reported value can be reconstructed.
    table = {"columns": ["metric", "value", "unit", "ci_lo", "ci_hi"],
             "rows": [dict(metric=k, **v) for k, v in metrics.items()]}
    data = json.dumps(table, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    if len(data) > 10 * 1024 * 1024 or len(metrics) > 128:
        raise ValueError("Step output exceeds attachment limit")
    _write_result("table.json", data)
    for i, m in enumerate(metrics.values()):
        m.update(source_artifact_sha256=hashlib.sha256(data).hexdigest(), locator=f"/rows/{i}")
    _write_result("metrics.json", json.dumps(metrics, allow_nan=False).encode())
    _write_result("checks.json", json.dumps(dict(witnesses=witnesses, arms=arms, matrix=design,
                                                contrast=contrast), allow_nan=False).encode())


if __name__ == "__main__":
    # Reuse the same trusted witness checker on both sides of the target-release boundary.
    sys.path.insert(0, "/kernel" if str(Path(__file__)) == "/worker.py" else str(Path(__file__).resolve().parents[1]))
    from researchos.v3_evolution import evaluate_sentinel_witness
    # The parent sends the config only after the process tree has a lifetime owner.
    if os.name == "posix":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_LIMIT, OUTPUT_LIMIT))
    config = json.load(sys.stdin)
    path = Path(sys.argv[1])
    if config.get("certified_input"):
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != config["certified_input"]:
                raise ValueError("VAULT_INTEGRITY_VIOLATION")
    _pilot(config, path)
    sys.exit(0)


import shutil
import signal
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from uuid import uuid4

from .blobs import MAX_BLOB_BYTES
from .config import guarded_path
from .io_utils import ident, now
from .v3_contracts import (Claim, Execution, Fanout, Join, SealedPlanManifest, canonical_json,
                           check_digest, digest, interval, number, topological_order)
from .v3_dag import (BranchResult, ExposureLedger, GateBinding, GateQC, TaskDAG, assess_design,
                     convergence_join, evaluate_decision_gate)
from .v3_evolution import evaluate_sentinel_witness
from .v3_memory import DAY, RunSpool
from .v3_router import CacheKey, MethodCard, MethodRegistry, TierCache
from .windows_job import ExtendedLimits, WindowsJob
from .workspace_db import (COMMANDS, WorkspaceDB, WorkspaceError, _apply_command, _insert, _rows)


CARDS = {"card_hto_clr_snr_v1": "01a_hto_demux", "card_ambient_decontx_v1": "01b_ambient_rna",
         "card_ambient_soupx_v1": "01b_ambient_rna", "card_donor_pseudobulk_de_v1": "10a_identifiable_de",
         "card_collinear_grn_audit_v1": "03_regulon_epigenetics"}
SLOTS = {"hto_rescue": "01a_hto_demux", "ambient_decont_sensitivity": "01b_ambient_rna",
         "collinear_grn_audit": "03_regulon_epigenetics", "custom_script": "99_frontier_sandbox"}
ACTIVE = {"QUEUED", "RUNNING", "SEALED"}
QUOTA = OUTPUT_LIMIT


def _oci_config():
    distro = os.getenv("RESEARCHOS_WSL_DISTRO", "")
    image = os.getenv("RESEARCHOS_OCI_IMAGE", "")
    if os.name == "nt" and re.fullmatch(r"[A-Za-z0-9][\w.-]*", distro) and re.fullmatch(
            r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}", image):
        return ["wsl.exe", "-d", distro, "--exec"], image
    return None


def tier2_oci_available():
    config = _oci_config()
    if not config:
        return False
    wsl, image = config
    def probe(*args):
        return subprocess.check_output(wsl + list(args), timeout=5, stderr=subprocess.DEVNULL, text=True).strip()
    try:
        return ("wsl2" in probe("uname", "-r").lower() and
                probe("podman", "info", "--format", "{{.Host.Security.Rootless}} {{.Host.CgroupVersion}}") == "true v2"
                and probe("podman", "image", "inspect", "--format", "{{.Digest}}", image) == image.split("@")[1])
    except (OSError, subprocess.SubprocessError):
        return False


def _sealed(branch, sha, mode, epoch, steps, body):
    raw = body.get("manifest") or body.get("sealed_plan_manifest")
    if raw is not None:
        spec = dict(raw)
        claimed = spec.pop("spec_hash", None)
        for key, cls in (("execution", Execution), ("fanout", Fanout), ("join", Join)):
            spec[key] = cls(**spec[key])
        spec["claims"] = tuple(Claim(**c) for c in spec["claims"])
        plan = SealedPlanManifest(**spec)
        if (claimed and claimed != plan.spec_hash or plan.input_snapshot != sha or
                plan.registry_epoch != epoch or dict(plan.nodes) != {k: tuple(v["depends_on"]) for k,v in steps.items()}):
            raise ValueError("Sealed plan does not match the requested inputs, steps or registry")
        return plan
    arms = ("tracer", "empty_droplet") if mode == "ambient_decont_sensitivity" else ("primary",)
    claim = Claim("H1", "local pilot", "cell", "donor", "paired_mean_difference" if len(arms) == 2 else mode,
                  (-0.2, 0.2), (0.5, 1e9))
    return SealedPlanManifest(digest([branch, steps]), sha, epoch, body.get("cohort_lineage") or sha,
                              body.get("hypothesis_family") or mode, (claim,),
                              Fanout("SENSITIVITY", arms, dict.fromkeys(arms, "H1"), {"H1": 0.05}),
                              Join("ALL_PASS"), Execution(body.get("tier_floor", "TIER_1"), 0),
                              {name: step["depends_on"] for name, step in steps.items()})


def _compile(body, filename):
    query = (body.get("query") or "").lower()
    mode = body.get("workflow") or body.get("mode")
    if not mode:
        mode = ("custom_script" if body.get("custom_code") else "hto_rescue" if "hto" in query else
                "collinear_grn_audit" if re.search("共线|grn|collinear|调控", query + filename) else
                "ambient_decont_sensitivity")
    supplied = body.get("steps")
    if supplied is None:
        manifest = body.get("manifest") or body.get("sealed_plan_manifest") or {}
        supplied = [dict(step_id=k, depends_on=v) for k, v in manifest.get("nodes", {mode: []}).items()]
    if not isinstance(supplied, list) or not 1 <= len(supplied) <= 12:
        raise ValueError("Expected 1 to 12 steps")
    steps = {}
    for entry in supplied:
        step = entry if isinstance(entry, dict) else {"step_id": entry}
        key = ident(step.get("step_id") or step.get("id") or mode)
        code = step.get("custom_code", step.get("code", body.get("custom_code")))
        workflow = step.get("mode") or step.get("workflow") or ("custom_script" if code else mode)
        timeout = number(step.get("timeout_s", body.get("timeout_s", 30)))
        if (workflow not in SLOTS or key in steps or not 0 < timeout <= 300 or
                workflow == "custom_script" and (not isinstance(code, str) or not 0 < len(code) <= 65536)):
            raise ValueError("Invalid step definition")
        steps[key] = dict(mode=workflow, timeout_s=timeout, custom_code=code, depends_on=step.get("depends_on", []))
    order = topological_order({k: v["depends_on"] for k, v in steps.items()})
    return steps[order[-1]]["mode"], steps


def _validate_outputs(scratch):
    def load(name):
        path = guarded_path(scratch / name, scratch)
        if path.stat().st_size > MAX_BLOB_BYTES:
            raise ValueError("Step output exceeds attachment limit")
        return path.read_bytes()
    table = load("table.json")
    sha = hashlib.sha256(table).hexdigest()
    rows = json.loads(table)["rows"]
    metrics = json.loads(load("metrics.json"))
    if not isinstance(metrics, dict) or len(metrics) != len(rows) or len(rows) > 128:
        raise ValueError("Invalid metrics.json")
    for i, (key, metric) in enumerate(metrics.items()):
        if (not isinstance(metric, dict) or set(metric) != {"value", "unit", "ci_lo", "ci_hi",
                "source_artifact_sha256", "locator"} or not isinstance(metric["unit"], str) or not metric["unit"]
                or metric["source_artifact_sha256"] != sha or metric["locator"] != f"/rows/{i}"
                or rows[i] != dict(metric=key, **{k: metric[k] for k in ("value", "unit", "ci_lo", "ci_hi")})):
            raise ValueError("Invalid metric witness or row locator")
        number(metric["value"])
        if (metric["ci_lo"], metric["ci_hi"]) != (None, None):
            interval((metric["ci_lo"], metric["ci_hi"]))
    return table.decode(), metrics, json.loads(load("checks.json"))


class V3RuntimeManager:
    def __init__(self, daemon):
        self.d = daemon
        self.root = daemon.config.run_spool_dir
        self.scratch = guarded_path(self.root / "scratch", self.root)
        self.scratch.mkdir(exist_ok=True)
        self.path = guarded_path(self.root / "run_spool.sqlite", self.root)
        self.spool = RunSpool(self.path)
        self.ledger = ExposureLedger(self.path)
        self.registry = MethodRegistry()
        self.worker_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        self.cards = [MethodCard(k, slot, "SCOPED" if "soupx" in k else "DEFAULT", digest([k, slot, self.worker_hash]),
                                 frozenset({"d2"}) if "soupx" in k else frozenset()) for k, slot in CARDS.items()]
        self.registry.compile_registry(self.cards)
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.decision_locks = [threading.Lock() for _ in range(64)]
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="v3-step")
        self.futures, self.processes = {}, {}
        self.closed = False
        with self.spool.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY,branch TEXT,request TEXT,fingerprint TEXT,
                  base_seq INTEGER,created_at REAL,state TEXT,pack TEXT,bundle TEXT,output TEXT,
                  decision_key TEXT,decision_hash TEXT, UNIQUE(branch,request));
                CREATE TABLE IF NOT EXISTS run_receipts(run_id TEXT, step TEXT, receipt_id TEXT, key_json TEXT,
                  output_digest TEXT, attested INTEGER, PRIMARY KEY(run_id,step));
                CREATE TABLE IF NOT EXISTS run_events(run_id TEXT,seq INTEGER,state TEXT,detail TEXT,
                  PRIMARY KEY(run_id,seq));
            """)
            interrupted = db.execute("SELECT run_id FROM runs WHERE state IN ('QUEUED','RUNNING','SEALED')").fetchall()
            for (rid,) in interrupted:
                self._event(db, rid, "FAILED", "Daemon stopped during execution")
        for (rid,) in interrupted:
            for path in self.scratch.glob(ident(rid) + "_*"):
                shutil.rmtree(guarded_path(path, self.scratch))
        # If the process died between the workspace transaction and the spool acknowledgement,
        # the immutable branch event is the authority for the decision and its retry key.
        with self.d.workspace.connection("read") as workspace, self.spool.transaction() as db:
            for rid, branch in db.execute("SELECT run_id,branch FROM runs WHERE state='AWAITING_DECISION'").fetchall():
                event = workspace.execute("SELECT payload FROM branch_events WHERE branch_id=? AND idempotency_key=?",
                                          (branch, "v3-approve-"+rid)).fetchone()
                if event:
                    payload = json.loads(event[0])
                    request = payload["request_id"]
                    self._event(db, rid, "COMMITTED", "approve")
                    db.execute("UPDATE runs SET decision_key=?,decision_hash=? WHERE run_id=?",
                               (request, digest([request, "approve", payload["bundle_sha256"]]), rid))
        self.expire()

    def groups(self):
        out = dict(in_development=[], routable=[], retired_or_probation=[])
        for c in self.cards:
            status = self.registry.status(c.card_id)
            group = ("routable" if status in {"DEFAULT", "SCOPED"} else
                     "in_development" if status == "CANDIDATE" else "retired_or_probation")
            out[group].append(dict(card_id=c.card_id, slot=c.slot, scope=sorted(c.scope), status=status))
        return dict(registry_epoch=self.registry.registry_epoch, **out)

    def expire(self):
        cutoff = time.time() - DAY
        self.spool.expire(time.time())
        with self.spool.transaction() as db:
            db.execute("DELETE FROM run_events WHERE run_id IN (SELECT run_id FROM runs WHERE created_at<=?)", (cutoff,))
            db.execute("UPDATE runs SET pack=NULL,bundle=NULL,output=NULL WHERE created_at<=? AND (bundle IS NOT NULL OR pack IS NOT NULL)",
                       (cutoff,))

    @staticmethod
    def _event(db, rid, state, detail):
        db.execute("INSERT INTO run_events SELECT ?,COALESCE(MAX(seq),0)+1,?,? FROM run_events WHERE run_id=?",
                   (rid, state, detail, rid))
        db.execute("UPDATE runs SET state=? WHERE run_id=?", (state, rid))

    def _transition(self, rid, state, detail, **fields):
        with self.changed, self.spool.transaction() as db:
            row = db.execute("SELECT state FROM runs WHERE run_id=?", (rid,)).fetchone()
            if row[0] == "CANCELLED":
                return False
            for k, v in fields.items():
                db.execute(f"UPDATE runs SET {k}=? WHERE run_id=?", (canonical_json(v).decode(), rid))
            self._event(db, rid, state, detail)
            self.changed.notify_all()
            return True

    def get(self, rid):
        with self.spool.transaction() as db:
            row = db.execute("SELECT branch,base_seq,created_at,state,pack,bundle FROM runs WHERE run_id=?",
                             (rid,)).fetchone()
            if not row:
                raise WorkspaceError(404, "Unknown run")
            if row[2] <= time.time()-DAY:
                raise WorkspaceError(410, "Run expired")
            events = [dict(seq=s, state=t, step_name=u) for s, t, u in db.execute(
                "SELECT seq,state,detail FROM run_events WHERE run_id=? ORDER BY seq", (rid,))]
        return dict(run_id=rid, branch_id=row[0], base_seq=row[1], created_at=row[2], state=row[3],
                    diagnostic_pack=json.loads(row[4]) if row[4] else None,
                    decision_bundle=json.loads(row[5]) if row[5] else None, events=events)

    def _prior(self, branch, request, fingerprint):
        with self.spool.transaction() as db:
            prior = db.execute("SELECT run_id,fingerprint FROM runs WHERE branch=? AND request=?",
                               (branch, request)).fetchone()
        if prior:
            if prior[1] != fingerprint:
                raise WorkspaceError(409, "Request ID reused with a different payload")
            return self.get(prior[0])

    def start(self, branch, body):
        fingerprint = digest(body)
        request = ident(body["request_id"])
        if prior := self._prior(branch, request, fingerprint):
            return prior
        with self.d.workspace.connection("read") as db:
            row = db.execute("SELECT seq FROM branches WHERE branch_id=?", (branch,)).fetchone()
        if not row:
            raise WorkspaceError(404, "Unknown branch")
        if row[0] != body["base_seq"]:
            raise WorkspaceError(409, "Branch base_seq advanced")
        manifest = body.get("manifest") or body.get("sealed_plan_manifest") or {}
        tier = body.get("tier_floor", manifest.get("execution", {}).get("tier_floor", "TIER_1"))
        if tier == "TIER_2" and not tier2_oci_available():
            raise WorkspaceError(422, "TIER_2_CERTIFIED_OCI unavailable; refusing silent downgrade")
        sha = body.get("dataset_digest") or manifest.get("input_snapshot")
        if not sha:
            _, compiled = _compile(body, "")
            pilot = ("fibroblast_collinear_grn" if any(v["mode"] == "collinear_grn_audit" for v in compiled.values())
                     else "bone_early_healing_d3")
            sha = self.d.vault.seed_demo_dataset(pilot)["dataset_digest"]
        path = self.d.vault.verify_ready(sha)
        dataset = self.d.vault._public(self.d.vault.metadata(sha))
        mode, steps = _compile(body, dataset["filename"])
        plan = _sealed(branch, sha, mode, self.registry.registry_epoch, steps, body)
        if plan.execution.tier_floor != tier:
            raise ValueError("Conflicting execution tiers")
        profile = dataset["blind_profile"]
        for step in steps.values():
            route = self.registry.route(plan.registry_epoch, SLOTS[step["mode"]], profile["blind_token"],
                                       **{k: profile[k] for k in ("n_donors","batch_confounded","rank_deficient")})
            if route.r1 == "blocked" and step["mode"] != "collinear_grn_audit":
                raise ValueError("Design is blocked; run a design audit first")
            step["card_id"] = route.card.card_id if route.card else step["mode"]
            step["card_sha256"] = (route.card.card_sha256 if route.card else
                                   digest([step["mode"], step["custom_code"], self.worker_hash]))
        with self.lock:
            if prior := self._prior(branch, request, fingerprint):
                return prior
            if self.closed or len(self.futures) >= 8:
                raise WorkspaceError(503, "Local worker queue is full or closed")
            self.expire()
            rid = "run_" + uuid4().hex
            with self.spool.transaction() as db:
                db.execute("INSERT INTO runs(run_id,branch,request,fingerprint,base_seq,created_at,state) "
                           "VALUES(?,?,?,?,?,?,'QUEUED')", (rid, branch, request, fingerprint, row[0], time.time()))
                self._event(db, rid, "QUEUED", mode)
            future = self.pool.submit(self._run, rid, plan, steps, dataset, path)
            self.futures[rid] = future
            future.add_done_callback(lambda _: self._finished(rid))
            return self.get(rid)

    def _finished(self, rid):
        with self.lock:
            self.futures.pop(rid, None)

    @staticmethod
    def _kill(proc, job):
        job.close()
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif proc.poll() is None:
            proc.kill()

    def _execute(self, rid, key, config, path, tier):
        scratch = guarded_path(self.scratch / f"{rid}_{key}", self.scratch)
        scratch.mkdir()
        env = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
        env.update(PATH=str(Path(sys.executable).parent), TEMP=str(scratch), TMP=str(scratch), TZ="UTC",
                   PYTHONHASHSEED="0", PYTHONUTF8="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1",
                   OPENBLAS_NUM_THREADS="1")
        script = Path(__file__).resolve()
        # A Windows venv redirector can spawn the real interpreter before job assignment.
        interpreter = getattr(sys, "_base_executable", sys.executable)
        cmd = [interpreter, "-B", "-s", "-P", "-X", "utf8", str(script), str(path)]
        oci = None
        proc = job = None
        try:
            if tier == "TIER_2":
                wsl, image = _oci_config()
                def linux(p):
                    return subprocess.check_output(wsl + ["wslpath", "-a", str(p)], text=True, timeout=5).strip()
                name = rid + "-" + key
                oci = wsl + ["podman", "rm", "-f", "--ignore", name]
                config = dict(config, certified_input=path.name)
                cmd = wsl + ["podman", "run", "-i", "--name", name, "--pull=never", "--network=none",
                             "--read-only", "--cap-drop=all", "--security-opt=no-new-privileges", "--memory=256m",
                             "--cpus=1", "--pids-limit=16", "--timeout", str(math.ceil(config["timeout_s"])),
                             "--volume", linux(path) + ":/input:ro", "--volume", linux(script) + ":/worker.py:ro",
                             "--volume", linux(scratch) + ":/out:rw", "--workdir=/out"]
                for module in ("v3_evolution.py", "v3_memory.py", "v3_contracts.py"):
                    cmd.extend(["--volume", linux(script.with_name(module)) + ":/kernel/researchos/" + module + ":ro"])
                for k, v in env.items():
                    if k not in {"SYSTEMROOT", "PATH", "TEMP", "TMP"}:
                        cmd.extend(["--env", f"{k}={v}"])
                cmd += ["--entrypoint=python3", image, "-s", "-P", "-B", "/worker.py", "/input"]
            with (scratch / "worker.log").open("wb") as log:
                with self.lock:
                    if self.closed or self.get(rid)["state"] == "CANCELLED":
                        raise ValueError("Run cancelled")
                    proc = subprocess.Popen(cmd, cwd=scratch, env=env, stdin=subprocess.PIPE, stdout=log,
                                            stderr=subprocess.STDOUT, start_new_session=os.name != "nt",
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    job = WindowsJob(proc.pid)
                    if os.name == "nt" and not job.handle:
                        raise RuntimeError("Failed to assign isolated worker to WindowsJob")
                    if os.name == "nt":
                        limits = ExtendedLimits()
                        limits.basic.flags = 0x2000 | 0x200  # Kill on close and bound aggregate job memory.
                        limits.job_memory = 512 * 1024 * 1024
                        if not job.kernel.SetInformationJobObject(job.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                            raise RuntimeError("Failed to set worker resource limits")
                    self.processes[rid] = proc, job
                    self._transition(rid, "RUNNING", key)
                proc.stdin.write(canonical_json(config))
                proc.stdin.close()
                deadline = time.monotonic() + config["timeout_s"]
                while proc.poll() is None and time.monotonic() < deadline:
                    if sum(f.stat().st_size for f in scratch.iterdir()) > QUOTA:
                        raise ValueError("Scratch output quota exceeded")
                    try:
                        proc.wait(timeout=.05)
                    except subprocess.TimeoutExpired:
                        pass
                if proc.poll() is None:
                    raise TimeoutError("Step wall-clock timeout")
            if sum(f.stat().st_size for f in scratch.iterdir()) > QUOTA:
                raise ValueError("Scratch output quota exceeded")
            raw = (scratch / "worker.log").read_bytes()
            pack = self.spool.append(rid+"_"+key, raw, proc.returncode, time.time())
            if proc.returncode:
                return None, pack, None
            evidence = None
            if oci:
                inspection = subprocess.check_output(wsl + ["podman", "inspect", name], text=True, timeout=5)
                container, = json.loads(inspection)
                policy = container["HostConfig"]
                mounts = {m["Destination"]: m["RW"] for m in container["Mounts"]}
                image_id = subprocess.check_output(wsl + ["podman", "image", "inspect", "--format",
                                                          "{{.Id}}", image], text=True, timeout=5).strip()
                if (container["Image"].removeprefix("sha256:") != image_id.removeprefix("sha256:")
                        or container["State"]["ExitCode"] != 0 or not policy["ReadonlyRootfs"]
                        or policy["NetworkMode"] != "none" or policy["Memory"] != 256*1024*1024
                        or mounts.get("/input") is not False or mounts.get("/worker.py") is not False):
                    raise ValueError("OCI execution envelope could not be verified")
                evidence = dict(image_digest=image.split("@sha256:")[1], input_digest=path.name,
                                inspection_sha256=digest(container), container_id=container["Id"])
            return _validate_outputs(scratch), pack, evidence
        finally:
            with self.lock:
                self.processes.pop(rid, None)
                if proc is not None:
                    if job is not None:
                        self._kill(proc, job)
                    elif proc.poll() is None:
                        proc.kill()
                    if not proc.stdin.closed:
                        try:
                            proc.stdin.close()
                        except BrokenPipeError:
                            pass
                    proc.wait(timeout=5)
            if oci:
                subprocess.run(oci, timeout=6, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Job termination can precede Windows releasing inherited file handles.
            for attempt in range(20):
                try:
                    shutil.rmtree(guarded_path(scratch, self.scratch))
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(.05)

    def _run(self, rid, plan, steps, dataset, path):
        try:
            dag = TaskDAG(plan)
            # The cache root is the small canonical input manifest, never the multi-GB payload.
            inputs = canonical_json({"dataset_digest": plan.input_snapshot})
            root = hashlib.sha256(inputs).hexdigest()
            tier = plan.execution.tier_floor
            def verify_execution(key, output, attestation):
                return bool(attestation and attestation["input_digest"] == plan.input_snapshot and
                            attestation["image_digest"] == key.image_digest and attestation["output_digest"] == output
                            and attestation["key_digest"] == key.key_digest and attestation["inspection_sha256"])
            cache = TierCache({root: inputs}, verify_execution)
            receipts, outputs = {}, {}
            profile = dataset["blind_profile"]
            for key in dag.order:
                config = steps[key] | {"format": profile["format"], "batch_confounded": profile["batch_confounded"],
                                       "upstream_metrics": {p: outputs[p] for p in plan.nodes[key]}}
                result, pack, evidence = self._execute(rid, key, config, path, tier)
                if result is None:
                    self._transition(rid, "FAILED", key, pack=pack)
                    return
                table, metrics, checks = result
                design = assess_design(checks["matrix"], checks["contrast"])
                witnesses = {k: evaluate_sentinel_witness(exec_ok=True, schema_ok=True, **v)
                             for k, v in checks["witnesses"].items()}
                passed = bool(witnesses) and all(w.tech_qc_pass for w in witnesses.values())
                rows = {arm: BranchResult(plan.spec_hash, plan.fanout.branch_to_claim[arm], passed, ci)
                        for arm, ci in checks["arms"].items()}
                joined = convergence_join(plan, rows)
                artifact_sha = hashlib.sha256(table.encode()).hexdigest()
                output_sha = digest([artifact_sha, metrics, joined.output_manifest_digest])
                cache_key = CacheKey.build(namespace=plan.cohort_lineage, assurance_tier=tier,
                    input_manifest_digest=root, upstream_digests=[receipts[p] for p in plan.nodes[key]],
                    card_sha256=config["card_sha256"],
                    image_digest=_oci_config()[1].split("@sha256:")[1] if tier == "TIER_2" else digest(sys.version),
                    canonical_params=dict(config=config, spec=plan.spec_hash), seed=0, checker_versions={"gate": 1})
                if evidence:
                    evidence.update(key_digest=cache_key.key_digest, output_digest=output_sha)
                receipt = cache.record(cache_key, output_sha, evidence)
                with self.spool.transaction() as db:
                    description = asdict(cache_key)
                    for field in ("canonical_params", "checker_versions"):
                        description[field] = json.loads(description[field])
                    db.execute("INSERT INTO run_receipts VALUES(?,?,?,?,?,?)", (rid, key, receipt.receipt_id,
                               canonical_json(description).decode(), output_sha, receipt.attested))
                receipts[key], outputs[key] = receipt.receipt_id, metrics
                joined = replace(joined, output_manifest_digest=output_sha)
                binding = GateBinding(key, plan.registry_epoch, joined.output_manifest_digest, "qc_"+rid, plan.claims[0].estimand)
                qc = GateQC(binding, "PASS", "PASS", "PASS" if passed or not witnesses else "FAIL", design)
                decision = evaluate_decision_gate(dag, binding, qc, joined, claim_id=plan.claims[0].claim_id,
                                                  redteam_blockers=int(profile["n_donors"] < 3),
                                                  cache=cache, receipt_id=receipt.receipt_id)
                if decision.state == "HALT_RECOVER":
                    raise ValueError(decision.state)
            certified = cache.tier2_certified(receipt.receipt_id, namespace=plan.cohort_lineage, output_digest=output_sha)
            if not witnesses or passed:
                self.ledger.record(rid, plan, plan.spec_hash, "unblind")
            bundle = dict(five_way_state=decision.state, level=decision.level, tier=tier, tier2_certified=certified,
                          workflow=config["mode"], binding=asdict(binding), tech_qc=decision.tech_qc,
                          bio_judgment=decision.bio_judgment, design=asdict(design), spec_hash=plan.spec_hash,
                          sentinel_witness={k: asdict(w) for k,w in witnesses.items()}, metrics=metrics,
                          dataset_digest=plan.input_snapshot, blind_profile=profile, receipt_id=receipt.receipt_id,
                          producer_receipts=receipts, execution_evidence=evidence, output_sha256=artifact_sha, metrics_sha256=digest(metrics),
                          disagreement=asdict(joined.disagreement) if joined.disagreement else None,
                          cohort_lineage=plan.cohort_lineage, hypothesis_family=plan.hypothesis_family,
                          exposure_count=self.ledger.count(plan.cohort_lineage, plan.hypothesis_family),
                          options=["approve", "reject"])
            bundle["bundle_sha256"] = digest(bundle)
            if self._transition(rid, "SEALED", key, pack=pack, bundle=bundle, output=table):
                self._transition(rid, "AWAITING_DECISION", key)
        except Exception as exc:
            raw = f"{type(exc).__name__}: {exc}".encode()
            pack = self.spool.append(rid+"_error", raw, 1, time.time())
            self._transition(rid, "FAILED", str(exc), pack=pack)

    def wait_events(self, rid, after):
        with self.changed:
            self.changed.wait_for(lambda: len(self.get(rid)["events"]) > after or
                                  self.get(rid)["state"] not in ACTIVE, timeout=2)
        return self.get(rid)

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            for rid in list(self.futures):
                if self.get(rid)["state"] in ACTIVE:
                    self._transition(rid, "CANCELLED", "Shutdown")
            for proc, job in self.processes.values():
                self._kill(proc, job)
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.spool.close()


    def decide(self, rid, request, action, bundle_sha=None):
        with self.decision_locks[hash(rid) % len(self.decision_locks)]:
            return self._decide(rid, request, action, bundle_sha)

    def _decide(self, rid, request, action, bundle_sha):
        fingerprint = digest([request, action, bundle_sha])
        wait = None
        # Approval can upload blobs. Keep it out of the process registry lock so other runs can be stopped.
        if action == "approve":
            run = self.get(rid)
            if run["state"] not in {"AWAITING_DECISION", "COMMITTED"}:
                raise WorkspaceError(409, f"Cannot approve a {run['state']} run")
            if run["state"] == "AWAITING_DECISION":
                bundle = run["decision_bundle"]
                if (bundle_sha != bundle["bundle_sha256"] or
                        bundle_sha != digest({k: v for k, v in bundle.items() if k != "bundle_sha256"})):
                    raise WorkspaceError(409, "Decision bundle digest mismatch")
                self._commit(run, request)
        with self.lock:
            run = self.get(rid)
            state = run["state"]
            with self.spool.transaction() as db:
                saved, old_hash = db.execute("SELECT decision_key,decision_hash FROM runs WHERE run_id=?", (rid,)).fetchone()
            if saved == request:
                if old_hash != fingerprint:
                    raise WorkspaceError(409, "Decision request ID reused with a different payload")
            else:
                if action == "cancel" and state in ACTIVE | {"AWAITING_DECISION"}:
                    if rid in self.processes:
                        self._kill(*self.processes[rid])
                    wait = self.futures.get(rid)
                    final = "CANCELLED"
                elif state == "AWAITING_DECISION" and action == "reject":
                    final = "REJECTED"
                elif state == "AWAITING_DECISION" and action == "approve":
                    final = "COMMITTED"
                else:
                    raise WorkspaceError(409, f"Cannot {action} a {state} run")
                with self.spool.transaction() as db:
                    self._event(db, rid, final, action)
                    db.execute("UPDATE runs SET decision_key=?,decision_hash=? WHERE run_id=?", (request, fingerprint, rid))
                self.changed.notify_all()
        if wait and not wait.cancel():
            wait.result(timeout=20)
        response = self.get(rid)
        if response["state"] == "COMMITTED":
            response["snapshot"] = self.d.workspace.snapshot(run["branch_id"], self.d.writer)
        return response

    def _commit(self, run, request):
        rid, branch, b = run["run_id"], run["branch_id"], run["decision_bundle"]
        artifact = "art_" + rid
        workspace, writer = self.d.workspace, self.d.writer
        with writer.lock:
            with workspace.connection("read") as db:
                seq = db.execute("SELECT seq FROM branches WHERE branch_id=?", (branch,)).fetchone()[0]
            if seq != run["base_seq"]:
                self._transition(rid, "STALE", "Branch advanced")
                raise WorkspaceError(409, "Branch base_seq advanced; run is STALE")
            with self.spool.transaction() as db:
                table = json.loads(db.execute("SELECT output FROM runs WHERE run_id=?", (rid,)).fetchone()[0])
            table_bytes = table.encode()
            if hashlib.sha256(table_bytes).hexdigest() != b["output_sha256"] or digest(b["metrics"]) != b["metrics_sha256"]:
                raise ValueError("Sealed outputs changed")
            self.d.blobs.put(table_bytes, "table.json", "application/json")
            self.d.blobs.put(canonical_json(b["metrics"]), "metrics.json", "application/json")
            provenance = {k: b[k] for k in ("metrics", "metrics_sha256", "tier", "level", "tier2_certified", "receipt_id",
                          "dataset_digest", "workflow", "cohort_lineage", "hypothesis_family", "blind_profile", "binding")}
            provenance.update(observation_unit="cell", independent_unit="donor", source_locators=[b["output_sha256"]],
                              n_donors=b["blind_profile"]["n_donors"], run_id=rid)
            commands = [("attach_artifact", dict(artifact_id=artifact, title=b["workflow"], kind="table",
                        blob_sha256=b["output_sha256"], table_data=json.loads(table), provenance=provenance)),
                        ("record_qc_assessment", dict(qc_id=b["binding"]["qc_id"], target_ref=digest(b["binding"]),
                        run_outcome="completed", tech_qc=b["tech_qc"], bio_judgment=b["bio_judgment"],
                        notes=b["five_way_state"]))]
            if b["five_way_state"] == "STOP_WET_BREAKPOINT":
                commands.append(("open_wet_breakpoint", dict(breakpoint_id="wet_"+rid,
                    question="能否通过独立扰动区分共线转录因子的效应？", expected_readout="交叉批次的单因子扰动读出",
                    qc_criteria=["供者独立重复", "批次内同时包含处理与对照"], sample_aliases=[])))
            if b["disagreement"]:
                commands.append(("record_contradiction", dict(title="Sensitivity arms disagree",
                    worker_claim="The arms have a common effect", reviewer_objection="Intervals cross decision regions",
                    evidence_locators=b["disagreement"]["branch_ids"])))
            with workspace.connection("write") as db:
                if seq != db.execute("SELECT seq FROM branches WHERE branch_id=?", (branch,)).fetchone()[0]:
                    self._transition(rid, "STALE", "Branch advanced")
                    raise WorkspaceError(409, "Branch base_seq advanced; run is STALE")
                stamp = now()
                for name, data in commands:
                    _apply_command(db, branch, seq+1, stamp, COMMANDS[name].model_validate(data), writer)
                # One event is one user decision. All typed projections share that cursor.
                _insert(db, "branch_events", dict(branch_id=branch, seq=seq+1, command_type="approve_run",
                    payload=dict(run_id=rid, request_id=request, bundle_sha256=b["bundle_sha256"],
                                 commands=[dict(command_type=n, payload=p) for n,p in commands]),
                    created_at=stamp, idempotency_key="v3-approve-"+rid))
                db.execute("UPDATE branches SET seq=?,updated_at=? WHERE branch_id=?", (seq+1, stamp, branch))
                if b["tier2_certified"]:
                    db.execute("""CREATE TABLE IF NOT EXISTS v3_certified_receipts(
                        branch TEXT, artifact TEXT, receipt_id TEXT, blob TEXT, metrics TEXT,
                        PRIMARY KEY(branch,artifact))""")
                    db.execute("INSERT INTO v3_certified_receipts VALUES(?,?,?,?,?)", (branch, artifact,
                               b["receipt_id"], b["output_sha256"], b["metrics_sha256"]))


class LiveWorkspaceDB(WorkspaceDB):
    """Validate promotion inside the same transaction as the v1.5 proposal intent."""
    def _intent(self, db, branch_id, seq, spec, writer):
        self.guard_promotion(db, branch_id, spec.model_dump())
        return super()._intent(db, branch_id, seq, spec, writer)

    @staticmethod
    def guard_promotion(db, branch, intent):
        if intent.get("kind") != "claim_revision" or intent.get("payload", {}).get("status") != "validated_finding":
            return
        row = db.execute("SELECT blob_sha256,provenance FROM artifacts WHERE branch_id=? AND artifact_id=?",
                         (branch, intent.get("target_artifact_id"))).fetchone()
        if row:
            provenance = json.loads(row[1])
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='v3_certified_receipts'").fetchone()
            if exists and db.execute("SELECT 1 FROM v3_certified_receipts WHERE branch=? AND artifact=? "
                    "AND receipt_id=? AND blob=? AND metrics=?", (branch, intent["target_artifact_id"],
                    provenance.get("receipt_id"), row[0], digest(provenance.get("metrics")))).fetchone():
                return
        raise WorkspaceError(422, "validated_finding requires a certified TIER_2 producer receipt")


def verify_report_claims(text, metrics):
    """Associate claims with their named metric or unique signed magnitude inside each clause."""
    errors = []
    if not isinstance(metrics, dict):
        return errors
    numeric = r"(?<![\w.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
    for clause in re.split(r"[;\n。；]|(?<=\.)\s+", (text or "").replace("−", "-")):
        for key, m in metrics.items():
            if not isinstance(m, dict) or type(m.get("value")) not in (float, int):
                continue
            expected = m["value"]
            named = re.search(r"(?<!\w)"+re.escape(key)+r"(?!\w)", clause, re.I)
            claim = clause[named.end():] if named else clause
            values = [float(v) for v in re.findall(numeric, claim)]
            if not named and not any(abs(v) == abs(expected) for v in values):
                continue
            if named and values and values[0] != expected:
                errors.append(("check_numbers", key))
            flip = values and expected and (values[0] == -expected if named else -expected in values and expected not in values)
            direction_text = clause if named and len(re.findall(numeric, clause)) == 1 else claim
            up = re.search(r"\bincreas|\bpositive\b|\bupregulated\b|升高|上调", direction_text, re.I)
            down = re.search(r"\bdecreas|\bnegative\b|\bdownregulated\b|降低|下调", direction_text, re.I)
            if flip or (up and expected < 0) or (down and expected > 0):
                errors.append(("check_directions", key))
            if str(m.get("unit", "")).lower() in {"cell", "cells", "细胞"} and re.search(
                    r"donors?|independent\s+n|供者|独立样本", claim, re.I):
                errors.append(("check_units", key))
    return list(dict.fromkeys(errors))


def audit_branch_red_team(d, branch):
    titles = dict(pseudoreplication="供者重复数与推断单位不符", confounded="批次或设计混杂",
                  multiplicity="多次探索缺少校正或阴性结果披露", check_numbers="报告数值与来源不符",
                  check_directions="报告方向与来源不符", check_units="细胞数被引用为独立供者数",
                  missing_source="指标来源无法核对", assurance="本地探索产物被表述为确证发现")
    with d.writer.lock:
        # Whitelisted projections only. Do not pass the full snapshot, notes, or messages to the auditor.
        with d.workspace.connection("read") as db:
            artifacts = _rows(db, "SELECT * FROM artifacts WHERE branch_id=? ORDER BY created_seq", branch)
            assessments = _rows(db, "SELECT * FROM qc_assessments WHERE branch_id=?", branch)
            row = db.execute("SELECT seq FROM branches WHERE branch_id=?", (branch,)).fetchone()
            if not row:
                raise WorkspaceError(404, "Unknown branch")
            seq = row[0]
            wet = {r[0] for r in db.execute("SELECT opened_seq FROM wet_breakpoints WHERE branch_id=?", (branch,))}
            prior = {r[0] for r in db.execute("SELECT contradiction_id FROM contradictions WHERE branch_id=?", (branch,))}
        issues = []
        for a in artifacts:
            p = a["provenance"]
            text = a.get("content_text") or ""
            if not text and a["kind"] == "draft" and a["blob_sha256"]:
                raw, media = d.blobs.get(a["blob_sha256"])
                if media.startswith("text/"):
                    text = raw.decode("utf8", "replace")
            source = next((x for x in artifacts if x["artifact_id"] == a["parent_artifact_id"]), None)
            if source:
                p = source["provenance"] | p
            metrics = p.get("metrics", {})
            if p.get("metrics_sha256"):
                try:
                    raw, _ = d.blobs.get(check_digest(p["metrics_sha256"]))
                    metrics = json.loads(raw)
                except (ValueError, OSError):
                    metrics = {}
                    findings_missing = [("missing_source", "metrics_sha256")]
                else:
                    findings_missing = []
            else:
                findings_missing = []
            metrics = metrics if isinstance(metrics, dict) else {}
            findings = findings_missing + verify_report_claims(text, metrics)
            profile = p.get("blind_profile", {})
            profile = profile if isinstance(profile, dict) else {}
            n = p.get("n_donors", profile.get("n_donors"))
            if ((p.get("observation_unit") == "cell" and p.get("independent_unit") in {"cell", "cells"}) or
                    isinstance(n, int) and n < 3 and (re.search("significan|confirmatory|显著|确证", text, re.I)
                    or p.get("status") == "validated_finding")):
                findings.append(("pseudoreplication", "independent_unit"))
            if any(p.get(k) or profile.get(k) for k in ("rank_deficient", "batch_confounded")) and (
                    a["created_seq"] not in wet and not p.get("stratified")):
                findings.append(("confounded", "design"))
            count = d.v3_runtime.ledger.count(p.get("cohort_lineage", branch), p.get("hypothesis_family", ""))
            if count >= 3 and not (p.get("family_error_control") or p.get("negative_vault_disclosure")):
                findings.append(("multiplicity", "exposure"))
            if p.get("tier") in {"TIER_1", "TIER_1_LOCAL_SANDBOX"} and (
                    "validated_finding" in (p.get("status"), p.get("level")) or "validated_finding" in text):
                findings.append(("assurance", "tier"))
            for kind, key in findings:
                cid = "rt_" + digest([branch, a["artifact_id"], kind, key])[:32]
                evidence = [a["artifact_id"]+"#"+key]
                m = metrics.get(key)
                if isinstance(m, dict) and m.get("locator"):
                    evidence.append(str(m.get("source_artifact_sha256", ""))+str(m["locator"]))
                evidence.extend(q["qc_id"] for q in assessments if q["seq"] == a["created_seq"])
                if cid not in prior:
                    payload = dict(contradiction_id=cid, title=titles[kind], worker_claim=text[:1000] or a["title"],
                                   reviewer_objection=titles[kind], evidence_locators=evidence)
                    d.workspace.command(branch, dict(command_type="record_contradiction", expected_seq=seq,
                                        payload=payload), cid, d.writer)
                    seq += 1
                    prior.add(cid)
                issues.append(cid)
        snapshot = d.workspace.snapshot(branch, d.writer)
    return dict(contradictions=[c for c in snapshot["contradictions"] if c["contradiction_id"] in issues],
                snapshot=snapshot)

"""Sealed workflow execution, durable unblinding and donor-level decisions."""
from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from threading import Lock

from .v3_contracts import (SealedPlanManifest, check_digest, canonical_json, digest, interval,
                           names, number, probability, topological_order, validate_relational_provenance)
from .v3_router import SLOTS


@dataclass(frozen=True)
class ArtifactRef:
    source_branch_id: str
    artifact_id: str
    created_seq: int
    content_digest: str


@dataclass(frozen=True)
class FrozenInputManifest:
    source_branch_id: str
    source_seq: int
    refs: tuple[ArtifactRef, ...]

    def __post_init__(self):
        object.__setattr__(self, "refs", tuple(self.refs))

    @classmethod
    def capture(cls, db, branch_id, expected_seq):
        cursor = db.execute("SELECT seq FROM branches WHERE branch_id=?", (branch_id,)).fetchone()
        if cursor is None or cursor[0] != expected_seq:
            raise ValueError("fork cursor changed")
        refs = []
        for row in db.execute("SELECT * FROM artifacts WHERE branch_id=? AND created_seq<=? ORDER BY artifact_id",
                              (branch_id, expected_seq)):
            content = dict(blob=row["blob_sha256"], text=row["content_text"],
                           table=json.loads(row["table_data"]) if row["table_data"] else None,
                           provenance=json.loads(row["provenance"]), kind=row["kind"])
            refs.append(ArtifactRef(branch_id, row["artifact_id"], row["created_seq"], digest(content)))
        return cls(branch_id, expected_seq, tuple(refs))


class TaskDAG:
    def __init__(self, manifest: SealedPlanManifest, *, retry_db=None):
        """Workers in separate processes share the same retry_db (typically workspace.path)."""
        self.manifest = manifest
        self.retry_db = retry_db
        self.order = topological_order(manifest.nodes)
        self._budgets = {}
        self._lock = Lock()

    def budget(self, step_id):
        if step_id not in self.manifest.nodes:
            raise ValueError("unknown gate")
        with self._lock:
            if step_id not in self._budgets:
                self._budgets[step_id] = RetryBudget(self.manifest.execution.total_retry_cap, self.retry_db,
                                                      (self.manifest.spec_hash, step_id))
            return self._budgets[step_id]

    def execute(self, handlers):
        """Run registered macro-nodes; siblings can finish independently of a failed path."""
        if set(handlers) != set(self.order):
            raise ValueError("one handler per registered macro-node is required")
        outcomes = {}
        for step in self.order:
            parents = self.manifest.nodes[step]
            blocked = tuple(p for p in parents if outcomes[p].state != "completed")
            if blocked:
                outcomes[step] = StepOutcome("blocked", blocked_by=blocked)
                continue
            try:
                output = handlers[step]({p: outcomes[p].output_digest for p in parents})
                outcomes[step] = StepOutcome("completed", check_digest(output))
            except Exception as exc:
                outcomes[step] = StepOutcome("execution_error", error=type(exc).__name__)
        return outcomes

    def fan_out(self, workspace, writer, source_branch_id, expected_seq):
        """Reuse the v1.5 branch constructor in one transaction including frozen refs."""
        from .workspace_db import Branch  # Optional host model, imported only at the adapter boundary.

        with writer.lock, workspace.connection("write") as db:
            frozen = FrozenInputManifest.capture(db, source_branch_id, expected_seq)
            project_id, head = db.execute("SELECT project_id,pinned_ledger_commit FROM branches WHERE branch_id=?",
                                          (source_branch_id,)).fetchone()
            db.execute("""CREATE TABLE IF NOT EXISTS v3_fork_inputs(
                child_id TEXT PRIMARY KEY REFERENCES branches(branch_id), spec_hash TEXT NOT NULL, manifest BLOB NOT NULL)""")
            payload = canonical_json(frozen)
            for child in self.manifest.fanout.expected_branch_ids:
                prior = db.execute("SELECT spec_hash,manifest FROM v3_fork_inputs WHERE child_id=?", (child,)).fetchone()
                if prior is not None:
                    if tuple(prior) != (self.manifest.spec_hash, payload):
                        raise ValueError("conflicting fork")
                    continue
                spec = Branch(branch_id=child, title=child, parent_branch_id=source_branch_id, forked_from_seq=expected_seq)
                workspace._create_branch(db, project_id, spec, head)
                db.execute("INSERT INTO v3_fork_inputs VALUES(?,?,?)", (child, self.manifest.spec_hash, payload))
            return frozen


@dataclass(frozen=True)
class StepOutcome:
    state: str
    output_digest: str | None = None
    blocked_by: tuple = ()
    error: str | None = None


@dataclass(frozen=True)
class BlindSelection:
    card_hash: str | None
    gate_vector: tuple
    design_cert: str
    target_reads: int = 0


class BlindRoutingTable:
    """Bind a sealed hash to a finite table before any target is visible."""

    def __init__(self):
        self._plans = {}
        self._lock = Lock()

    def bind(self, plan, registry, step_slots, profiles):
        slots = tuple(step_slots)
        if len(slots) != len(plan.nodes) or not set(slots) <= SLOTS or set(profiles) != registry.alphabet:
            raise ValueError("incomplete blind route specification")
        routes = {}
        with registry.lock:
            for i, slot in enumerate(slots):
                for token, profile in profiles.items():
                    route = registry.route(plan.registry_epoch, slot, token, **profile)
                    vector = (route.r1, route.card is not None, route.codeact_allowed)
                    cert = digest([plan.spec_hash, registry.registry_hash, slot, token, profile, vector])
                    routes[i, token] = BlindSelection(route.card.card_sha256 if route.card else None, vector, cert)
        with self._lock:
            existing = self._plans.get(plan.spec_hash)
            if existing is not None and existing[2] != routes:
                raise ValueError("blind program already sealed")
            self._plans[plan.spec_hash] = (registry, plan.registry_epoch, routes)

    def run_loop_a(self, spec_hash, blind_enum_T, step_idx):
        check_digest(spec_hash)
        if type(blind_enum_T) is not str or type(step_idx) is not int or step_idx < 0:
            raise ValueError("invalid blind technical token or step")
        with self._lock:
            program = self._plans.get(spec_hash)
        if program is None:
            raise ValueError("unknown sealed blind program")
        registry, epoch, routes = program
        with registry.lock:
            if registry.registry_epoch != epoch or (step_idx, blind_enum_T) not in routes:
                raise ValueError("stale registry or unknown blind route")
            return routes[step_idx, blind_enum_T]


_blind_table = BlindRoutingTable()
bind_blind_routes = _blind_table.bind
run_loop_a = _blind_table.run_loop_a


class ExposureLedger:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS exposure_events(
                    event_id TEXT PRIMARY KEY, cohort_lineage TEXT NOT NULL, hypothesis_family TEXT NOT NULL,
                    old_spec_hash TEXT NOT NULL, new_spec_hash TEXT NOT NULL, reason TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS exposure_family ON exposure_events(cohort_lineage,hypothesis_family);
                CREATE TRIGGER IF NOT EXISTS exposure_no_delete BEFORE DELETE ON exposure_events
                    BEGIN SELECT RAISE(ABORT,'immutable exposure'); END;
                CREATE TRIGGER IF NOT EXISTS exposure_no_update BEFORE UPDATE ON exposure_events
                    BEGIN SELECT RAISE(ABORT,'immutable exposure'); END;
                CREATE TRIGGER IF NOT EXISTS exposure_no_replace BEFORE INSERT ON exposure_events
                    WHEN EXISTS(SELECT 1 FROM exposure_events WHERE event_id=NEW.event_id)
                    BEGIN SELECT RAISE(ABORT,'immutable exposure'); END;
            """)

    def record(self, event_id, plan, new_spec_hash, reason):
        names((event_id, reason))
        check_digest(new_spec_hash)
        event = (event_id, plan.cohort_lineage, plan.hypothesis_family, plan.spec_hash, new_spec_hash, reason)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM exposure_events WHERE event_id=?", (event_id,)).fetchone()
            if prior is None:
                db.execute("INSERT INTO exposure_events VALUES(?,?,?,?,?,?)", event)
            elif prior != event:
                raise ValueError("conflicting exposure event")
        return self.count(plan.cohort_lineage, plan.hypothesis_family)

    def unblind(self, event_id, plan, release):
        self.record(event_id, plan, plan.spec_hash, "unblind")
        return release()

    def amend(self, event_id, old, new):
        if (old.cohort_lineage, old.hypothesis_family) != (new.cohort_lineage, new.hypothesis_family):
            raise ValueError("amendment changed the exposure family")
        self.record(event_id, old, new.spec_hash, "amend")
        return new

    def count(self, cohort_lineage, hypothesis_family):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM exposure_events WHERE cohort_lineage=? AND hypothesis_family=?",
                              (cohort_lineage, hypothesis_family)).fetchone()[0]

    def multiple_testing_warning(self, plan):
        return self.count(plan.cohort_lineage, plan.hypothesis_family) >= 3


@dataclass(frozen=True)
class BranchResult:
    spec_hash: str
    claim_id: str
    admissible: bool
    ci: tuple | None = None
    paired_difference: tuple | None = None
    p: float | None = None

    def __post_init__(self):
        for attr in ("ci", "paired_difference"):
            if getattr(self, attr) is not None:
                object.__setattr__(self, attr, interval(getattr(self, attr)))
        if self.p is not None:
            probability(self.p)
        if type(self.admissible) is not bool:
            raise ValueError("invalid branch status")


@dataclass(frozen=True)
class BlindDisagreementCard:
    branch_ids: tuple
    status: str = "UNRESOLVED"

    def open_contradiction(self, workspace, writer, branch_id, seq, key):
        payload = dict(title="Sensitivity arms disagree", worker_claim="Common decision across registered arms",
                       reviewer_objection="Registered intervals do not establish a common decision",
                       evidence_locators=list(self.branch_ids), status="open")
        return workspace.command(branch_id, dict(command_type="record_contradiction", expected_seq=seq,
                                                 payload=payload), key, writer)


@dataclass(frozen=True)
class JoinResult:
    spec_hash: str
    rows: tuple
    output_manifest_digest: str
    robust: bool = False
    decision_invariant: bool = False
    region: str | None = None
    disagreement: BlindDisagreementCard | None = None
    rejected_ids: frozenset = frozenset()
    alpha_released: float = 0.0
    pooled_effect: None = None
    bio_writes: int = 0

    @property
    def contradiction(self):
        return "open" if self.disagreement else None


def _inside(ci, region):
    return ci is not None and region[0] <= ci[0] <= ci[1] <= region[1]


def convergence_join(plan, results):
    fanout = plan.fanout
    if set(results) - set(fanout.expected_branch_ids):
        raise ValueError("unregistered branch result")
    rows = tuple((b, results.get(b)) for b in fanout.expected_branch_ids)
    args = dict(spec_hash=plan.spec_hash, rows=rows, output_manifest_digest=digest([plan.spec_hash, rows]))
    for b, r in rows:
        if r and (r.spec_hash != plan.spec_hash or r.claim_id != fanout.branch_to_claim[b]):
            raise ValueError("branch result does not match sealed claim")
    if any(r is None or not r.admissible for _, r in rows):
        return JoinResult(**args)
    if plan.join.rule == "FAMILY":
        if any(r.p is None for _, r in rows):
            return JoinResult(**args)
        # The entire family must be present to spend its registered budget.
        # Repeated arms of one claim must all pass (intersection-union p = max).
        allocations = fanout.alpha_allocations
        budget = math.fsum(allocations.values())
        by_claim = {}
        for _, r in rows:
            value = r.p if allocations[r.claim_id] else 1.0
            by_claim[r.claim_id] = max(value, by_claim.get(r.claim_id, 0.0))
        rejected = set()
        positive = [c for c in by_claim if allocations[c] > 0]
        tests = sorted(positive, key=lambda c: (by_claim[c] / allocations[c], c))
        remaining_weight = math.fsum(allocations[c] for c in tests)
        for claim_id in tests:
            w = allocations[claim_id]
            if remaining_weight <= 0 or by_claim[claim_id] > budget * (w / remaining_weight) + 1e-15:
                break
            rejected.add(claim_id)
            remaining_weight = max(0.0, remaining_weight - w)
        return JoinResult(**args, robust=bool(rejected), decision_invariant=bool(rejected),
                          rejected_ids=frozenset(rejected), alpha_released=budget)
    if any(r.ci is None for _, r in rows):
        return JoinResult(**args)
    claim, = plan.claims
    for label, region in (("equivalent", claim.equivalence_band), ("support", claim.support_region)):
        all_in_region = all(_inside(r.ci, region) for _, r in rows)
        if plan.join.rule == "ALL_PASS":
            passed = all_in_region
        else:
            primary = plan.join.primary_id
            passed = _inside(results[primary].ci, region) and all(
                _inside(results[b].paired_difference, (-delta, delta)) for b, delta in plan.join.delta_by_branch.items())
        if passed:
            return JoinResult(**args, robust=True, decision_invariant=all_in_region, region=label)
    classifications = {(_inside(r.ci, claim.equivalence_band), _inside(r.ci, claim.support_region)) for _, r in rows}
    discordant = len(classifications) > 1 or (plan.join.rule == "PRIMARY_BOUNDED" and len(rows) > 1)
    if not discordant and len(rows) > 1:
        discordant = max(r.ci[0] for _, r in rows) > min(r.ci[1] for _, r in rows)
    return JoinResult(**args, disagreement=BlindDisagreementCard(fanout.expected_branch_ids) if discordant else None)


@dataclass(frozen=True)
class DesignCertificate:
    rank: int
    contrast_estimable: bool
    residual_norm: float


def assess_design(matrix, contrast, epsilon=1e-10):
    """Project a contrast onto the row space via pivoted, twice-reorthogonalized Gram-Schmidt."""
    a = tuple(number(v) for v in contrast)
    rows = [tuple(number(v) for v in row) for row in matrix]
    if not a or not rows or any(len(r) != len(a) for r in rows) or not 0 < number(epsilon) < 1:
        raise ValueError("invalid design dimensions or tolerance")
    threshold = epsilon * max(math.hypot(*r) for r in rows)

    def remove(v, unit):
        for _ in range(2):
            dot = math.fsum(x*y for x, y in zip(v, unit))
            v = tuple(x - dot*y for x, y in zip(v, unit))
        return v

    residual, rank = a, 0
    while rows:
        pivot = max(range(len(rows)), key=lambda i: math.hypot(*rows[i]))
        row = rows.pop(pivot)
        length = math.hypot(*row)
        if length <= threshold:
            break
        unit = tuple(x / length for x in row)
        rows = [remove(r, unit) for r in rows]
        residual = remove(residual, unit)
        rank += 1
    norm = math.hypot(*residual)
    return DesignCertificate(rank, norm <= epsilon * math.hypot(*a), norm)


class RetryBudget:
    def __init__(self, cap, path=None, gate=None):
        if type(cap) is not int or not 0 <= cap <= 2:
            raise ValueError("invalid gate retry cap")
        self.cap, self._used, self._lock = cap, 0, Lock()
        self.path, self.gate = path, gate
        if path is not None:
            with closing(sqlite3.connect(path, timeout=10)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS v3_gate_retries(spec_hash TEXT, step_id TEXT,
                           used INTEGER NOT NULL CHECK(used BETWEEN 0 AND 2), PRIMARY KEY(spec_hash,step_id))""")
                db.execute("INSERT OR IGNORE INTO v3_gate_retries VALUES(?,?,0)", gate)

    @property
    def used(self):
        if self.path is not None:
            with closing(sqlite3.connect(self.path, timeout=10)) as db:
                return db.execute("SELECT used FROM v3_gate_retries WHERE spec_hash=? AND step_id=?", self.gate).fetchone()[0]
        with self._lock:
            return self._used

    def consume(self):
        if self.path is not None:
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                return db.execute("UPDATE v3_gate_retries SET used=used+1 WHERE spec_hash=? AND step_id=? AND used<?",
                                  (*self.gate, self.cap)).rowcount == 1
        with self._lock:
            if self._used >= self.cap:
                return False
            self._used += 1
            return True


@dataclass(frozen=True)
class GateBinding:
    step_id: str
    epoch: int
    output_manifest_digest: str
    qc_id: str
    estimand: str

    def __post_init__(self):
        names((self.step_id, self.qc_id, self.estimand))
        check_digest(self.output_manifest_digest)
        if type(self.epoch) is not int or self.epoch < 0:
            raise ValueError("invalid QC epoch")


@dataclass(frozen=True)
class GateQC:
    binding: GateBinding
    tech_qc: str
    artifact_validity: str
    sentinel_fidelity: str
    design: DesignCertificate
    permission: bool = True
    outcome: str = "completed"
    recoverable: bool = False

    def __post_init__(self):
        if type(self.permission) is not bool or type(self.recoverable) is not bool:
            raise ValueError("permission and retry flags must be boolean")


@dataclass(frozen=True)
class Decision:
    state: str
    binding: GateBinding
    retries: int
    claim_id: str
    tech_qc: str = "inconclusive"
    bio_judgment: str = "uninterpretable"
    card_fault: bool = False
    bio_writes: int = 0
    level: str = "observation"
    selected_regulator: None = None

    @property
    def inferential_release(self):
        return self.level == "validated_finding"

    def open_wet_breakpoint(self, workspace, writer, branch_id, expected_seq, question, expected_readout,
                            qc_criteria, sample_aliases):
        if self.state != "STOP_WET_BREAKPOINT":
            raise ValueError("wet breakpoint requires an unidentifiable design")
        key = "wet_" + digest(self.binding)
        payload = dict(breakpoint_id=key, question=question, expected_readout=expected_readout,
                       qc_criteria=qc_criteria, sample_aliases=sample_aliases)
        return workspace.command(branch_id, dict(command_type="open_wet_breakpoint", expected_seq=expected_seq,
                                                 payload=payload), key, writer)

    def prepare_negative(self, workspace, writer, branch_id, expected_seq, payload, statements, *, resolve_row=None):
        """Carry all independent witnesses into the v1 apply receipt, checking clauses within each statement."""
        if (self.state != "HYPOTHESIS_PIVOT" or payload.get("claim_id") != self.claim_id
                or payload.get("outcome") not in {"negative", "null"}):
            raise ValueError("negative proposal requires an equivalence decision")
        statements = tuple(tuple(clauses) for clauses in statements)
        if not statements:
            raise ValueError("negative result needs relational provenance")
        for clauses in statements:
            validate_relational_provenance(clauses, resolve_row=resolve_row)
        # v1.5 only checks the passing flag. Bind its immutable assessment to our exact gate.
        with writer.lock:
            with workspace.connection("read") as db:
                row = db.execute("""SELECT target_ref,run_outcome,tech_qc,bio_judgment FROM qc_assessments
                    WHERE branch_id=? AND qc_id=?""", (branch_id, self.binding.qc_id)).fetchone()
            if row is None or tuple(row) != (digest(self.binding), "completed", "pass", "refutes"):
                raise ValueError("unrelated workspace QC assessment")
            intent = dict(kind="negative_result", source_qc_assessment_id=self.binding.qc_id, payload=payload,
                          markdown=canonical_json(statements).decode())
            key = "v3-negative-" + digest(self.binding)
            return workspace.command(branch_id, dict(command_type="prepare_proposal", expected_seq=expected_seq,
                                                     payload=intent), key, writer)

    def fork_pivot(self, workspace, writer, branch_id):
        """Pin the follow-up branch to a ledger revision containing the applied negative result."""
        if self.state != "HYPOTHESIS_PIVOT":
            raise ValueError("pivot requires a negative decision")
        fingerprint = digest(self.binding)
        pivot_id = "pivot_" + digest([branch_id, fingerprint])
        with writer.lock:
            source = workspace.snapshot(branch_id, writer)
            submitted = {e["seq"] for e in source["events"] if e["idempotency_key"] == "v3-negative-" + fingerprint}
            if not any(link["created_seq"] in submitted and link["v1_status"] == "APPLIED"
                       for link in source["proposal_links"]):
                raise ValueError("pivot evidence has not been applied")
            with workspace.connection("read") as db:
                saved = db.execute("SELECT response FROM idempotency_records WHERE scope=? AND key=?",
                                   ("branches/" + source["branch"]["project_id"], pivot_id)).fetchone()
            if saved:
                return json.loads(saved[0])["branch"]
            spec = dict(branch_id=pivot_id, title="Follow-up: " + self.claim_id, parent_branch_id=branch_id,
                        pinned_ledger_commit=writer.commit, forked_from_seq=source["seq"])
            response, _ = workspace.create_branch(source["branch"]["project_id"], spec, pivot_id, writer.commit)
            return response["branch"]


def evaluate_decision_gate(dag, binding, qc, joined, *, claim_id, redteam_blockers=0, cache=None, receipt_id=None):
    plan = dag.manifest
    claim = next((c for c in plan.claims if c.claim_id == claim_id), None)
    if (qc.binding != binding or binding.epoch != plan.registry_epoch or claim is None
            or binding.estimand != claim.estimand or joined.spec_hash != plan.spec_hash
            or binding.output_manifest_digest != joined.output_manifest_digest):
        raise ValueError("unrelated QC, output or estimand")
    if type(redteam_blockers) is not int or redteam_blockers < 0:
        raise ValueError("invalid blocker count")
    budget = dag.budget(binding.step_id)

    def decision(state, **fields):
        return Decision(state, binding, budget.used, claim_id, **fields)

    if qc.permission is not True or qc.outcome not in {"completed", "execution_error"}:
        return decision("HALT_RECOVER")
    if qc.outcome == "execution_error":
        if qc.recoverable and budget.consume():
            return decision("PATCH_RERUN")
        return decision("HALT_RECOVER")
    if not qc.design.contrast_estimable:
        return decision("STOP_WET_BREAKPOINT")
    if qc.artifact_validity != "PASS" or qc.sentinel_fidelity != "PASS" or qc.tech_qc != "PASS":
        return decision("BLOCK_TOOL_FAULT", tech_qc="fail", card_fault=True)
    certified = cache is not None and cache.tier2_certified(
        receipt_id, namespace=plan.cohort_lineage, output_digest=joined.output_manifest_digest)
    if (redteam_blockers or not joined.robust or (plan.execution.tier_floor == "TIER_2" and not certified)):
        return decision("DOWNGRADE_EXPLORATORY", tech_qc="pass")
    if joined.region == "equivalent":
        if not joined.decision_invariant:
            return decision("DOWNGRADE_EXPLORATORY", tech_qc="pass")
        return decision("HYPOTHESIS_PIVOT", tech_qc="pass", bio_judgment="refutes", bio_writes=1)
    family_support = claim_id in joined.rejected_ids and all(
        _inside(row.ci, claim.support_region) for _, row in joined.rows if row.claim_id == claim_id)
    if joined.region == "support" or family_support:
        return decision("COMMIT_ADVANCE", tech_qc="pass", bio_judgment="supports",
                        level="validated_finding" if certified else "observation")
    return decision("DOWNGRADE_EXPLORATORY", tech_qc="pass")

"""Orthogonal witnesses, paired policy evaluation and roster-locked calibration."""
from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, replace

from .v3_contracts import check_digest, digest, names, number, probability
from .v3_memory import _Database


@dataclass(frozen=True)
class SentinelWitness:
    exec_ok: bool
    schema_ok: bool
    negative_control_ok: bool
    failures: tuple
    tech_qc_pass: bool
    card_fault: bool
    loop2_target_opened: bool = False
    hypothesis_pivot: bool = False
    bio_writes: int = 0


def evaluate_sentinel_witness(*, exec_ok, schema_ok, negative, estimated, reference, estimated_var, reference_var):
    def retained(value, baseline):
        return (math.isfinite(value) and math.isfinite(baseline) and baseline > 0
                and 0.8 <= value / baseline <= 1.2)

    negative_ok = -0.1 <= negative <= 0.1
    checks = (("execution", exec_ok is True), ("schema", schema_ok is True), ("negative_specificity", negative_ok),
              ("endogenous_recovery", retained(estimated, reference)),
              ("donor_variance", retained(estimated_var, reference_var)))
    failures = tuple(label for label, ok in checks if not ok)
    return SentinelWitness(exec_ok, schema_ok, negative_ok, failures, not failures, bool(failures))


@dataclass(frozen=True)
class Matrix:
    """Blind policy input. Row and column labels in this benchmark are opaque identifiers."""
    rows: tuple
    columns: tuple
    values: tuple

    def __post_init__(self):
        rows, cols = names(self.rows), names(self.columns)
        values = tuple(tuple(number(x) for x in row) for row in self.values)
        if (not rows or not cols or len(set(rows)) != len(rows) or len(set(cols)) != len(cols)
                or len(rows) != len(values) or any(len(row) != len(cols) for row in values)):
            raise ValueError("invalid hold-out matrix")
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "columns", cols)
        object.__setattr__(self, "values", values)

    def variants(self):
        return (self, Matrix(self.rows[::-1], self.columns, self.values[::-1]),
                Matrix(self.rows, self.columns[::-1], tuple(row[::-1] for row in self.values)),
                Matrix(tuple(f"anon-r-{i}" for i in range(len(self.rows))),
                       tuple(f"anon-c-{i}" for i in range(len(self.columns))), self.values))


@dataclass(frozen=True)
class HoldoutUnit:
    unit_id: str
    study: str
    stratum: str
    matrix: Matrix
    truth: float | None  # None is steward-declared non-estimability, never candidate abstention.

    def __post_init__(self):
        names((self.unit_id, self.study, self.stratum))
        if self.truth is not None:
            probability(self.truth)


@dataclass(frozen=True)
class BenchmarkScore:
    state: str
    roster_n: int
    coverage: float
    not_estimable: int
    failure_rate: float
    invariant: bool
    slot_lcb: float
    stratum_lcbs: tuple
    output_digest: str
    tier2_certified: bool
    audit_status: str

    @property
    def promotions(self):
        return int(self.state.startswith("PROMOTE_"))


def _prediction(policy, matrix):
    try:
        result = policy(matrix)
        return ("abstain", None) if result is None else ("ok", probability(result))
    except Exception:
        # A crashing policy consumes its scheduled evaluation like any other failure.
        return "failure", None


def _study_lcb(rows, seed, draws):
    by_study = defaultdict(list)
    for study, delta in rows:
        by_study[study].append(delta)
    blocks = [statistics.fmean(by_study[s]) for s in sorted(by_study)]
    rng = random.Random(seed)
    samples = sorted(statistics.fmean(rng.choices(blocks, k=len(blocks))) for _ in range(draws))
    return samples[max(0, math.ceil(0.05 * draws) - 1)], len(blocks)


def evaluate_candidate_policy(roster, candidate, incumbent, *, namespace, candidate_sha, incumbent_sha,
                              candidate_budget, incumbent_budget, protected_strata, scope=None, seed=0,
                              draws=1000, min_studies=2, min_gain=0.0, tolerance=0.0, cache=None, receipt_id=None,
                              spool=None, now=None):
    """Evaluate both complete policies on the steward's roster, with one call per scheduled view.

    A scoped proposal uses incumbent fallback outside its proposed scope. The
    attested output binds the entire evaluation transcript and the policy configuration.
    """
    units = sorted(roster, key=lambda u: u.unit_id)
    protected = set(names(protected_strata))
    strata = {u.stratum for u in units}
    scope = None if scope is None else frozenset(names(scope))
    if (not units or len({u.unit_id for u in units}) != len(units) or not protected or protected != strata
            or (scope is not None and (not scope or not scope <= strata))):
        raise ValueError("incomplete hold-out roster or unknown scope")
    if type(draws) is not int or draws < 20 or type(min_studies) is not int or min_studies < 2:
        raise ValueError("invalid study bootstrap design")
    if number(min_gain) < 0 or number(tolerance) < 0:
        raise ValueError("invalid promotion thresholds")
    check_digest(candidate_sha)
    check_digest(incumbent_sha)
    if type(candidate_budget) is not int or type(incumbent_budget) is not int:
        raise ValueError("invalid invocation budget")
    if candidate_budget != incumbent_budget or candidate_budget < len(units)*4:
        raise ValueError("both policies require equal sufficient invocation budgets")
    transcript, slot_rows, by_stratum = [], [], defaultdict(list)
    covered = failures = not_estimable = 0
    invariant = True
    for unit in units:
        views = unit.matrix.variants()
        default = [_prediction(incumbent, view) for view in views]
        policy = candidate if scope is None or unit.stratum in scope else incumbent
        proposed = [_prediction(policy, view) for view in views]
        invariant &= len(set(proposed)) == len(set(default)) == 1
        transcript.append((unit, default, proposed))

        def utility(response):
            status, value = response
            if unit.truth is None:
                return float(status == "abstain")
            return 1 - (value-unit.truth)**2 if status == "ok" else 0.0

        if unit.truth is None:
            not_estimable += 1
            failures += proposed[0][0] != "abstain"
        elif proposed[0][0] == "ok":
            covered += 1
        else:
            failures += 1
        row = (unit.study, utility(proposed[0]) - utility(default[0]))
        slot_rows.append(row)
        by_stratum[unit.stratum].append(row)
    lcb, count = _study_lcb(slot_rows, seed, draws)
    eligible = invariant and failures == 0 and count >= min_studies and lcb > min_gain
    lcbs = []
    for group in sorted(protected):
        bound, studies = _study_lcb(by_stratum[group], seed, draws)
        eligible &= studies >= min_studies and bound >= -tolerance
        lcbs.append((group, bound))
    fingerprint = digest([namespace, candidate_sha, incumbent_sha, candidate_budget, seed, draws, min_studies,
                          min_gain, tolerance, sorted(protected), sorted(scope) if scope else None, transcript])
    certified = cache is not None and cache.tier2_certified(receipt_id, namespace=namespace, output_digest=fingerprint)
    audit = "AUDIT_INCOMPLETE" if spool is None else spool.pin(fingerprint, now)
    if audit == "PINNED" and spool.receipt(fingerprint)["exit_code"] != 0:
        audit = "AUDIT_INCOMPLETE"
    state = "REJECT"
    if eligible and certified and audit == "PINNED":
        state = "PROMOTE_DEFAULT" if scope is None else "PROMOTE_SCOPED"
    return BenchmarkScore(state, len(units), covered/len(units), not_estimable, failures/len(units),
                          invariant, lcb, tuple(lcbs), fingerprint, certified, audit)


@dataclass(frozen=True)
class VaultTrap:
    evidence_digest: str
    matrix: Matrix
    discredited_call: str

    def __post_init__(self):
        check_digest(self.evidence_digest)

    @property
    def vault_evidence_hash(self):
        return digest(self)


def replay_vault_trap(registry, card_id, policy, trap):
    with registry.lock:
        if registry.status(card_id) in {"SCOPED", "DEFAULT", "PROBATION"} and policy(trap.matrix) == trap.discredited_call:
            registry.set_status(card_id, "PROBATION")
            return True
        return False


@dataclass(frozen=True)
class CalibrationScore:
    roster_n: int
    credit_eligible: bool
    coverage: float
    brier: float | None = None
    ece: float | None = None
    skill: float | None = None


class CalibrationCohort(_Database):
    """One append-only scheduled roster per database. The caller supplies a trusted clock."""

    def __init__(self, deadlines, *, clock, path=":memory:"):
        super().__init__(path)
        self.clock = clock
        roster = sorted((k, number(v)) for k, v in deadlines.items())
        if not roster:
            raise ValueError("empty breakpoint roster")
        names(k for k, _ in roster)
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS calibration(
                id TEXT PRIMARY KEY, deadline REAL NOT NULL, p REAL, q REAL, committed REAL, y INTEGER, observed REAL)""")
            existing = db.execute("SELECT id,deadline FROM calibration ORDER BY id").fetchall()
            if existing and existing != roster:
                raise ValueError("scheduled breakpoint roster is immutable")
            db.executemany("INSERT OR IGNORE INTO calibration(id,deadline) VALUES(?,?)", roster)

    def commit(self, breakpoint_id, p, q):
        with self.transaction() as db:
            stamp = number(self.clock())
            if not db.execute("""UPDATE calibration SET p=?,q=?,committed=MAX(?,COALESCE(observed,?))
                              WHERE id=? AND p IS NULL""",
                              (probability(p), probability(q), stamp, stamp, breakpoint_id)).rowcount:
                raise ValueError("unknown breakpoint or duplicate prediction")

    def readout(self, breakpoint_id, y):
        if type(y) is not int or y not in (0, 1):
            raise ValueError("expected binary outcome")
        with self.transaction() as db:
            if not db.execute("UPDATE calibration SET y=?,observed=? WHERE id=? AND y IS NULL",
                              (y, number(self.clock()), breakpoint_id)).rowcount:
                raise ValueError("unknown breakpoint or duplicate readout")

    def score(self, bins=10):
        if type(bins) is not int or bins < 1:
            raise ValueError("invalid ECE bins")
        with self.transaction() as db:
            rows = db.execute("SELECT deadline,p,q,committed,y,observed FROM calibration ORDER BY id").fetchall()
        valid = [(p, q, y) for deadline, p, q, t, y, observed in rows if p is not None and y is not None
                 and t <= deadline and t < observed]
        score = CalibrationScore(len(rows), len(valid) == len(rows), len(valid)/len(rows))
        if not score.credit_eligible:
            return score
        brier = statistics.fmean((p-y)**2 for p, _, y in valid)
        baseline = statistics.fmean((q-y)**2 for _, q, y in valid)
        groups = defaultdict(list)
        for p, _, y in valid:
            groups[min(bins-1, int(p*bins))].append(p-y)
        ece = math.fsum(abs(math.fsum(group)) for group in groups.values()) / len(rows)
        return replace(score, brier=brier, ece=ece, skill=min(baseline, 0.25)-brier)

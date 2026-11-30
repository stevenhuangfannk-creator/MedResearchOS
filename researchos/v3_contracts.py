"""Immutable v3 protocol objects. The wire format is compact, sorted UTF-8 JSON."""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from types import MappingProxyType


def _wire(value):
    if is_dataclass(value):
        return {f.name: _wire(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise ValueError("JSON object keys must be strings")
        return {k: _wire(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_wire(v) for v in value]
    return value


def canonical_json(value) -> bytes:
    return json.dumps(_wire(value), ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def check_digest(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("expected a SHA-256 digest")
    return value


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("expected a finite number")
    return value


def probability(value):
    if not 0 <= number(value) <= 1:
        raise ValueError("probability outside [0, 1]")
    return value


def interval(value):
    lo, hi = value
    if number(lo) > number(hi):
        raise ValueError("reversed interval")
    return lo, hi


def names(values):
    if isinstance(values, str):
        raise ValueError("expected a sequence of identifiers")
    result = tuple(values)
    if any(not isinstance(v, str) or not v.strip() for v in result):
        raise ValueError("empty identifier")
    return result


def topological_order(nodes):
    pending = {node: set(names(deps)) for node, deps in nodes.items()}
    names(pending)
    if not 1 <= len(pending) <= 12:
        raise ValueError("expected 1 to 12 macro-nodes")
    order = []
    while pending:
        ready = sorted(n for n, deps in pending.items() if deps.issubset(order))
        if not ready:
            raise ValueError("cycle or dangling dependency")
        order.extend(ready)
        for node in ready:
            del pending[node]
    return tuple(order)


@dataclass(frozen=True)
class Claim:
    claim_id: str
    population: str
    observation_unit: str
    independent_unit: str
    estimand: str
    equivalence_band: tuple
    support_region: tuple

    def __post_init__(self):
        names((self.claim_id, self.population, self.observation_unit, self.independent_unit, self.estimand))
        lo, hi = interval(self.equivalence_band)
        support = interval(self.support_region)
        if hi <= 0 or lo != -hi or not (support[1] < lo or support[0] > hi):
            raise ValueError("support and symmetric equivalence regions must be distinct")
        object.__setattr__(self, "equivalence_band", (lo, hi))
        object.__setattr__(self, "support_region", support)


@dataclass(frozen=True)
class Fanout:
    kind: str
    expected_branch_ids: tuple
    branch_to_claim: Mapping
    alpha_allocations: Mapping

    def __post_init__(self):
        ids = names(self.expected_branch_ids)
        if not 1 <= len(ids) <= 6 or len(set(ids)) != len(ids) or set(ids) != set(self.branch_to_claim):
            raise ValueError("invalid branch roster")
        object.__setattr__(self, "expected_branch_ids", ids)
        for attr in ("branch_to_claim", "alpha_allocations"):
            object.__setattr__(self, attr, MappingProxyType(dict(getattr(self, attr))))


@dataclass(frozen=True)
class Join:
    rule: str
    primary_id: str | None = None
    delta_by_branch: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "delta_by_branch", MappingProxyType(dict(self.delta_by_branch)))


@dataclass(frozen=True)
class Execution:
    tier_floor: str
    total_retry_cap: int

    def __post_init__(self):
        if self.tier_floor not in ("TIER_1", "TIER_2") or type(self.total_retry_cap) is not int or not 0 <= self.total_retry_cap <= 2:
            raise ValueError("invalid execution envelope")


@dataclass(frozen=True)
class SealedPlanManifest:
    plan_id: str
    input_snapshot: str
    registry_epoch: int
    cohort_lineage: str
    hypothesis_family: str
    claims: tuple[Claim, ...]
    fanout: Fanout
    join: Join
    execution: Execution
    nodes: Mapping
    alpha: float = 0.05
    spec_hash: str = field(init=False)

    def __post_init__(self):
        names((self.plan_id, self.cohort_lineage, self.hypothesis_family))
        check_digest(self.input_snapshot)
        if type(self.registry_epoch) is not int or self.registry_epoch < 0:
            raise ValueError("invalid registry epoch")
        claims = tuple(self.claims)
        ids = {c.claim_id for c in claims}
        branches = set(self.fanout.expected_branch_ids)
        alloc = self.fanout.alpha_allocations
        if ids != set(self.fanout.branch_to_claim.values()) or len(ids) != len(claims) or set(alloc) != ids:
            raise ValueError("claim roster mismatch")
        if not probability(self.alpha) or math.fsum(probability(v) for v in alloc.values()) > self.alpha:
            raise ValueError("invalid family error budget")
        rule = self.join.rule
        if self.fanout.kind == "SENSITIVITY":
            if len(ids) != 1 or rule not in {"ALL_PASS", "PRIMARY_BOUNDED"}:
                raise ValueError("sensitivity arms require one common claim")
        elif self.fanout.kind != "MULTI_HYPOTHESIS" or rule != "FAMILY" or len(ids) < 2:
            raise ValueError("FAMILY requires distinct registered hypotheses")
        primary, delta = self.join.primary_id, self.join.delta_by_branch
        if primary is not None and primary not in branches:
            raise ValueError("unknown primary arm")
        if set(delta) - branches or any(number(d) < 0 for d in delta.values()):
            raise ValueError("invalid paired-difference bounds")
        if rule == "PRIMARY_BOUNDED" and (primary is None or set(delta) != branches - {primary}):
            raise ValueError("missing paired-difference bounds")
        nodes = {n: names(deps) for n, deps in self.nodes.items()}
        topological_order(nodes)
        object.__setattr__(self, "nodes", MappingProxyType(nodes))
        object.__setattr__(self, "claims", claims)
        body = {f.name: getattr(self, f.name) for f in fields(self) if f.init}
        object.__setattr__(self, "spec_hash", digest(body))


@dataclass(frozen=True)
class TypedCheckReceipt:
    kind: str
    tech_qc: str = "inconclusive"
    bio_judgment: str = "uninterpretable"
    deleted_cell_ids: frozenset = frozenset()
    evidence_cell_ids: frozenset = frozenset()

    def __post_init__(self):
        if self.kind not in {"permission", "artifact_validity", "scientific_review", "execution_error"}:
            raise ValueError("unknown L1 checker")
        if self.tech_qc not in {"pass", "fail", "inconclusive"} or self.bio_judgment != "uninterpretable":
            raise ValueError("L1 cannot decide a biological hypothesis")
        for attr in ("deleted_cell_ids", "evidence_cell_ids"):
            object.__setattr__(self, attr, frozenset(names(getattr(self, attr))))
        if self.kind == "scientific_review" and (self.deleted_cell_ids or self.tech_qc == "fail"):
            raise ValueError("scientific review must retain the cells")


def validate_relational_provenance(clauses, *, cross_clause=None, resolve_row=None):
    """Validate the witnesses of one statement before Methods, Results or ledger release."""
    clauses = tuple(clauses)
    if cross_clause is None:
        cross_clause = len(clauses) > 1
    units = set()
    for clause in clauses:
        try:
            revision, unit, locator = (clause[k] for k in
                                       ("source_revision", "observation_unit", "relational_locator_or_row"))
            names((revision, unit))
            if not (type(locator) is int and locator >= 0) and not (isinstance(locator, str) and locator.strip()):
                raise ValueError("missing relational locator")
            key = clause["observation_unit_key"] if cross_clause else clause.get("observation_unit_key", unit)
            names((key,))
            if resolve_row is not None and resolve_row(revision, locator) != (unit, key):
                raise ValueError("locator does not resolve to the stated observation unit")
        except KeyError as exc:
            raise ValueError(f"missing provenance field {exc}") from exc
        units.add((revision, unit, key))
    if not units or (cross_clause and len(units) != 1):
        raise ValueError("clauses lack a common relational witness")
    return True

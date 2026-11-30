"""Finite technical routing and content-addressed execution receipts."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from threading import RLock
from types import MappingProxyType

from .v3_contracts import canonical_json, check_digest, digest, names


SLOTS = frozenset("""
01_preprocessing_annotation 01a_hto_demux 01b_ambient_rna 02_trajectory_plasticity
03_regulon_epigenetics 04_module_metabolism 05_cell_crosstalk 06_spatial_architecture
07_perturbation_druggability 08_clinical_ml_biomarker 09_macro_multiomics_innovation
10_replicate_aware_inference 10a_identifiable_de 11_reference_mapping_representation
12_clinical_biostats_survival 13_medimg_geometry 99_frontier_sandbox
""".split())
BLIND_ALPHABET = frozenset(f"d{i}" for i in range(16))


def prerequisite_gate(n_donors, *, batch_confounded=False, rank_deficient=False, prerequisites_met=True):
    if type(n_donors) is not int or n_donors < 0:
        raise ValueError("invalid independent donor count")
    if not all(type(v) is bool for v in (batch_confounded, rank_deficient, prerequisites_met)):
        raise ValueError("blind design gates require boolean flags")
    if batch_confounded or rank_deficient or not prerequisites_met:
        return "blocked"
    return "design_only" if n_donors < 3 else "routable"


@dataclass(frozen=True)
class MethodCard:
    card_id: str
    slot: str
    status: str
    card_sha256: str
    scope: frozenset = frozenset()

    def __post_init__(self):
        names((self.card_id,))
        check_digest(self.card_sha256)
        if self.slot not in SLOTS or self.status not in {"CANDIDATE", "DEFAULT", "SCOPED", "PROBATION", "RETIRED"}:
            raise ValueError("invalid method card")
        object.__setattr__(self, "scope", frozenset(names(self.scope)))
        if self.status == "SCOPED" and not self.scope:
            raise ValueError("empty SCOPED partition")


@dataclass(frozen=True)
class CompileResult:
    registry_epoch: int
    registry_hash: str
    error: str | None = None
    overlap_ids: frozenset = frozenset()


@dataclass(frozen=True)
class Route:
    r1: str
    card: MethodCard | None = None
    codeact_allowed: bool = False


class MethodRegistry:
    """Publish one complete partition under a lock shared with publication checks."""

    def __init__(self, alphabet=BLIND_ALPHABET, *, dependencies=None):
        self.alphabet = frozenset(names(alphabet))
        if not self.alphabet:
            raise ValueError("empty technical alphabet")
        self.dependencies = dependencies
        self.lock = dependencies.lock if dependencies is not None else RLock()
        self.registry_epoch = 0
        self.registry_hash = digest([sorted(self.alphabet), []])
        self._cards = {}
        self._route = {}

    def compile_registry(self, cards):
        with self.lock:
            cards = sorted(cards, key=lambda card: card.card_id)
            by_id = {c.card_id: c for c in cards}
            if len(by_id) != len(cards):
                raise ValueError("duplicate card ID")
            owners, defaults, overlap = {}, {}, set()
            description = []
            for c in cards:
                if not c.scope <= self.alphabet:
                    raise ValueError("unknown scope")
                description.append([c.card_id, c.slot, c.status, c.card_sha256, sorted(c.scope)])
                if c.status == "DEFAULT":
                    if c.slot in defaults:
                        raise ValueError("ambiguous default")
                    defaults[c.slot] = c
                if c.status == "SCOPED":
                    for t in c.scope:
                        if (c.slot, t) in owners:
                            overlap.add(t)
                        owners[c.slot, t] = c
            if overlap:
                return CompileResult(self.registry_epoch, self.registry_hash, "OVERLAPPING_SCOPE", frozenset(overlap))
            fingerprint = digest([sorted(self.alphabet), description])
            if fingerprint != self.registry_hash:
                epoch = self.registry_epoch + 1
                route = {(epoch, s, t): owners.get((s, t), defaults.get(s))
                         for s in SLOTS for t in self.alphabet}
                if self.dependencies is not None:
                    changed = [cid for cid, old in self._cards.items()
                               if old.status in {"DEFAULT", "SCOPED"} and old != by_id.get(cid)]
                    self.dependencies.invalidate_cards(changed)
                self._cards, self._route = by_id, route
                self.registry_epoch, self.registry_hash = epoch, fingerprint
            return CompileResult(self.registry_epoch, self.registry_hash)

    def set_status(self, card_id, status):
        with self.lock:
            cards = dict(self._cards)
            cards[card_id] = replace(cards[card_id], status=status)
            return self.compile_registry(cards.values())

    def status(self, card_id):
        with self.lock:
            return self._cards[card_id].status

    def route(self, epoch, slot, t_id, **profile):
        r1 = prerequisite_gate(**profile)
        with self.lock:
            if epoch != self.registry_epoch or slot not in SLOTS:
                raise ValueError("stale registry epoch or unknown slot")
            if r1 != "routable" or t_id not in self.alphabet:
                return Route(r1)
            card = self._route.get((epoch, slot, t_id))
            return Route(r1, card, card is None)


@dataclass(frozen=True)
class CacheKey:
    namespace: str
    assurance_tier: str
    input_manifest_digest: str
    upstream_digests: tuple
    card_sha256: str
    image_digest: str
    canonical_params: bytes
    seed: int
    checker_versions: bytes

    @classmethod
    def build(cls, *, namespace, assurance_tier, input_manifest_digest, upstream_digests,
              card_sha256, image_digest, canonical_params, seed, checker_versions):
        return cls(namespace, assurance_tier, input_manifest_digest, tuple(upstream_digests),
                   card_sha256, image_digest, canonical_json(canonical_params), seed, canonical_json(checker_versions))

    def __post_init__(self):
        names((self.namespace,))
        if self.assurance_tier not in {"TIER_1", "TIER_2"} or type(self.seed) is not int:
            raise ValueError("invalid execution key")
        object.__setattr__(self, "upstream_digests", tuple(self.upstream_digests))
        for value in (self.input_manifest_digest, *self.upstream_digests, self.card_sha256, self.image_digest):
            check_digest(value)
        if not all(type(v) is bytes for v in (self.canonical_params, self.checker_versions)):
            raise ValueError("expected immutable canonical JSON bytes")
        for encoded in (self.canonical_params, self.checker_versions):
            if canonical_json(json.loads(encoded)) != encoded:
                raise ValueError("cache key contains non-canonical JSON")

    @property
    def key_digest(self):
        return digest([self.namespace, self.assurance_tier, self.input_manifest_digest, self.upstream_digests,
                       self.card_sha256, self.image_digest, self.canonical_params.decode(), self.seed,
                       self.checker_versions.decode()])


@dataclass(frozen=True)
class ProducerReceipt:
    key: CacheKey
    output_digest: str
    attested: bool

    @property
    def receipt_id(self):
        return digest([self.key.key_digest, self.output_digest, self.attested])


class TierCache:
    """Parents are producer receipt IDs, never untyped output hashes.

    The trusted runner's verifier checks the attestation over (key, output).
    A cache without a verifier can serve exploratory artifacts only.
    """

    def __init__(self, inputs_vault, verify_attestation=None):
        self._roots = MappingProxyType({check_digest(k): bytes(v) for k, v in inputs_vault.items()})
        if any(hashlib.sha256(v).hexdigest() != k for k, v in self._roots.items()):
            raise ValueError("input vault digest mismatch")
        self._verify = verify_attestation
        self._receipts, self._keys = {}, {}
        self._lock = RLock()

    def record(self, key, output_digest, attestation=None):
        check_digest(output_digest)
        with self._lock:
            if key.input_manifest_digest not in self._roots:
                raise ValueError("unregistered input manifest")
            for parent in key.upstream_digests:
                if parent not in self._receipts or self._receipts[parent].key.namespace != key.namespace:
                    raise ValueError("missing or foreign producer")
            attested = bool(key.assurance_tier == "TIER_2" and self._verify and
                            self._verify(key, output_digest, attestation))
            receipt = ProducerReceipt(key, output_digest, attested)
            existing = self._keys.get(key.key_digest)
            if existing is not None and existing != receipt:
                raise ValueError("conflicting cached execution")
            self._keys[key.key_digest] = self._receipts[receipt.receipt_id] = receipt
            return receipt

    def lookup(self, key):
        with self._lock:
            return self._keys.get(key.key_digest)

    def tier2_certified(self, receipt_id, *, namespace, output_digest):
        with self._lock:
            root = self._receipts.get(receipt_id)
            if root is None or root.output_digest != output_digest:
                return False
            pending, seen = [receipt_id], set()
            while pending:
                rid = pending.pop()
                if rid in seen:
                    continue
                producer = self._receipts[rid]
                key = producer.key
                if (not producer.attested or key.assurance_tier != "TIER_2" or key.namespace != namespace
                        or key.input_manifest_digest not in self._roots):
                    return False
                seen.add(rid)
                pending.extend(key.upstream_digests)
            return True

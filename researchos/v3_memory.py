"""Bounded diagnostics, evidence reachability and finite-domain procedural memory."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock
from types import MappingProxyType

from .v3_contracts import TypedCheckReceipt, canonical_json, check_digest, digest, names, number


DAY = 86400


class _Database:
    """One serialized connection for local storage, or the host's transactional connection."""

    def __init__(self, path, workspace=None):
        self.workspace = workspace
        self.lock = RLock()
        self.db = None if workspace else sqlite3.connect(path, check_same_thread=False, timeout=10)

    @contextmanager
    def transaction(self):
        if self.workspace is not None:
            with self.workspace.connection("write") as db:
                yield db
        else:
            with self.lock, self.db:
                self.db.execute("BEGIN IMMEDIATE")
                yield self.db

    def close(self):
        if self.db is not None:
            self.db.close()


_ERROR = re.compile(r"(?:\b(?:error|fatal|exception|panic|fail(?:ed|ure)?)\b|\b\w+(?:Error|Exception)\b)", re.I)


def diagnostic_pack(raw: bytes, exit_code: int):
    """Bounded UTF-8 JSON with original byte offsets, even for invalid UTF-8 logs."""
    if type(exit_code) is not int:
        raise ValueError("invalid process exit code")
    counts, spans = Counter(), {}
    start = 0
    for line in raw.splitlines(keepends=True):
        value = line.decode("utf-8", "replace").strip()
        match = _ERROR.search(value)
        if match:
            signature = re.sub(r"\b\d+\b", "#", value[match.start():])[:96]
            counts[signature] += 1
            spans.setdefault(signature, (start, start + len(line), value[:192]))
        start += len(line)
    ranked = sorted(counts, key=lambda s: (-counts[s], s))
    rare = sorted(counts, key=lambda s: (counts[s], spans[s][0]))
    pack = dict(raw_log_sha256=hashlib.sha256(raw).hexdigest(), exit_code=exit_code,
                status="FAIL" if exit_code else "PASS", signatures=[], first_error=None, rare_error=None,
                truncated=False, excerpt="")
    if spans:
        pack.update(first_error=next(iter(spans.values())), rare_error=spans[rare[0]])
    for signature in ranked:
        pack["signatures"].append((signature, counts[signature]))
        if len(canonical_json(pack)) > 8800:
            pack["signatures"].pop()
            break
    excerpt = raw[:8800].decode("utf-8", "replace")
    lo, hi = 0, len(excerpt)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        pack["excerpt"] = excerpt[:mid]
        if len(canonical_json(pack)) <= 8800:
            lo = mid
        else:
            hi = mid - 1
    pack["excerpt"] = excerpt[:lo]
    pack["truncated"] = lo < len(excerpt) or len(raw) > 8800 or len(pack["signatures"]) < len(ranked)
    return pack


class RunSpool(_Database):
    def __init__(self, path=":memory:"):
        super().__init__(path)
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS step_run(
                run_id TEXT PRIMARY KEY, digest TEXT NOT NULL, exit_code INTEGER NOT NULL,
                created REAL NOT NULL, pinned INTEGER NOT NULL, raw BLOB)""")

    def append(self, run_id, raw, exit_code, now, *, evidence_role=None):
        pack = diagnostic_pack(raw, exit_code)
        if evidence_role not in {None, "promoted", "disputed", "benchmarked"}:
            raise ValueError("unknown evidence role")
        with self.transaction() as db:
            receipt = (run_id, pack["raw_log_sha256"], exit_code)
            existing = db.execute("SELECT digest,exit_code FROM step_run WHERE run_id=?", (run_id,)).fetchone()
            if existing is not None and tuple(existing) != receipt[1:]:
                raise ValueError("conflicting step receipt")
            db.execute("INSERT OR IGNORE INTO step_run VALUES(?,?,?,?,?,?)",
                       (*receipt, number(now), int(evidence_role is not None), raw))
            if evidence_role is not None and not self._pin(db, run_id, now):
                raise ValueError("AUDIT_INCOMPLETE")
        return pack

    @staticmethod
    def _pin(db, run_id, now):
        return db.execute("""UPDATE step_run SET pinned=1 WHERE run_id=? AND raw IS NOT NULL
                             AND (pinned=1 OR created>?)""", (run_id, number(now)-DAY)).rowcount == 1

    def pin(self, run_id, now):
        with self.transaction() as db:
            return "PINNED" if self._pin(db, run_id, now) else "AUDIT_INCOMPLETE"

    def expire(self, now):
        with self.transaction() as db:
            return db.execute("UPDATE step_run SET raw=NULL WHERE pinned=0 AND created<=? AND raw IS NOT NULL",
                              (number(now)-DAY,)).rowcount

    def receipt(self, run_id):
        with self.transaction() as db:
            row = db.execute("SELECT run_id,digest,exit_code FROM step_run WHERE run_id=?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(run_id)
            return dict(zip(("run_id", "raw_log_sha256", "exit_code"), row))

    def raw(self, run_id):
        with self.transaction() as db:
            row = db.execute("SELECT raw FROM step_run WHERE run_id=?", (run_id,)).fetchone()
            return row[0] if row else None


class ReachabilityStore(_Database):
    """Collect explicitly abandoned objects. A host sweep imports implicit roots in the write transaction."""

    def __init__(self, path=":memory:", *, blobs=None):
        super().__init__(path, blobs.workspace if blobs is not None else None)
        self.blobs = blobs
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS v3_objects(
                digest TEXT PRIMARY KEY, data BLOB, abandoned_at REAL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS blob_ref(
                owner_kind TEXT, owner_id TEXT, digest TEXT, expires REAL, PRIMARY KEY(owner_kind,owner_id,digest))""")
            db.execute("CREATE INDEX IF NOT EXISTS v3_ref_digest ON blob_ref(digest)")
            db.execute("CREATE TABLE IF NOT EXISTS v3_unlink(digest TEXT PRIMARY KEY)")
            db.execute("""CREATE TABLE IF NOT EXISTS v3_spool_branch(
                branch_id TEXT PRIMARY KEY, abandoned_at REAL, retained INTEGER NOT NULL)""")

    def track_branch(self, branch_id, digests, *, family_member=False):
        """Track ephemeral branch outputs. Registered family members include failed arms."""
        names((branch_id,))
        with self.transaction() as db:
            db.execute("INSERT INTO v3_spool_branch VALUES(?,NULL,?)", (branch_id, int(family_member)))
            for sha in digests:
                if not db.execute("SELECT 1 FROM v3_objects WHERE digest=?", (check_digest(sha),)).fetchone():
                    raise ValueError("unknown branch output")
                db.execute("INSERT OR IGNORE INTO blob_ref VALUES('spool_branch',?,?,NULL)", (branch_id, sha))

    def abandon_branch(self, branch_id, now):
        with self.transaction() as db:
            if not db.execute("UPDATE v3_spool_branch SET abandoned_at=COALESCE(abandoned_at,?) WHERE branch_id=?",
                              (number(now), branch_id)).rowcount:
                raise KeyError(branch_id)
            db.execute("""UPDATE v3_objects SET abandoned_at=COALESCE(abandoned_at,?) WHERE digest IN
                          (SELECT digest FROM blob_ref WHERE owner_kind='spool_branch' AND owner_id=?)""",
                       (now, branch_id))

    def put(self, data):
        sha = hashlib.sha256(data).hexdigest()
        while True:
            if self.blobs is not None:
                self.blobs.put(data, sha, "text/plain")
            with self.transaction() as db:
                if self.blobs is not None and not db.execute("SELECT 1 FROM blobs WHERE sha256=?", (sha,)).fetchone():
                    continue  # A sweep won the race between upload and adoption.
                db.execute("""INSERT INTO v3_objects VALUES(?,?,NULL) ON CONFLICT(digest)
                              DO UPDATE SET abandoned_at=NULL""", (sha, data if self.blobs is None else None))
                return sha

    def abandon(self, sha, now):
        check_digest(sha)
        with self.transaction() as db:
            if self.workspace is not None and db.execute("SELECT 1 FROM blobs WHERE sha256=?", (sha,)).fetchone():
                db.execute("INSERT OR IGNORE INTO v3_objects VALUES(?,NULL,NULL)", (sha,))
            if not db.execute("UPDATE v3_objects SET abandoned_at=COALESCE(abandoned_at,?) WHERE digest=?",
                              (number(now), sha)).rowcount:
                raise KeyError(sha)

    def protect(self, owner_kind, owner_id, sha, *, expires=None):
        names((owner_kind, owner_id))
        check_digest(sha)
        if expires is not None and owner_kind != "lease":
            raise ValueError("only leases can expire")
        with self.transaction() as db:
            exists = db.execute("SELECT 1 FROM v3_objects WHERE digest=?", (sha,)).fetchone()
            if not exists and (self.blobs is None or not db.execute(
                    "SELECT 1 FROM blobs WHERE sha256=?", (sha,)).fetchone()):
                raise ValueError("dangling evidence reference")
            db.execute("INSERT OR REPLACE INTO blob_ref VALUES(?,?,?,?)",
                       (owner_kind, owner_id, sha, number(expires) if expires is not None else None))

    @staticmethod
    def _host_roots(db):
        db.execute("""INSERT OR IGNORE INTO blob_ref SELECT 'artifacts',branch_id||'/'||artifact_id,blob_sha256,NULL
                      FROM artifacts WHERE blob_sha256 IS NOT NULL""")
        db.execute("""INSERT OR IGNORE INTO blob_ref SELECT 'wet_breakpoints.readout',branch_id||'/'||breakpoint_id,
                      json_extract(readout,'$.blob_sha256'),NULL FROM wet_breakpoints
                      WHERE json_extract(readout,'$.blob_sha256') IS NOT NULL""")
        # Intent payloads may contain embedded blob digests outside the artifact FK.
        db.execute("DELETE FROM blob_ref WHERE owner_kind='workspace.pending_intent'")
        db.execute("""INSERT OR IGNORE INTO blob_ref SELECT 'workspace.pending_intent',p.link_id,b.sha256,NULL
                      FROM proposal_links p JOIN branch_events e ON e.branch_id=p.branch_id AND e.seq=p.created_seq
                      JOIN json_tree(e.payload) j JOIN blobs b ON j.atom=b.sha256
                      WHERE p.status IN ('PENDING_SUBMIT','RECONCILE_REQUIRED')""")

    def sweep(self, now):
        now = number(now)
        with self.transaction() as db:
            if self.blobs is not None:
                self._host_roots(db)
            db.execute("DELETE FROM blob_ref WHERE owner_kind='lease' AND expires<=?", (now,))
            db.execute("""DELETE FROM blob_ref WHERE owner_kind='spool_branch' AND owner_id IN
                       (SELECT branch_id FROM v3_spool_branch WHERE retained=0 AND abandoned_at<?)""", (now-30*DAY,))
            db.execute("DELETE FROM v3_spool_branch WHERE retained=0 AND abandoned_at<?", (now-30*DAY,))
            expired = {r[0] for r in db.execute("""SELECT digest FROM v3_objects o WHERE abandoned_at<?
                       AND NOT EXISTS(SELECT 1 FROM blob_ref r WHERE o.digest=r.digest)""", (now-30*DAY,))}
            for sha in expired:
                db.execute("DELETE FROM v3_objects WHERE digest=?", (sha,))
                if self.blobs is not None:
                    db.execute("DELETE FROM blobs WHERE sha256=?", (sha,))
                    db.execute("INSERT OR IGNORE INTO v3_unlink VALUES(?)", (sha,))
        if self.blobs is not None:
            # After metadata commit, retry pending unlinks; a concurrent re-upload wins.
            from .config import guarded_path
            with self.transaction() as db:
                for (sha,) in db.execute("SELECT digest FROM v3_unlink").fetchall():
                    if not db.execute("SELECT 1 FROM blobs WHERE sha256=?", (sha,)).fetchone():
                        guarded_path(self.blobs.root / check_digest(sha), self.blobs.root).unlink(missing_ok=True)
                    db.execute("DELETE FROM v3_unlink WHERE digest=?", (sha,))
        return expired


@dataclass(frozen=True, order=True)
class Node:
    namespace: str
    kind: str
    node_id: str

    def __post_init__(self):
        names((self.namespace, self.kind, self.node_id))


class DependencyGraph:
    def __init__(self):
        self.lock = RLock()
        self._edges = defaultdict(set)
        self._nodes = set()
        self._stale = set()
        self.epoch = 0

    def add(self, upstream, downstream):
        if upstream.namespace != downstream.namespace:
            raise ValueError("cross-cohort dependency")
        with self.lock:
            if downstream not in self._edges[upstream]:
                self._edges[upstream].add(downstream)
                self._nodes.update((upstream, downstream))
                self.epoch += 1
                if upstream in self._stale:
                    self._stale.update({downstream} | self.blast_radius(downstream))

    def import_index(self, index, namespace, nodes):
        """Only import IndexDB edges with both endpoints in the caller's bound cohort."""
        with index.connection() as db, self.lock:
            for src, dst, kind in db.execute("SELECT upstream_id,downstream_id,downstream_kind FROM lineage_deps"):
                if src in nodes and nodes.get(dst) == kind:
                    self.add(Node(namespace, nodes[src], src), Node(namespace, kind, dst))

    def blast_radius(self, upstream):
        with self.lock:
            seen, pending = {upstream}, [upstream]
            while pending:
                for child in self._edges.get(pending.pop(), ()):
                    if child not in seen:
                        seen.add(child)
                        pending.append(child)
            return seen - {upstream}

    def invalidate_cards(self, card_ids):
        with self.lock:
            for node in self._edges:
                if node.kind == "card" and node.node_id in card_ids:
                    self._stale.update({node} | self.blast_radius(node))
            if card_ids:
                self.epoch += 1

    def status(self, node):
        with self.lock:
            return "STALE_EVIDENCE" if node in self._stale else "current"

    def publish(self, dependency_epoch, nodes, commit):
        with self.lock:
            nodes = set(nodes)
            if not nodes or not nodes <= self._nodes or dependency_epoch != self.epoch or self._stale.intersection(nodes):
                raise ValueError("STALE_EVIDENCE")
            return commit()


@dataclass(frozen=True)
class Rule:
    title: str
    slot: str
    predicate: frozenset
    evidence_edges: tuple
    known_failure: str
    near_miss: str

    def __post_init__(self):
        names((self.title, self.slot, self.known_failure, self.near_miss))
        object.__setattr__(self, "predicate", frozenset(names(self.predicate)))
        object.__setattr__(self, "evidence_edges", names(self.evidence_edges))

    @property
    def predicate_digest(self):
        return digest([self.slot, sorted(self.predicate)])


class GuardrailMemory(_Database):
    """Compiled checkers are finite lookup tables, verified on the entire registered domain."""

    def __init__(self, alphabet, evidence, *, checker_cap=10, path=":memory:"):
        super().__init__(path)
        self.alphabet = frozenset(names(alphabet))
        self.evidence = MappingProxyType({k: frozenset(names(v)) for k, v in evidence.items()})
        if type(checker_cap) is not int or checker_cap < 0:
            raise ValueError("invalid checker cap")
        self.checker_cap = checker_cap
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS v3_rules(
                predicate_digest TEXT PRIMARY KEY, slot TEXT NOT NULL, title TEXT NOT NULL,
                predicate TEXT NOT NULL, evidence TEXT NOT NULL, status TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS v3_checker(
                predicate_digest TEXT, t_id TEXT, cells TEXT NOT NULL, PRIMARY KEY(predicate_digest,t_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS v3_checker_input ON v3_checker(t_id)")
            db.execute("CREATE TABLE IF NOT EXISTS v3_guardrail_domain(config TEXT PRIMARY KEY)")
            config = digest([sorted(self.alphabet), {k: sorted(v) for k, v in self.evidence.items()}, checker_cap])
            existing = db.execute("SELECT config FROM v3_guardrail_domain").fetchone()
            if existing and existing[0] != config:
                raise ValueError("guardrail evidence or finite domain changed")
            db.execute("INSERT OR IGNORE INTO v3_guardrail_domain VALUES(?)", (config,))

    def admit(self, rule):
        if (not rule.predicate <= self.alphabet or rule.known_failure not in rule.predicate
                or rule.near_miss not in self.alphabet - rule.predicate
                or not rule.evidence_edges or any(not self.evidence.get(k) for k in rule.evidence_edges)):
            return False
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM v3_rules WHERE predicate_digest=?", (rule.predicate_digest,)).fetchone():
                return False
            if db.execute("SELECT count(*) FROM v3_rules WHERE slot=? AND status='active'",
                          (rule.slot,)).fetchone()[0] >= 10:
                return False
            db.execute("INSERT INTO v3_rules VALUES(?,?,?,?,?,'active')", (rule.predicate_digest, rule.slot, rule.title,
                       canonical_json(sorted(rule.predicate)).decode(), canonical_json(rule.evidence_edges).decode()))
            return True

    def compile(self, rule_id, checker_table):
        """Each table entry carries the typed route and its exact evidence cell IDs."""
        with self.transaction() as db:
            row = db.execute("SELECT predicate,evidence FROM v3_rules WHERE predicate_digest=? AND status='active'",
                             (rule_id,)).fetchone()
            if not row or db.execute("SELECT count(*) FROM v3_rules WHERE status='compiled'").fetchone()[0] >= self.checker_cap:
                return False
            cells = self._cells(row[1])
            expected = {t: TypedCheckReceipt("scientific_review", evidence_cell_ids=cells) for t in json.loads(row[0])}
            if dict(checker_table) != expected:
                return False
            db.executemany("INSERT INTO v3_checker VALUES(?,?,?)",
                           [(rule_id, t, canonical_json(sorted(r.evidence_cell_ids)).decode())
                            for t, r in expected.items()])
            db.execute("UPDATE v3_rules SET status='compiled' WHERE predicate_digest=?", (rule_id,))
            return True

    def _cells(self, evidence):
        return frozenset().union(*(self.evidence[k] for k in json.loads(evidence)))

    def evaluate(self, slot, t_id):
        if t_id not in self.alphabet:
            raise ValueError("unknown guardrail input")
        with self.transaction() as db:
            cells = set()
            for edges, in db.execute("""SELECT evidence FROM v3_rules WHERE slot IN ('global',?)
                    AND status='active' AND EXISTS(
                    SELECT 1 FROM json_each(predicate) WHERE value=?)""", (slot, t_id)):
                cells.update(self._cells(edges))
            for row, in db.execute("""SELECT c.cells FROM v3_checker c JOIN v3_rules r USING(predicate_digest)
                                  WHERE c.t_id=? AND r.status='compiled' AND r.slot IN ('global',?)""", (t_id, slot)):
                cells.update(json.loads(row))
            return TypedCheckReceipt("scientific_review", evidence_cell_ids=cells) if cells else None

    @property
    def active_bytes(self):
        with self.transaction() as db:
            return sum(len(canonical_json(tuple(row))) for row in db.execute(
                "SELECT title,predicate,evidence FROM v3_rules WHERE status='active'"))

    def revert(self, rule_id):
        with self.transaction() as db:
            if not db.execute("UPDATE v3_rules SET status='reverted' WHERE predicate_digest=?", (rule_id,)).rowcount:
                raise KeyError(rule_id)

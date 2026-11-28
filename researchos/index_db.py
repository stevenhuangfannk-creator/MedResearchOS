"""Disposable WAL projection of the published Git tree and task journal."""
import json
import sqlite3
from collections import deque
from contextlib import contextmanager

from .config import assert_safe_write_path
from .io_utils import head, instant, snapshot

DDL = """
CREATE TABLE IF NOT EXISTS claims(rev_id TEXT PRIMARY KEY,claim_id TEXT,statement TEXT,status TEXT,
 scope_json TEXT,recorded_at TEXT,accepted_seq INTEGER,supersedes TEXT,stale INTEGER DEFAULT 0,stale_reason TEXT);
CREATE INDEX IF NOT EXISTS claims_history ON claims(claim_id,accepted_seq);
CREATE TABLE IF NOT EXISTS claim_edges(id INTEGER PRIMARY KEY AUTOINCREMENT,rev_id TEXT,claim_id TEXT,
 source_id TEXT,evidence_hash TEXT,locator TEXT,relation TEXT);
CREATE TABLE IF NOT EXISTS lineage_deps(id INTEGER PRIMARY KEY AUTOINCREMENT,upstream_id TEXT,
 upstream_hash TEXT,downstream_id TEXT,downstream_kind TEXT);
CREATE INDEX IF NOT EXISTS lineage_upstream ON lineage_deps(upstream_id);
CREATE TABLE IF NOT EXISTS artifacts(node_id TEXT PRIMARY KEY,kind TEXT,stale INTEGER DEFAULT 0,stale_reason TEXT);
CREATE TABLE IF NOT EXISTS invalidations(node_id TEXT,accepted_seq INTEGER,recorded_at TEXT,reason TEXT,
 PRIMARY KEY(node_id,accepted_seq));
CREATE TABLE IF NOT EXISTS summary_cache(node_id TEXT,level TEXT,input_tree_hash TEXT,generator_version TEXT,
 text TEXT,PRIMARY KEY(node_id,level));
CREATE VIRTUAL TABLE IF NOT EXISTS fts_docs USING fts5(doc_id,zone,title,body,uri);
CREATE TABLE IF NOT EXISTS tasks(task_id TEXT PRIMARY KEY,status TEXT,current_epoch INTEGER,payload_json TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS task_events(id INTEGER PRIMARY KEY AUTOINCREMENT,task_id TEXT,epoch INTEGER,
 event_type TEXT,payload_json TEXT,created_at TEXT);
CREATE TABLE IF NOT EXISTS projection_meta(key TEXT PRIMARY KEY,value TEXT);
"""


class IndexDB:
    def __init__(self, db_path):
        self.path = assert_safe_write_path(db_path, db_path.parent)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)

    @contextmanager
    def connection(self):
        for suffix in ("", "-shm", "-wal", "-journal"):
            assert_safe_write_path(str(self.path) + suffix, self.path.parent)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def rebuild_from_ssot(self, repo_dir):
        commit = head(repo_dir)
        self.project(commit, snapshot(repo_dir, commit))
        return commit

    def project(self, commit, files):
        rows = {p: json.loads(b) for p, b in files.items() if p.endswith(".json")}
        revoked = {path for p, r in rows.items() if p.startswith("accepted/receipts/")
                   and r.get("action") == "revert" for path in r["withdrawn"]}
        seq = max((r["accepted_seq"] for p, r in rows.items() if p.startswith("accepted/receipts/")), default=0)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for table in ("claims", "claim_edges", "lineage_deps", "fts_docs", "artifacts", "summary_cache", "invalidations"):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM sqlite_sequence WHERE name IN ('claim_edges','lineage_deps')")
            marks = []
            for path, raw in sorted(files.items()):
                if path in revoked or path.endswith(".gitkeep"):
                    continue
                _, zone, rel = path.split("/", 2)
                doc = rows.get(path, {})
                if zone == "receipts":
                    continue
                if zone == "beliefs" and path.endswith(".json"):
                    db.execute("INSERT INTO claims VALUES(?,?,?,?,?,?,?,?,0,NULL)", (
                        doc["rev_id"], doc["claim_id"], doc["statement"], doc["status"],
                        json.dumps(doc["scope"], sort_keys=True), doc["recorded_at"],
                        doc["accepted_seq"], doc["supersedes"]))
                    for edge in doc["evidence"]:
                        db.execute("INSERT INTO claim_edges(rev_id,claim_id,source_id,evidence_hash,locator,relation)"
                                   " VALUES(?,?,?,?,?,?)", (doc["rev_id"], doc["claim_id"], edge["source_id"],
                                                            edge["evidence_hash"], edge["locator"], edge["relation"]))
                        self._edge(db, edge["source_id"], edge["evidence_hash"], doc["claim_id"], "claim")
                if zone == "work" and rel.startswith("lineage/"):
                    self._edge(db, doc["upstream_id"], doc["upstream_hash"], doc["downstream_id"], doc["downstream_kind"])
                if zone == "work" and rel.startswith("staleness/"):
                    marks.append(doc)
                db.execute("INSERT INTO fts_docs VALUES(?,?,?,?,?)", (rel, zone, doc.get("statement", rel),
                           raw.decode("utf-8"), f"ros://os/{zone}/{rel}"))
            for mark in sorted(marks, key=lambda r: r["accepted_seq"]):
                self._propagate_stale(db, mark["affected"], mark["reason"], mark["accepted_seq"], mark["recorded_at"])
            db.executemany("INSERT OR REPLACE INTO projection_meta VALUES(?,?)",
                           [("schema_version", "1"), ("indexed_commit", commit), ("accepted_seq", str(seq))])

    @staticmethod
    def _edge(db, upstream, fingerprint, downstream, kind):
        db.execute("INSERT INTO lineage_deps(upstream_id,upstream_hash,downstream_id,downstream_kind)"
                   " VALUES(?,?,?,?)", (upstream, fingerprint, downstream, kind))
        db.execute("INSERT OR IGNORE INTO artifacts(node_id,kind) VALUES(?,?)", (downstream, kind))

    def replay_belief(self, claim_id, as_of_seq=None, as_of_time=None, scope=None):
        sql, args = "SELECT * FROM claims WHERE claim_id=?", [claim_id]
        cutoff = instant(as_of_time).isoformat(timespec="microseconds") if as_of_time else None
        if as_of_seq is not None:
            sql += " AND accepted_seq<=?"
            args.append(as_of_seq)
        if as_of_time is not None:
            sql += " AND recorded_at<=?"
            args.append(cutoff)
        if scope is not None:
            sql += " AND scope_json=?"
            args.append(json.dumps(scope, sort_keys=True))
        with self.connection() as db:
            row = db.execute(sql + " ORDER BY accepted_seq DESC LIMIT 1", args).fetchone()
            if row is None:
                return None
            item = dict(row)
            if as_of_seq is not None or as_of_time is not None:
                marks = db.execute("SELECT reason FROM invalidations WHERE node_id IN (?,?) AND accepted_seq>=?"
                                   " AND (? IS NULL OR accepted_seq<=?) AND (? IS NULL OR recorded_at<=?)"
                                   " ORDER BY accepted_seq DESC LIMIT 1",
                                   (claim_id, item["rev_id"], item["accepted_seq"], as_of_seq, as_of_seq,
                                    cutoff, cutoff)).fetchone()
                item.update(stale=int(marks is not None), stale_reason=marks[0] if marks else None)
        item["scope"] = json.loads(item.pop("scope_json"))
        return item

    def blast_radius(self, upstream_id, new_hash=None):
        with self.connection() as db:
            return self._blast(db, upstream_id, new_hash)

    @staticmethod
    def _blast(db, upstream_id, new_hash):
        seen, queue = {upstream_id}, deque([upstream_id])
        while queue:
            node = queue.popleft()
            for child, fingerprint in db.execute(
                "SELECT downstream_id,upstream_hash FROM lineage_deps WHERE upstream_id=?", (node,)
            ):
                if child in seen or (node == upstream_id and fingerprint == new_hash):
                    continue
                seen.add(child)
                queue.append(child)
        return sorted(seen - {upstream_id})

    @staticmethod
    def _propagate_stale(db, nodes, reason, seq, recorded_at):
        """Replay the nodes, sequence and timestamp from a committed invalidation."""
        db.executemany("INSERT OR REPLACE INTO invalidations VALUES(?,?,?,?)",
                       [(n,seq,recorded_at,reason) for n in nodes])
        db.executemany("UPDATE artifacts SET stale=1,stale_reason=? WHERE node_id=?", [(reason,n) for n in nodes])
        db.executemany("UPDATE claims SET stale=1,stale_reason=? WHERE (claim_id=? OR rev_id=?) AND accepted_seq<=?",
                       [(reason,n,n,seq) for n in nodes])

    def search(self, query, limit=30):
        if not query.strip():
            return []
        phrase = '"' + query.replace('"', '""') + '"'
        with self.connection() as db:
            rows = db.execute("SELECT doc_id,zone,title,uri FROM fts_docs WHERE fts_docs MATCH ? "
                              "ORDER BY rank,uri LIMIT ?", (phrase, limit))
            hits = [dict(r) for r in rows]
            if not hits:
                # unicode61 treats consecutive Han characters as one token.
                rows = db.execute("SELECT doc_id,zone,title,uri FROM fts_docs WHERE instr(body,?)>0 "
                                  "OR instr(title,?)>0 ORDER BY uri LIMIT ?", (query, query, limit))
                hits = [dict(r) for r in rows]
            return hits

    def tasks(self):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM tasks ORDER BY task_id")]

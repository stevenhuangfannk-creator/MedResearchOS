"""Branch-local process state. Only CoreWriter can publish a scientific record."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .config import assert_safe_write_path
from .io_utils import canonical, digest, now, validator


class WorkspaceError(ValueError):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Project(Input):
    project_id: Identifier | None = None
    title: Text
    description: str = ""
    entry_hint: str = ""


class Branch(Input):
    branch_id: Identifier | None = None
    title: Text
    parent_branch_id: Identifier | None = None
    forked_from_seq: Annotated[int, Field(ge=0)] | None = None
    pinned_ledger_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None = None


class Command(Input):
    command_type: str
    expected_seq: int
    payload: dict


class Note(Input):
    text: Text
    source_locators: list[str] = Field(default_factory=list)


class Artifact(Input):
    artifact_id: Identifier | None = None
    parent_artifact_id: Identifier | None = None
    title: Text
    kind: Literal["table", "figure", "draft", "code", "notebook"]
    blob_sha256: Sha256 | None = None
    content_text: str | None = None
    table_data: dict | list | None = None
    provenance: dict = Field(default_factory=dict)


class Breakpoint(Input):
    breakpoint_id: Identifier | None = None
    question: Text
    expected_readout: Text
    qc_criteria: list[str]
    sample_aliases: list[str]


class Readout(Input):
    breakpoint_id: Identifier
    summary: Text
    blob_sha256: Sha256 | None = None
    raw_values: dict = Field(default_factory=dict)


class Assessment(Input):
    qc_id: Identifier | None = None
    target_ref: Text
    run_outcome: Literal["completed", "aborted"]
    tech_qc: Literal["pass", "fail", "inconclusive"]
    bio_judgment: Literal["supports", "refutes", "uninterpretable"]
    notes: str = ""


class Contradiction(Input):
    contradiction_id: Identifier | None = None
    title: Text
    worker_claim: Text
    reviewer_objection: Text
    evidence_locators: list[str]
    status: Literal["open", "resolved"] = "open"


class Pin(Input):
    claim_id: Identifier
    rev_id: Identifier


class Adopt(Input):
    claim_id: Identifier
    new_rev_id: Identifier


class ProposalIntent(Input):
    kind: Text
    payload: dict
    markdown: str = ""
    target_artifact_id: Identifier | None = None
    source_qc_assessment_id: Identifier | None = None


class Reconcile(Input):
    link_id: Identifier
    action: Literal["attach", "cancel"]
    v1_proposal_id: Identifier | None = None


COMMANDS = {
    "add_note": Note, "attach_artifact": Artifact, "open_wet_breakpoint": Breakpoint,
    "record_readout": Readout, "record_qc_assessment": Assessment,
    "record_contradiction": Contradiction, "pin_claim_ref": Pin, "adopt_claim_update": Adopt,
    "prepare_proposal": ProposalIntent, "reconcile_proposal": Reconcile,
}

DDL = """
CREATE TABLE IF NOT EXISTS projects(
 project_id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, entry_hint TEXT NOT NULL,
 created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS branches(
 branch_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, title TEXT NOT NULL,
 parent_branch_id TEXT REFERENCES branches, forked_from_seq INTEGER NOT NULL, pinned_ledger_commit TEXT NOT NULL,
 seq INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS branch_events(
 branch_id TEXT NOT NULL REFERENCES branches, seq INTEGER NOT NULL, command_type TEXT NOT NULL,
 payload TEXT NOT NULL, created_at TEXT NOT NULL, idempotency_key TEXT NOT NULL, PRIMARY KEY(branch_id,seq));
CREATE TABLE IF NOT EXISTS blobs(
 sha256 TEXT PRIMARY KEY, size_bytes INTEGER NOT NULL, content_type TEXT NOT NULL, filename TEXT NOT NULL,
 created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artifacts(
 branch_id TEXT NOT NULL REFERENCES branches, artifact_id TEXT NOT NULL, parent_artifact_id TEXT, title TEXT NOT NULL,
 kind TEXT NOT NULL, blob_sha256 TEXT REFERENCES blobs, content_text TEXT, table_data TEXT, provenance TEXT NOT NULL,
 created_seq INTEGER NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(branch_id,artifact_id),
 FOREIGN KEY(branch_id,parent_artifact_id) REFERENCES artifacts(branch_id,artifact_id));
CREATE TABLE IF NOT EXISTS claim_refs(
 branch_id TEXT NOT NULL REFERENCES branches, ref_id TEXT NOT NULL, claim_id TEXT NOT NULL, pinned_rev_id TEXT NOT NULL,
 pinned_statement TEXT NOT NULL, pinned_status TEXT NOT NULL, pinned_scope TEXT NOT NULL, source_locators TEXT NOT NULL,
 pinned_seq INTEGER NOT NULL, adopted_seq INTEGER, PRIMARY KEY(branch_id,claim_id));
CREATE TABLE IF NOT EXISTS wet_breakpoints(
 branch_id TEXT NOT NULL REFERENCES branches, breakpoint_id TEXT NOT NULL, question TEXT NOT NULL, expected_readout TEXT NOT NULL,
 qc_criteria TEXT NOT NULL, sample_aliases TEXT NOT NULL, status TEXT NOT NULL, readout TEXT, opened_seq INTEGER NOT NULL,
 closed_seq INTEGER, PRIMARY KEY(branch_id,breakpoint_id));
CREATE TABLE IF NOT EXISTS qc_assessments(
 branch_id TEXT NOT NULL REFERENCES branches, qc_id TEXT NOT NULL, target_ref TEXT NOT NULL, run_outcome TEXT NOT NULL,
 tech_qc TEXT NOT NULL, bio_judgment TEXT NOT NULL, notes TEXT NOT NULL, seq INTEGER NOT NULL, created_at TEXT NOT NULL,
 CHECK(tech_qc='pass' OR bio_judgment='uninterpretable'), PRIMARY KEY(branch_id,qc_id));
CREATE TABLE IF NOT EXISTS contradictions(
 branch_id TEXT NOT NULL REFERENCES branches, contradiction_id TEXT NOT NULL, title TEXT NOT NULL, worker_claim TEXT NOT NULL,
 reviewer_objection TEXT NOT NULL, evidence_locators TEXT NOT NULL, status TEXT NOT NULL, seq INTEGER NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(branch_id,contradiction_id));
CREATE TABLE IF NOT EXISTS proposal_links(
 branch_id TEXT NOT NULL REFERENCES branches, link_id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
 v1_proposal_id TEXT UNIQUE, snapshot_digest TEXT NOT NULL, pinned_base_commit TEXT NOT NULL, draft_digest TEXT NOT NULL,
 target_artifact_id TEXT, source_qc_assessment_id TEXT, error_detail TEXT, created_seq INTEGER NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(branch_id,target_artifact_id) REFERENCES artifacts(branch_id,artifact_id),
 FOREIGN KEY(branch_id,source_qc_assessment_id) REFERENCES qc_assessments(branch_id,qc_id));
CREATE TABLE IF NOT EXISTS idempotency_records(
 scope TEXT NOT NULL, key TEXT NOT NULL, request_digest TEXT NOT NULL, response TEXT, PRIMARY KEY(scope,key));
"""

JSON_FIELDS = {"payload", "table_data", "provenance", "pinned_scope", "source_locators", "qc_criteria",
               "sample_aliases", "readout", "evidence_locators"}


def _row(row):
    return {k: json.loads(v) if k in JSON_FIELDS and v is not None else v for k, v in dict(row).items()}


def _one(db, query, *params, error=404):
    row = db.execute(query, params).fetchone()
    if row is None:
        raise WorkspaceError(error, "Referenced workspace record does not exist")
    return _row(row)


def _rows(db, query, *params):
    return [_row(r) for r in db.execute(query, params)]


def _insert(db, table, row):
    # Table and column names come only from the schema and validated models.
    values = [canonical(v).decode() if k in JSON_FIELDS and v is not None else v for k, v in row.items()]
    db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})", values)
    return row


def _new_id(prefix):
    return f"{prefix}_{uuid4().hex}"


def _identify(row, column, prefix):
    if row.get(column) is None:
        row[column] = _new_id(prefix)
    return row


def _reserve(db, scope, key, body):
    """Look up before CAS. A NULL response reserves a two-phase operation across crashes."""
    if key is None:
        return None
    if not key.strip():
        raise WorkspaceError(422, "Idempotency-Key is empty")
    fingerprint = digest(canonical(body))
    row = db.execute("SELECT request_digest,response FROM idempotency_records WHERE scope=? AND key=?",
                     (scope, key)).fetchone()
    if row:
        if row["request_digest"] != fingerprint:
            raise WorkspaceError(409, "Idempotency-Key was used with a different request")
        if row["response"] is None:
            raise WorkspaceError(409, "Interrupted submission. Inspect the branch proposal links.")
        return json.loads(row["response"])
    db.execute("INSERT INTO idempotency_records VALUES(?,?,?,NULL)", (scope, key, fingerprint))


def _save_response(db, scope, key, response):
    if key is not None:
        # Preserve response field order as well as values for exact HTTP replay.
        saved = json.dumps(response, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        db.execute("UPDATE idempotency_records SET response=? WHERE scope=? AND key=?",
                   (saved, scope, key))
    return response


def _recover_pending(db, branch_id=None):
    sql = ("UPDATE proposal_links SET status='RECONCILE_REQUIRED',error_detail=?,updated_at=? "
           "WHERE status='PENDING_SUBMIT'")
    args = ["Submission interrupted. Attach the matching v1 proposal or cancel this intent.", now()]
    if branch_id is not None:
        sql += " AND branch_id=?"
        args.append(branch_id)
    db.execute(sql, args)


class WorkspaceDB:
    def __init__(self, db_path):
        self.path = assert_safe_write_path(db_path, Path(db_path).parent)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)
            _recover_pending(db)

    @contextmanager
    def connection(self, transaction=None):
        for suffix in ("", "-shm", "-wal", "-journal"):
            assert_safe_write_path(str(self.path) + suffix, self.path.parent)
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                if transaction:
                    db.execute("BEGIN IMMEDIATE" if transaction == "write" else "BEGIN")
                yield db
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorname in ("SQLITE_CONSTRAINT_PRIMARYKEY", "SQLITE_CONSTRAINT_UNIQUE"):
                raise WorkspaceError(409, "Identifier already in use") from exc
            raise
        finally:
            db.close()

    def create_project(self, body, key, head):
        with self.connection("write") as db:
            if saved := _reserve(db, "projects", key, body):
                return saved, 200
            project = _identify(Project.model_validate(body).model_dump(), "project_id", "prj")
            project["created_at"] = now()
            _insert(db, "projects", project)
            branch = self._create_branch(db, project["project_id"], Branch(title="main"), head)
            return _save_response(db, "projects", key, {"project": project, "default_branch": branch}), 201

    def projects(self):
        with self.connection("read") as db:
            projects = _rows(db, "SELECT * FROM projects ORDER BY created_at,project_id")
            for p in projects:
                p["branches"] = _rows(db, "SELECT * FROM branches WHERE project_id=? ORDER BY created_at,branch_id",
                                      p["project_id"])
            return {"projects": projects}

    def create_branch(self, project_id, body, key, head):
        scope = "branches/" + project_id
        with self.connection("write") as db:
            if saved := _reserve(db, scope, key, body):
                return saved, 200
            _one(db, "SELECT project_id FROM projects WHERE project_id=?", project_id)
            branch = self._create_branch(db, project_id, Branch.model_validate(body), head)
            return _save_response(db, scope, key, {"branch": branch}), 201

    @staticmethod
    def _create_branch(db, project_id, spec, head):
        parent_seq = 0
        if spec.parent_branch_id is not None:
            parent = _one(db, "SELECT * FROM branches WHERE branch_id=? AND project_id=?",
                          spec.parent_branch_id, project_id)
            parent_seq, head = parent["seq"], parent["pinned_ledger_commit"]
        fork = parent_seq if spec.forked_from_seq is None else spec.forked_from_seq
        if fork > parent_seq:
            raise WorkspaceError(422, "Fork cursor exceeds parent sequence")
        stamp = now()
        return _insert(db, "branches", dict(_identify(spec.model_dump(), "branch_id", "br"),
                       project_id=project_id, seq=0, forked_from_seq=fork, pinned_ledger_commit=spec.pinned_ledger_commit or head,
                       created_at=stamp, updated_at=stamp))

    def events(self, branch_id, after):
        with self.connection("read") as db:
            _one(db, "SELECT branch_id FROM branches WHERE branch_id=?", branch_id)
            return _rows(db, "SELECT * FROM branch_events WHERE branch_id=? AND seq>? ORDER BY seq", branch_id, after)

    def snapshot(self, branch_id, writer):
        # The same writer lock spans both submit phases, so inspection cannot recover a live submit.
        with writer.lock, self.connection("write") as db:
            _recover_pending(db, branch_id)
            return self._snapshot(db, branch_id, writer)

    @staticmethod
    def _snapshot(db, branch_id, writer):
        branch = _one(db, "SELECT * FROM branches WHERE branch_id=?", branch_id)
        state = dict(branch=branch, project=_one(db, "SELECT * FROM projects WHERE project_id=?", branch["project_id"]),
                     seq=branch["seq"], pinned_ledger_commit=branch["pinned_ledger_commit"],
                     current_ledger_head=writer.commit, ledger_drifted=branch["pinned_ledger_commit"] != writer.commit)
        for field, table, order in (("events", "branch_events", "seq"), ("artifacts", "artifacts", "created_seq"),
                                    ("claim_refs", "claim_refs", "pinned_seq"), ("wet_breakpoints", "wet_breakpoints", "opened_seq"),
                                    ("qc_assessments", "qc_assessments", "seq"), ("contradictions", "contradictions", "seq"),
                                    ("proposal_links", "proposal_links", "created_seq")):
            state[field] = _rows(db, f"SELECT * FROM {table} WHERE branch_id=? ORDER BY {order}", branch_id)
        for ref in state["claim_refs"]:
            latest = writer.index.replay_belief(ref["claim_id"], scope=ref["pinned_scope"])
            ref["latest_rev_id"] = latest["rev_id"] if latest else None
            ref["upstream_changed"] = ref["latest_rev_id"] != ref["pinned_rev_id"]
        for link in state["proposal_links"]:
            link.pop("draft_digest")
            link["base_drifted"] = link["pinned_base_commit"] != writer.commit
            link["v1_status"] = None
            if link["v1_proposal_id"]:
                try:
                    link["v1_status"] = writer._draft(link["v1_proposal_id"])["status"]
                except FileNotFoundError:
                    link["error_detail"] = "Linked v1 proposal is missing"
        state["handoff_bundle"] = _handoff(state)
        return state

    def command(self, branch_id, body, key, writer):
        if not key or not key.strip():
            raise WorkspaceError(422, "Idempotency-Key is required")
        scope = "commands/" + branch_id
        with writer.lock:
            with self.connection("write") as db:
                if saved := _reserve(db, scope, key, body):
                    return saved
                cmd = Command.model_validate(body)
                branch = _one(db, "SELECT * FROM branches WHERE branch_id=?", branch_id)
                if cmd.expected_seq != branch["seq"]:
                    raise WorkspaceError(409, f"Current branch sequence is {branch['seq']}")
                if cmd.command_type not in COMMANDS:
                    raise WorkspaceError(422, "Unknown branch command")
                payload = COMMANDS[cmd.command_type].model_validate(cmd.payload)
                seq, stamp = branch["seq"] + 1, now()
                _recover_pending(db, branch_id)
                if isinstance(payload, ProposalIntent):
                    result, draft = self._intent(db, branch_id, seq, payload, writer)
                else:
                    result = _apply_command(db, branch_id, seq, stamp, payload, writer)
                event = _insert(db, "branch_events", dict(branch_id=branch_id, seq=seq, created_at=stamp,
                                command_type=cmd.command_type, payload=cmd.payload, idempotency_key=key))
                db.execute("UPDATE branches SET seq=?,updated_at=? WHERE branch_id=?", (seq, stamp, branch_id))
                if not isinstance(payload, ProposalIntent):
                    return self._finish(db, event, result, writer)

            # The intent, event, cursor and key are durable before v1 can create a draft.
            proposal = writer.submit_proposal(**draft)
            with self.connection("write") as db:
                result = _attach(db, result, proposal)
                return self._finish(db, event, result, writer)

    def _finish(self, db, event, result, writer):
        branch_id = event["branch_id"]
        state = self._snapshot(db, branch_id, writer)
        if "link_id" in result:
            result = next(link for link in state["proposal_links"] if link["link_id"] == result["link_id"])
        response = dict(branch_id=branch_id, seq=event["seq"], event=event, result=result, snapshot=state)
        return _save_response(db, "commands/" + branch_id, event["idempotency_key"], response)

    def _intent(self, db, branch_id, seq, spec, writer):
        if spec.kind not in validator("proposal").schema["properties"]["kind"]["enum"]:
            raise WorkspaceError(422, "Unknown v1 proposal kind")
        if spec.target_artifact_id:
            _member(db, "artifacts", "artifact_id", branch_id, spec.target_artifact_id)
        qc = None
        if spec.source_qc_assessment_id:
            qc = _member(db, "qc_assessments", "qc_id", branch_id, spec.source_qc_assessment_id)
        if spec.kind == "negative_result" and (qc is None or qc["tech_qc"] != "pass"):
            raise WorkspaceError(422, "A negative result requires a passing source QC assessment")
        payload = writer._pointer(spec.payload) if spec.kind == "source_pointer" else spec.payload
        draft = dict(kind=spec.kind, payload=payload, markdown=spec.markdown)
        fingerprint = digest(canonical(draft))
        if db.execute("SELECT 1 FROM proposal_links WHERE branch_id=? AND draft_digest=? "
                      "AND status='RECONCILE_REQUIRED'", (branch_id, fingerprint)).fetchone():
            raise WorkspaceError(409, "Reconcile the existing intent for this proposal first")
        state = self._snapshot(db, branch_id, writer)
        link = dict(branch_id=branch_id, link_id=_new_id("link"), kind=spec.kind, status="PENDING_SUBMIT",
                    snapshot_digest=digest(canonical(state)), pinned_base_commit=writer.commit, draft_digest=fingerprint,
                    target_artifact_id=spec.target_artifact_id, source_qc_assessment_id=spec.source_qc_assessment_id,
                    created_seq=seq, updated_at=now())
        return _insert(db, "proposal_links", link), draft


def _member(db, table, column, branch_id, value):
    return _one(db, f"SELECT * FROM {table} WHERE branch_id=? AND {column}=?", branch_id, value, error=422)


def _attach(db, link, proposal):
    if (proposal["base_commit"] != link["pinned_base_commit"] or
            proposal["proposal_digest"] != link["draft_digest"]):
        raise WorkspaceError(422, "v1 proposal differs from the frozen submission")
    db.execute("UPDATE proposal_links SET status='SUBMITTED',v1_proposal_id=?,error_detail=NULL,updated_at=? "
               "WHERE link_id=?", (proposal["proposal_id"], now(), link["link_id"]))
    return link


def _reconcile(db, branch_id, spec, writer):
    link = _member(db, "proposal_links", "link_id", branch_id, spec.link_id)
    if link["status"] != "RECONCILE_REQUIRED":
        raise WorkspaceError(409, "Proposal link does not require reconciliation")
    if spec.action == "attach":
        if not spec.v1_proposal_id:
            raise WorkspaceError(422, "attach requires v1_proposal_id")
        return _attach(db, link, writer._draft(spec.v1_proposal_id))
    db.execute("UPDATE proposal_links SET status='CANCELLED',error_detail=NULL,updated_at=? WHERE link_id=?",
               (now(), spec.link_id))
    return link


def _claim_ref(db, branch_id, seq, spec, writer):
    previous = None
    if isinstance(spec, Adopt):
        previous = _member(db, "claim_refs", "claim_id", branch_id, spec.claim_id)
        latest = writer.index.replay_belief(spec.claim_id, scope=previous["pinned_scope"])
        if latest is None or latest["rev_id"] != spec.new_rev_id:
            raise WorkspaceError(422, "Requested revision is not the current revision in the pinned scope")
        rev_id = spec.new_rev_id
    else:
        rev_id = spec.rev_id
    with writer.index.connection() as index:
        rev = _one(index, "SELECT statement,status,scope_json FROM claims WHERE claim_id=? AND rev_id=?",
                   spec.claim_id, rev_id, error=422)
        locators = [r[0] for r in index.execute("SELECT locator FROM claim_edges WHERE rev_id=? ORDER BY id", (rev_id,))]
    ref = dict(branch_id=branch_id, claim_id=spec.claim_id, pinned_rev_id=rev_id,
               pinned_statement=rev["statement"], pinned_status=rev["status"], pinned_scope=json.loads(rev["scope_json"]),
               source_locators=locators, ref_id=previous["ref_id"] if previous else _new_id("ref"),
               pinned_seq=previous["pinned_seq"] if previous else seq, adopted_seq=seq if previous else None)
    if previous:
        db.execute("DELETE FROM claim_refs WHERE branch_id=? AND claim_id=?", (branch_id, spec.claim_id))
    return _insert(db, "claim_refs", ref)


def _apply_command(db, branch_id, seq, stamp, spec, writer):
    fields = spec.model_dump()
    if isinstance(spec, Note):
        return fields
    if isinstance(spec, (Artifact, Readout)) and spec.blob_sha256:
        _one(db, "SELECT sha256 FROM blobs WHERE sha256=?", spec.blob_sha256, error=422)
    if isinstance(spec, Artifact):
        if spec.parent_artifact_id:
            _member(db, "artifacts", "artifact_id", branch_id, spec.parent_artifact_id)
        return _insert(db, "artifacts", dict(_identify(fields, "artifact_id", "art"), branch_id=branch_id,
                                             created_at=stamp, created_seq=seq))
    if isinstance(spec, Breakpoint):
        return _insert(db, "wet_breakpoints", dict(_identify(fields, "breakpoint_id", "wet"), branch_id=branch_id,
                                                   status="open", readout=None, opened_seq=seq, closed_seq=None))
    if isinstance(spec, Readout):
        point = _member(db, "wet_breakpoints", "breakpoint_id", branch_id, spec.breakpoint_id)
        if point["status"] != "open":
            raise WorkspaceError(409, "Breakpoint already closed")
        readout = spec.model_dump(exclude={"breakpoint_id"})
        db.execute("UPDATE wet_breakpoints SET readout=?,closed_seq=?,status='closed' WHERE branch_id=? AND breakpoint_id=?",
                   (canonical(readout).decode(), seq, branch_id, spec.breakpoint_id))
        return dict(point, status="closed", closed_seq=seq, readout=readout)
    if isinstance(spec, Assessment):
        if spec.tech_qc != "pass" and spec.bio_judgment != "uninterpretable":
            raise WorkspaceError(422, "Non-passing QC requires an uninterpretable biological judgment")
        return _insert(db, "qc_assessments", dict(_identify(fields, "qc_id", "qc"), branch_id=branch_id,
                                                  seq=seq, created_at=stamp))
    if isinstance(spec, Contradiction):
        if spec.contradiction_id and spec.status == "resolved":
            changed = db.execute(
                "UPDATE contradictions SET title=?,worker_claim=?,reviewer_objection=?,evidence_locators=?,"
                "status='resolved',seq=? WHERE branch_id=? AND contradiction_id=? AND status='open'",
                (spec.title, spec.worker_claim, spec.reviewer_objection, canonical(spec.evidence_locators).decode(),
                 seq, branch_id, spec.contradiction_id))
            if changed.rowcount:
                return _member(db, "contradictions", "contradiction_id", branch_id, spec.contradiction_id)
        return _insert(db, "contradictions", dict(_identify(fields, "contradiction_id", "conflict"),
                                                  branch_id=branch_id, seq=seq, created_at=stamp))
    if isinstance(spec, (Pin, Adopt)):
        return _claim_ref(db, branch_id, seq, spec, writer)
    return _reconcile(db, branch_id, spec, writer)


def _handoff(state):
    claims = state["claim_refs"]
    locators = []
    for event in state["events"]:
        if event["command_type"] == "add_note":
            locators.extend(event["payload"].get("source_locators", []))
    for artifact in state["artifacts"]:
        sources = artifact["provenance"].get("source_locators", [])
        if isinstance(sources, list):
            locators.extend(s for s in sources if isinstance(s, str))
    for row in state["contradictions"]:
        locators.extend(row["evidence_locators"])
    scopes = []
    for ref in claims:
        locators.extend(ref["source_locators"])
        if ref["pinned_scope"] not in scopes:
            scopes.append(ref["pinned_scope"])
    return dict(branch_id=state["branch"]["branch_id"], as_of_seq=state["seq"],
                pinned_ledger_commit=state["pinned_ledger_commit"], pinned_claims=claims,
                source_locators=list(dict.fromkeys(locators)), scopes=scopes,
                open_contradictions=[r for r in state["contradictions"] if r["status"] == "open"],
                failed_or_inconclusive_attempts=[r for r in state["qc_assessments"]
                                                 if r["run_outcome"] == "aborted" or r["tech_qc"] != "pass"],
                open_wet_breakpoints=[r for r in state["wet_breakpoints"] if r["status"] == "open"])

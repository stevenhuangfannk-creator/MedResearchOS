"""The sole publication authority. Git's ref compare-and-swap is the commit point."""
import asyncio
import hashlib
import json
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

from .config import assert_safe_write_path, guarded_path
from .index_db import IndexDB
from .io_utils import canonical, digest, git, git_command, head, ident, instant, now, read_json, snapshot, validate, write_bytes, write_json

ACCEPTED = ("work", "episodes", "episodes/negative_vault", "beliefs", "skills", "sources", "receipts")
CONTROL = ("drafts", "reviews", "approvals", "inflight")
HWM_REF = "refs/researchos/hwm"


class StaleBaseError(ValueError):
    pass


class DigestMismatch(ValueError):
    pass


class ApprovalError(ValueError):
    pass


def serialized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.lock:
            if getattr(self, "needs_repair", False):
                self.refresh(repair=True)
            return method(self, *args, **kwargs)
    return wrapped


def key():
    return uuid4().hex


class CoreWriter:
    def __init__(self, config, index=None):
        self.config, self.repo = config, config.repo_dir
        self.lock, self.async_lock = threading.RLock(), asyncio.Lock()
        self.queue = asyncio.Queue()
        self.consumer = None
        self.index = index or IndexDB(config.db_path)
        self.repo.mkdir(parents=True, exist_ok=True)
        new_repo = not assert_safe_write_path(self.repo / ".git", self.repo).exists()
        if new_repo:
            if any(p.name != ".researchd.lock" for p in self.repo.iterdir()):
                raise ValueError("Expected a new or dedicated ResearchOS repository")
            git(self.repo, "init", "-q")
        # Apply to existing stores too, before any branch is created or advanced.
        entries = git(self.repo, "config", "--local", "--list", "-z").stdout.split(b"\0")
        settings = dict(entry.split(b"\n", 1) for entry in entries if b"\n" in entry)
        for name, value in (("core.logallrefupdates", "always"), ("gc.reflogexpire", "never"),
                            ("gc.reflogexpireunreachable", "never")):
            if settings.get(name.encode("ascii")) != value.encode("ascii"):
                git(self.repo, "config", "--local", "--replace-all", name, value)
        if new_repo:
            for zone, dirs in (("accepted", ACCEPTED), ("control", CONTROL)):
                for name in dirs:
                    target = assert_safe_write_path(self.repo / zone / name / ".gitkeep", self.repo)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch()
            git(self.repo, "add", "--", "accepted", "control")
            git(self.repo, "commit", "-qm", "Initialize ResearchOS ledger")
            initial_branch = self._attached_branch()
            initial_commit = head(self.repo)
            git(self.repo, "checkout", "--detach", "--quiet", "HEAD")
            if initial_branch:
                git(self.repo, "update-ref", "-d", initial_branch, initial_commit)
        self.refresh(repair=True)

    async def execute(self, method, *args, **kwargs):
        """FIFO submission shared by REST, MCP and the worker pool."""
        if self.consumer is None or self.consumer.done():
            self.consumer = asyncio.create_task(self._consume())
        result = asyncio.get_running_loop().create_future()
        self.queue.put_nowait((result, method, args, kwargs))
        return await asyncio.shield(result)

    async def _consume(self):
        async with self.async_lock:
            while not self.queue.empty():
                result, method, args, kwargs = self.queue.get_nowait()
                try:
                    value = await asyncio.to_thread(method, *args, **kwargs)
                except Exception as error:
                    result.set_exception(error)
                else:
                    result.set_result(value)
                finally:
                    self.queue.task_done()

    def _control(self, zone, pid):
        return assert_safe_write_path(self.repo / "control" / zone / (ident(pid) + ".json"), self.repo)

    def _save(self, draft, status):
        draft = dict(draft, status=status)
        write_json(self._control("drafts", draft["proposal_id"]), draft, self.repo)
        return draft

    def _draft(self, pid):
        draft = read_json(self._control("drafts", pid))
        validate("proposal", draft)
        if draft["proposal_id"] != pid or self._digest(draft) != draft["proposal_digest"]:
            raise DigestMismatch("Draft content differs from its fingerprint")
        return draft

    @staticmethod
    def _digest(draft):
        return digest(canonical({k: draft[k] for k in ("kind", "payload", "markdown")}))

    def refresh(self, repair=False):
        self.commit = head(self.repo)
        self.files = snapshot(self.repo, self.commit)
        self.seq = max((r["accepted_seq"] for r in self.records("receipts")), default=0)
        self._restore_watermark()
        if repair:
            for path, data in self.files.items():
                target = assert_safe_write_path(self.repo / path, self.repo)
                if not target.exists() or target.read_bytes() != data:
                    write_bytes(target, data, self.repo)
            git(self.repo, "read-tree", self.commit)
            latest = {r.get("proposal_id"): r for r in sorted(self.records("receipts"), key=lambda r: r["accepted_seq"])}
            for receipt in latest.values():
                if pid := receipt.get("proposal_id"):
                    path = self._control("drafts", pid)
                    if path.exists():
                        d = read_json(path)
                        state = "REVERTED" if receipt["action"] == "revert" else "APPLIED"
                        if d["status"] != state:
                            self._save(d, state)
        self.index.project(self.commit, self.files)
        self.needs_repair = False

    def records(self, prefix):
        start = "accepted/" + prefix + "/"
        return [json.loads(data) for path, data in self.files.items()
                if path.startswith(start) and "/" not in path[len(start):] and path.endswith(".json")]

    def withdrawn(self):
        return {p for r in self.records("receipts") for p in r.get("withdrawn", [])}

    @property
    def _hwm_path(self):
        return assert_safe_write_path(self.repo / "control/hwm.json", self.repo)

    def _attached_branch(self):
        result = git(self.repo, "symbolic-ref", "-q", "HEAD", check=False)
        if result.returncode == 1:
            return None
        if result.returncode:
            raise StaleBaseError("Cannot resolve the symbolic HEAD")
        return result.stdout.decode("utf-8").strip()

    def _reflog_stamp(self, ref):
        log = git(self.repo, "reflog", "show", "--format=%H", ref, check=False)
        entries = log.stdout.splitlines()
        if log.returncode or not entries:
            raise StaleBaseError(f"Reflog is unavailable for {ref}")
        stamp = ""
        for oid in reversed(entries):
            stamp = digest(stamp.encode("ascii") + oid)
        return stamp

    def _generation(self):
        if self._attached_branch() is not None:
            raise StaleBaseError("Ledger HEAD must remain detached")
        return {"HEAD": self._reflog_stamp("HEAD")}

    def _rev_count(self):
        return int(git(self.repo, "rev-list", "--count", "HEAD").stdout)

    @staticmethod
    def _next_watermark(previous, commit):
        return dict(last_commit=commit, last_seq=previous["last_seq"] + 1,
                    rev_count=previous["rev_count"] + 1,
                    reflog_hashes={ref: digest((stamp + commit).encode("ascii"))
                                   for ref, stamp in previous["reflog_hashes"].items()})

    def _invalidate_old_approvals(self):
        for file in (self.repo / "control/drafts").glob("*.json"):
            draft = read_json(guarded_path(file, self.repo))
            if draft["status"] == "APPROVED":
                self._save(draft, "STALE")

    def _migrate_to_detached(self, mark):
        """Verify the old fence and allow exactly the reflog entry made by checkout."""
        old = mark["reflog_hashes"]
        branch = self._attached_branch()
        pending = mark.get("detaching_from")
        source = pending or branch
        if pending and branch is not None and branch != pending:
            raise StaleBaseError("Ledger branch changed during migration")
        if old.keys() != {"HEAD"}:
            if not source or old.keys() != {"HEAD", source} or self._reflog_stamp(source) != old[source]:
                raise StaleBaseError("Legacy branch diverged from its publication watermark")
        expected = {"HEAD": old["HEAD"]}
        if not pending or branch is not None:
            if self._reflog_stamp("HEAD") != old["HEAD"] or head(self.repo) != self.commit:
                raise StaleBaseError("Legacy HEAD diverged from its publication watermark")
            self._invalidate_old_approvals()
            if branch is not None:
                # This intent distinguishes our interrupted checkout from an
                # unrecorded change of HEAD. Invalidation precedes the intent.
                mark["detaching_from"] = branch
                write_json(self._hwm_path, mark, self.repo)
                git(self.repo, "checkout", "--detach", "--quiet", "HEAD")
        if source:
            expected["HEAD"] = digest((old["HEAD"] + self.commit).encode("ascii"))
        observed = self._generation()
        if observed != expected or head(self.repo) != self.commit:
            raise StaleBaseError("Unexpected HEAD movement during migration")
        mark["reflog_hashes"] = observed
        mark.pop("detaching_from", None)

    def _restore_watermark(self):
        path = self._hwm_path
        ref = git(self.repo, "rev-parse", "--verify", "--quiet", HWM_REF, check=False)
        ref_oid = ref.stdout.decode("ascii").strip()
        if not path.exists():
            if ref_oid:
                raise StaleBaseError("Watermark checkpoint missing for an existing ledger ref")
            self._invalidate_old_approvals()
            initial = dict(last_commit=self.commit, last_seq=self.seq, rev_count=self._rev_count(),
                           reflog_hashes=self._generation(), initializing=True)
            write_json(path, initial, self.repo)
        mark = read_json(path)
        legacy = "reflog_hash" in mark and "reflog_hashes" not in mark
        if legacy:
            mark["reflog_hashes"] = {"HEAD": mark.pop("reflog_hash")}
        migrate = legacy or mark["reflog_hashes"].keys() != {"HEAD"} or "detaching_from" in mark
        if not migrate and self._attached_branch() is not None:
            raise StaleBaseError("Ledger HEAD must remain detached")
        at_checkpoint = self.commit == mark["last_commit"] and self.seq == mark["last_seq"]
        if at_checkpoint and ref_oid == self.commit and not migrate and not mark.get("initializing"):
            return
        if ref_oid != self.commit and not (not ref_oid and at_checkpoint and mark.get("initializing")):
            raise StaleBaseError("Publication and watermark refs disagree")
        if not at_checkpoint:
            # Recover exactly one receipted child after interruption at the ref CAS.
            parent = mark["last_commit"]
            if (self.seq != mark["last_seq"] + 1
                    or git(self.repo, "rev-parse", "HEAD^").stdout.decode().strip() != parent
                    or not any(r["accepted_seq"] == self.seq and r["base_commit"] == parent
                               for r in self.records("receipts"))):
                raise StaleBaseError("Cannot recover the publication watermark")
            mark = self._next_watermark(mark, self.commit)
        if mark["rev_count"] != self._rev_count():
            raise StaleBaseError("Git history diverged from its publication watermark")
        if migrate:
            self._migrate_to_detached(mark)
        elif mark["reflog_hashes"] != self._generation():
            raise StaleBaseError("HEAD history diverged from its publication watermark")
        if not ref_oid:
            commands = f"verify HEAD {self.commit}\ncreate {HWM_REF} {self.commit}\n"
            git(self.repo, "update-ref", "--create-reflog", "--stdin", data=commands.encode("ascii"))
        mark.pop("initializing", None)
        write_json(path, mark, self.repo)

    def _check_watermark(self, base):
        mark = read_json(self._hwm_path)
        refs = git(self.repo, "rev-parse", "HEAD", HWM_REF, check=False)
        if (refs.returncode or refs.stdout.decode().splitlines() != [base, base]
                or mark["last_commit"] != base or mark["last_seq"] != self.seq
                or mark["rev_count"] != self._rev_count() or mark["reflog_hashes"] != self._generation()):
            raise StaleBaseError("Approval base or Git history generation changed")
        return mark

    def _commit_refs(self, base, commit, approval):
        cmd, env = git_command(self.repo, "update-ref", "--create-reflog", "-m", "researchd publish", "--stdin")
        # prepare holds the HEAD and HWM locks through the second history
        # check. A competing Git writer cannot oscillate between check and commit.
        with subprocess.Popen(cmd, env=env, shell=False, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as tx:
            try:
                tx.stdin.write(b"start\n")
                tx.stdin.flush()
                if tx.stdout.readline().strip() != b"start: ok":
                    raise StaleBaseError("Unable to start publication transaction")
                if self._attached_branch() is not None or read_json(self._hwm_path)["reflog_hashes"].keys() != {"HEAD"}:
                    raise StaleBaseError("Ledger HEAD must remain detached")
                request = f"update HEAD {commit} {base}\nupdate {HWM_REF} {commit} {base}\nprepare\n"
                tx.stdin.write(request.encode("ascii"))
                tx.stdin.flush()
                if tx.stdout.readline().strip() != b"prepare: ok":
                    _, error = tx.communicate()
                    raise StaleBaseError("Unable to lock publication base: " + error.decode("utf-8", "replace"))
                mark = self._check_watermark(base)
                if approval and instant(approval["expires_at"]) <= datetime.now(timezone.utc):
                    raise ApprovalError("Approval expired")
                reply, error = tx.communicate(b"commit\n")
                if tx.returncode or reply.strip() != b"commit: ok":
                    raise RuntimeError("Git ref transaction failed: " + error.decode("utf-8", "replace"))
            finally:
                if tx.poll() is None:
                    tx.communicate(b"abort\n")
        return self._next_watermark(mark, commit)

    def _publish(self, base, files, *, action, proposal_id=None, **details):
        self._check_watermark(base)
        seq, aid = self.seq + 1, key()
        receipt = dict(apply_id=aid, proposal_id=proposal_id, base_commit=base, accepted_seq=seq,
                       recorded_at=now(), action=action, paths=sorted(files), **details)
        additions = {p: (v.encode("utf-8") if isinstance(v, str) else canonical(v) + b"\n")
                     for p, v in files.items()}
        additions[f"accepted/receipts/{aid}.json"] = canonical(receipt) + b"\n"
        for rel in additions:
            if not rel.startswith("accepted/") or rel in self.files:
                raise ValueError(f"Immutable path already published or outside accepted: {rel}")
            assert_safe_write_path(self.repo / rel, self.repo / "accepted")
        with tempfile.TemporaryDirectory(dir=self.repo / ".git", prefix="researchos-") as temp:
            stage = Path(temp)
            env = {"GIT_INDEX_FILE": str(stage / "index"), "GIT_WORK_TREE": str(stage)}
            git(self.repo, "read-tree", base, env=env)
            for rel, data in additions.items():
                target = assert_safe_write_path(stage / rel, stage)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            git(self.repo, "add", "--", *additions, env=env)
            tree = git(self.repo, "write-tree", env=env).stdout.decode().strip()
            commit = git(self.repo, "commit-tree", tree, "-p", base, "-m", f"{action} {aid}").stdout.decode().strip()
            next_mark = self._commit_refs(base, commit, details.get("approval"))
            self.needs_repair = True
        # A crash after the CAS is repaired from HEAD, never by reversing history.
        write_json(self._hwm_path, next_mark, self.repo)
        for rel, data in additions.items():
            write_bytes(self.repo / rel, data, self.repo, durable=False)
        git(self.repo, "read-tree", commit)
        self.files.update(additions)
        self.seq, self.commit = seq, commit
        self.index.project(commit, self.files)
        self.needs_repair = False
        return receipt

    @serialized
    def submit_proposal(self, kind, payload, markdown=""):
        base = self.commit
        self._check_watermark(base)
        if kind == "source_pointer":
            payload = self._pointer(payload)
        d = dict(proposal_id=key(), kind=kind, payload=payload, markdown=markdown, base_commit=base, status="DRAFT")
        d["proposal_digest"] = self._digest(d)
        validate("proposal", d)
        return self._save(d, "DRAFT")

    def _claim(self, payload):
        allowed = {"claim_id", "rev_id", "statement", "status", "scope", "evidence", "supersedes"}
        if payload.keys() - allowed:
            raise ValueError("Unknown claim fields")
        card = {"evidence": [], "supersedes": None, **payload, "accepted_seq": self.seq + 1, "recorded_at": now()}
        validate("claim_card", card)
        cid, rid = ident(card["claim_id"]), ident(card["rev_id"])
        with self.index.connection() as db:
            if db.execute("SELECT 1 FROM claims WHERE rev_id=?", (rid,)).fetchone():
                raise ValueError("Revision ID already exists")
            if card["supersedes"] and not db.execute("SELECT 1 FROM claims WHERE claim_id=? AND rev_id=?",
                                                     (cid, card["supersedes"])).fetchone():
                raise ValueError("Unknown predecessor for this claim")
        previous = self.index.replay_belief(cid, scope=card["scope"])
        if previous and previous["rev_id"] != card["supersedes"]:
            raise ValueError("Revision must supersede current head in this scope")
        return card

    def _pointer(self, data):
        sid = ident(data["source_id"])
        locator = data.get("locator", "")
        if not isinstance(locator, str):
            raise ValueError("Expected text locator")
        if data.get("rel_path") is not None:
            rel = data["rel_path"]
            root = self.config.knowledge_hub_dir
            file = guarded_path(root / rel, root)
            rel = file.relative_to(root).as_posix()
            with file.open("rb") as stream:
                fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
            uri = "ros://knowledge/" + quote(rel, safe="/")
            if data.get("sha256", fingerprint) != fingerprint or data.get("uri", uri) != uri:
                raise ValueError("Source changed or URI does not match its path")
            return dict(source_id=sid, rel_path=rel, uri=uri, locator=locator, sha256=fingerprint, external_only=False)
        uri = data.get("uri", "")
        if urlsplit(uri).scheme not in {"http", "https", "doi"}:
            raise ValueError("Expected an external URI or Knowledge Hub path")
        return dict(source_id=sid, rel_path=None, uri=uri, locator=locator, sha256=None, external_only=True)

    @serialized
    def pre_register_run(self, run_id, dataset_id, claim_id, hypothesis_id, pre_registered_threshold, covariates):
        plan = {k: ident(v) for k, v in (("run_id", run_id), ("dataset_id", dataset_id), ("claim_id", claim_id),
                                         ("hypothesis_id", hypothesis_id))}
        plan.update(pre_registered_threshold=pre_registered_threshold, covariates=covariates)
        validate("run_receipt", dict(plan, mode="confirmatory", outcome="null", accepted_seq=self.seq+1,
                                    recorded_at=now(), exploratory_count=0, multiple_testing_warning=False))
        if f"accepted/episodes/{run_id}.json" in self.files:
            raise ValueError("Outcome already recorded")
        return self._publish(self.commit, {f"accepted/work/preregistrations/{run_id}.json": plan}, action="preregister")

    def _run(self, data):
        row = dict(data)
        rid = ident(row["run_id"])
        if row["mode"] == "confirmatory":
            path = f"accepted/work/preregistrations/{rid}.json"
            if path not in self.files:
                raise ValueError("Confirmatory run requires a prior registration")
            for k, v in json.loads(self.files[path]).items():
                if k in row and row[k] != v:
                    raise ValueError(f"Run disagrees with registration: {k}")
                row[k] = v
        elif f"accepted/work/preregistrations/{rid}.json" in self.files:
            raise ValueError("Registered run must remain confirmatory")
        count = sum(r.get("mode") == "exploratory" and (r["dataset_id"], r["claim_id"]) ==
                    (row["dataset_id"], row["claim_id"]) for r in self.records("episodes") if "mode" in r)
        count += row["mode"] == "exploratory"
        row.update(exploratory_count=count, multiple_testing_warning=count >= 3,
                   recorded_at=now(), accepted_seq=self.seq + 1)
        validate("run_receipt", row)
        files = {f"accepted/episodes/{rid}.json": row}
        if row["outcome"] in ("negative", "null") or row["mode"] == "confirmatory":
            files[f"accepted/episodes/negative_vault/{rid}.json"] = row
        return files

    def _outputs(self, d):
        p, kind = d["payload"], d["kind"]
        if kind == "claim_revision":
            c = self._claim(p)
            stem = f"accepted/beliefs/{c['claim_id']}/{c['rev_id']}"
            return {stem + ".json": c, stem + ".md": d["markdown"] or c["statement"]}
        if kind == "source_pointer":
            pointer = self._pointer(p)
            return {f"accepted/sources/{pointer['source_id']}.json": pointer}
        if kind in {"episode", "negative_result"}:
            if kind == "negative_result" and p.get("outcome") not in {"negative", "null"}:
                raise ValueError("Expected negative or null outcome")
            return self._run(p)
        if kind == "skill_patch":
            if not d["markdown"].strip():
                raise ValueError("Skill patch requires Markdown")
            return {f"accepted/skills/{ident(p['skill_id'])}/{d['proposal_id']}.md": d["markdown"]}
        if set(p) != {"upstream_id", "upstream_hash", "downstream_id", "downstream_kind"}:
            raise ValueError("Incomplete lineage edge")
        for name in ("upstream_id", "downstream_id", "downstream_kind"):
            ident(p[name])
        if not isinstance(p["upstream_hash"], str) or not p["upstream_hash"]:
            raise ValueError("Expected upstream fingerprint")
        return {f"accepted/work/lineage/{d['proposal_id']}.json": p}

    def _state(self, pid, expected):
        d = self._draft(pid)
        if d["status"] != expected:
            raise ValueError(f"Expected {expected}, found {d['status']}")
        return d

    @serialized
    def record_l1_check(self, pid):
        d = self._state(pid, "DRAFT")
        outputs = self._outputs(d)
        if set(outputs) & self.files.keys():
            raise ValueError("Output already exists")
        write_json(self._control("reviews", pid), {"l1_digest": d["proposal_digest"]}, self.repo)
        return self._save(d, "L1_CHECKED")

    @serialized
    def record_red_review(self, pid, passed, review):
        d = self._state(pid, "L1_CHECKED")
        if type(passed) is not bool or not isinstance(review, str) or not review.strip():
            raise ValueError("A red-team decision and review are required")
        path = self._control("reviews", pid)
        report = read_json(path)
        if report["l1_digest"] != d["proposal_digest"]:
            raise DigestMismatch("L1 fingerprint changed")
        report.update(passed=passed, review=review, reviewed_at=now())
        write_json(path, report, self.repo)
        return self._save(d, "REVIEWED" if passed else "REJECTED")

    @serialized
    def issue_l3_approval(self, pid, approver, expires_at=None):
        d = self._state(pid, "REVIEWED")
        try:
            self._check_watermark(d["base_commit"])
        except StaleBaseError:
            self._save(d, "STALE")
            raise
        review = read_json(self._control("reviews", pid))
        if not review["passed"] or review["l1_digest"] != d["proposal_digest"]:
            raise ApprovalError("Review does not match draft")
        expires = expires_at or (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
        token = dict(proposal_id=pid, proposal_digest=d["proposal_digest"], base_commit=d["base_commit"],
                     expires_at=expires, approver=approver)
        validate("approval_token", token)
        write_json(self._control("approvals", pid), token, self.repo)
        self._save(d, "APPROVED")
        return token

    @serialized
    def apply_proposal(self, pid):
        if result := next((r for r in self.records("receipts") if r["action"] == "apply" and
                           r.get("proposal_id") == pid), None):
            d = self._draft(pid)
            if d["status"] not in {"APPLIED", "REVERTED"}:
                self._save(d, "APPLIED")
            return result
        d = self._state(pid, "APPROVED")
        token = read_json(self._control("approvals", pid))
        validate("approval_token", token)
        if any(token[k] != d[k] for k in ("proposal_id", "proposal_digest", "base_commit")):
            raise ApprovalError("Approval binding differs from draft")
        if instant(token["expires_at"]) <= datetime.now(timezone.utc):
            raise ApprovalError("Approval expired")
        report = read_json(self._control("reviews", pid))
        if not report["passed"] or report["l1_digest"] != d["proposal_digest"]:
            raise ApprovalError("Review binding differs from approval")
        try:
            self._check_watermark(token["base_commit"])
            receipt = self._publish(token["base_commit"], self._outputs(d), action="apply", proposal_id=pid,
                                    approval=token, review=report, draft=d)
        except StaleBaseError:
            self._save(d, "STALE")
            raise
        self._save(d, "APPLIED")
        return receipt

    @serialized
    def revert_apply(self, pid, reason):
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Revert reason is required")
        d = self._draft(pid)
        receipts = [r for r in self.records("receipts") if r.get("proposal_id") == pid]
        if old := next((r for r in receipts if r["action"] == "revert"), None):
            if d["status"] != "REVERTED":
                self._save(d, "REVERTED")
            return old
        if d["status"] != "APPLIED":
            raise ValueError("Only an applied proposal can be reverted")
        applied = next(r for r in receipts if r["action"] == "apply")
        withdrawn = applied["paths"]
        if d["kind"] == "claim_revision":
            c = d["payload"]
            latest = self.index.replay_belief(c["claim_id"], scope=c["scope"])
            if latest["rev_id"] != c["rev_id"]:
                raise ValueError("Revert later revisions first or propose a new revision")
            source = dict(c, status="refuted_or_scoped_out", evidence=[])
            if latest["supersedes"]:
                prev = json.loads(self.files[f"accepted/beliefs/{c['claim_id']}/{latest['supersedes']}.json"])
                source.update({k:prev[k] for k in ("statement", "status", "evidence")})
            source.update(rev_id=key(), supersedes=c["rev_id"])
            files = self._outputs(dict(d, payload=source, markdown=reason))
            withdrawn = []
        else:
            files = {f"accepted/work/withdrawals/{pid}.json": {"paths": withdrawn, "reason": reason}}
        receipt = self._publish(self.commit, files, action="revert", proposal_id=pid, reason=reason,
                                reverts=applied["apply_id"], withdrawn=withdrawn)
        self._save(d, "REVERTED")
        return receipt

    @serialized
    def register_source_pointer(self, source_id, rel_path=None, uri=None, locator=""):
        data = dict(source_id=source_id, locator=locator, rel_path=rel_path)
        if uri is not None:
            data["uri"] = uri
        p = self._pointer(data)
        self._publish(self.commit, {f"accepted/sources/{source_id}.json": p}, action="register_source")
        return p

    @serialized
    def record_run_receipt(self, **run):
        files = self._run(run)
        self._publish(self.commit, files, action="record_run")
        return next(iter(files.values()))

    @serialized
    def mark_stale(self, upstream_id, new_hash=None):
        nodes = self.index.blast_radius(ident(upstream_id), new_hash)
        if nodes:
            mark = dict(upstream_id=upstream_id, new_hash=new_hash, affected=nodes,
                        reason=f"STALE_EVIDENCE: {upstream_id}", accepted_seq=self.seq + 1, recorded_at=now())
            self._publish(self.commit, {f"accepted/work/staleness/{key()}.json": mark}, action="invalidate")
        return nodes

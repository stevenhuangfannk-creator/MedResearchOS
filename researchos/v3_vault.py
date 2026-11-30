"""Content-addressed, read-only input snapshots and structural profiling."""
import csv
import hashlib
import io
import json
import itertools
import math
import os
import sqlite3
import stat
import tempfile
from contextlib import closing
from pathlib import Path
from threading import RLock

from .config import guarded_path
from .io_utils import now
from .v3_contracts import check_digest
from .v3_dag import assess_design


class _CopyReader(io.RawIOBase):
    """Hash and stage the exact bytes consumed by the streaming parser."""
    def __init__(self, source, target):
        self.source, self.target = source, target
        self.sha = hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, buffer):
        size = self.source.readinto(buffer)
        chunk = memoryview(buffer)[:size]
        self.target.write(chunk)
        self.sha.update(chunk)
        return size


def _json_records(stream):
    """Incrementally decode a records array, optionally wrapped in a rows object."""
    decoder = json.JSONDecoder()
    src = io.TextIOWrapper(stream, encoding="utf-8-sig")
    buf = ""
    def refill():
        nonlocal buf
        chunk = src.read(65536)
        buf += chunk
        return bool(chunk)
    def peek():
        nonlocal buf
        buf = buf.lstrip()
        while not buf and refill():
            buf = buf.lstrip()
        return buf[:1]
    def take(mark):
        nonlocal buf
        if peek() != mark:
            raise ValueError("Invalid tabular JSON")
        buf = buf[1:]
    def value():
        nonlocal buf
        peek()
        while True:
            try:
                item, end = decoder.raw_decode(buf)
            except json.JSONDecodeError:
                if len(buf) > 8*1024*1024 or not refill():
                    raise ValueError("Invalid or oversized JSON record") from None
            else:
                buf = buf[end:]
                return item
    wrapped = peek() == "{"
    if wrapped:
        take("{")
        while True:
            field = value()
            take(":")
            if field == "rows":
                break
            value()
            take(",")
    take("[")
    if peek() != "]":
        while True:
            row = value()
            if not isinstance(row, dict):
                raise ValueError("Expected tabular JSON records")
            yield row
            if peek() == "]":
                break
            take(",")
    take("]")
    if wrapped:
        while peek() == ",":
            take(",")
            value()
            take(":")
            value()
        take("}")
    if peek():
        raise ValueError("Trailing JSON data")


def _profile(stream, fmt):
    if stream.peek(8)[:8] == b"\x89HDF\r\n\x1a\n" and fmt != "h5ad":
        fmt = "hdf5"
    profile = dict(format=fmt, row_count=None, col_count=None, n_donors=0, n_batches=0,
                   batch_confounded=False, rank_deficient=False, count_domain="opaque",
                   blind_token="d0", target_reads=0)
    if fmt not in {"csv", "tsv", "json"}:
        return profile
    if fmt == "json":
        records = _json_records(stream)
        first = next(records, None)
        headers = list(first) if first is not None else []
        rows = itertools.chain([first], records) if first is not None else ()
    else:
        reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""),
                                delimiter="," if fmt == "csv" else "\t")
        rows, headers = reader, reader.fieldnames or []
    if len(set(headers)) != len(headers):
        raise ValueError("Duplicate column names")
    aliases = {h.lower(): h for h in headers}
    donors, batches, conditions = set(), {}, set()
    donor = aliases.get("donor", aliases.get("donor_id"))
    batch = aliases.get("batch", aliases.get("batch_id"))
    condition = aliases.get("condition")
    meta = {"donor", "donor_id", "batch", "batch_id", "condition", "cell_type", "sample_id", "cell_id"}
    measures = [h for h in headers if h.lower() not in meta]
    predictors = [h for h in headers if h.lower().startswith(("tf_", "design_"))]
    basis = []
    width = len(predictors) + 1
    domain, total, missing_meta = "opaque", 0, False
    for row in rows:
        total += 1
        if None in row or set(row) != set(headers):
            raise ValueError("Inconsistent table columns")
        if donor:
            if row[donor] in (None, ""):
                missing_meta = True
            else:
                donors.add(row[donor])
        if condition and row[condition] in (None, ""):
            missing_meta = True
        if batch:
            if row[batch] in (None, ""):
                missing_meta = True
            else:
                levels = batches.setdefault(row[batch], set())
                if condition and row[condition] not in (None, ""):
                    levels.add(row[condition])
                    conditions.add(row[condition])
        if predictors and len(basis) < width:
            design_row = [1, *(float(row[h]) for h in predictors)]
            if assess_design([*basis, design_row], [1]*width).rank > len(basis):
                basis.append(design_row)
        # Classify numeric representation only. No aggregation by biological outcome.
        if domain != "continuous":
            for h in measures:
                try:
                    v = float(row[h])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(v) or v < 0 or not v.is_integer():
                    domain = "continuous"
                    break
                domain = "integer_counts"
    confounded = len(conditions) > 1 and bool(batches) and all(len(v) == 1 for v in batches.values())
    rank_def = confounded or missing_meta or bool(predictors and len(basis) < width)
    return dict(profile, row_count=total, col_count=len(headers), n_donors=len(donors),
                n_batches=len(batches), batch_confounded=confounded, rank_deficient=rank_def,
                count_domain=domain, blind_token="d3" if rank_def else "d2" if len(donors) >= 3 else "d1")


class InputsVault:
    def __init__(self, root, spool):
        self.root = guarded_path(root, root)
        self.stage = guarded_path(self.root / ".staging", self.root)
        self.stage.mkdir(parents=True, exist_ok=True)
        guarded_path(spool, spool).mkdir(parents=True, exist_ok=True)
        self.path = guarded_path(spool / "v3_vault.sqlite", spool)
        self.lock = RLock()
        with closing(self._db()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS datasets(dataset_digest TEXT PRIMARY KEY,
                filename TEXT, size_bytes INTEGER, mtime_ns INTEGER, dev TEXT, inode TEXT,
                blind_profile_json TEXT, created_at TEXT)""")

    def _db(self):
        for suffix in ("", "-journal", "-shm", "-wal"):
            guarded_path(str(self.path) + suffix, self.path.parent)
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _public(row):
        return {k: row[k] for k in ("dataset_digest", "filename", "size_bytes", "created_at")} | {
            "blind_profile": json.loads(row["blind_profile_json"])}

    def list(self):
        with closing(self._db()) as db:
            return [self._public(row) for row in db.execute("SELECT * FROM datasets ORDER BY created_at")]

    def metadata(self, sha):
        with closing(self._db()) as db:
            row = db.execute("SELECT * FROM datasets WHERE dataset_digest=?", (check_digest(sha),)).fetchone()
        if row is None:
            raise ValueError("Unknown dataset digest")
        return row

    def ingest_path(self, source_path):
        source = Path(source_path).absolute()
        guarded_path(source, source.parent)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(source, flags)
        except OSError as exc:
            raise ValueError("Expected a regular input file") from exc
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                raise ValueError("Expected a regular input file")
            stream = os.fdopen(fd, "rb")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        with stream:
            return self._ingest(stream, source.name)

    def ingest_bytes(self, data, filename="inline.csv"):
        return self._ingest(io.BytesIO(data), filename)

    def _ingest(self, source, filename):
        filename = Path(filename).name
        fmt = Path(filename).suffix.lower().lstrip(".") or "binary"
        with tempfile.NamedTemporaryFile(dir=guarded_path(self.stage, self.root), delete=False) as tmp:
            staged = Path(tmp.name)
        try:
            with staged.open("wb") as target:
                tee = _CopyReader(source, target)
                with io.BufferedReader(tee, 1024 * 1024) as reader:
                    profile = _profile(reader, fmt)
                    while not reader.closed and reader.read(1024 * 1024):
                        pass
                target.flush()
                os.fsync(target.fileno())
            sha = tee.sha.hexdigest()
            dest = guarded_path(self.root / sha, self.root)
            with self.lock, closing(self._db()) as db, db:
                existing = db.execute("SELECT * FROM datasets WHERE dataset_digest=?", (sha,)).fetchone()
                if existing:
                    self.verify_ready(sha)
                    return self._public(existing)
                if dest.exists():  # Recover a publication interrupted before metadata commit.
                    with dest.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                            raise ValueError("VAULT_INTEGRITY_VIOLATION")
                else:
                    staged.chmod(0o444)
                    os.replace(staged, dest)
                dest.chmod(0o444)
                s = dest.stat()
                stamp = now()
                db.execute("INSERT INTO datasets VALUES(?,?,?,?,?,?,?,?)",
                           (sha, filename, s.st_size, s.st_mtime_ns, str(s.st_dev), str(s.st_ino), json.dumps(profile), stamp))
                return dict(dataset_digest=sha, filename=filename, size_bytes=s.st_size, blind_profile=profile,
                            created_at=stamp)
        finally:
            if staged.exists():
                guarded_path(staged, self.stage).chmod(0o600)
                staged.unlink()

    def verify_ready(self, dataset_digest):
        with self.lock:
            row = self.metadata(dataset_digest)
            try:
                path = guarded_path(self.root / dataset_digest, self.root)
                s = path.stat()
                if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                    raise ValueError("invalid file")
                attrs = (s.st_size, s.st_mtime_ns, str(s.st_dev), str(s.st_ino))
                if s.st_mode & 0o222 or attrs != tuple(row[k] for k in ("size_bytes", "mtime_ns", "dev", "inode")):
                    with path.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() != dataset_digest:
                            raise ValueError("digest changed")
                    path.chmod(0o444)
                    with closing(self._db()) as db, db:
                        db.execute("UPDATE datasets SET size_bytes=?,mtime_ns=?,dev=?,inode=? WHERE dataset_digest=?",
                                   (*attrs, dataset_digest))
                return path
            except (ValueError, OSError) as exc:
                raise ValueError("VAULT_INTEGRITY_VIOLATION") from exc

    def seed_demo_dataset(self, preset_id):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        if preset_id == "bone_early_healing_d3":
            writer.writerow(("donor", "condition", "batch", "cell_type", "col1a1", "ambient_tracer",
                             "fibro_reference", "hto_a", "hto_b"))
            for d in range(6):
                ref = 35 + 7*d
                for cond in ("sham", "injury"):
                    for cell in ("myeloid", "fibroblast", "empty"):
                        for i in range(6):
                            spill = 3 + 6*(cond == "injury") + i % 3
                            writer.writerow((f"D{d+1}", cond, d % 2, cell, spill + ref*(cell == "fibroblast"),
                                             spill, ref, 2+i+24*(d % 2 == 0 and cell != "empty"),
                                             3+i+26*(d % 2 == 1 and cell != "empty")))
        elif preset_id == "fibroblast_collinear_grn":
            writer.writerow(("donor", "condition", "batch", "tf_a", "tf_b", "target_count"))
            for d in range(8):
                writer.writerow((f"F{d+1}", ("control", "treated")[d % 2], d % 2, d+2, 2*(d+2), 11+3*d))
        else:
            raise ValueError("Unknown pilot dataset")
        return self.ingest_bytes(buffer.getvalue().encode(), preset_id + ".csv")

"""Canonical JSON, durable replacement and isolated Git subprocesses."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from .config import assert_safe_write_path


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def instant(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Timestamp needs an explicit timezone")
    return dt.astimezone(timezone.utc)


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value):
        raise ValueError("Invalid identifier")
    return value


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_bytes(path, data, root, *, durable=True):
    path = assert_safe_write_path(path, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            if durable:
                os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, obj, root):
    write_bytes(path, canonical(obj) + b"\n", root)


@lru_cache
def validator(name):
    file = Path(__file__).resolve().parent.parent / "schemas" / f"{name}.schema.json"
    return Draft202012Validator(read_json(file), format_checker=FormatChecker())


def validate(name, record):
    try:
        validator(name).validate(record)
    except ValidationError as error:
        raise ValueError(f"{name} {error.json_path}: {error.message}") from error


@lru_cache
def git_executable():
    executable = Path(shutil.which("git") or "git")
    if os.name == "nt" and executable.parent.name.lower() == "cmd":
        native = executable.parents[1] / "mingw64/bin/git.exe"
        if native.is_file():
            return str(native)
    return str(executable)


def git_command(repo, *args, env=None):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    clean.update(GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                 GIT_TERMINAL_PROMPT="0")
    cmd = [git_executable(), "--literal-pathspecs", "-c", "core.hooksPath=" + os.devnull,
           "-c", "core.autocrlf=false", "-c", "core.fsmonitor=false",
           "-c", "user.name=ResearchOS", "-c", "user.email=researchd@localhost",
           "-C", str(repo), *args]
    return cmd, clean | (env or {})


def git(repo, *args, data=None, env=None, check=True):
    cmd, environment = git_command(repo, *args, env=env)
    result = subprocess.run(cmd, input=data, capture_output=True, shell=False, env=environment)
    if check and result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    return result


def head(repo):
    return git(repo, "rev-parse", "--verify", "HEAD").stdout.decode("ascii").strip()


def snapshot(repo, commit):
    """Read committed UTF-8 blobs in one batch, independent of the checkout."""
    entries = git(repo, "ls-tree", "-rz", commit, "--", "accepted").stdout.split(b"\0")
    blobs = []
    for entry in filter(None, entries):
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if mode != b"100644" or kind != b"blob":
            raise ValueError("Unexpected object in accepted tree")
        blobs.append((path.decode("utf-8"), oid))
    raw = git(repo, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid in blobs)).stdout
    result = {}
    pos = 0
    for path, oid in blobs:
        end = raw.index(b"\n", pos)
        found, kind, size = raw[pos:end].split()
        if (found, kind) != (oid, b"blob"):
            raise ValueError("Missing committed object")
        pos = end + 1
        result[path] = raw[pos:pos + int(size)]
        pos += int(size) + 1
    return result

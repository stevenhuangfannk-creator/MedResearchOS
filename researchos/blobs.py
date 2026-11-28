"""Small, content-addressed workspace attachments."""
import re
from pathlib import Path

from .config import assert_safe_write_path, guarded_path
from .io_utils import digest, now, write_bytes
from .workspace_db import WorkspaceError

MAX_BLOB_BYTES = 10 * 1024 * 1024
MIME_TYPES = {"text/plain", "text/markdown", "text/csv", "application/json", "application/pdf",
              "image/png", "image/jpeg", "image/webp", "image/svg+xml"}


class BlobStore:
    def __init__(self, blobs_dir, workspace_db):
        self.root = assert_safe_write_path(blobs_dir, Path(blobs_dir))
        self.workspace = workspace_db

    def put(self, data, filename, content_type):
        if len(data) > MAX_BLOB_BYTES:
            raise WorkspaceError(413, "Blob exceeds 10 MiB")
        if content_type not in MIME_TYPES:
            raise WorkspaceError(415, "Unsupported blob content type")
        if not isinstance(filename, str) or not filename:
            raise WorkspaceError(422, "A filename is required")
        sha = digest(data)
        path = guarded_path(self.root / sha, self.root)
        with self.workspace.connection("write") as db:
            stored = db.execute("SELECT * FROM blobs WHERE sha256=?", (sha,)).fetchone()
            if stored and path.is_file():
                with path.open("rb") as f:
                    if f.read(len(data) + 1) == data:
                        return dict(stored)
            # A crash after replacement can leave unreferenced bytes. Re-upload is safe.
            write_bytes(path, data, self.root, durable=True)
            db.execute("INSERT INTO blobs(sha256,size_bytes,content_type,filename,created_at) VALUES(?,?,?,?,?) "
                       "ON CONFLICT(sha256) DO NOTHING", (sha, len(data), content_type, filename, now()))
            return dict(db.execute("SELECT * FROM blobs WHERE sha256=?", (sha,)).fetchone())

    def get(self, sha):
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise WorkspaceError(422, "Invalid SHA-256")
        with self.workspace.connection() as db:
            meta = db.execute("SELECT * FROM blobs WHERE sha256=?", (sha,)).fetchone()
        if meta is None:
            raise WorkspaceError(404, "Unknown blob")
        path = guarded_path(self.root / sha, self.root)
        try:
            with path.open("rb") as f:
                data = f.read(MAX_BLOB_BYTES + 1)
        except FileNotFoundError as exc:
            raise WorkspaceError(500, "Stored blob is missing") from exc
        if len(data) != meta["size_bytes"] or digest(data) != sha:
            raise WorkspaceError(500, "Stored blob failed integrity verification")
        return data, meta["content_type"]

"""Local configuration and filesystem boundaries."""
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

_REPO_ROOT = Path(__file__).resolve().parent.parent
MOUNTS = (_REPO_ROOT / "mounts" / "skills", _REPO_ROOT / "mounts" / "corpus")


class PathViolation(ValueError):
    pass


def guarded_path(target, root):
    """Check lexical and physical containment, including every existing ancestor."""
    path, root = Path(target), Path(root).absolute()
    win = PureWindowsPath(path)
    if (".." in win.parts or str(win).startswith(("\\\\", "\\??\\"))
            or any(":" in p or p.endswith((" ", ".")) or _reserved(p)
                   for p in win.parts if p != win.anchor)):
        raise PathViolation(f"Unsafe path: {path}")
    path = path.absolute()
    if not path.is_relative_to(root):
        raise PathViolation(f"Outside {root}: {path}")
    for item in (*reversed(path.parents), path):
        try:
            attrs = item.lstat()
        except FileNotFoundError:
            continue
        if os.path.islink(item) or getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise PathViolation(f"Linked path: {item}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise PathViolation(f"Escaped root: {path}")
    return path


def _reserved(part):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def assert_safe_write_path(target, allowed_root):
    path = guarded_path(target, allowed_root)
    for mount in MOUNTS:
        if PureWindowsPath(path).is_relative_to(PureWindowsPath(mount)):
            raise PathViolation(f"Read-only mount: {mount}")
    return path


@dataclass
class ResearchOSConfig:
    data_dir: Path | None = None
    repo_dir: Path | None = None
    db_path: Path | None = None
    worktrees_dir: Path | None = None
    cortex_dir: Path | None = None
    knowledge_hub_dir: Path | None = None
    l3_secret: str | None = field(default=None, repr=False)
    workspace_db_path: Path | None = None
    blobs_dir: Path | None = None

    def __post_init__(self):
        def setting(name, default):
            value = getattr(self, name) or os.getenv("RESEARCHOS_" + name.upper()) or default
            return Path(value).absolute()
        self.data_dir = setting("data_dir", _REPO_ROOT / "data_store")
        self.repo_dir = setting("repo_dir", self.data_dir / "repo")
        self.db_path = setting("db_path", self.data_dir / "index.sqlite")
        self.worktrees_dir = setting("worktrees_dir", self.data_dir / "worktrees")
        self.workspace_db_path = setting("workspace_db_path", self.data_dir / "workspace.sqlite")
        self.blobs_dir = setting("blobs_dir", self.data_dir / "blobs")
        self.cortex_dir = setting("cortex_dir", MOUNTS[0])
        self.knowledge_hub_dir = setting("knowledge_hub_dir", MOUNTS[1])
        if self.l3_secret is None:
            self.l3_secret = os.getenv("RESEARCHOS_L3_SECRET")
        storage = (self.repo_dir, self.db_path, self.worktrees_dir, self.workspace_db_path, self.blobs_dir)
        sidecars = tuple(Path(str(db) + suffix) for db in (self.db_path, self.workspace_db_path)
                         for suffix in ("-shm", "-wal", "-journal"))
        for path in (*storage, *sidecars):
            assert_safe_write_path(path, path)
            for mount in MOUNTS:
                if path.is_relative_to(mount) or mount.is_relative_to(path):
                    raise PathViolation(f"Storage overlaps reference mount: {path}")
        locations = (*storage, *sidecars, self.cortex_dir, self.knowledge_hub_dir)
        if any(a.is_relative_to(b) for i, a in enumerate(locations)
               for j, b in enumerate(locations) if i != j):
            raise PathViolation("Storage locations overlap")

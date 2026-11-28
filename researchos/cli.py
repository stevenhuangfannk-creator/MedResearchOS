"""Command-line entry points for a local ResearchOS store."""
import argparse
import json
import sqlite3
from contextlib import closing

from .config import ResearchOSConfig, assert_safe_write_path
from .daemon import ResearchDaemon
from .runner import CortexIntegrityViolation, verify_cortex_clean


def doctor(config, require_ready):
    result = dict(cortex_available=config.cortex_dir.is_dir(),
                  knowledge_available=config.knowledge_hub_dir.is_dir())
    try:
        verify_cortex_clean(config.cortex_dir)
    except CortexIntegrityViolation as exc:
        result.update(cortex_clean=False, cortex_dirty_reason=str(exc))
    else:
        available = result["cortex_available"]
        result.update(cortex_clean=available, cortex_dirty_reason=None if available else "Cortex mount unavailable")

    # Preserve first-run initialization. An existing index can be inspected while
    # researchd owns the store, and a damaged DB must still produce a diagnostic.
    try:
        if not config.db_path.exists():
            ResearchDaemon(config).close()
        for suffix in ("", "-wal", "-shm", "-journal"):
            assert_safe_write_path(str(config.db_path) + suffix, config.db_path.parent)
        with closing(sqlite3.connect(config.db_path.as_uri() + "?mode=ro", uri=True)) as db:
            result.update(sqlite=db.execute("PRAGMA quick_check").fetchone()[0],
                          journal_mode=db.execute("PRAGMA journal_mode").fetchone()[0])
            indexed = db.execute("SELECT value FROM projection_meta WHERE key='indexed_commit'").fetchone()
            result["indexed_commit"] = indexed[0] if indexed else None
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
        result.update(sqlite="unavailable", store_error=str(exc))
    if require_ready:
        result["ready"] = (result["sqlite"] == "ok" and result["cortex_available"]
                           and result["knowledge_available"] and result["cortex_clean"])
    print(json.dumps(result, ensure_ascii=False))
    if require_ready and not result["ready"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(prog="researchd")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init-store", "l0-tree", "rebuild-index", "mcp"):
        sub.add_parser(name)
    sub.add_parser("doctor").add_argument("--ready", action="store_true")
    sub.add_parser("serve").add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn
        from .server import create_app
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
        return
    if args.command == "mcp":
        from .mcp_server import mcp
        mcp.run(transport="stdio")
        return
    config = ResearchOSConfig()
    if args.command == "doctor":
        doctor(config, args.ready)
        return
    d = ResearchDaemon(config)
    try:
        if args.command == "l0-tree":
            print(d.context.get_l0_tree())
        elif args.command == "rebuild-index":
            print(d.index.rebuild_from_ssot(d.config.repo_dir))
        else:
            print(d.config.repo_dir)
    finally:
        d.close()


if __name__ == "__main__":
    main()

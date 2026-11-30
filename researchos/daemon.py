"""Composition root and exclusive lifetime of an embedded researchd instance."""
import asyncio
import os

from .blobs import BlobStore
from .config import ResearchOSConfig, assert_safe_write_path
from .context_uri import ContextRouter
from .runner import ResearchRunner
from .store import CoreWriter
from .v3_runtime import LiveWorkspaceDB, V3RuntimeManager
from .v3_vault import InputsVault


class ResearchDaemon:
    def __init__(self, config=None):
        self.config = config or ResearchOSConfig()
        repo = self.config.repo_dir
        repo.mkdir(parents=True, exist_ok=True)
        self.owner = assert_safe_write_path(repo / ".researchd.lock", repo).open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.owner.seek(0)
                msvcrt.locking(self.owner.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.close()
            raise RuntimeError("Another researchd owns this store") from exc
        try:
            self.writer = CoreWriter(self.config)
            self.index = self.writer.index
            self.workspace = LiveWorkspaceDB(self.config.workspace_db_path)
            self.blobs = BlobStore(self.config.blobs_dir, self.workspace)
            self.context = ContextRouter(self.config, self.writer, self.index)
            self.runner = ResearchRunner(self.config, self.writer, self.index)
            self.runner.recover_inflight()
            self.vault = InputsVault(self.config.inputs_vault_dir, self.config.run_spool_dir)
            self.v3_runtime = V3RuntimeManager(self)
        except BaseException:
            self.close()
            raise

    def close(self):
        if hasattr(self, "v3_runtime"):
            self.v3_runtime.close()
        self.owner.close()

    async def shutdown(self):
        await self.runner.stop()
        await self.writer.queue.join()
        self.close()

    async def read(self, fn, *args, **kwargs):
        def locked_read():
            with self.writer.lock:
                return fn(*args, **kwargs)
        return await asyncio.to_thread(locked_read)

"""Loopback REST, snapshot SSE and streamable MCP on the same authority."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .daemon import ResearchDaemon
from .mcp_server import create_mcp
from .store import ApprovalError, StaleBaseError
from .v15_routes import workspace_router
from .v3_routes import v3_router
from .workspace_db import WorkspaceError


class Proposal(BaseModel):
    kind: str
    payload: dict
    markdown: str = ""


class Review(BaseModel):
    passed: bool
    review: str = Field(min_length=1)


class Approval(BaseModel):
    approver: str = Field(min_length=1)
    expires_at: str | None = None


class Change(BaseModel):
    upstream_id: str
    new_hash: str | None = None


def create_app(daemon=None):
    d = daemon or ResearchDaemon()
    mcp = create_mcp(d)
    if hasattr(mcp.settings, "streamable_http_path"):
        mcp.settings.stateless_http = True
        mcp.settings.json_response = True
        mount = mcp.streamable_http_app()
    else:
        mount = mcp.streamable_http_app(stateless_http=True, json_response=True)

    @asynccontextmanager
    async def lifespan(app):
        try:
            await d.runner.start()
            async with mount.router.lifespan_context(mount):
                yield
        finally:
            if daemon is None:
                await d.shutdown()
            else:
                await d.runner.stop()

    app = FastAPI(title="researchd", lifespan=lifespan)
    app.state.daemon, app.state.mcp = d, mcp
    app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["Idempotency-Key", "Content-Type",
                                                                    "Last-Event-ID", "X-ResearchOS-L3"])
    app.include_router(workspace_router(d))
    app.include_router(v3_router(d))

    @app.exception_handler(WorkspaceError)
    async def workspace_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    def human(supplied):
        expected = d.config.l3_secret
        if not expected or not supplied or not secrets.compare_digest(expected.encode(), supplied.encode()):
            raise HTTPException(403, "Human L3 credential required")

    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    @app.exception_handler(FileNotFoundError)
    async def invalid(request, exc):
        code = 404 if isinstance(exc, FileNotFoundError) else 409 if isinstance(exc, (StaleBaseError, ApprovalError)) else 422
        return JSONResponse({"detail": str(exc)}, status_code=code)

    @app.get("/health")
    async def health():
        return {"status": "ok", "indexed_commit": d.writer.commit}

    @app.get("/l0-tree")
    async def l0_tree():
        return {"text": await d.read(d.context.get_l0_tree)}

    @app.get("/uri")
    async def read_uri(uri: str, level: str = "L1", max_chars: int = 4000,
                       start_line: int = 1, end_line: int | None = None):
        return await d.read(d.context.read_uri, uri, level, max_chars, start_line, end_line)

    @app.get("/search")
    async def search(q: str):
        return await d.read(d.index.search, q)

    @app.get("/claims/{claim_id}")
    @app.get("/claims/{claim_id}/replay")
    async def replay(claim_id: str, as_of_seq: int | None = None, as_of_time: str | None = None, scope: str | None = None):
        row = await d.read(d.index.replay_belief, claim_id, as_of_seq, as_of_time, json.loads(scope) if scope else None)
        if row is None:
            raise HTTPException(404, "No revision at this point")
        return row

    @app.post("/blast-radius")
    async def blast(change: Change):
        return await d.writer.execute(d.writer.mark_stale, change.upstream_id, change.new_hash)

    @app.post("/proposals", status_code=201)
    async def submit(body: Proposal):
        return await d.writer.execute(d.writer.submit_proposal, **body.model_dump())

    @app.post("/proposals/{pid}/l1-check")
    async def l1(pid: str):
        return await d.writer.execute(d.writer.record_l1_check, pid)

    @app.post("/proposals/{pid}/red-review")
    async def review(pid: str, body: Review):
        return await d.writer.execute(d.writer.record_red_review, pid, **body.model_dump())

    @app.post("/proposals/{pid}/approve")
    async def approve(pid: str, body: Approval, x_researchos_l3: str | None = Header(None)):
        human(x_researchos_l3)
        return await d.writer.execute(d.writer.issue_l3_approval, pid, **body.model_dump())

    @app.post("/proposals/{pid}/apply")
    async def apply(pid: str):
        return await d.writer.execute(d.writer.apply_proposal, pid)

    @app.post("/proposals/{pid}/revert")
    async def revert(pid: str, reason: str = Body(embed=True), x_researchos_l3: str | None = Header(None)):
        human(x_researchos_l3)
        return await d.writer.execute(d.writer.revert_apply, pid, reason)

    @app.get("/tasks")
    async def tasks():
        return await d.read(d.index.tasks)

    @app.post("/tasks/recover")
    async def recover():
        return await d.writer.execute(d.runner.recover_inflight)

    @app.get("/events")
    async def events(request: Request, once: bool = False):
        async def stream():
            previous = None
            while not await request.is_disconnected():
                def state():
                    return {"commit": d.writer.commit, "tasks": d.index.tasks()}
                data = json.dumps(await d.read(state), ensure_ascii=False)
                if data != previous:
                    yield f"event: state\ndata: {data}\n\n"
                    previous = data
                else:
                    yield ": heartbeat\n\n"
                if once:
                    break
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    app.mount("/", mount)
    return app

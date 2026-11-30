"""Stage 2A HTTP endpoints and finite, resumable run event streams."""
import asyncio
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from .config import guarded_path
from .v3_contracts import canonical_json
from .v3_runtime import ACTIVE, audit_branch_red_team
from .workspace_db import Identifier, Input, WorkspaceError


class Ingest(Input):
    source_path: str | None = None
    preset_id: str | None = None
    filename: str = "inline.csv"
    content_text: Annotated[str, Field(max_length=10*1024*1024)] | None = None


class Start(Input):
    request_id: Identifier
    base_seq: Annotated[int, Field(ge=0)]
    dataset_digest: str | None = None
    workflow: str | None = None
    mode: str | None = None
    query: str | None = None
    tier_floor: Literal["TIER_1", "TIER_2"] | None = None
    custom_code: str | None = None
    timeout_s: Annotated[float, Field(gt=0, le=300)] = 30
    steps: list[dict | str] | None = None
    manifest: dict | None = None
    sealed_plan_manifest: dict | None = None
    cohort_lineage: str | None = None
    hypothesis_family: str | None = None


class DecisionRequest(Input):
    request_id: Identifier
    action: Literal["approve", "reject", "cancel"]
    bundle_sha256: str | None = None


def v3_router(d):
    router = APIRouter(prefix="/v15")
    runtime = d.v3_runtime

    @router.post("/vault/ingest", status_code=201)
    def ingest(body: Ingest):
        if sum(x is not None for x in (body.preset_id, body.content_text, body.source_path)) != 1:
            raise ValueError("Choose exactly one dataset source")
        if body.preset_id is not None:
            return d.vault.seed_demo_dataset(body.preset_id)
        if body.source_path is not None:
            path = d.config.authorize_ingest_path(body.source_path)
            return d.vault.ingest_path(path)
        return d.vault.ingest_bytes(body.content_text.encode(), body.filename)

    @router.get("/vault")
    def datasets():
        return {"datasets": d.vault.list()}

    @router.get("/registry/cards")
    def cards():
        return runtime.groups()

    @router.post("/branches/{branch_id}/runs", status_code=202)
    def start(branch_id: str, body: Start):
        try:
            return runtime.start(branch_id, body.model_dump(exclude_none=True))
        except (KeyError, TypeError) as exc:
            raise WorkspaceError(422, "Invalid step or manifest: "+str(exc)) from exc

    @router.get("/runs/{run_id}")
    def get(run_id: str):
        return runtime.get(run_id)

    @router.get("/runs/{run_id}/stream")
    async def stream(run_id: str, request: Request, after: int = 0, once: bool = False,
                     last_event_id: int | None = Header(None)):
        initial = await asyncio.to_thread(runtime.get, run_id)
        async def replay():
            cursor = max(0, after, last_event_id or 0)
            run = initial
            while True:
                for e in run["events"]:
                    if e["seq"] > cursor:
                        cursor = e["seq"]
                        yield f"id: {cursor}\nevent: run_event\ndata: {canonical_json(e).decode()}\n\n"
                if once or run["state"] not in ACTIVE or await request.is_disconnected():
                    break
                run = await asyncio.to_thread(runtime.wait_events, run_id, cursor)
                if len(run["events"]) <= cursor:
                    yield ": keep-alive\n\n"
        return StreamingResponse(replay(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})

    @router.post("/runs/{run_id}/decision")
    def decide(run_id: str, body: DecisionRequest):
        return runtime.decide(run_id, body.request_id, body.action, body.bundle_sha256)

    @router.post("/branches/{branch_id}/red-team")
    def audit(branch_id: str):
        return audit_branch_red_team(d, branch_id)

    @router.get("/exposure")
    def exposure(cohort_lineage: str, hypothesis_family: str):
        count = runtime.ledger.count(cohort_lineage, hypothesis_family)
        return {"count": count, "multiple_testing_warning": count >= 3}
    return router

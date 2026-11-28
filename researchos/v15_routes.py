"""HTTP surface for logical workspaces and their attachment store."""
import asyncio
import base64
import binascii

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .blobs import MAX_BLOB_BYTES
from .io_utils import canonical
from .workspace_db import Input, WorkspaceError


class BlobUpload(Input):
    filename: str
    content_type: str
    content_base64: str


async def _bounded_stream(request, limit):
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > limit:
            raise WorkspaceError(413, "Upload exceeds size limit")
        yield chunk


async def _upload(request):
    media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    # Bound chunked requests as well. Leave room for the transport envelope.
    overhead = 1024 * 1024
    if media == "application/json":
        encoded_limit = 4 * ((MAX_BLOB_BYTES + 2) // 3)
        raw = bytearray()
        async for chunk in _bounded_stream(request, encoded_limit + overhead):
            raw.extend(chunk)
        spec = BlobUpload.model_validate_json(raw)
        if len(spec.content_base64) > encoded_limit:
            raise WorkspaceError(413, "Blob exceeds 10 MiB")
        try:
            data = base64.b64decode(spec.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise WorkspaceError(422, "Invalid base64 attachment") from exc
        return data, spec.filename, spec.content_type
    if media == "multipart/form-data":
        stream = _bounded_stream(request, MAX_BLOB_BYTES + overhead)
        try:
            form = await MultiPartParser(request.headers, stream, max_files=1, max_fields=0).parse()
        except MultiPartException as exc:
            raise WorkspaceError(422, str(exc)) from exc
        try:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise WorkspaceError(422, "Expected a file part named file")
            return await file.read(MAX_BLOB_BYTES + 1), file.filename, file.content_type
        finally:
            await form.close()
    raise WorkspaceError(415, "Expected application/json or multipart/form-data")


def workspace_router(d):
    router = APIRouter(prefix="/v15")
    workspace = d.workspace

    @router.post("/projects", status_code=201)
    async def create_project(body: dict, idempotency_key: str | None = Header(None)):
        result, status = await d.read(lambda: workspace.create_project(body, idempotency_key, d.writer.commit))
        return JSONResponse(result, status_code=status)

    @router.get("/projects")
    def projects():
        return workspace.projects()

    @router.post("/projects/{project_id}/branches", status_code=201)
    async def create_branch(project_id: str, body: dict, idempotency_key: str | None = Header(None)):
        result, status = await d.read(lambda: workspace.create_branch(project_id, body, idempotency_key, d.writer.commit))
        return JSONResponse(result, status_code=status)

    @router.get("/branches/{branch_id}/snapshot")
    def snapshot(branch_id: str):
        return workspace.snapshot(branch_id, d.writer)

    @router.post("/branches/{branch_id}/commands")
    async def command(branch_id: str, body: dict, idempotency_key: str = Header()):
        return await d.writer.execute(workspace.command, branch_id, body, idempotency_key, d.writer)

    @router.get("/branches/{branch_id}/events")
    async def events(branch_id: str, request: Request, after: int = 0, once: bool = False):
        backlog = await asyncio.to_thread(workspace.events, branch_id, after)

        async def stream():
            batch, cursor = backlog, after
            while True:
                for event in batch:
                    cursor = event["seq"]
                    yield f"id: {cursor}\nevent: branch_event\ndata: {canonical(event).decode()}\n\n"
                if once or await request.is_disconnected():
                    break
                await asyncio.sleep(1)
                batch = await asyncio.to_thread(workspace.events, branch_id, cursor)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @router.post("/blobs", status_code=201)
    async def upload(request: Request):
        args = await _upload(request)
        return await asyncio.to_thread(d.blobs.put, *args)

    @router.get("/blobs/{sha256}")
    def download(sha256: str):
        data, media = d.blobs.get(sha256)
        chunk_size = 64 * 1024
        chunks = (data[start:start + chunk_size] for start in range(0, len(data), chunk_size))
        return StreamingResponse(chunks, media_type=media, headers={"Content-Length": str(len(data)),
                                 "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})

    return router

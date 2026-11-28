"""Official MCP tools. Import and discovery never initialize a production store."""
from contextlib import asynccontextmanager

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError as exc:
    if exc.name != "mcp.server.fastmcp":
        raise
    from mcp.server.mcpserver import MCPServer as FastMCP

from .daemon import ResearchDaemon


def create_mcp(daemon=None):
    shared = daemon

    @asynccontextmanager
    async def lifespan(server):
        nonlocal shared
        if daemon is not None:
            yield {}
            return
        shared = ResearchDaemon()
        try:
            await shared.runner.start()
            yield {}
        finally:
            await shared.shutdown()
            shared = None

    server = FastMCP("researchd", lifespan=lifespan)

    @server.tool()
    async def ros_l0_tree() -> str:
        """List the stable top-level context map."""
        return await shared.read(shared.context.get_l0_tree)

    @server.tool()
    async def ros_read_uri(uri: str, level: str = "L1", max_chars: int = 4000,
                           start_line: int = 1, end_line: int | None = None) -> dict:
        """Read an allowlisted overview or verified line slice."""
        return await shared.read(shared.context.read_uri, uri, level, max_chars, start_line, end_line)

    @server.tool()
    async def ros_search(q: str) -> list[dict]:
        """Search published evidence."""
        return await shared.read(shared.index.search, q)

    @server.tool()
    async def ros_blast_radius(upstream_id: str, new_hash: str | None = None) -> list[str]:
        """Preview dependent claims and artifacts."""
        return await shared.read(shared.index.blast_radius, upstream_id, new_hash)

    @server.tool()
    async def ros_replay_belief(claim_id: str, as_of_seq: int | None = None,
                                as_of_time: str | None = None, scope: dict | None = None) -> dict | None:
        """Replay a claim at a sequence or UTC instant, optionally within a cohort."""
        return await shared.read(shared.index.replay_belief, claim_id, as_of_seq, as_of_time, scope)

    @server.tool()
    async def ros_list_negative_vault() -> list[dict]:
        """List recorded vault outcomes, including registered positive results."""
        return await shared.read(shared.writer.records, "episodes/negative_vault")

    @server.tool()
    async def ros_submit_proposal(kind: str, payload: dict, markdown: str = "") -> dict:
        """Submit a structured draft with optional original notes."""
        return await shared.writer.execute(shared.writer.submit_proposal, kind, payload, markdown)

    @server.tool()
    async def ros_record_negative_result(payload: dict, markdown: str = "") -> dict:
        """Submit a negative or null outcome for review."""
        if payload.get("outcome") not in {"negative", "null"}:
            raise ValueError("Expected a negative or null outcome")
        return await shared.writer.execute(shared.writer.submit_proposal, "negative_result", payload, markdown)

    return server


mcp = create_mcp()

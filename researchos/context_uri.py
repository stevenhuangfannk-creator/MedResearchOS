"""Read-only, allowlisted progressive context views."""
import json
from urllib.parse import quote, unquote, urlsplit

from .config import PathViolation, guarded_path
from .io_utils import canonical, digest

HUBS = ("D1_oral-data-management-center", "M1_sc-qc-foundation-hub", "M2_sc-trajectory-fate-hub",
        "M3_spatial-ccc-niche-hub", "M4_sc-grn-virtual-cell-hub", "R0_Frontier-Radar", "W1_WetLab-Methods-Atlas")
LITERATURE = ("00_Local_Literature/Radar_Inbox", "00_Local_Literature/Reviews")
OS_ZONES = ("beliefs", "episodes", "skills", "sources", "work")


class ContextRouter:
    def __init__(self, config, writer, index):
        self.config, self.writer, self.index = config, writer, index

    def _entries(self, scope):
        if scope == "os":
            withdrawn = self.writer.withdrawn()
            for path in self.writer.files.copy():
                _, zone, rel = path.split("/", 2)
                if zone in OS_ZONES and not rel.endswith(".gitkeep") and path not in withdrawn:
                    yield zone + "/" + rel
            return
        root = self.config.knowledge_hub_dir if scope == "knowledge" else self.config.cortex_dir
        if not root.exists():
            return
        def children(folder):
            try:
                base = guarded_path(folder, root)
                if base.is_dir():
                    for item in base.iterdir():
                        if not item.name.startswith("."):
                            try:
                                yield guarded_path(item, root)
                            except PathViolation:
                                continue
            except PathViolation:
                return
        if scope == "knowledge":
            candidates = [root / "00_HOME_总导航.md", *(root / h / "README.md" for h in HUBS)]
            folders = [root / p for p in LITERATURE]
            while folders:
                for item in children(folders.pop()):
                    if item.is_dir():
                        folders.append(item)
                    elif item.suffix.lower() in (".md", ".txt"):
                        yield item.relative_to(root).as_posix()
        else:
            candidates = [root / "README.md"]
            for folder, name in (("brains", "README.md"), ("skills", "SKILL.md")):
                candidates.extend(p / name for p in children(root / folder) if p.is_dir())
        for item in candidates:
            try:
                if guarded_path(item, root).is_file():
                    yield item.relative_to(root).as_posix()
            except PathViolation:
                continue

    def get_l0_tree(self):
        roots = {"ros://os/" + z + "/" for z in OS_ZONES}
        # Keep the top-level map stable when new evidence and inbox files arrive.
        roots.update("ros://knowledge/" + p for p in ("00_HOME_总导航.md", *(h + "/README.md" for h in HUBS),
                                                      *(p + "/" for p in LITERATURE)))
        roots.update("ros://cortex/" + p for p in ("README.md", "brains/", "skills/"))
        # Include sorted leaf URIs within a fixed UTF-8 budget.
        leaves = sorted({"ros://cortex/" + p for p in self._entries("cortex")}
                        | {"ros://os/" + p for p in self._entries("os")})
        budget = 4400 - sum(len(s.encode("utf-8")) + 1 for s in roots)
        for uri in leaves:
            cost = len(uri.encode("utf-8")) + 1
            if uri not in roots and cost <= budget:
                roots.add(uri)
                budget -= cost
        return "\n".join(sorted(roots))

    def _is_file(self, scope, path):
        if scope == "os":
            rel = "accepted/" + path
            return (path.split("/")[0] in OS_ZONES and rel in self.writer.files
                    and rel not in self.writer.withdrawn())
        parts = path.split("/")
        if scope == "cortex":
            allowed = (path == "README.md" or len(parts) == 3 and
                       (parts[0], parts[-1]) in {("brains","README.md"), ("skills","SKILL.md")})
            root = self.config.cortex_dir
        else:
            allowed = (path == "00_HOME_总导航.md" or len(parts) == 2 and parts[0] in HUBS and parts[1] == "README.md"
                       or path.lower().endswith((".md", ".txt")) and any(path.startswith(p + "/") for p in LITERATURE))
            root = self.config.knowledge_hub_dir
        return allowed and guarded_path(root / path, root).is_file()

    def read_uri(self, uri, level="L1", max_chars=4000, start_line=1, end_line=None):
        u = urlsplit(uri)
        scope = u.netloc
        if u.scheme != "ros" or scope not in ("os", "knowledge", "cortex") or u.query or u.fragment:
            raise ValueError("Expected ros://{os,knowledge,cortex}/path")
        raw = unquote(u.path.removeprefix("/")).rstrip("/")
        if any(x in raw for x in ("\\", ":", "\0")) or raw.startswith("/") or any(
            p.startswith(".") or not p for p in raw.split("/") if raw
        ):
            raise PathViolation("Invalid context path")
        if level not in ("L0", "L1", "L2") or not 1 <= max_chars <= 65536 or start_line < 1 or (
            end_line is not None and end_line < start_line
        ):
            raise ValueError("Invalid context slice")
        if not self._is_file(scope, raw):
            if level == "L2":
                raise FileNotFoundError(uri)
            prefix = raw + "/" if raw else ""
            children = sorted({p[len(prefix):].split("/")[0] for p in self._entries(scope) if p.startswith(prefix)})
            if raw and not children and f"ros://{scope}/{raw}/" not in self.get_l0_tree().splitlines():
                raise FileNotFoundError(uri)
            return dict(uri=uri, level=level, text=(uri if level == "L0" else "\n".join(children))[:max_chars])
        if level == "L0":
            return dict(uri=uri, level=level, text=uri[:max_chars])
        if scope == "os":
            data = self.writer.files["accepted/" + raw]
        else:
            root = self.config.cortex_dir if scope == "cortex" else self.config.knowledge_hub_dir
            data = guarded_path(root / raw, root).read_bytes()
        fingerprint = digest(data)
        pointers = [r for r in self.writer.records("sources") if scope == "knowledge" and r.get("rel_path") == raw
                    and f"accepted/sources/{r['source_id']}.json" not in self.writer.withdrawn()]
        mismatched = sorted(r["source_id"] for r in pointers if r["sha256"] != fingerprint)
        result = dict(uri=uri, level=level, sha256=fingerprint, stale=bool(mismatched), stale_sources=mismatched)
        if level == "L2":
            lines = data.decode("utf-8").splitlines(keepends=True)
            selected = "".join(lines[start_line - 1:end_line])
            return dict(result, start_line=start_line, end_line=min(len(lines), end_line or len(lines)),
                        truncated=len(selected) > max_chars, text=selected[:max_chars])
        node = f"ros://{scope}/" + quote(raw, safe="/")
        with self.index.connection() as db:
            cached = db.execute("SELECT text FROM summary_cache WHERE node_id=? AND level='L1' "
                                "AND input_tree_hash=? AND generator_version='1'", (node, fingerprint)).fetchone()
            if cached:
                overview = json.loads(cached[0])
            else:
                lines = data.decode("utf-8-sig").splitlines()
                front, body = [], lines
                if lines[:1] == ["---"] and "---" in lines[1:81]:
                    end = lines.index("---", 1)
                    front, body = lines[1:end], lines[end+1:]
                overview = dict(frontmatter="\n".join(front)[:800],
                                headings=[s[:160] for s in body if s.startswith("#")][:24],
                                summary=next((s.strip()[:320] for s in body if s.strip() and not s.startswith("#")), ""))
                db.execute("INSERT OR REPLACE INTO summary_cache VALUES(?,'L1',?,'1',?)",
                           (node, fingerprint, canonical(overview).decode()))
        text = "\n".join(filter(None, [overview["frontmatter"], *overview["headings"], overview["summary"]]))
        return dict(result, text=text[:max_chars])

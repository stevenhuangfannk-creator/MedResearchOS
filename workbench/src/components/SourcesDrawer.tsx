import { useMemo, useState } from "react";
import { BookOpen, FolderLock, HardDrive, Search, X } from "lucide-react";
import { SourceEntry } from "../types/v15";

interface Props {
  open: boolean;
  onClose: () => void;
  sources: SourceEntry[];
  onCiteLocator: (source: SourceEntry) => void;
}

const ZONE_LABELS: Record<SourceEntry["zone"], { label: string; badge: string }> = {
  project: { label: "当前课题数据与结果（只读引用）", badge: "PROJECT RO" },
  cortex: { label: "Skills 只读能力库 (mounts/skills)", badge: "SKILLS RO" },
  knowledge: { label: "Corpus 专题知识库 (mounts/corpus)", badge: "CORPUS RO" },
  os: { label: "MedResearchOS accepted/ 证据区", badge: "OS LEDGER" },
};

export function SourcesDrawer({ open, onClose, sources, onCiteLocator }: Props) {
  const [query, setQuery] = useState("");
  const [zone, setZone] = useState<SourceEntry["zone"] | "all">("all");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sources.filter((item) => {
      if (zone !== "all" && item.zone !== zone) return false;
      if (!q) return true;
      return (
        item.title.toLowerCase().includes(q) ||
        item.uri.toLowerCase().includes(q) ||
        item.locator.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q)
      );
    });
  }, [sources, query, zone]);

  if (!open) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="引用来源检索">
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div className="drawer-title-group">
            <BookOpen size={17} />
            <h2>统一引用来源检索（ros:// 只读入口）</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="关闭抽屉">
            <X size={16} />
          </button>
        </div>

        <p className="drawer-note">
          <FolderLock size={14} />
          <span>
            不把外部只读知识库与能力模块全树塞进左侧栏；在此按需秒搜并插入精确 <code className="mono">locator</code> 或 <code className="mono">SHA-256</code> 引用。
          </span>
        </p>

        <div className="drawer-search-bar">
          <Search size={15} className="search-icon" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索 Col11a2、0302、omics-brain、M1_sc-qc 或 locator…"
            autoFocus
          />
        </div>

        <div className="filter-pills">
          {(["all", "project", "cortex", "knowledge", "os"] as const).map((z) => (
            <button
              key={z}
              type="button"
              className={`pill-btn ${zone === z ? "active" : ""}`}
              onClick={() => setZone(z)}
            >
              {z === "all" ? "全部来源" : z.toUpperCase()}
            </button>
          ))}
        </div>

        <div className="drawer-list">
          {filtered.length === 0 ? (
            <div className="empty-inline">未匹配到包含 “{query}” 的只读引用条目。</div>
          ) : (
            filtered.map((item) => (
              <div key={item.id} className="source-card">
                <div className="source-card-top">
                  <span className="source-zone-tag">
                    <HardDrive size={11} />
                    {ZONE_LABELS[item.zone].badge}
                  </span>
                  <button
                    type="button"
                    className="btn-subtle btn-sm"
                    onClick={() => {
                      onCiteLocator(item);
                      onClose();
                    }}
                  >
                    引用到当前输入
                  </button>
                </div>
                <div className="source-title">{item.title}</div>
                <div className="source-uri mono">{item.uri}</div>
                <div className="source-summary">{item.summary}</div>
                <div className="source-meta mono">
                  <span>locator: {item.locator}</span>
                  {item.sha256 && <span>sha256: {item.sha256.slice(0, 12)}…</span>}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

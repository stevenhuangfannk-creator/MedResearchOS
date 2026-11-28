# 03 · MedResearchOS v1.5 Workspace API Contract (Frozen)

Version: `1.5.0-v0.1` · Companion layer above `researchd` v1.0 SSOT (`accepted/`).

## 1. Architectural Invariants

1. **Zero Second Truth**: `workspace.sqlite` stores process state (`projects`, logical `branches`, append-only `branch_events`, `artifacts`, `claim_refs`, `wet_breakpoints`, `qc_assessments`, `contradictions`, `proposal_links`, `blobs`, `idempotency_records`). Only `./data_store/repo/accepted/` holds accepted scientific records via v1.0 `CoreWriter`.
2. **Logical Branches != Git Branches**: Creating or switching a v1.5 branch **never** runs `git checkout`, `git branch`, or `git worktree`. Branches track `forked_from_seq` and `pinned_ledger_commit`.
3. **Three Separate Axes**:
   - `run_outcome`: `"completed" | "aborted"`
   - `tech_qc`: `"pass" | "fail" | "inconclusive"`
   - `bio_judgment`: `"supports" | "refutes" | "uninterpretable"`
   - **Hard Rule**: Whenever `tech_qc != "pass"`, `bio_judgment` MUST be `"uninterpretable"` (`422` otherwise), and `prepare_proposal(kind="negative_result")` is rejected (`422`).
4. **Immutable Snapshot & Cross-Store Reconciliation**:
   - `prepare_proposal` freezes `snapshot_digest` and `pinned_base_commit` before writing a `PENDING_SUBMIT` intent row in `workspace.sqlite`, then invokes v1 `submit_proposal`.
   - If interrupted before finalization, `PENDING_SUBMIT` transitions on recovery/inspection to `RECONCILE_REQUIRED` and is resolved manually via `reconcile_proposal` (`attach` or `cancel`) — **never** auto-resubmitting a duplicate v1 draft.
5. **Pinned Cross-Project References**: `claim_refs` pins `(claim_id, pinned_rev_id)` and checks `IndexDB.replay_belief(claim_id, scope=pinned_scope)` to surface `upstream_changed` + `latest_rev_id` without mutating the pin until `adopt_claim_update`.

## 2. Storage Configuration (`ResearchOSConfig`)

- `workspace_db_path`: defaults to `data_dir / "workspace.sqlite"` (env `RESEARCHOS_WORKSPACE_DB_PATH`), WAL mode + foreign keys ON.
- `blobs_dir`: defaults to `data_dir / "blobs"` (env `RESEARCHOS_BLOBS_DIR`), verified against `assert_safe_write_path` and disjoint from `repo_dir`, `db_path`, `worktrees_dir`, `cortex_dir` (`mounts/skills`), `knowledge_hub_dir` (`mounts/corpus`).

## 3. Frozen HTTP Endpoints

### 3.1 `POST /v15/projects` & `GET /v15/projects`
- `POST` optional header `Idempotency-Key`.
- Request JSON:
  ```json
  {
    "project_id": "optional_ident",
    "title": "Demo 1: Early Bone Healing",
    "entry_hint": "sc_scrna_dual_track",
    "description": "..."
  }
  ```
- Response (`201`, or `200` on idempotent replay):
  `{ "project": { ... }, "default_branch": { "branch_id", "project_id", "title": "main", "parent_branch_id": null, "forked_from_seq": 0, "pinned_ledger_commit": "<v1 HEAD>", "seq": 0, ... } }`
- `GET /v15/projects` returns `{ "projects": [ { ...project, "branches": [...] } ] }`.

### 3.2 `POST /v15/projects/{project_id}/branches`
- Optional header `Idempotency-Key`.
- Request JSON:
  ```json
  {
    "branch_id": "optional_ident",
    "title": "Track II Provisional Matrix",
    "parent_branch_id": "br_main",
    "forked_from_seq": 2,
    "pinned_ledger_commit": "optional_40_hex"
  }
  ```
- Defaults `pinned_ledger_commit` to parent branch's `pinned_ledger_commit` (or current v1 `HEAD` if no parent).
- Rejects `forked_from_seq < 0` or `forked_from_seq > parent.seq` (`422`), missing project/parent (`404`).
- Response (`201`): `{ "branch": { ... } }`.

### 3.3 `GET /v15/branches/{branch_id}/snapshot`
- Returns `404` if branch missing.
- Response (`200`):
  ```json
  {
    "project": { "project_id", "title", "entry_hint", "description", "created_at" },
    "branch": { "branch_id", "project_id", "title", "parent_branch_id", "forked_from_seq", "pinned_ledger_commit", "seq", "created_at", "updated_at" },
    "seq": 0,
    "pinned_ledger_commit": "<sha>",
    "current_ledger_head": "<sha>",
    "ledger_drifted": false,
    "events": [ { "branch_id", "seq", "command_type", "payload", "created_at", "idempotency_key" } ],
    "artifacts": [ { "artifact_id", "parent_artifact_id", "title", "kind", "blob_sha256", "content_text", "table_data", "provenance", "created_seq", "created_at" } ],
    "claim_refs": [ { "ref_id", "claim_id", "pinned_rev_id", "latest_rev_id", "upstream_changed", "pinned_statement", "pinned_status", "pinned_scope", "pinned_seq", "adopted_seq" } ],
    "wet_breakpoints": [ { "breakpoint_id", "question", "expected_readout", "qc_criteria", "sample_aliases", "status", "readout", "opened_seq", "closed_seq" } ],
    "qc_assessments": [ { "qc_id", "target_ref", "run_outcome", "tech_qc", "bio_judgment", "notes", "seq", "created_at" } ],
    "contradictions": [ { "contradiction_id", "title", "worker_claim", "reviewer_objection", "evidence_locators", "status", "seq", "created_at" } ],
    "proposal_links": [ { "link_id", "kind", "status", "v1_proposal_id", "v1_status", "snapshot_digest", "pinned_base_commit", "base_drifted", "target_artifact_id", "source_qc_assessment_id", "error_detail", "created_seq", "updated_at" } ],
    "handoff_bundle": {
      "branch_id": "...",
      "as_of_seq": 0,
      "pinned_ledger_commit": "...",
      "pinned_claims": [],
      "source_locators": [],
      "scopes": [],
      "open_contradictions": [],
      "failed_or_inconclusive_attempts": [],
      "open_wet_breakpoints": []
    }
  }
  ```

### 3.4 `POST /v15/branches/{branch_id}/commands`
- Requires header `Idempotency-Key` (`422` if absent/empty; replay with identical `{command_type, expected_seq, payload}` returns original `200` response; same key with different body returns `409`).
- Request JSON: `{ "command_type": "...", "expected_seq": 0, "payload": { ... } }`.
- Optimistic CAS: returns `409` if `expected_seq != branch.seq`.
- Allowed `command_type` payloads:
  - `add_note`: `{ "text": str, "source_locators"?: list[str] }`
  - `attach_artifact`: `{ "artifact_id"?: str, "parent_artifact_id"?: str|null, "title": str, "kind": "table"|"figure"|"draft"|"code"|"notebook", "blob_sha256"?: str|null, "content_text"?: str|null, "table_data"?: dict|list|null, "provenance"?: dict }`
  - `open_wet_breakpoint`: `{ "breakpoint_id"?: str, "question": str, "expected_readout": str, "qc_criteria": list[str], "sample_aliases": list[str] }`
  - `record_readout`: `{ "breakpoint_id": str, "summary": str, "blob_sha256"?: str|null, "raw_values"?: dict }`
  - `record_qc_assessment`: `{ "qc_id"?: str, "target_ref": str, "run_outcome": "completed"|"aborted", "tech_qc": "pass"|"fail"|"inconclusive", "bio_judgment": "supports"|"refutes"|"uninterpretable", "notes"?: str }`
  - `record_contradiction`: `{ "contradiction_id"?: str, "title": str, "worker_claim": str, "reviewer_objection": str, "evidence_locators": list[str], "status"?: "open"|"resolved" }`
  - `pin_claim_ref`: `{ "claim_id": str, "rev_id": str }`
  - `adopt_claim_update`: `{ "claim_id": str, "new_rev_id": str }`
  - `prepare_proposal`: `{ "kind": str, "payload": dict, "markdown"?: str, "target_artifact_id"?: str|null, "source_qc_assessment_id"?: str|null }`
  - `reconcile_proposal`: `{ "link_id": str, "action": "attach"|"cancel", "v1_proposal_id"?: str }`
- Response (`200`): `{ "branch_id", "seq", "event": {...}, "result": {...}, "snapshot": {...} }`.

### 3.5 `GET /v15/branches/{branch_id}/events`
- Query params: `after: int = 0`, `once: bool = false`.
- Streams `text/event-stream` (`Cache-Control: no-cache`).
- Emits every persisted event for `branch_id` with `seq > after` ordered by `seq ASC`:
  ```
  id: <seq>
  event: branch_event
  data: <canonical JSON of event>

  ```
- When `once=true`, closes immediately after emitting all backlog events `seq > after`.

### 3.6 `POST /v15/blobs` & `GET /v15/blobs/{sha256}`
- `POST /v15/blobs`: accepts `multipart/form-data` (`file`) OR `application/json` (`{"filename": str, "content_type": str, "content_base64": str}`).
- Enforces max size `10 * 1024 * 1024` bytes (`413` if exceeded) and allowlisted MIME types (`text/plain`, `text/markdown`, `text/csv`, `application/json`, `application/pdf`, `image/png`, `image/jpeg`, `image/webp`, `image/svg+xml`; `415` otherwise).
- Writes atomically to `blobs_dir/<sha256>` via `write_bytes(..., durable=True)`.
- Returns `201`: `{ "sha256", "size_bytes", "content_type", "filename", "created_at" }`.
- `GET /v15/blobs/{sha256}`: verifies `sha256` format & file integrity before streaming bytes with stored `content_type`.

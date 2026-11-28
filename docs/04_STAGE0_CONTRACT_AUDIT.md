# 04 · Stage 0 · v1.0 核心契约审计报告

审计基线对应 v1.0 核心账本冻结边界。下文的 `HEAD` 指 `researchd` 管理的账本仓库。入口矩阵逐项对应源码。五项边界测试通过 `tests/conftest.py` 的 `tmp_path` 配置将账本、SQLite 索引与引用目录定位在临时目录中。

## 1 · HEAD & `base_commit` Mutation Boundaries

每次成功发布都以当前基线为唯一父提交，追加一张带 `base_commit` 和 `accepted_seq` 的发布回执。Git 在同一 `update-ref --stdin` 事务中将 detached `HEAD` 与 `refs/researchos/hwm` 从预期旧值推进到同一新值。提交后写回 `control/hwm.json`，序号加一。[发布事务与水位检查](../researchos/store.py#L272)

| CoreWriter 操作 | HTTP 入口 | MCP 工具 | 成功调用对 HEAD 的影响 |
| :--- | :--- | :--- | :--- |
| `submit_proposal` | `POST /proposals` | `ros_submit_proposal`、`ros_record_negative_result` | 保持。写入 `control/drafts`。后一个工具限定 `negative/null`，提交 `negative_result` 草稿。 |
| `record_l1_check` | `POST /proposals/{pid}/l1-check` | — | 保持。检查预期输出并写入 L1 摘要，草稿转为 `L1_CHECKED`。 |
| `record_red_review` | `POST /proposals/{pid}/red-review` | — | 保持。保存评审，草稿转为 `REVIEWED` 或 `REJECTED`。 |
| `issue_l3_approval` | `POST /proposals/{pid}/approve` | — | 保持。检查草稿基线，写入 token，草稿转为 `APPROVED`。 |
| `apply_proposal` | `POST /proposals/{pid}/apply` | — | 首次有效 apply 推进一次，动作为 `apply`。已有同一 pid 的 apply 回执时返回原回执。 |
| `revert_apply` | `POST /proposals/{pid}/revert` | — | 首次有效撤回推进一次，动作为 `revert`。追加补偿修订或撤回记录。携有效理由重试时返回原 revert 回执。 |
| `pre_register_run` | — | — | 推进，动作为 `preregister`。计划进入 `accepted/work/preregistrations/`。 |
| `record_run_receipt` | — | — | 推进，动作为 `record_run`。写入 episode，负结果、零结果及所有验证性运行另存入 negative vault。方法返回运行记录。 |
| `register_source_pointer` | — | — | 推进，动作为 `register_source`。写入 `accepted/sources/`，方法返回指针。 |
| `mark_stale` | `POST /blast-radius` | — | 依赖遍历得到非空集合时推进，动作为 `invalidate`。结果为空时返回 `[]`，保持 HEAD。 |

表中横线表示没有直接映射的入口。HTTP 的 approve 与 revert 均检查人工 L3 凭据。MCP 的同名 blast-radius 功能直接调用索引查询。[HTTP 路由](../researchos/server.py#L74) · [MCP 工具](../researchos/mcp_server.py#L33) · [CoreWriter 发布与控制方法](../researchos/store.py#L348)

| 其余 HTTP / MCP 入口 | 实现与 HEAD 影响 |
| :--- | :--- |
| `GET /health`、`GET /events` | 读取当前提交，事件接口同时读取任务。保持。 |
| `GET /l0-tree`、`ros_l0_tree`、`GET /uri`、`ros_read_uri` | 读取上下文。L1 内容读取可以填充 SQLite 摘要缓存。保持。 |
| `GET /search`、`ros_search`、`GET /claims/{claim_id}`、`GET /claims/{claim_id}/replay`、`ros_replay_belief` | 查询索引或回放 claim。保持。 |
| `ros_blast_radius`、`ros_list_negative_vault` | 分别查询依赖索引和已发布记录。即使找到受影响节点也保持。 |
| `GET /tasks`、`POST /tasks/recover` | 前者读索引，后者可改任务日志、恢复文件与 SQLite 投影。两者均保持。 |

**待用 token 在发布时失效。** L3 token 绑定 `proposal_id`、`proposal_digest`、`base_commit`。apply 校验绑定、到期时间、评审，以及双引用、检查点序号、提交数和 HEAD reflog 指纹。任何一次发布都会使旧基线上的待用 token 失效，包括无关运行的预注册或另一条依赖的失效标记。草稿在后续 apply 检查旧 token 时才标记为 `STALE`，并抛出 `StaleBaseError`。[L3 签发和 apply](../researchos/store.py#L486)

## 2 · Detached-HEAD Pinned Commit Durability

`snapshot(repo, old_commit)` 用 `git ls-tree -rz <old_commit> -- accepted` 列出该提交的普通文件，再用一次 `git cat-file --batch` 按对象 ID 取回原始字节，返回路径到字节的映射。范围仅含该提交中的 `accepted/`，可直接在当前仓库读取，无需 checkout 或新增 worktree。[snapshot 实现](../researchos/io_utils.py#L118)

## 3 · Submission vs Apply Idempotency

| 相同输入的重试 | 观察结果 |
| :--- | :--- |
| `submit_proposal(kind, payload, markdown)` | 每次以 `uuid4().hex` 生成 pid。同一基线连续提交相同内容，得到相同摘要、不同 UUID 和两份独立的 `DRAFT`。 |
| `apply_proposal(pid)` | 先查已接受回执中的 `action == "apply"` 与同一 pid。首次发布后重试，返回整张相同回执，序号与 HEAD 均保持，账本只有一次 apply。 |

**v1.5 设计依据。** 客户端为同一逻辑请求复用 `Idempotency-Key`。适配层先在 `workspace.sqlite` 唯一登记键、请求指纹和 `PENDING_SUBMIT`，再调用 v1，成功后关联返回的 pid。若进程在写出草稿之后、SQLite 保存 pid 之前中断，恢复状态置为 `RECONCILE_REQUIRED` 由人工对账（`attach` 或 `cancel`），避免静默重复提交。

## 4 · v1 `/events` vs v1.5 `/v15/branches/{branch_id}/events`

v1 的 `/events` 仅轮询全局提交与任务状态，不消费 `after` 或 `Last-Event-ID`。因此 v1.5 增加了按逻辑分支持久化的有序事件流 `/v15/branches/{branch_id}/events?after={seq}`，严格发送 `seq > after` 的持久化事件。

## 5 · Schema Strictness (`additionalProperties: false`)

四个 schema 的顶层对象均封闭，校验采用 JSON Schema Draft 2020-12 与 `FormatChecker`。

| 对象 | 核心字段与封闭约束 |
| :--- | :--- |
| [proposal](../schemas/proposal.schema.json) | 七项全必填：`proposal_id`、`kind`、`payload`、`markdown`、`base_commit`、`proposal_digest`、`status`。 |
| [claim_card](../schemas/claim_card.schema.json) | 九项全必填；嵌套 `scope`（`species/disease/modality/cohort`）与 `evidence[]` 均封闭 (`additionalProperties: false`)。 |
| [approval_token](../schemas/approval_token.schema.json) | 五项全必填：`proposal_id`、`proposal_digest`、`base_commit`、`expires_at`、`approver`。 |
| [run_receipt](../schemas/run_receipt.schema.json) | 九项基础必填；`mode == "confirmatory"` 时额外必填 `hypothesis_id`、`pre_registered_threshold`、`covariates`。 |

## 6 · 可复现验证命令

```powershell
python -X utf8 -m pytest tests/test_v1_contract_boundaries.py -v
```

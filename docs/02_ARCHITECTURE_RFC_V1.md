# 02 · MedResearchOS RFC v1 · 本地研究状态与执行协议

本规范冻结 v1.0 的持久化边界、审批条件、上下文协议和故障语义。单机部署，一个数据目录同时只运行一个写服务。

## 库的职责与发布单位

| 挂载 / 目录 | 角色 | 留存内容 |
| :--- | :--- | :--- |
| `./mounts/skills`（可通过 `RESEARCHOS_CORTEX_DIR` 指定） | 只读能力库 | 方法、领域分析技能、工具入口 |
| `./mounts/corpus`（可通过 `RESEARCHOS_KNOWLEDGE_HUB_DIR` 指定） | 只读文献与语料库 | 原文、索引、证据定位 |
| `./data_store`（可通过 `RESEARCHOS_DATA_DIR` 指定） | 研究活动状态与账本 | 提案、判断、指纹、审查记录、运行收据 |

`data_store/repo/` 是专用 Git 仓库。`accepted/` 下的 `work/`、`episodes/`、`episodes/negative_vault/`、`beliefs/`、`skills/`、`sources/`、`receipts/` 保存追加式记录。`control/` 下的 `drafts/`、`reviews/`、`approvals/`、`inflight/` 保存原子替换的本机控制日志。控制操作不移动发布 HEAD。发布收据将审批依据随证据一起冻结。源指针只保存 URI、相对路径、散列与定位。外部 URI 只登记，不联网抓取。

## `researchd` 与写入协议

一个 asyncio 进程同时提供 FastAPI、SSE 和 MCP。HTTP 与 MCP 共用一套 `CoreWriter` 写队列、异步锁和线程内可重入锁。工作协程池在独立沙盒执行耗时任务。SQLite 使用 WAL，读者可以在同一事务快照中检索。服务之间无 IPC。

Zero-YAML-Tax 流程允许直接把自然语言笔记放入 Markdown 字段，结合结构化字段或运行收据生成 Draft。L1 校验类型、标识、作用域和证据结构。Red-Team 给出通过或驳回及理由。人工 L3 凭单独的本机凭据签发四元绑定 `(proposal_id, proposal_digest, base_commit, expires_at)`，另记 `approver`。工作节点和 MCP 无签发入口。提交后改变 `kind`、`payload` 或 `Markdown` 均使摘要失效。

专用账本的 HEAD 始终保持 detached。`control/hwm.json` 记录发布提交、接受序号、可达提交数和本工作树 HEAD reflog 的顺序摘要。新库在初始提交后分离 HEAD 并删除临时分支。其他工作树可删除或重建自己的分支，发布连续性由独立的 HEAD 日志和 `refs/researchos/hwm` 共同维护。账本启用 `core.logAllRefUpdates=always`，并保留可达与不可达提交的 reflog 项。

发布时先核对落盘提案、审查记录和授权，再用隔离 Git index 构造候选提交。引用事务在 prepare 前确认 HEAD 已分离。取得 `HEAD.lock` 与水位引用锁后，再次确认 HEAD 仍处于 detached 状态，并核对 reflog 代际、基线和授权期限，随后原子推进两个引用。迁移旧水位时先按原格式核实历史，作废尚未使用的 L3 授权，再分离 HEAD 并记录新水位。迁移完成后，重新挂接分支会使发布被拒绝。

若进程在引用提交后、JSON 水位写入前中断，重启按父提交、发布收据、序号和 reflog 核对这一步，再补齐水位与检出文件。撤销追加补偿版本和收据。相同提案重试可由收据识别。

## 研究证据与时间

认识阶梯采用 `hypothesis → observation → validated_finding → refuted_or_scoped_out`。允许证据充足时跳级，也允许在限定范围内推翻既有结论。每个版本带 `species`、`disease`、`modality`、`cohort`。`recorded_at` 使用 UTC，`accepted_seq` 为发布顺序，`supersedes` 指向上一版本。不同 cohort 可从共同祖先分支。历史查询按序号或时间取当时的版本，可进一步限定 scope。

Epistemic Makefile 将参数、数据散列和上游结果连接至图件及主张。变更事件沿有向图传播 `STALE_EVIDENCE`，记录受影响对象和原因，环只遍历一次。只读查询可预览影响范围。索引可由指定 Git HEAD 的 `accepted/` 对象重建，工作区未发布的修改不参与。

`IndexDB.blast_radius` 只读遍历依赖图，目标低于 1 秒。`POST /blast-radius` 通过唯一的发布入口 `CoreWriter.mark_stale` 写入变更、受影响对象和 Git 收据。私有投影方法 `IndexDB._propagate_stale` 只使用已发布记录中的对象、原因、接受序号和时间更新 SQLite。重建后保留原有失效原因与记录时间。

探索性检验按 `(dataset_id, claim_id)` 计数，第 3 次起显示重复检验黄牌。确证性检验先登记假设、阈值与协变量，再关联结局。每个结局都进入 `episodes/`。`negative_vault/` 收录全部确证性结局，包括阳性，以及所有阴性和无效应结局，避免只挑阳性报告。

## `ros://` 上下文协议

- **L0**：以稳定排序输出可用入口，按字符与 UTF-8 长度限制前缀预算。
- **L1**：按内容散列及生成器版本缓存结构化提要。
- **L2**：返回同一字节快照的行片段和 SHA-256，发现登记指纹变化即标记 stale。
- `os` 仅开放指定 `accepted/` 分区；`knowledge` 仅开放总导航、专题库 README 与本地 Inbox/Reviews 文本；`cortex`（Skills 只读挂载）仅开放根 README、`brains/*/README.md`、`skills/*/SKILL.md`。目录链接、二进制与隐藏目录均跳过。

## Windows 执行与恢复

外调前先将 `INFLIGHT`、任务标识、`attempt_epoch`、提示词散列、幂等键、沙盒目录及开始时间持久化到 `control/inflight/`。每次租约独占 `worktrees/<task_id>_e<epoch>/`。完成回传需匹配当前租约和请求绑定。状态流转：`Submitted → Leased → ArtifactReady → Reviewed → QCDecided`，另有 `Failed`、`Rejected` 和 `OUTCOME_UNKNOWN`。恢复先使旧租约失效；匹配的完成收据可直接收获，无收据或收据损坏则休眠，由人工决定后续尝试。

子进程在 Windows Job Object 中启用 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`。宿主禁止嵌套时退回直接终止子进程。外调前后对只读技能仓执行禁用可选索引写入的 `git status --porcelain`，脏仓或检查失败均熔断。重解析点、设备名、路径穿越和跨根写入在文件边界拒绝。

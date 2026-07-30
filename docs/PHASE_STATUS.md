# 阶段状态

## 当前阶段：Phase 3 已实现

### 已完成

- Phase 1：严格 TSV、文本 Ktype、标准化、聚类、JSONL 契约和固定表头导出。
- Phase 2：SQLite 三层缓存、稳定签名与 ID、锁定事实、冲突回滚和来源统计。
- `run-batch` 单命令批次编排。
- 每次运行唯一 `run_id`，并持久化到 `batch_runs`。
- 每批次运行锁、PID/主机检查、心跳更新和陈旧锁安全恢复。
- `PREPARED`、`APPLIED`、`BUILT`、`VALIDATED`、`EXPORTED` 检查点。
- 缺研究结果时进入 `WAITING_RESEARCH`；存在 PENDING 时进入 `PENDING_REVIEW`。
- 从任意已落盘检查点重跑时通过幂等操作安全恢复。
- 研究结果写库前和累计合并前创建一致的 SQLite 在线备份。
- 有限 PENDING 重试、失败阶段白名单、最大次数和指数退避元数据。
- `PENDING=0` 后只执行机械校验、导出和可选合并，不重新研究精确缓存。
- 累计映射/尺寸快照合并、内容冲突检测和旧快照保护。
- `status.json`、`metrics.json`、`validation_report.json`、`audit_report.json`、
  `research_events.jsonl` 和 `run.log`。
- PowerShell 单命令启动与数据库备份脚本。

## Phase 3 验收证据

- 单命令可准备新批次，也可恢复已有批次。
- 活动锁不会被第二个运行删除；过期且不可达的锁可恢复。
- 中断于 APPLIED 后重跑可完成，尺寸组和映射不重复。
- 已完成批次重跑返回 `ALREADY_COMPLETE`，不重复构建或合并。
- 映射严格 10 列，尺寸严格 6 列；引用完整且无孤立尺寸组。
- 精确缓存命中产生零研究项。
- READY 映射均引用一个锁定尺寸组，宽度口径来自
  `WITHOUT_MIRRORS` 契约。
- 合并冲突停止操作并保留旧累计快照。
- 可重试 PENDING 达到上限后保留，不进行无限重试。

## 当前限制

- 项目不会自行绕过登录、验证码、robots 或访问控制。
- 网页、PDF 和浏览器研究仍由 Codex/研究人员完成并写入 JSONL；
  `run-batch` 负责本地可靠编排，不伪造外部事实。
- 跨机器共享工作目录时，陈旧锁主要依据心跳超时；无法远程检查另一主机的 PID。
- 两张累计 TSV 分别原子替换；SQLite 仍是可重建快照的权威事实源。

## 后续维护方向

- 根据真实批次指标调整来源路由，但不得由使用统计自动修改配置。
- 扩充车型别名和已验证边界覆盖率。
- 为实际 HTTP/PDF 研究执行器接入同一重试事件和检查点协议。
- 在明确部署环境后增加集中式锁或作业调度器。

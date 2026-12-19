# EU Ktype 物理车身尺寸解析系统

本项目将发动机/配置粒度的 EU Auto-Data `Ktype` 解析为稳定的物理车身分支，
并生成两张相互引用的 TSV：

- Ktype 映射表：固定 10 列，连接 Ktype、物理分支和尺寸组。
- DIMENSION_GROUP 表：固定 6 列，每个锁定尺寸组只保存一套长、宽、高及直接来源。

当前已完成 Phase 3：SQLite 是长期事实源，系统采用 cache-first 流程，并支持单命令
批次编排、运行锁、检查点恢复、幂等重跑、有限重试、机械验收和累计快照合并。

项目不会编造尺寸。无法确认物理边界、无后视镜宽度或直接来源时，结果必须保持
`PENDING`。

## 安装

需要 Python 3.11 或更高版本。

```powershell
python -m pip install -e ".[dev]"
python -m fitment.cli init-project
python -m fitment.cli init-db
python -m fitment.cli --help
```

默认数据库为 `data/fitment.sqlite`。迁移可重复执行；对已有数据库应用新迁移前会在
`data/backups/` 创建备份。

## 输入格式

输入必须是 UTF-8 TSV，并严格使用以下表头和顺序：

```text
Make	Model	VariantName	BodyStyle	DriveType	Energy	EngineOutputKW	EngineOutputHP	Product Start Month-Year	Product End Month-Year	LastProcessedDate	Ktype
```

Ktype 始终按文本处理，不丢失前导零。测试输入位于
`tests/fixtures/opel_sample.tsv`。

## 推荐：单命令批次流程

首次运行：

```powershell
python -m fitment.cli run-batch `
  --input .\data\input\all.tsv `
  --batch-id opel_sample
```

`run-batch` 会依次执行：

```text
获取批次锁
  → 标准化与物理车身聚类
  → 查询 SQLite 精确缓存
  → 校验研究结果
  → 备份数据库
  → 事务应用 READY/PENDING
  → 构建并机械校验
  → PENDING=0 时导出
  → 可选合并累计快照
  → 写入指标和审计报告
  → 释放批次锁
```

若存在尚未提供结果的研究簇，命令安全停在 `WAITING_RESEARCH`。为
`research_queue.jsonl` 中每个簇填写 `research_results.jsonl` 后，直接重跑：

```powershell
python -m fitment.cli run-batch --batch-id opel_sample
```

若结果仍有 PENDING，批次停在 `PENDING_REVIEW`，不会伪装为完成，也不会执行最终
合并。

完整批次可同时合并到累计快照：

```powershell
python -m fitment.cli run-batch --batch-id opel_sample --merge
```

## 自动分批研究

`scripts/run_batch_series.ps1` 可顺序执行：

```text
切分输入行范围
  → run-batch 准备与缓存查询
  → WAITING_RESEARCH 时调用 Codex 实时研究
  → run-batch 完整校验、导出和 merge
  → 仅在成功合并后进入下一批
```

先用 Dry Run 检查批次编号和行范围，不调用 Codex、也不写批次：

```powershell
.\scripts\run_batch_series.ps1 `
  -InputPath ".\data\input\ktype-after10000.tsv" `
  -BatchSize 100 `
  -StartRow 1 `
  -MaxBatches 3 `
  -DryRun
```

实际运行前三批：

```powershell
.\scripts\run_batch_series.ps1 `
  -InputPath ".\data\input\ktype-after10000.tsv" `
  -BatchSize 100 `
  -StartRow 1 `
  -MaxBatches 3
```

持续处理全部批次，并让每一批无限迭代到 PENDING 为 0：

```powershell
.\scripts\run_batch_series.ps1 `
  -InputPath ".\data\input\ktype-after10000.tsv" `
  -BatchSize 100 `
  -StartRow 1 `
  -MaxBatches 0 `
  -MaxCodexRunsPerBatch 0
```

`MaxBatches` 默认为 `1`，设置为 `0` 才会一直处理到输入末尾。建议先观察少量批次的
API 用量和 PENDING 比例，再扩大范围。脚本使用确定性批次 ID，重复执行同一命令会
复用检查点、已完成结果和 SQLite 缓存。

每个批次默认最多调用 Codex 三次；已有 `PENDING_REVIEW` 时也会继续针对待定簇
补充研究。设置 `-MaxCodexRunsPerBatch 0` 表示不限制研究轮次：脚本会持续迭代，
直到当前批次 PENDING 为 0、成功 merge 后才进入下一批。此模式可能产生较高 API
用量，也可能在确实找不到可靠证据的簇上长期运行。

默认情况下，Python 的成功输出会被抑制，Codex 的详细输出写入当前批次的
`codex-run-NN.log`，终端只显示批次和迭代进度；需要实时显示完整 Codex 输出时
可加 `-ShowCodexOutput`。
达到非零次数上限仍有 PENDING 时，序列会以警告正常暂停；异常阶段、Codex 非零
退出或验证失败仍会作为程序错误停止。Codex 提示模板位于
`prompts/research_batch.md`。

累计文件：

- `data/snapshots/ktype_mapping_all.tsv`
- `data/snapshots/dimension_groups_all.tsv`

合并前会备份数据库。相同 ID 内容不一致时停止合并、记录 `MERGE_CONFLICT`，并保留
旧快照。

## 研究结果要求

每个待研究项代表一个物理车身簇，而不是单个发动机 Ktype。

READY 必须满足：

- 正整数长、宽、高来自同一物理配置；
- `width_basis` 必须为 `WITHOUT_MIRRORS`；
- 使用可追溯的 HTTP(S) 直接规格页；
- 多物理分支时，用各分支的 `member_ktypes` 覆盖当前簇；同一 Ktype 因门数、
  改款或其他物理差异需要派生多行时，可以出现在多个分支中。

无法闭合证据时使用 PENDING，并准确填写 `failure_stage`、`reason` 和
`retryable`。

## 缓存与幂等规则

- 聚类键不包含发动机、功率、燃料或普通传动配置。
- 只有 `verified=1`、`confidence=HIGH`、覆盖完整且尺寸已锁定的车身边界才能精确命中。
- 精确缓存命中不会进入研究队列，也不会重新访问来源。
- 低置信度边界只作为候选，不能自动生成映射。
- 相同物理签名和相同尺寸复用原尺寸组。
- 锁定物理签名出现不同尺寸时，整个事务回滚并记录 `CACHE_CONFLICT`。
- 重复应用结果、重复构建和重复运行已完成批次不会重复创建事实或映射。

## 运行锁与恢复

每个批次使用 `batches/<batch_id>/.run.lock`，包含：

```text
batch_id
run_id
host
pid
started_at
heartbeat_at
```

系统不会删除活动锁。只有心跳过期且对应进程不可达时，才允许恢复陈旧锁。

每个阶段写入 `status.json` 和 `research_events.jsonl`。数据库中的 `batch_runs`
保存每次运行的唯一 `run_id`。进程中断后再次执行同一 `run-batch` 命令即可从持久化
状态恢复；已完成的事务会通过幂等检查跳过。

批次还会生成：

- `metrics.json`
- `validation_report.json`
- `audit_report.json`
- `run.log`

## PENDING 重试

仅允许重试以下失败阶段：

- `SOURCE_DISCOVERY`
- `PAGE_ACCESS`
- `PDF_ACCESS`
- `DIMENSION_EXTRACTION`

默认最多 3 次，基础退避 60 秒，随后指数增长：

```powershell
python -m fitment.cli retry-pending `
  --batch-id opel_sample `
  --max-attempts 3 `
  --base-delay-seconds 60
```

403、验证码、宽度口径不明、来源冲突、缓存冲突和车身边界不明不会因为重试而降低
证据标准。

## 分步命令

需要调试单个阶段时，可继续使用：

```powershell
python -m fitment.cli prepare --input .\data\input\all.tsv --batch-id opel_sample
python -m fitment.cli queue-show --batch-id opel_sample --pending-only
python -m fitment.cli validate-research --batch-id opel_sample
python -m fitment.cli apply-results --batch-id opel_sample
python -m fitment.cli build-batch --batch-id opel_sample
python -m fitment.cli validate-batch --batch-id opel_sample --complete
python -m fitment.cli export --batch-id opel_sample
python -m fitment.cli verify-export --batch-id opel_sample
```

## 常用命令

| 命令 | 用途 |
|---|---|
| `run-batch` | 运行或恢复一个完整批次 |
| `retry-pending` | 有限次数重新排队可重试 PENDING |
| `merge` | 将完整批次安全合并到累计快照 |
| `status` | 显示批次阶段和最后检查点 |
| `metrics` | 显示缓存、来源和失败统计 |
| `backup-db` | 创建一致的 SQLite 在线备份 |
| `init-db` / `migrate-db` | 初始化或幂等迁移数据库 |
| `prepare` | 标准化、聚类、查缓存、生成研究队列 |
| `apply-results` | 事务写入事实、边界、映射和审计 |
| `validate-batch` | 校验覆盖、表头、引用及尺寸完整性 |
| `export` / `verify-export` | 生成并验证最终两张 TSV |
| `lint` / `test` | 执行静态检查和完整测试 |

所有命令统一使用：

```powershell
python -m fitment.cli <command>
```

数据库相关命令支持 `--database` 指定独立数据库。

## 数据安全

- 不修改批次的 `raw_input.tsv`。
- 不把 SQLite 当文本编辑，不执行临时生产写 SQL。
- 所有事实写入均通过固定 Python 事务。
- 应用结果和合并前创建数据库备份。
- 文本状态使用临时文件和原子替换。
- 搜索摘要、论坛、广告和 AI 摘要只能作为线索。
- 终端只输出计数、错误和路径，不打印全量累计 TSV。

详细状态与验收证据见 [`docs/PHASE_STATUS.md`](docs/PHASE_STATUS.md)。

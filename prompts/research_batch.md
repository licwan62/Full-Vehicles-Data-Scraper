# 当前批次自动研究

读取 `AGENTS.md`、`Doc/CODEX_STARTUP.md`、`docs/PHASE_STATUS.md`，并只处理批次
`{{BATCH_ID}}`。

任务：

1. 读取 `batches/{{BATCH_ID}}/status.json`、`research_queue.jsonl` 和已有的
   `research_results.jsonl`。
2. 研究尚未返回当前有效结果的 `QUEUED` 物理车身簇，以及已有结果但状态仍为
   `PENDING` 的簇；不得逐个发动机 Ktype 重复搜索。已有 `READY` 结果默认保留，
   除非发现可证明的结构或尺寸错误。对于 `PENDING`，应针对旧结果记录的证据缺口
   补充搜索；证据足够时更新为 `READY`，确实无法可靠消除歧义时才继续保留
   结构化 `PENDING`。
3. 先检查 SQLite 精确缓存和队列提供的候选，再使用实时网页搜索、直接车型规格页
   及可访问的厂商 PDF。
4. READY 必须确认物理分支、门数、必要的改款边界，以及来自同一物理配置的正整数
   长、宽、高；宽度必须明确为不含后视镜。
5. 无法闭合证据时写结构化 PENDING，不猜测、不拼接不同配置的尺寸。
6. 将每个完成簇持久化到 `batches/{{BATCH_ID}}/research_results.jsonl`，保留已有
   有效结果；更新已有 `PENDING` 时替换该簇的旧记录，确保每个 `cluster_id`
   恰好只有一条结果，不得追加重复记录；同步必要的事件和状态。
7. 运行 `python -m fitment.cli validate-research --batch-id {{BATCH_ID}}`，修复契约
   错误。若仍有未完成簇，继续处理，直到所有队列项都有 READY 或明确 PENDING。

本轮不要执行 merge，也不要开始下一批；外层批处理器负责机械构建、校验、导出、
merge 和推进下一批。若实跑暴露项目代码缺陷，可在当前任务范围内修复并运行测试，
但不得修改原始输入快照或绕过访问控制。

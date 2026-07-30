# CODEX_STARTUP.md

## 1. 文档用途

本文档用于指导 Codex CLI 从空目录开始，创建并逐步优化一个 **EU Auto-Data Ktype 物理车身尺寸解析项目**。

项目将发动机/配置粒度的 `Ktype` 解析为稳定的物理车身分支，并输出两张互相解耦的表：

1. `Ktype 映射表`：表达 Ktype、派生映射行和尺寸组之间的关系。
2. `DIMENSION_GROUP 表`：保存每个物理尺寸组唯一一套长、宽、高及直接来源。

长期目标不是让 Codex 每批重新阅读超长提示词并逐个 Ktype 搜索，而是形成以下流水线：

```text
输入 TSV
  → Python 标准化与聚类
  → SQLite 三层缓存命中
  → 仅将未解决的物理车身簇交给 Codex 研究
  → JSONL 结构化研究结果
  → Python 事务写库、生成映射、校验与导出
```

核心职责：

- **Codex**：研究车型、搜索来源、解析网页/PDF、判断物理边界、返回结构化事实。
- **Python**：解析、聚类、缓存查询、稳定 ID、事务、排序、校验和导出。
- **SQLite**：保存跨批次的长期事实、车身边界、来源统计和审计记录。

> 原则：模型负责判断；代码负责记忆、约束、计算和落盘。

---

## 2. 目标数据契约

### 2.1 Ktype 映射表

固定表头和顺序：

```tsv
id	Ktype	NormalizedBodyStyle	Generation	BodyCode	Doors	DIMENSION_GROUP_ID	MatchConfidence	Notes	IterationStatus
```

关键规则：

- `Ktype` 始终按文本读取和写入。
- 一个 Ktype 可因门数、改款、轴距、顶高、宽体、CAB/BED 等物理差异派生多行。
- 单一物理分支时 `id=Ktype`；多分支时使用稳定、可读的 ASCII 后缀。
- `PENDING` 行不得填写 `DIMENSION_GROUP_ID`。
- 映射表不保存三维、尺寸来源或抓取过程字段。

### 2.2 DIMENSION_GROUP 表

固定表头和顺序：

```tsv
DIMENSION_GROUP_ID	LengthMM	WidthMM	HeightMM	DimensionSource	SourceURL
```

关键规则：

- 每个 `DIMENSION_GROUP_ID` 恰好一行。
- 长宽高必须来自同一物理配置，均为正整数毫米。
- `WidthMM` 必须是不含外后视镜的宽度。
- 来源必须是直接规格页或已实际读取的资料，不得仅依据搜索摘要。
- 已锁定尺寸组不得静默覆盖；冲突必须停止写入并进入审查。

---

## 3. 三阶段实施路线

不要一次实现全部功能。每一阶段都必须先达到验收标准，再开始下一阶段。

### Phase 1：建立可重复的本地流水线

目标：

- 从空目录生成可运行的 Python 项目。
- 用 Codex CLI 替代人工复制 ChatGPT 回复。
- 使用 JSONL 在 Codex 与 Python 之间传递研究事实。
- 先保留简单的逐候选簇研究，不实现完整三层缓存。

阶段产物：

- 项目骨架、`AGENTS.md`、配置文件和数据契约。
- `prepare`、`validate-research`、`build-batch`、`export` 命令。
- `research_queue.jsonl` 和 `research_results.jsonl`。
- 最小单元测试和一个小型样例批次。

优化目标：

- 不再复制粘贴聊天结果。
- 研究结果可中断、可重复验证、可由代码生成 TSV。
- 同一输入重复运行产生相同输出。

### Phase 2：聚类优先和三层缓存

目标：

- 将研究单位从 Ktype 改为物理车身簇。
- 引入 SQLite 三层缓存和别名字典。
- 精确缓存命中时完全跳过网页研究。
- 首次确认后锁定尺寸事实。

阶段产物：

- `fitment.sqlite` 及数据库迁移。
- 物理签名、车型家族键和稳定尺寸组 ID 生成器。
- 三层缓存查询、写入、冲突检测和审计。
- 来源使用统计与研究失败分类。

优化目标：

- 不因发动机、功率、燃料或普通配置产生重复研究。
- 相邻历史批次的重复尺寸研究量降低至少 60%。
- 缓存精确命中不产生新的搜索调用。
- 锁定尺寸组冲突时事务回滚，不污染事实库。

### Phase 3：生产化批处理

目标：

- 一条命令运行一个批次。
- 支持中断恢复、幂等重跑、机械验收和累计表合并。
- Codex 只处理 `PENDING` 的未解决簇。
- 将正常批次自动化，复杂冲突留给人工审查。

阶段产物：

- `run-batch` 编排命令和 PowerShell 启动脚本。
- 运行锁、检查点、数据库备份、失败恢复和审计报告。
- 批次指标、来源成功率、缓存命中率和 PENDING 报告。
- 完整测试集和可重复的端到端验收样例。

优化目标：

- `PENDING=0` 后只做一次机械校验和导出，不再深度检索。
- 重复运行已完成批次不重复建组、不重复合并。
- 任意阶段中断后，可从本地状态继续。
- 100 个 Ktype 的常规批次只研究缓存未命中的物理簇。

---

## 4. 推荐目录结构

Codex 应生成以下结构；未进入相应阶段的目录可先保留空占位文件：

```text
eu-ktype-fitment/
├─ AGENTS.md
├─ CODEX_STARTUP.md
├─ README.md
├─ pyproject.toml
├─ .gitignore
│
├─ config/
│  ├─ aliases.yaml
│  ├─ normalization_rules.yaml
│  ├─ source_registry.yaml
│  └─ validation_rules.yaml
│
├─ contracts/
│  ├─ mapping.schema.json
│  ├─ dimension_group.schema.json
│  └─ research_result.schema.json
│
├─ data/
│  ├─ input/
│  │  └─ all.tsv
│  ├─ fitment.sqlite
│  ├─ backups/
│  └─ snapshots/
│     ├─ ktype_mapping_all.tsv
│     └─ dimension_groups_all.tsv
│
├─ batches/
│  └─ .gitkeep
│
├─ prompts/
│  ├─ research_cluster.md
│  └─ current_batch.md
│
├─ scripts/
│  ├─ bootstrap.ps1
│  ├─ run_batch.ps1
│  └─ backup_database.ps1
│
├─ src/
│  └─ fitment/
│     ├─ __init__.py
│     ├─ cli.py
│     ├─ settings.py
│     ├─ contracts.py
│     ├─ ingest.py
│     ├─ normalize.py
│     ├─ aliases.py
│     ├─ cluster.py
│     ├─ signatures.py
│     ├─ database.py
│     ├─ migrations.py
│     ├─ cache.py
│     ├─ research_queue.py
│     ├─ apply_results.py
│     ├─ id_allocator.py
│     ├─ validate.py
│     ├─ export.py
│     ├─ merge.py
│     ├─ metrics.py
│     └─ fetch/
│        ├─ html.py
│        ├─ pdf.py
│        └─ browser.py
│
└─ tests/
   ├─ fixtures/
   ├─ test_ingest.py
   ├─ test_normalize.py
   ├─ test_clustering.py
   ├─ test_cache.py
   ├─ test_conflicts.py
   ├─ test_contracts.py
   ├─ test_export.py
   └─ test_end_to_end.py
```

每个批次目录应为：

```text
batches/all_4401-4500/
├─ raw_input.tsv
├─ normalized_rows.tsv
├─ cluster_plan.tsv
├─ research_queue.jsonl
├─ research_results.jsonl
├─ research_events.jsonl
├─ status.json
├─ metrics.json
├─ validation_report.json
├─ run.log
├─ all_4401-4500_ktype_dimension_mapping_final.tsv
└─ all_4401-4500_dimension_groups_final.tsv
```

---

## 5. 技术栈

优先采用简单、可审计、Windows 友好的技术：

- Python 3.11 或更高版本。
- `sqlite3`：SQLite 数据访问；第一版避免引入复杂 ORM。
- `pydantic`：JSONL 和配置数据验证。
- `typer`：项目 CLI。
- `PyYAML`：别名、来源和校验配置。
- `httpx`：公开 HTML/PDF 的受控下载。
- `beautifulsoup4`：静态 HTML 清洗。
- `pypdf` 或 `pdfplumber`：PDF 文本和表格提取。
- `playwright`：仅作为 JavaScript 页面回退，不作为默认抓取方式。
- `pytest`：单元测试和端到端测试。
- `ruff`：格式和静态检查。

依赖原则：

- 标准库能稳定完成的工作不额外引入依赖。
- 网页搜索用于发现来源，不等于已取得可落盘证据。
- HTTP、PDF 或浏览器读取失败时记录失败原因，不尝试绕过验证码、登录或访问控制。
- 不承诺任意网站都可访问；无法取得直接证据时保持 `PENDING`。

---

## 6. SQLite 三层缓存

SQLite 是长期事实源，TSV 是交付和快照格式。不得把对话历史当作缓存。

### 6.1 Layer 1：尺寸事实缓存

表：`dimension_groups`

建议字段：

```text
dimension_group_id TEXT PRIMARY KEY
physical_signature TEXT NOT NULL
canonical_make TEXT NOT NULL
canonical_model TEXT NOT NULL
generation TEXT NOT NULL
body_code TEXT
normalized_body_style TEXT NOT NULL
doors INTEGER
facelift_stage TEXT
wheelbase_class TEXT
roof_class TEXT
cab_class TEXT
bed_class TEXT
rear_wheel_class TEXT
widebody_class TEXT
external_package TEXT
year_start TEXT
year_end TEXT
length_mm INTEGER NOT NULL
width_mm INTEGER NOT NULL
height_mm INTEGER NOT NULL
width_basis TEXT NOT NULL
dimension_source TEXT NOT NULL
source_url TEXT NOT NULL
locked INTEGER NOT NULL DEFAULT 1
created_batch TEXT NOT NULL
created_at TEXT NOT NULL
supersedes_group_id TEXT
```

约束：

- `width_basis` 仅允许 `WITHOUT_MIRRORS`。
- 三维均大于零。
- `physical_signature + 三维` 用于精确复用，但不能仅凭三维碰巧相同就合并不同物理车身。
- `locked=1` 后禁止原地覆盖尺寸。
- 同一签名出现不同三维时创建 `CACHE_CONFLICT`，由研究确认是错误、改款还是新物理分支。

### 6.2 Layer 2：车身边界缓存

表：`body_boundaries`

建议字段：

```text
boundary_id TEXT PRIMARY KEY
family_key TEXT NOT NULL
branch_key TEXT NOT NULL
canonical_make TEXT NOT NULL
canonical_model TEXT NOT NULL
generation TEXT
body_code TEXT
normalized_body_style TEXT
doors INTEGER
year_start TEXT
year_end TEXT
facelift_stage TEXT
wheelbase_class TEXT
roof_class TEXT
cab_class TEXT
bed_class TEXT
rear_wheel_class TEXT
widebody_class TEXT
external_package TEXT
physical_difference INTEGER NOT NULL
same_dimensions_as_branch TEXT
confidence TEXT NOT NULL
verified INTEGER NOT NULL DEFAULT 0
source_name TEXT
source_url TEXT
created_batch TEXT NOT NULL
updated_at TEXT NOT NULL
```

用途：

- 保存门数、代际、改款、轴距、顶高、驾驶室、货斗和宽体边界。
- `verified=1` 且 `confidence=HIGH` 的规则才允许自动拆分或命中。
- 低置信度边界只生成候选，不自动污染映射。

### 6.3 Layer 3：来源路由和使用统计

表：`source_registry`、`source_usage_stats`

路由配置建议保存在 `config/source_registry.yaml`，统计写入 SQLite。

路由字段：

```text
source_id
source_name
domain
priority
preferred_for
market_scope
year_strength
body_type_strength
width_basis_reliability
requires_crosscheck
enabled
```

自动统计：

```text
attempt_count
access_success_count
direct_page_count
complete_dimensions_count
width_basis_confirmed_count
pdf_parse_success_count
http_403_count
conflict_count
average_duration_ms
last_success_at
last_failure_reason
```

维护规则：

- 使用统计全自动更新。
- 来源优先级、启停和市场策略默认只生成建议，不自动改写。
- 搜索摘要、论坛、广告和 AI 摘要只能作为线索。

### 6.4 支撑表

还应建立：

- `model_aliases`
- `ktype_mappings`
- `batch_runs`
- `research_audit`
- `cache_audit_log`
- `schema_migrations`

所有写入必须经 Python 命令和事务执行；Codex 不得直接把 `.sqlite` 当普通文件编辑，也不得对生产表运行随意的写 SQL。

---

## 7. 聚类和物理签名

### 7.1 两级聚类

先生成车型家族键：

```text
family_key =
CanonicalMake
+ CanonicalModel
+ Generation
+ NormalizedBodyStyle
```

再结合已验证的车身边界生成物理签名：

```text
physical_signature =
family_key
+ BodyCode
+ Doors
+ FaceliftStage
+ WheelbaseClass
+ RoofClass
+ CabClass
+ BedClass
+ RearWheelClass
+ WideBodyClass
+ ExternalPackage
```

不得加入：

- 发动机排量或代号
- 功率
- 燃料或能源
- 变速箱
- 不改变外廓的普通配置等级

### 7.2 聚类输出

`cluster_plan.tsv` 是内部审计文件，默认不在终端完整打印。它至少包含：

```text
cluster_id
family_key
physical_signature_candidate
member_ktypes
production_start
production_end
cache_status
cache_candidate
research_status
research_questions
```

只有新增拆分、合并、冲突和 `PENDING` 需要在运行摘要中报告。

---

## 8. JSONL 研究队列

### 8.1 `research_queue.jsonl`

每行是一个未解决物理车身簇，不是一个 Ktype。

示例：

```json
{"schema_version":"1.0","batch_id":"all_4401-4500","cluster_id":"CL-JEEP-CHEROKEE-XJ-SUV","canonical_make":"Jeep","canonical_model":"Cherokee","generation_candidate":"XJ","normalized_body_style":"SUV","member_ktypes":["4595","4596","4597","4598","4599"],"production_start":"1984-10","production_end":"2001-09","known_boundaries":[],"cache_candidates":[],"research_questions":["确认车身改款边界","确认2门与4门物理分支","获取同一配置的不含镜长宽高"],"preferred_sources":["official","automobile_catalog","auto_data"],"status":"QUEUED"}
```

要求：

- 必须包含 `schema_version`、`batch_id`、`cluster_id`。
- 仅放研究所需字段，不复制完整累计表。
- `member_ktypes` 只用于回填关联，Codex 不应逐项重复搜索。
- 队列由 Python 生成；Codex 只读取 `QUEUED` 或可重试的 `PENDING` 项。

### 8.2 `research_results.jsonl`

每个 `cluster_id` 最多有一个当前有效结果；历史事件另写 `research_events.jsonl`。

READY 示例：

```json
{"schema_version":"1.0","batch_id":"all_4401-4500","cluster_id":"CL-JEEP-CHEROKEE-XJ-SUV","status":"READY","canonical_make":"Jeep","canonical_model":"Cherokee","generation":"Cherokee II (XJ)","body_code":"XJ","branches":[{"branch_key":"prefl","normalized_body_style":"SUV","doors":[2,4],"year_start":"1991-01","year_end":"1996-12","facelift_stage":"prefl","length_mm":4240,"width_mm":1790,"height_mm":1623,"width_basis":"WITHOUT_MIRRORS","dimension_source":"Direct vehicle specification page","source_url":"https://example.com/direct-page"}],"notes":""}
```

PENDING 示例：

```json
{"schema_version":"1.0","batch_id":"all_4401-4500","cluster_id":"CL-UNKNOWN-001","status":"PENDING","failure_stage":"WIDTH_BASIS","reason":"已找到宽度，但直接来源未说明是否包含后视镜。","candidate_urls":["https://example.com/candidate"],"retryable":true}
```

允许的失败阶段：

```text
ALIAS_RESOLUTION
GENERATION_BOUNDARY
BODY_BRANCH
SOURCE_DISCOVERY
PAGE_ACCESS
PDF_ACCESS
DIMENSION_EXTRACTION
WIDTH_BASIS
SOURCE_CONFLICT
CACHE_CONFLICT
CONTRACT_VALIDATION
```

### 8.3 研究工具顺序

```text
SQLite 精确缓存
  → 来源路由
  → 实时网页搜索发现直接 URL
  → 静态 HTTP 获取
  → PDF 下载与本地解析
  → Playwright 动态页面回退
  → 仍无法闭合则 PENDING
```

禁止：

- 仅依据搜索摘要写入 READY。
- 绕过验证码、登录墙、robots 或其他访问控制。
- 从不同物理配置拼接长宽高。
- 宽度口径未知时猜测 `WITHOUT_MIRRORS`。

---

## 9. 项目根目录 `AGENTS.md`

Codex 应创建以下内容，并在后续实现中保持精简；详细字段契约放在 `contracts/` 和配置文件中。

```markdown
# AGENTS.md

## Project objective

Build and maintain an EU Auto-Data Ktype-to-physical-dimension resolution system.
The durable state is stored in project files and SQLite, never in chat memory.

## Mandatory workflow

1. Read CODEX_STARTUP.md, the current phase status, and only the current batch.
2. Treat Ktype as text at every boundary.
3. Normalize and cluster before any external research.
4. Research physical body clusters, never individual engine Ktypes.
5. Query all local caches before using web search.
6. Reuse an exact locked dimension group without reopening its sources.
7. A READY result requires one physical configuration, positive integer dimensions,
   width without mirrors, and a direct traceable source.
8. Search snippets are leads only. Do not use them as final dimension evidence.
9. If body boundaries, width basis, page access, or sources remain unresolved,
   emit a structured PENDING result.
10. Never overwrite a locked dimension group.
11. On a cache conflict, stop the write, preserve the old fact, and create an
    auditable conflict for review.
12. Write model research to JSONL. Use project Python commands for database writes,
    stable IDs, mapping expansion, sorting, validation, export, and merge.
13. After PENDING reaches zero, run one mechanical validation and export. Do not
    restart vehicle research for non-blocking wording or ordering preferences.

## File safety

- Never edit raw input snapshots.
- Never edit a SQLite binary as text.
- Do not execute ad hoc write SQL against production cache tables.
- Back up the database before a write migration or batch merge.
- Use transactions and atomic file replacement for durable outputs.
- Preserve unrelated user changes.

## Output discipline

- Do not print full cumulative TSV files to the terminal.
- Store detailed results in files and print only compact counts, failures, and paths.
- The mapping TSV has exactly 10 required columns.
- The dimension-group TSV has exactly 6 required columns.
- Do not create a subseries output table.

## Verification

Before declaring a phase or batch complete, run:

python -m fitment.cli lint
python -m fitment.cli test
python -m fitment.cli validate-batch --batch-id <BATCH_ID>

For a final batch, also run:

python -m fitment.cli export --batch-id <BATCH_ID>
python -m fitment.cli verify-export --batch-id <BATCH_ID>
```

---

## 10. CLI 设计

项目自身的 CLI 统一使用：

```powershell
python -m fitment.cli <command>
```

至少实现以下命令：

```text
init-project
init-db
migrate-db
prepare
queue-show
validate-research
apply-results
validate-batch
export
verify-export
merge
metrics
status
retry-pending
lint
test
run-batch
```

建议调用：

```powershell
python -m fitment.cli prepare `
  --input ".\data\input\all.tsv" `
  --start-row 4401 `
  --end-row 4500 `
  --batch-id "all_4401-4500"

python -m fitment.cli queue-show `
  --batch-id "all_4401-4500" `
  --pending-only `
  --max-items 20

python -m fitment.cli validate-research `
  --batch-id "all_4401-4500"

python -m fitment.cli apply-results `
  --batch-id "all_4401-4500"

python -m fitment.cli validate-batch `
  --batch-id "all_4401-4500" `
  --complete

python -m fitment.cli export `
  --batch-id "all_4401-4500" `
  --mapping-name "all_4401-4500_ktype_dimension_mapping_final.tsv" `
  --dimensions-name "all_4401-4500_dimension_groups_final.tsv"

python -m fitment.cli merge `
  --batch-id "all_4401-4500"
```

---

## 11. Codex CLI 安装、认证和运行

### 11.1 安装与检查

使用一种受支持的安装方式，例如：

```powershell
npm install --global @openai/codex
codex --version
codex doctor
```

认证：

```powershell
codex login
codex login status
```

可使用 ChatGPT 登录或项目允许的 API 认证方式。认证和额度属于运行环境配置，不应写入仓库；不得提交 token、API key 或本地认证文件。

### 11.2 交互式开发

在项目根目录启动：

```powershell
codex --search `
  --sandbox workspace-write `
  --ask-for-approval on-request `
  -C "D:\eu-ktype-fitment"
```

用途：

- 初次脚手架开发。
- 查看实现进度。
- 处理复杂 `PENDING`。
- 审查数据库迁移和验收结果。

### 11.3 非交互式执行

`codex exec` 用于脚本化任务。`-` 表示从标准输入读取提示词：

```powershell
Get-Content ".\prompts\current_batch.md" -Raw |
  codex exec `
    --search `
    --sandbox workspace-write `
    -C "D:\eu-ktype-fitment" `
    -
```

如需机器可读的 Codex 运行事件，可加 `--json`。注意：该输出是 Codex 的 JSONL 事件流，不等于业务文件 `research_results.jsonl`。

恢复最近一次非交互会话：

```powershell
codex exec resume --last `
  "读取当前批次 status.json，只继续未完成且允许重试的簇。"
```

项目恢复能力必须依赖 SQLite、JSONL 和 `status.json`；不得只依赖 `resume` 会话。

### 11.4 安全设置

- 构建项目时使用 `workspace-write`。
- 初期保留 `on-request` 审批。
- 只有项目已具备备份、事务、锁和测试后，才考虑无人值守。
- 不使用 `--yolo` 或跳过沙箱的危险模式。
- 实时车型研究显式开启 `--search`；缓存命中流程不应启动搜索。

---

## 12. 从零生成项目的 Codex 启动提示

将本文件复制到一个空项目目录后，在该目录运行 Codex，并发送以下任务：

```text
读取 CODEX_STARTUP.md，并从零建立本项目。

当前只实施 Phase 1，不提前实现 Phase 2/3 的生产逻辑，但要保留清晰扩展点。

执行要求：

1. 先检查当前目录和现有文件，保留用户已有内容。
2. 创建文档规定的 Phase 1 目录、pyproject.toml、AGENTS.md、配置、契约和 Python 包。
3. 实现最小可运行 CLI：
   - init-project
   - prepare
   - validate-research
   - build-batch
   - export
   - lint
   - test
4. Ktype 全程按文本处理。
5. 实现 research_queue.jsonl 和 research_results.jsonl 的 Pydantic 契约。
6. 用一个小型 fixture 演示多个发动机 Ktype 归入一个候选物理车身簇。
7. Python 生成两张严格表头的 TSV；Codex 不手工拼接最终表。
8. 编写并运行测试。
9. 创建 docs/PHASE_STATUS.md，记录已完成、未完成、已知限制和进入 Phase 2 的条件。
10. 不执行真实大批量网页研究，不写入虚构尺寸数据。

完成前运行项目的 lint、test 和端到端样例，并报告：

- 创建的关键文件；
- 可执行命令；
- 测试结果；
- Phase 1 验收项；
- 尚未满足的 Phase 2 前置条件。
```

Phase 1 验收通过后，再发送：

```text
读取 CODEX_STARTUP.md 和 docs/PHASE_STATUS.md，实施 Phase 2。

必须：

- 建立 SQLite 迁移和三层缓存；
- 实现 family_key 与 physical_signature；
- prepare 阶段先聚类、再查询缓存、最后生成未解决研究队列；
- 所有数据库写入通过固定 Python 命令和事务；
- 锁定尺寸组不得覆盖；
- 冲突产生 CACHE_CONFLICT 并回滚；
- 增加缓存命中、车身边界和冲突测试；
- 不把来源搜索统计自动改造成来源优先级规则；
- 更新 PHASE_STATUS.md。

用 fixture 证明：

1. 多个发动机 Ktype 只产生一个研究簇；
2. 精确缓存命中不会进入 research_queue；
3. 同 ID 不同三维会失败且旧事实不变；
4. READY 结果可批量展开为映射。
```

Phase 2 验收通过后，再发送：

```text
读取 CODEX_STARTUP.md 和 docs/PHASE_STATUS.md，实施 Phase 3。

必须：

- 实现 run-batch 编排；
- 添加运行锁、检查点、数据库备份和幂等恢复；
- 添加批次 status.json、metrics.json、validation_report.json；
- PENDING=0 后只执行机械校验、导出和可选合并；
- 合并前备份，尺寸冲突停止，不静默覆盖；
- 增加 PowerShell 启动脚本；
- 增加中断恢复和重复运行端到端测试；
- 更新 README、运维说明和 PHASE_STATUS.md。

不得执行全量生产数据跑批，除非项目测试全部通过并明确获得当前输入范围。
```

---

## 13. 日常批次提示词

项目成熟后，每个批次提示词应很短：

```text
读取 AGENTS.md、CODEX_STARTUP.md 和当前批次状态。

批次：
- input: data/input/all.tsv
- rows: 4401-4500
- batch_id: all_4401-4500
- mapping_output: all_4401-4500_ktype_dimension_mapping_final.tsv
- dimensions_output: all_4401-4500_dimension_groups_final.tsv

运行项目的 cache-first 流程：

1. prepare；
2. 仅研究 research_queue 中未解决的物理车身簇；
3. 每个结果立即通过契约验证并安全写入；
4. 仅重试允许重试的 PENDING；
5. PENDING=0 后运行一次机械校验并导出；
6. 校验通过后才允许合并累计快照。

终端只输出批次摘要、PENDING 原因、校验结果和最终路径。
不要打印完整累计 TSV，不要重新研究精确命中的锁定尺寸组。
```

---

## 14. 验收标准

### 14.1 Phase 1

- [ ] 项目可在干净环境安装。
- [ ] `python -m fitment.cli --help` 成功。
- [ ] 输入按 Tab 解析，Ktype 文本不变。
- [ ] JSONL 每行独立验证，错误包含行号和字段。
- [ ] 小型 fixture 可生成两张固定表头 TSV。
- [ ] 所有测试通过。
- [ ] Codex 无需在终端输出完整 TSV。

### 14.2 Phase 2

- [ ] 数据库迁移可重复执行。
- [ ] 三层缓存表和审计表存在。
- [ ] 聚类键不含发动机、功率、燃料或变速箱。
- [ ] 精确锁定缓存命中不产生研究任务。
- [ ] 新尺寸组经验证后锁定。
- [ ] 锁定事实冲突会回滚并生成审计记录。
- [ ] 车身边界低置信度规则不自动生效。
- [ ] 来源统计自动更新，路由策略不被擅自改写。

### 14.3 Phase 3

- [ ] 单命令可运行一个批次。
- [ ] 批次有运行锁和唯一 `run_id`。
- [ ] 中断后可从持久状态继续。
- [ ] 重复运行不会重复创建尺寸组或映射。
- [ ] 映射表严格 10 列，尺寸表严格 6 列。
- [ ] `id` 唯一，每个输入 Ktype 至少一行。
- [ ] 所有 READY 映射引用恰好一个尺寸组。
- [ ] 尺寸组无孤立行，三维和来源完整。
- [ ] `WidthMM` 均已确认不含后视镜。
- [ ] `PENDING=0` 后不再外部研究。
- [ ] 合并冲突会停止并保留旧快照。

---

## 15. 失败恢复

### 15.1 持久状态

每完成一个研究簇即写入：

- `research_events.jsonl`：追加式事件日志。
- `research_results.jsonl`：当前有效结果的原子快照。
- `status.json`：批次计数、阶段和最后检查点。
- SQLite 审计表：应用结果后的事务记录。

### 15.2 原子写入

文本快照写入流程：

```text
写入同目录临时文件
  → 刷新并关闭
  → 完成契约验证
  → 原子替换目标文件
```

数据库流程：

```text
备份
  → BEGIN IMMEDIATE
  → 验证并写入
  → 更新审计
  → COMMIT
```

任一步失败：

```text
ROLLBACK
  → 保留旧事实
  → 写失败事件
  → 标记可重试或需人工处理
```

### 15.3 运行锁

每个批次使用锁文件或数据库锁记录：

```text
batch_id
run_id
host
pid
started_at
heartbeat_at
```

发现旧锁时先判断进程是否存在及心跳是否过期，不得直接删除活跃锁。

### 15.4 重试策略

可自动重试：

- 短暂网络失败
- 下载超时
- 临时 5xx
- PDF 解析器瞬时失败

不可自动无限重试：

- 403、验证码或登录墙
- 宽度口径不明确
- 来源冲突
- 缓存冲突
- 车型边界不明
- JSON 契约持续不合格

每项设置最大尝试次数、指数退避和最终失败分类。达到上限后保持 `PENDING`，不要通过降低证据标准来“完成”。

### 15.5 恢复命令

```powershell
python -m fitment.cli status --batch-id "all_4401-4500"
python -m fitment.cli retry-pending --batch-id "all_4401-4500"
python -m fitment.cli validate-batch --batch-id "all_4401-4500"
```

Codex 会话丢失时，启动新会话并要求它读取上述持久状态即可。

---

## 16. 省额度和提速原则

1. 不把完整 `all.tsv` 放进模型上下文。
2. 不把全量累计尺寸组复制进提示词。
3. 永久规则放入 `AGENTS.md`、契约和配置文件。
4. Python 先标准化、聚类和查缓存。
5. Codex 只读取未解决簇及少量精确候选。
6. 精确缓存命中不搜索、不重读来源。
7. 同一物理车身簇一次研究尽量解决全部相关 Ktype。
8. 终端命令只返回摘要；禁止全库 `SELECT *`。
9. 详细研究事实直接写 JSONL，不在最终消息重复。
10. Python 负责大表生成、排序、去重和引用检查。
11. 常规格式任务不使用高成本深度研究。
12. 浏览器自动化只作回退；优先静态页面和已知 PDF。
13. 不为提高措辞或非阻塞置信度重复核验已闭合尺寸组。
14. 初期不启用多代理；只有独立研究簇足够多且额度允许时才评估并行。
15. 记录每批缓存命中率、实际研究簇数和来源成功率，以数据决定后续优化。

推荐终端摘要：

```text
Batch: all_4401-4500
Input Ktypes: 100
Candidate clusters: 27
Exact cache hits: 18
Research queued: 9
Research ready: 8
Pending clusters: 1
New dimension groups: 6
Reused dimension groups: 21
Validation: NOT READY
```

---

## 17. 完成定义

项目“生成完成”不等于只创建目录。Codex 只有在以下条件满足时，才能声明对应阶段完成：

- 代码、契约、迁移、测试和文档均已落盘。
- 所有约定命令真实可运行。
- 测试使用代表性 fixture 验证业务不变量。
- 失败路径已测试，而不只测试成功路径。
- 没有使用虚构车辆尺寸填充演示数据。
- `docs/PHASE_STATUS.md` 如实记录限制和下一阶段条件。
- Git 工作区中的改动范围清楚，未覆盖用户已有内容。

最终生产项目的成功标准是：

> 输入一个明确的 Ktype 行范围后，系统先聚类并复用缓存，只研究新的物理车身簇；研究事实经契约验证后由 Python 事务写入 SQLite，随后生成并机械验证两张完整 TSV。任务可中断恢复，历史尺寸事实不可静默覆盖，无法闭合的证据明确保持 PENDING。


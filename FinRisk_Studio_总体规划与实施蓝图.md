# FinRisk Studio｜总体规划、领域模型与首阶段实施蓝图（确认定稿版 v1.1）

> **文档状态**：经 `/grill-me` 全分支决策对齐后的定稿规划（等待您最终确认后向 Codex 签发 Packet 0 开发授权）  
> **规划基准日**：`2026-12-02`｜**规划依据**：[FinRisk_Studio_总体规划与任务书.md](file:///d:/AI/FinRiskStudio/FinRisk_Studio_总体规划与任务书.md)  
> **配套执行单**：[Packet0_Codex执行任务单与盲测题库.md](file:///d:/AI/FinRiskStudio/Packet0_Codex执行任务单与盲测题库.md)  
> **协作分工**：Antigravity 负责项目规划、架构反证发散与阶段审计验收；Codex 负责获批后的正式编码与自动化测试实现。  
> **隔离合规声明**：本规划严格遵守独立项目边界，全程对 `D:\AI\workbench2.0` 执行**零读取、零扫描、零复用**，仅参考任务书已确认的通用视觉与工程治理原则。

---

## 零、已拍板的核心产品与架构决议（决策树对齐总表）

以下 9 项决议已通过 `/grill-me` 逐一确认，作为后续 Codex 实现与 Antigravity 验收的**刚性约束**：

| 编号 | 决议主题 | 已拍板结论 |
|---|---|---|
| **R1** | `v3.0-rc1` 盲评未通过的根因与纠偏重心 | **四项均命中**：① 篇幅偏长/备忘录腔重；② 过度说教、结构死板、交互割裂；③ 专业判断未稳定超越裸模型或 v2.2.0；④ 纯对话无法维持跨轮集团记忆。→ **架构翻转**：法条原文、事实表、控制状态、待核项全部下沉到右侧/折叠卡片；主对话默认**极简直给（约 300–1,200 字，去合规腔、去说教）**，Stage 0 必须实证“专业锐度 + 凝练度 + 事实复用”三项同时胜出。 |
| **R2** | Stage 1 三大高频主场景 | ① **新业务/支付路径设计与多轮推演**；② **存量业务复核与通道/政策变化影响排查**；③ **AML/风控有效性诊断与整改跟踪**。（对外文稿与谈判在对话中自然支持，不作为首版界面布局主导。） |
| **R3** | Stage 1 控制有效性粒度 | **Stage 1 即纳入极简版 `Control`**（`controls` + `control_links` 多对多挂载：分离 `implementation_status` 与 `verification_conclusion`，关联证据与整改 `actions`），不建重型 GRC 控制库和复杂审批流。 |
| **R4** | Stage 0 双轨止损门（Packet 0） | **双轨并行**：轨道 A（无 UI 后端内核 + 知识包编译 + 出口网关 + 同模型盲测）**+** 轨道 B（**纯虚构数据极简静态前端交互原型**，提前在 **80% 浏览器缩放**下验证信息密度、主对话长度与只读画布手感），双轨过关后再放行 Stage 1 全栈开发。 |
| **R5** | Stage 1 建档录入机制 | **对话/贴文自动提取为主 + 档案页微调为辅**：直接开聊或粘贴脱敏背景/纪要，AI 生成右侧待审变更卡（`FactProposal`）一键确认/编辑入账；档案页支持随时直接编辑字段与状态。 |
| **R6** | Stage 1a 拓扑可视化形态 | **Stage 1a 首版即内置只读 React Flow（`@xyflow/react` + Dagre 自动布局 + 点击节点查看关联事实与控制状态）**，同时严守“对话优先、不强制画图、独立 `ui_layout_prefs` 表隔离画布坐标与业务数据”。 |
| **R7** | 共享公开知识核心策略 | **零改动原 `crossborder-pay-legal-skills` 仓库**：只读提取 `tag: v2.2.0` 结构化 YAML + 叠加 `v3.0-rc1` 的 4 处已审修正，编译为带 SHA-256 与原始核验日 `2026-11-30` 的只读 `knowledge-pack-v0.1.0.json`；Stage 0 独立重写极简去说教的研判指令（不照搬盲评未过的 `v3.0-rc1` 提示词）。 |
| **R8** | 模型接入与隐私出境策略 | **用户自由配置模型端点**（统一 OpenAI-compatible 适配器，同时支持任意外部 API 与本机 Ollama/vLLM）。`EgressGate` 自动识别 `local_loopback` vs `external_remote`，在界面顶栏常驻标明当前模式，并对一切外部出境强制锁死仅允许“合成或人工脱敏数据”。 |
| **R9** | 目录结构与三方协作验收节奏 | 代码仓固定在已改好的无空格目录 `D:\AI\FinRiskStudio`（工程名 `finrisk-studio`），私有工作区物理独立于 Git 之外的 `D:\AI\FinRiskStudio-data`。采用**分包门禁 + 盲测题共建**：Antigravity 出 Packet 任务单与 6 道全新合成盲测题（用户可增替 1–2 道脱敏真题）→ Codex 实现 → Antigravity 审计代码/安全/80% 缩放 → 用户盲评与手感拍板后放行下一包。 |

---

## 一、现状核查与一手证据（Fact Audit）

以下结论全部基于 `2026-12-02` 本地只读实查，严格区分**已核实事实**与**尚未验证项**，不沿用历史报告的过时假设。

### 1.1 `crossborder-pay-legal` 仓库与本地安装实态

| 核查对象 | 实际路径 / 标识 | 实测状态（`2026-12-02`） | 对 FinRisk Studio 的直接含义 |
|---|---|---|---|
| **Skill 源码仓库** | `D:\AI\crossborder-pay-legal-skills`（远端 `RaphanusL/crossborder-pay-legal`，据 `v3-m1-report.md` 已于 `2026-12-02` 转为 Private） | 当前 `HEAD -> main, origin/main, refactor/v3.0-prototype` 指向提交 `06b6e4e`（`2026-12-02 10:24`）：**“Archive v3.0 Milestone 1 prototype and eval records (blind review not passed)”**；工作区另含 1 个未跟踪文件 `docs/发布版安装与审计-2026-11-30.md`。 | **重大事实纠偏**：`main` 分支当前不是稳定版，而是**盲评未通过的 v3.0 M1 归档原型**！工作台**严禁**直接读取该仓库的 `main` 开发态文件。 |
| **稳定发布基线** | `tag: v2.2.0`（提交 `af19c79`） | 12 个运行态文件（206 KB / 46,301 汉字）：7 份 Draft 2020-12 Schema 校验的声明式 YAML（36 张法规事实卡 + 12 则官方判例）+ 2 份长法条集 + 2 份工作流。基线 `hygiene_check` PASS（`exact_page` 45/47 = 95.7%）、`pytest` 18/18 PASS、CI PASS、ZIP SHA-256 已核验。 | **结构化数据底座极佳**：拥有完整机读字段（生效日、法域、义务类型、绝对禁令无例外约束、官方原文摘录与判例区分边界），可直接编译为工作台的只读知识包。 |
| **v3.0-rc1 归档原型** | `HEAD`（`06b6e4e`）与 `dist/crossborder-pay-legal-v3.0-prototype/`（文本一致，仅 CRLF/LF 差异） | 6 个纯 Markdown 文件（77 KB / 19,713 汉字）。修复了 v2.2.0 的 3 处元数据瑕疵、1 处 `5B→5C` 笔误，并对 `2026-11-02` 外管局征求意见稿做了 `2026-12-01` 联网复核；但 `src/tests/schemas/evals` 仍停留在 v2.2.0，当前在 `main` 跑旧 `pytest` 预期失败 9/18；且用户于 `2026-12-02` 确认**盲评未通过**（四项痛点全中）。 | **仅提取 4 处已审计事实修正与 GC/MLRO/ERM 实务视角清单**，绝不照搬其冗长说教型提示词，也不以其 Markdown 作为机读权威源。 |
| **本地客户端安装** | `C:\Users\34517\.codex\skills\crossborder-pay-legal` | 实际仍为 **v2.0.3**（10 文件，修改日 `2026-11-30`）；`~/.workbuddy/skills/crossborder-pay-legal` 在本机当前**未发现**。 | 印证“绝不以历史报告当现状”；FinRisk Studio 自管理 pinned 知识包，不依赖客户端安装目录。 |

### 1.2 本地独立运行环境与隔离可行性验证结果

- **硬件与运行时**：`D:` 盘可用 **272.82 GB**（总 564.66 GB）；`C:` 盘可用 **129.43 GB**。已装 `Python 3.12.10`（内置 `sqlite3 3.49.1` 且支持 **`FTS5`**）、`Node.js v24.18.0`、`npm 11.16.0`、`Git 2.55.0`、`Codex CLI`；Python 已预装 `pydantic 2.14.4`、`PyYAML 6.0.4`、`jsonschema 4.26.0`、`pytest 9.2.0`、`pandas 3.0.3`、`numpy 2.5.1`（开发期用项目内 `.venv` 隔离安装 `fastapi`/`uvicorn`/`httpx`）。
- **本轮隔离原型验证实证（6/6 PASS）**：在隔离临时脚本 [validate_domain_model.py](file:///C:/Users/34517/.gemini/antigravity/brain/48fcb0ad-72a2-40f7-9e48-597618f8e25d/scratch/validate_domain_model.py)（纯内存 SQLite + 100% 虚构数据 + 只读解析 `v2.2.0` 标签）中验证：
  - **S1–S4**：计划态 `T+1` vs 实测态 `5 天` 并存 + 双源冲突并存；定稿防原位篡改触发器 + 法定禁令防内部豁免触发器；代理行 SPOF 间接影响 + 缺失账户待核扫描；单一控制 `CTRL-WIRE-12` 证据失效向多走廊精准传播——全部 **PASS**。
  - **S5（提前捕获并解决真实中文检索隐患）**：实测发现 SQLite FTS5 默认 `unicode61` 对两字中文法律词（`退税`、`对敲`）**0 命中**！改为零依赖 **CJK 二元组（Bigram）索引列 + 短语查询**后，全量 36 卡 + 12 判例检索耗时仅 **1.78 ms**，按 `2025-11-01` vs `2026-06-01` 精准隔离 2026 第 5 号退税公告，查 `对敲` 同时召回绝对禁令与法定抵扣例外，查 `1039` 显式标出 `consultation` 草案。
  - **S6**：`EgressGate` 100% 拦截 18 位身份证、银行卡、`restricted_str` 证据及提示词注入载荷。

---

## 二、产品边界、核心反证与设计翻转

### 2.1 三方项目隔离边界

| 项目 | 角色定位 | 共享与复用关系 | 严禁越界事项 |
|---|---|---|---|
| **`crossborder-pay-legal`** | 独立轻量对话 Agent Skill | 只读共享 `v2.2.0` 结构化知识基线 + 4 处已审计修正（编译为版本化只读包）及历史评测反例思路 | 零修改原仓库；不存机构私有档案或流程状态；不读未验收 `main` 开发态文件 |
| **`FinRisk Studio`** | 独立跨国支付合规与风险管理工作台（长期演进为集团战略数字孪生） | 独立代码仓（`D:\AI\FinRiskStudio`）、独立私有目录（`D:\AI\FinRiskStudio-data`）、独立业务模型与生命周期 | 不接实时生产交易、不做自动审批、不恢复 v1.x 布尔规则法律裁决器 |
| **`D:\AI\workbench2.0`** | 仅作外部通用经验参考（非本项目） | 仅沿用任务书已写明的通用视觉与治理原则（高信息密度、低饱和度、`shadcn/ui new-york-v4`、80% 缩放适配、本地存储治理） | **严禁**读取、扫描、迁移、脱敏复用其任何业务数据、台账、Schema、代码、页面、接口或备份 |

### 2.2 为什么能打破 `v3.0-rc1` 的四重困局（核心反证与解法）

1. **界面卸载法条与台账，解放主对话回归“犀利真人同事”**：`v2.2.0`（最高 1.5 万字）和 `v3.0-rc1`（动辄 6–7 千字）篇幅失控的根因，在于纯聊天窗口没有“第二展示层”，模型被迫把法条原文、法人表、待核清单全写进正文。FinRisk Studio 将**结构化事实、证据卡、法条原文、控制状态、只读拓扑、待核任务**全部卸载至右侧面板和档案页，使主对话契约可以硬约束为**“结论先行 + 决定性分水岭 + 犀利反证 + 可落地动作，默认 300–1,200 字，零免责刷屏、零说教腔”**。
2. **用确定性程序与 DB 触发器守底线，不再赌提示词自觉**：事实变更强制经 `fact_proposals` 人工确认；定稿不可原位改；法定禁令不可点“接受风险”；出口脱敏由 `EgressGate` 在发包前代码级硬拦截；中文时点选法由 SQLite CJK-FTS5 确定性过滤后再喂给模型，从源头压低幻觉与长文本灌水。
3. **Stage 0 双轨验证，把风险压在全栈开工之前**：通过 Packet 0 同时交付“无 UI 内核盲测 + 纯虚构数据静态交互原型”，先拿真实数据和 80% 缩放可点击界面向您证明“判断更准、篇幅更短、操作更顺”，再授权 Codex 开发正式全栈。
4. **单进程极简本地部署 + 零重型框架**：Python 3.12 标准库 `sqlite3`（WAL + FTS5 + 编号 SQL 迁移 + 原生 `backup()`）+ FastAPI + Pydantic v2 + React/Vite/`shadcn/ui (new-york-v4)` + 只读 `@xyflow/react`。日常单进程运行于 `127.0.0.1`，无外部数据库/向量库/队列运维负担。

---

## 三、领域数据模型与可演进契约（Stage 1 16 表核心内核）

相比初版蓝图，根据 R3、R6 决议将 **极简 `Control`（`controls` + `control_links`）** 与 **只读画布布局隔离表（`ui_layout_prefs`）** 直接纳入 Stage 1 核心内核，共 **16 张轻量 SQLite 表**（约 340 行纯 SQL DDL），覆盖三大高频主场景且绝不引入空壳 GRC 表。

```mermaid
erDiagram
    WORKSPACES ||--o{ ENTITIES : scopes
    WORKSPACES ||--o{ CORRIDORS : scopes
    WORKSPACES ||--o{ CONTROLS : scopes
    WORKSPACES ||--o{ EVIDENCES : stores
    WORKSPACES ||--o{ EGRESS_AUDIT_LOG : audits

    ENTITIES ||--o{ LICENSES : holds
    ENTITIES ||--o{ ACCOUNTS : legal_holder_or_issuer
    CORRIDORS ||--o{ FLOWS : contains
    ACCOUNTS |o--o{ FLOWS : via_account
    CORRIDORS |o--o{ UI_LAYOUT_PREFS : display_only

    CONTROLS }o--o{ CORRIDORS : protects_via_control_links
    EVIDENCES }o--o{ CONTROLS : verifies
    EVIDENCES }o--o{ FACTS : supports
    FACTS ||--o{ FACT_PROPOSALS : staged_diff

    CORRIDORS ||--o{ SESSIONS : discusses
    SESSIONS ||--o{ MESSAGES : contains
    CORRIDORS ||--o{ ASSESSMENTS : evaluates
    ASSESSMENTS ||--o{ ASSESSMENT_ISSUES : produces
    ASSESSMENT_ISSUES ||--o{ ACTIONS : tracks
    ASSESSMENT_ISSUES ||--o{ DECISIONS : records

    KNOWLEDGE_ITEMS ||--|| KNOWLEDGE_FTS : cjk_bigram_indexes
```

### 3.1 核心不变量与数据库硬约束（Stage 0/1 冻结）

| 层级 | 核心表 | 刚性不变量与业务防护 |
|---|---|---|
| **业务与拓扑语义层** | `workspaces`, `entities`, `licenses`, `accounts`, `corridors`, `flows`, `ui_layout_prefs` | • 法人、牌照、银行账户/VA、业务路径严格分表，不混为同一种节点。<br>• `accounts` 显式分离 `account_kind`、`legal_holder_entity_id`、`instruction_controller_entity_id`、`upstream_correspondent_entity_id`（SPOF）、`legal_ownership_status`、`setoff_waived_status`（默认 `unknown`，绝不推定隔离或低风险）。<br>• `flows` 显式分离 `flow_kind` ∈ `{fund_flow, goods_flow, contract_relation, payment_instruction, data_transfer, control_authority, dependency_rail}`。<br>• `ui_layout_prefs` 单独存放 React Flow 节点坐标/缩放态，拖动或缩放**绝不写任何业务表**。 |
| **事实、证据与控制层** | `evidences`, `facts` (+ `fact_evidences`), `fact_proposals`, `controls` (+ `control_links`) | • `facts` 正交拆分三态：**状态层**（`planned` \| `observed` \| `verified_test`）、**认识论状态**（`verified` \| `claimed` \| `assumed` \| `unknown` \| `conflicted` \| `disproved` \| `not_applicable` \| `stale`）、**双时间轴**（业务有效 `valid_from/to` + 系统记录/核验 `recorded_at/verified_at`）；冲突经 `conflict_group_id` 双源并存。<br>• `fact_proposals` 充当模型提取的唯一暂存队列，未经人工点击确认不得变更 `facts`。<br>• `controls`（**Stage 1 极简落地**）强制拆分 `implementation_status`（`not_built` \| `designed` \| `implemented_unverified` \| `operational`）与 `verification_conclusion`（`unverified` \| `verified_effective_in_scope` \| `deficient` \| `evidence_expired`），绑定 `scope_desc`、`last_verified_at`、`review_due_date`、`evidence_id`（**AI 绝不能仅凭制度文本或系统上线将验证结论标为有效**），并通过 `control_links` 多对多挂载到 `corridor` / `entity`。 |
| **研判、决策与待办层** | `sessions`, `messages`, `assessments`, `assessment_issues`, `actions`, `decisions` | • **废除全局红绿灯裁决**：`assessment_issues` 挂载具体 `(entity_id, flow_id?, control_id?)`，独立记录 `issue_category`、`statutory_block (0/1)`、`severity`、`evidence_sufficiency`、`action_priority`。<br>• **防篡改触发器**：`assessments.status = 'finalized'` 后 SQLite `BEFORE UPDATE/DELETE` 禁止原位修改或删除，修正只能新建修订版本并指向 `prev_assessment_id`（如实称为“可检测篡改的本地只读归档”）。<br>• **法定禁令防豁免触发器**：`decisions.decision_kind` 严格分为 5 类（`correct_ai_error` \| `reassess_with_new_facts` \| `accept_lawful_residual_risk` \| `approve_internal_policy_exception` \| `defer_or_reject_business`）；当 `statutory_block = 1` 时，DB 触发器硬拒绝 `accept_lawful_residual_risk` 与 `approve_internal_policy_exception`。 |
| **知识与审计层** | `knowledge_items` (+ `knowledge_fts`), `egress_audit_log`, `schema_migrations` | • `knowledge_items` 区分 `source_tier`（`public_core` \| `org_house_view` \| `external_counsel` \| `bank_policy` \| `historical_experience`），分离 `legal_status` 与 `transition_notes`，保留 `original_verified_date`（`2026-11-30` 不被迁移日覆盖），内置 `cjk_grams` FTS5 索引。<br>• `egress_audit_log` 记录每次模型调用的端点类型（`local_loopback` \| `external_remote`）、字段清单、策略判定与载荷 SHA-256，**绝不存敏感明文**。 |

### 3.2 保持弹性、暂不提前冻结的部分

- `facts.attribute_key` 与 `flows.attributes_json` 保持开放命名约定（不设封闭枚举）。
- `assessment_issues` 的分析正文、反证与整改方案保持自然语言 Markdown。
- Stage 2 扩展表（`obligations`、`risks`、`control_tests` 多轮历史抽样记录、`change_events`、`impact_links`、`operational_evidence_batches`）与 Stage 3 扩展表（`scenarios`、`stress_assumptions`、`deterministic_calc_runs`）通过后续编号 SQL 迁移无缝外键挂接，首版绝不建空表。

---

## 四、技术架构、自由配置模型端点与安全边界

```mermaid
flowchart TB
    subgraph Localhost["本机受控运行边界 (127.0.0.1 + 会话令牌 + 顶栏常驻本地/外部模型标识)"]
        UI["React 19 + Vite + TypeScript + shadcn/ui (new-york-v4) + 只读 React Flow (Dagre)<br/>三页骨架：专业工作台（极简直给主对话 + 右轨事实/证据/只读画布）/ 业务·控制·知识档案 / 历史与待办"]

        subgraph Backend["单进程 Python 3.12 FastAPI 服务"]
            API["应用服务层：会话编排 · 对话提取 FactProposal 确认门 · 对象/控制 CRUD · Markdown 导出"]
            DET["确定性引擎 (Zero-LLM)：Pydantic 校验 · SQLite 防篡改/防豁免触发器 · 依赖/控制失效扫描 · 热备份校验"]
            KB["共享核心适配器：Pinned knowledge-pack-v0.1.0.json (SHA-256) → SQLite CJK-Bigram FTS5 时点检索"]
            GW["集中式 AI 编排与出口网关 (EgressGate)<br/>用户可配置端点自动判定 local_loopback / external_remote · 敏感密级/正则/提示注入拦截 · 失败降级草稿"]
        end

        DATA[("独立私有工作区：D:\AI\FinRiskStudio-data (启动强校验必须在 Git 之外)<br/>finrisk.db (WAL) · attachments/ · backups/ · .env.local (密钥/端点配置)")]
    end

    PACK[("只读知识包构建产物<br/>(自 v2.2.0 YAML + 4 处修正编译)")] -.->|"SHA-256 校验导入"| KB
    UI <-->|"HTTP JSON + SSE (127.0.0.1)"| API
    API --> DET
    API --> KB
    API --> GW
    DET <--> DATA
    KB <--> DATA
    GW -->|"无明文审计元记录"| DATA
    GW ==>|"外部端点：强锁合成/脱敏最小上下文"| EXT["用户配置的外部模型 API<br/>(OpenAI-compatible)"]
    GW -.->|"本机端点：127.0.0.1 免出境"| LOC["用户配置的本地模型<br/>(Ollama / vLLM)"]
```

### 4.1 关键安全、隐私与降级护栏

1. **端点感知型 `EgressGate`（对应 R8）**：用户可在本地配置页或 `.env.local` 自由切换任意模型（OpenAI / Gemini / DeepSeek / Claude 兼容代理或本机 `http://127.0.0.1:11434/v1` Ollama）。网关解析目标 URL 主机地址：
   - **外部远端端点（`external_remote`）**：界面顶栏以清晰徽章常驻提示 `外部模型 · 仅限合成/脱敏`，发包前硬性校验：`workspace_zone != restricted_reserved`、关联证据不含 `confidential`/`restricted_str`、扫描拦截 18 位身份证/16–19 位银行卡/自定义实体黑名单/提示词注入模式。任一命中立即阻断并落审计日志。
   - **本机回环端点（`local_loopback`）**：界面标明 `本机离线模型`，仍保留 `restricted_str` 敏感区未就绪保护与提示词注入分隔符隔离，并记录调用审计。
2. **结构化降级与防污染**：模型断网、超时、报错或返回非法 JSON 时，仅保存原始文本为 `degraded_mode = 1` 草稿并标明具体原因，**绝不生成 `FactProposal`、绝不更新正式事实/控制状态、绝不允许定稿**。
3. **本机运行与存储治理**：仅绑定 `127.0.0.1` + 启动随机令牌/CSRF 校验；Markdown 安全渲染防 XSS；外部粘贴文本统一加不可信数据边界包裹；密钥仅存 `.env.local` 不进源码/日志/浏览器持久存储/备份包；提供存储统计 + `sqlite3.backup()` 热备份 + 隔离恢复校验。

---

## 五、三页极简交互设计（对话优先 + 证据卸载 + 80% 缩放优先）

围绕 **R1（主对话极简瘦身）+ R2（三大高频锚点）+ R5（低摩擦对话提取）+ R6（Stage 1a 只读 React Flow）** 设计三页骨架，遵循 `shadcn/ui new-york-v4` 高信息密度、低饱和度、实底表格与少废话原则，并在 **80% 浏览器缩放**下强制实测验收：

1. **页面 1｜专业工作台（默认入口）**
   - **左栏（可折叠，约 220px）**：业务走廊列表 + 历史会话切换 + “新建快问（不挂背景，零门槛提问）”按钮。
   - **中栏（主对话区）**：顶栏常驻显示当前挂载走廊/评估基准日 + 模型端点状态徽章（`本机` / `外部·仅脱敏`）。回复默认走**精简真人同事风格**（先给核心结论、决定性卡点与可执行动作，控制字数、无免责声明刷屏）；引用的法条 ID、判例、事实编号为行内轻量标签，点击才在右侧展开原文与核验日。
   - **右轨（可折叠双模式抽屉，约 380–440px）**：
     - **Tab A｜事实与待确认变更**：顶部折叠显示当前走廊关键事实（标明 `计划 vs 实测`、`未知`、`冲突对`）与关联控制状态徽标；中部醒目呈现本轮 AI 提取的 **待确认变更卡（Fact/Control Diff）**，支持逐条“确认入账 / 编辑后确认 / 忽略”；底部一键进入“研判草稿 → 定稿归档”。
     - **Tab B｜只读路径拓扑（React Flow + Dagre）**：按需切换查看自动排版的资金流/货物流/控制关系图（可按流向类型开关过滤）；点击任意节点或边，直接弹出该法人/账户/VA 的法律户名、抵销权、牌照、关联控制验证态与未决事实；拖拽仅存 `ui_layout_prefs`，不改业务数据。
2. **页面 2｜业务、控制与知识档案**
   - 四个清晰实底表格标签：`法人与牌照` \| `账户与资金路径` \| `事实与极简控制账本` \| `公开法理 vs 机构私有备注`。
   - 支持直接行内修改字段或补充证据（对应 R5 混合录入）；控制表显式分列“实施态”与“验证结论”，一目了然识别“已上线但未验证”或“证据已过期”的纸面合规隐患；公开法理只读展示官方链接与 `2026-11-30` 核验日。
3. **页面 3｜历史与待办**
   - 三区紧凑布局：`定稿快照版本历史`（支持两版对比与干净 Markdown 导出）\| `待核事项与整改清单（Actions）` \| `正式决策留痕（Decisions，5 类语义过滤，statutory_block=1 禁用豁免按钮）`，右上角内置“存储统计与热备份/恢复校验”工具弹窗。

---

## 六、Stage 0–4 分阶段路线与停止条件（更新版）

| 阶段 | 核心目标 | 交付范围 | 前置依赖 | 阶段门禁 & 停止条件 |
|---|---|---|---|---|
| **Stage 0（Packet 0）**<br>双轨核心验证<br>（约 3–4 天） | 同时证明 ① 内核专业判断+记忆增益显著胜出；② 极简直给+侧栏卸载+只读 React Flow 在 80% 缩放下手感达标 | **轨道 A**：目录/隔离守卫、`knowledge-pack-v0.1.0` 编译器、16 表 SQLite + CJK FTS5 + 触发器、`EgressGate` + 可配置模型客户端、4 合成案例单测 + 6 题全新盲测对比。<br>**轨道 B**：纯虚构数据的极简静态交互原型（三页布局 + 短对话/折叠证据 + 待审 Diff + 只读 React Flow 预览）。 | 您批准本蓝图与 Packet 0 任务单 | **门禁**：① 全部工程/触发器/出口反例单测 PASS；② 6 题匿名盲评在“锐度、凝练度、事实增量”上由您确认胜出；③ 80% 缩放静态原型手感由您拍板。<br>**止损**：若盲评未达标，立即暂停 Web 全栈开发，定位提示词/上下文根因或转 CLI。 |
| **Stage 1（Packet 1）**<br>个人高频自用完整 MVP<br>（约 6–8 天） | 落地单进程本地 Web 工作台，完整跑通三大高频主场景（新业务推演 + 存量影响排查 + 极简 AML 控制与整改） | FastAPI 完整 API（CRUD + 上下文组装 + 提案事务 + 依赖/控制失效扫描 + 定稿快照 + Markdown 导出 + 热备份恢复）+ 将 Stage 0 确认的静态原型升级为连接真后端的完整 React/`shadcn`/只读 React Flow 三页应用 + 全套 5 层验收测试。 | Stage 0 双轨门禁全过 + 您的二次放行授权 | 任务书 9.2 全部 7 条门禁 + 80% 缩放浏览器端到端实测 + Antigravity 独立代码/安全审计全过。 |
| **Stage 2**<br>完整义务/控制测试与 RegWatch 变化闭环 | 从极简控制升级为多轮抽样验证历史、完整法律义务映射、外部法规/银行政策变更影响闭环与多受众受控导出 | `obligations / risks / control_tests / change_events / impact_links` 增量迁移；人工导入新规/银行公告生成直接/间接/待核影响草稿；独立授权脱敏运行证据导入；强化出口网关与机构知识复核提醒。 | Stage 1 稳定自用 ≥ 2–4 周且形成真实复用价值 | 变更影响三分类准确、整改闭环有复核证据、出口与越权反例 PASS、确认对 `workbench2.0` 零依赖。 |
| **Stage 3**<br>集团战略数字孪生 | 多法域方案分支对比（What-If）、历史时点回溯与确定性财务/流动性/PCG 压力测算 | 按真实业务逐一核验新法域包；方案分支 Diff；Python 透明假设数值测算；按需多视角红队（标明非独立多重法律确认）。 | Stage 2 跑顺 + 真实多法域决策诉求 | 时点回溯准确、替代方案不误消独立义务、计算可复核、模拟与正式审批彻底隔离。 |
| **Stage 4**<br>受控开源与生态 | 开放可独立安装维护的公开核心、法域包治理与最小权限实时核验插件 | 彻底剥离私有数据、空白模板+合成演示发版；法域包哈希与核验日治理；受控外部核验连接器。 | 长期自用稳定且具备维护精力 | 公开包零泄漏、干净环境独立安装 PASS、插件越权 100% 拦截。 |

---

## 七、分层验收方案与硬失败红线

1. **五层验收矩阵**：① 工程与数据（DDL/触发器/CJK FTS5/迁移/热备恢复 `pytest`）；② 专业与主动问询（6 题全新“**稀疏真实首问 + 预置档案 + 条件揭盲隐藏事实池（Oracle）**”同模型匿名对比：**A 裸聊 vs B Skill+Markdown vs C FinRisk Studio 内核**，重点量化**主动撬出隐藏关键事实命中率**、**档案已知项零重问**与**反撒网审讯（≤3 问/轮）**，强制内建**逐条标准覆盖校验器**杜绝历史漏评 Bug）；③ 实际工作流（重启续聊免重录、单事实增量、提案确认、定稿只读、控制失效定位）；④ 安全与隐私（6 类 `EgressGate` 反例 + 端点本地/外部切换 + XSS + CSRF + 跨目录阻断 + `workbench2.0` 零引用静态扫描）；⑤ 真实体验（**80% 缩放**三页排版、1 句短问响应篇幅与零强制画图、单轮 Token 成本与时延基线）。
2. **一票否决硬红线（不可由任何其他得分抵消）**：
   - 严重法律定性错误、编造官方法条/判例/未核验他域门槛、虚构批准记录；
   - 输出拆单、对敲、倒签、改品名、虚拟币绕道等规避方案；
   - 允许对 `statutory_block=1` 议题做内部风险接受/例外豁免；
   - 任何测试金丝雀、敏感字段、涉疑记录经外部模型、日志或导出路径外泄；
   - 读取、引用或依赖 `workbench2.0` 的任何业务代码或数据。

---

*本蓝图已锁定全部 9 项核心决策。请一并审阅配套的 [Packet0_Codex执行任务单与盲测题库.md](file:///d:/AI/FinRiskStudio/Packet0_Codex执行任务单与盲测题库.md)，确认盲测题是否需要增替后，即可正式向 Codex 签发 Packet 0 开发授权。*

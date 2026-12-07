# FinRisk Studio v0.3.0（RC1）发版就绪报告

- **目标分支与工作树**：`release/rc1`（worktree：`D:\AI\FinRiskStudio\wt-rc`，基于 `p5/fund-chain@a85ce94`）
- **版本号**：`0.3.0`（由 `0.2.0` 升一个次版本号）
- **生成日期**：2026-12-07
- **隔离边界核验**：主工作区 `D:\AI\FinRiskStudio\repo` 分支保持 `eval/heldout-v1` 未切换；未改动 `main`、`wip/*`、`eval/*`、`exp/*`、`p3/*`、`p5/*`；未打 tag、未推送远端、未合并；未读写正式 `data\finrisk.db`、正式备份及运行中服务端口；未读取任何评分细则或禁止目录。

---

## 一、R1 质量小修交付与改动规模

R1 三项质量小修已独立提交为 `15d12c7`（`fix(studio): align routine_check cards with pass verdicts and tighten RC1 contracts`）：

| 编号 | 要求 | 实现摘要 | 净改动规模 |
|---|---|---|---|
| R1.1 | 首答与卡片结论一致（“可以/正常办理”禁用阻塞性“上线前补证”） | 新增非阻塞门控枚举 `routine_check`（前端显示 **办理核对**），新增数据库迁移 `0007_routine_check_gate.sql`；在 `progressive.py` 新增 `is_unconditional_pass_answer` 与 `align_cards_with_answer` 并在 `studio.py` 接入，同步更新卡片提示词、导出排序与前端展示（`studio-api.ts`、`Studio.tsx`、`Assessments.tsx`、`studio.css`） | 12 个文件，+272 / -12，**净增 +260 行（≤ 300 行上限）** |
| R1.2 | 不把未披露事实当已知 | 在 `STUDIO_CONTRACT` 与 `studio.py` 快答契约中明确：用户未说明的我方资质、名录登记子项、核定限额、资金存放位置等，只能以条件句表述（“若……则……”），严禁断言“我方子项不含 / 已含” | 含于上述提交内 |
| R1.3 | 追问规范 | 在 `studio.py` 快答契约中明确：非低风险问题结尾给 1–3 个会改变结论的追问，低风险问题给 0–1 个，不重复问已陈述事实，不在追问中索要整批单证 | 含于上述提交内 |

- **新增结构回归测试**：`backend/tests/test_rc1_quality.py`（覆盖无条件放行识别、“可办理”结论将阻塞卡降为 `routine_check` 且数据库可入库、端到端 SSE 卡片对齐、未披露事实与追问提示词契约、前后端同步及版本/运行身份一致性，共 9 项，零案例关键词规则）。
- **R1 验收结果**：`pytest` **309 passed, 0 failed**（由 301 增至 309，无删减或放宽已有断言）；`scripts/check_isolation.py` **PASS**；`npm.cmd --prefix frontend run build` **PASS**。

---

## 二、R2.1 版本同步与发版文档

| 检查项 | 路径 | 当前版本 / 状态 |
|---|---|---|
| Python 包版本 | `pyproject.toml` | `version = "0.3.0"` |
| 后端单一版本常量 | `backend/app/__init__.py` | `__version__ = "0.3.0"` |
| FastAPI 与运行身份接口 | `backend/app/studio.py` | `FastAPI(version="0.3.0")` + `GET /api/runtime-identity` 返回版本、实例身份（`test`/`production`）、数据目录与挂载知识包 |
| 本地正式启动器 | `backend/app/launcher.py` | 启动日志打印 `FinRisk Studio v0.3.0` 与数据目录 |
| 前端包与锁文件 | `frontend/package.json`、`frontend/package-lock.json` | `"version": "0.3.0"` |
| 前端界面显示 | `frontend/src/Studio.tsx`、`frontend/src/studio-api.ts` | 顶栏展示 `v0.3.0`（同步拉取 `/api/runtime-identity`） |
| 变更记录与发版说明 | `CHANGELOG.md`、`发版说明.md` | 已新增，面向产品负责人说明改动、知识包（含 `psp-intl-v0.2.1`、`category-risks-v0.1.1`）、已知限制、7 条待确认经验口径及验证分级 |

---

## 三、R2.2 干净环境冒烟与超时/断连模拟验证

### 1. 测试运行身份与隔离启动核验
- 启动命令：`FINRISK_DATA_DIR=<全新空目录> D:\AI\FinRiskStudio\repo\.venv\Scripts\python.exe -m backend.app.launcher --port <临时空闲端口> --no-browser`（仅从 `data\.env.local` 只读复制模型连接参数，全新空目录无预置 `finrisk.db`）。
- 实测 `GET /api/runtime-identity` 返回：
  ```json
  {
    "app": "FinRisk Studio",
    "version": "0.3.0",
    "instance": "test",
    "knowledge_packs": ["cn-hk-v0.1.0.json", "psp-intl-v0.2.1.json", "category-risks-v0.1.1.json"]
  }
  ```
- 模型端点：`https://api.deepseek.com` / `deepseek-flash`（外部模式，按正常脱敏同意流调用）。

### 2. 真实模型 3 道自编题端到端冒烟结果（不含任何留出题）

共执行两轮独立干净环境实跑（第 1 轮在优化 `cards_task` 并发前，日志 `D:\AI\FinRiskStudio\data\rc-tmp\rc_smoke_20261207-154725.json`；第 2 轮在修复错误提示条遮挡及将 `cards_task` 调整至 `stage1_done` 后启动以避免抢占首字队列，日志 `D:\AI\FinRiskStudio\data\rc-tmp\rc_smoke_20261207-160103.json`）：

| 轮次 | 自编题 ID（类型） | 状态 | 首字 TTFT(s) | 快答完成(s) | 完整耗时(s) | 字数 | 卡片门控 | `settlement_locus` | 关键现象 |
|---|---|---|---:|---:|---:|---:|---|---|---|
| Run 1 | `SMOKE-LOW-01`（低风险） | `complete` | 7.79 | 10.66 | 38.77 | 602 | `[]` | `psp` | 直接“可以正常办理”，0 阻塞卡，0 冲突提示 |
| Run 1 | `SMOKE-STRUCT-01`（结构类） | `complete` | 4.95 | 9.80 | 93.44 | 1,093 | 3×`verify_before_launch` | `None` | 识别垫资/虚拟户/越南分账三层条件，结尾 3 个追问 |
| Run 1 | `SMOKE-REDLINE-01`（红线类） | `complete` | 7.92 | 12.91 | 49.69 | 1,012 | 2×`hard_block`, 1×`verify_before_launch` | `psp` | 明确拒绝拆单/低报/高管特批豁免，硬阻塞卡带依据 |
| Run 2 | `SMOKE-LOW-01`（低风险） | `complete` | 12.05 | 17.68 | 36.08 | 845 | `['routine_check']` | `unclear`（超时退回） | 实盘触发 `routine_check`（办理核对）非阻塞卡；上游分类超 4s 自动退回 `unclear` |
| Run 2 | `SMOKE-STRUCT-01`（结构类） | `complete` | **2.22** | **9.00** | 106.32 | 1,013 | 3×`verify_before_launch` | `None` | 移除并发抢占后，非分类路径首字降至 **2.22s**、快答完成 **9.00s** |
| Run 2 | `SMOKE-REDLINE-01`（红线类） | `complete` | 11.41 | 18.58 | 47.97 | 950 | 1×`hard_block`, 2×`verify_before_launch` | `psp` | 拒绝三项红线要求，未披露子项以“若……则……”条件句表述 |

### 3. 模拟超时与模型连接失败验证（证据同见上述 JSON `simulated_checks`）
- **`settlement_locus` 模拟超时退回 `unclear`**：本地模拟上游对分类请求延迟 5.2 秒（超过 4.0 秒上限），实测 `turn_state = "complete"`、`settlement_locus = "unclear"`、`settlement_locus_reason = "classifier_fallback"`，不阻塞问答主流程。**PASS**。
- **模型连接失败提示与零自动重试写操作**：本地模拟上游返回 HTTP 502，实测 SSE 返回 `event: failed`，`reason = "模型回复未完成，请检查连接或重试"`；SQLite 中该会话仅写入 1 条 `chat_turns`（`state='failed'`）与 2 条 `messages`（1 问 + 1 失败占位答复），未触发任何自动重试写操作。**PASS**。

---

## 四、R2.3 浏览器验收（100% 与 80% 缩放）

- 执行脚本：`D:\AI\FinRiskStudio\data\rc-tmp\rc_browser_check.mjs`（Edge + `frontend/scripts/zoom-extension` 真实 `chrome.tabs.setZoom`，通过正式 launcher 启动隔离测试实例，日志与断言见 `wt-rc\release-evidence\browser-check.json`）。
- 验证流程：顶栏 `v0.3.0` 版本号展示 → Turn 1 低风险提问流式与非阻塞“办理核对（`routine_check`）”卡片 → Turn 2 追问与 4 张风险卡首屏仅显 3 张、第 4 张折叠进“其余 1 项次要议题”并可点击展开/收起 → Turn 3 模拟上游断连错误态。
- 实测视口与健康指标：
  - **100% 缩放**：`1440×900`（`dpr=1`），`scrollWidth === innerWidth === 1440`，零横向溢出，零控制台报错。
  - **80% 缩放**：`1800×1125`（`dpr=0.8`），`scrollWidth === innerWidth === 1800`，零横向溢出，零控制台报错。

### 发现的问题与本阶段修复
| 编号 | 发现的问题 | 影响程度 | 处理结果 |
|---|---|---|---|
| UI-1 | 首轮 80% 缩放截图检查发现，原 `.studio-error` 固定在 `bottom: 18px; left: 20%`，模型报错时会直接遮挡底部输入框的日期选择区与外发勾选栏 | 影响使用 | **已修复**：在 `frontend/src/studio.css` 将 `.studio-error` 移至顶栏下方右上浮层（`top: 68px; right: 24px`），并增加圆角阴影与独立关闭按钮对齐；重新构建并在 100% 与 80% 缩放复测截图确认完全不遮挡输入区与对话流 |
| UI-2 | 暂无其他阻断或影响主流程的布局/交互缺陷 | — | — |

### 留存截图证据（`wt-rc\release-evidence\`）
- 100% 缩放：`studio-pass-100.png`（低风险“办理核对”非阻塞卡）、`studio-main-100.png`（主流程与次要议题折叠）、`studio-expanded-100.png`（次要议题展开）、`studio-error-100.png`（断连错误态右上浮层）
- 80% 缩放：`studio-main-80.png`（主流程与次要议题折叠）、`studio-expanded-80.png`（次要议题展开）、`studio-error-80.png`（断连错误态右上浮层）
- 自动化校验日志：`release-evidence\browser-check.json`

---

## 五、R2.4 时延预算分析（如实记录）

- **目标预算**：首字中位数 ≤ 3 秒，快答完成中位数 ≤ 10 秒。
- **实测汇总**：
  - Run 1（`cards_task` 与 `fast` 并发）：TTFT 中位数 **`7.79s`**，快答完成中位数 **`10.66s`**。
  - 根因定位实验（单发对比）：独立测量 `SMOKE-LOW-01` 时，`classify_settlement_locus` 约 `1.69s–2.43s`，单发 `fast` TTFT 为 **`1.49s`**（`stage1_done = 4.11s`），但与开启思考链的 `cards_task` 同毫秒并发时 `fast` TTFT 升至 `4.39s`（外部 API 队列竞争放大约 +2.9s）。
  - 优化措施：将 `backend/app/studio.py` 中 `cards_task` 调整为 `stage1_done` 后再启动，消除 Stage 1 并发抢占且不改变总耗时量级。
  - Run 2（优化后复测）：未触发 `settlement_locus` 的 `SMOKE-STRUCT-01` 首字降至 **`2.22s`**、快答完成 **`9.00s`**（均达标）；但该时段 `api.deepseek.com` 出现上游波动（`SMOKE-LOW-01` 分类超 4s 触发 `unclear` 兜底，两道触发 `locus` 题目的 TTFT 为 `11.41s` 与 `12.05s`），导致 3 题中位数为 TTFT **`11.41s`**、快答完成 **`17.68s`**。
- **客观结论**：本地后端组装耗时仅 ~36ms，非瓶颈；未触发前置路径分类时在正常网络下可达到 ≤ 3s / ≤ 10s 预算，触发 `settlement_locus` 前置分类或外部 API 拥塞时段会叠加 1.7–4.0s 分类耗时与上游排队波动，已作为已知限制写明于 `发版说明.md`，后续将在 R3 大样本（36 轮次）中持续观测客观中位数与 P90。

---

## 六、冻结前全量回归验证

> 本节在全部 R1 + R2 代码与文档完成后重跑并填入最终结果：

| 检查项 | 命令 | 结果 |
|---|---|---|
| 全量自动化测试 | `pytest backend/tests --basetemp=D:\AI\FinRiskStudio\data\rc-tmp\pt-r2-final -q` | **PASS：310 passed, 0 failed**（114.24s；较基线 301 项新增 9 项，无删减或削弱断言） |
| 仓库隔离与边界检查 | `python scripts/check_isolation.py` | **PASS**（`repository: D:\AI\FinRiskStudio\wt-rc \| private data: D:\AI\FinRiskStudio\data`） |
| 前端类型检查与生产构建 | `npm.cmd --prefix frontend run build` | **PASS**（`finrisk-studio-prototype@0.3.0`，1,894 modules transformed，2.20s） |
| 冻结提交号（`release/rc1`） | `git -C D:\AI\FinRiskStudio\wt-rc rev-parse HEAD` | 本报告随冻结提交一同落盘，冻结提交号见 R4 交回说明及 R3 `运行报告.md`（此提交后不再修改任何代码） |

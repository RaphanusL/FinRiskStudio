# FinRisk Studio

FinRisk Studio 是面向跨境支付机构风控与合规团队的**本地优先（Local-First）研判、架构推演与治理工作台**。服务仅监听本机回环地址（`127.0.0.1`），所有机构档案、会话记录、评估定稿与审计日志均保存于 Git 仓库之外的独立私有目录中。

---

## 一、产品定位与核心能力

1. **方案审单与分级门控核验**
   - 立足支付机构风控与合规视角，流式输出结构化 Markdown 研判结论（支持标题、列表、引用、代码块与 GFM 表格，禁用原始 HTML 透传执行），支持一键复制完整答复。
   - 后台独立提炼我方风险议题卡与复核修正提示；门控按四级分类：`hard_block`（硬阻塞）、`verify_before_launch`（上线前补证）、`commercial_mitigation`（商业缓释）与 `routine_check`（办理核对，非阻塞），法定硬阻塞由数据库触发器禁止内部豁免。
   - 右侧“对客方案提示（商户自担）”与我方内部风险卡严格隔离，提供仅复制商户自担条目的独立复制入口。
2. **多方案架构沙盒（Design Sandbox）**
   - 基于当前所挂载的机构档案（现有持牌资质与账户基线）及可配置的**架构推演边界条件**（引入外部持牌机构分段协作、配置合作银行隔离专户 / VA、调整合同关系与贸易申报结构、纳入拟新增牌照假设），正向推演 2–3 套异构可落地的合规资金编排架构并输出横向对比表。
   - 沙盒推演过程不污染正式机构档案与历史审计表；支持在右栏预览各方案的内存路径草图（区分现有主体与拟接入假设节点），选定目标方案后自动生成计划态待确认档案变更项并切回“方案审单”模式深入核验。
   - 内置反规避红线拦截机制，自动识别并剔除资金池不出境轧差、分拆申报、无牌贴牌代收等违规路径。
3. **评估定稿与双受众隔离导出**
   - 支持将“方案审单”轮次转入正式评估草稿，逐项记录合规/风控审批结论与整改待办（关闭待办须关联已核验证据）；定稿时生成 SHA-256 不可变快照指纹并支持修订分支差异对比。
   - 导出“对客简报”与“内部备忘录”双受众版本；对客简报受 SQLite 授权边界与出站门控约束，不混入我方内部风险议题、未核验控制或机构私有口径。
4. **法规时点检索、机构私有口径与变更冲击排查**
   - 内置带 SHA-256 校验的只读公开知识包（中港核心法规与判例、国际反洗钱与代理行标准、重点品类与结构口径、合规架构模式库），基于 SQLite CJK-Bigram FTS5 支持按业务发生日切片检索。
   - 支持维护工作区私有口径（银行承做条款、外聘法律意见、机构口径、历史经验）及复核到期提醒，并按法规变更或控制失效自动扫描受影响的走廊、控制与已定稿评估。

---

## 二、快速启用指南（免命令行）

Windows 桌面端提供零命令行依赖的双击启动入口（推荐 100% 或 80% 浏览器缩放）：

### 1. 日常正式使用：双击 `start-studio.cmd`
- 位于本仓库根目录，首次双击将依次自动完成四项环境自检：① 检查 `.venv` 虚拟环境（缺失时自动调用系统 Python 3.11+ 创建并安装后端依赖）；② 复用已构建的 `frontend\dist\index.html`（免 Node 运行；缺失时如已安装 `npm.cmd` 自动构建）；③ 自动初始化同级仓库外私有目录 `..\data\finrisk.db` 及公开知识包；④ 启动本地服务（默认端口 `18761`）并自动打开浏览器。

### 2. 隔离沙盒试用：双击 `start-sandbox-trial.cmd`
- 面向版本试用、演示或架构演练场景：强制将 `FINRISK_DATA_DIR` 指向同级独立目录 `..\data-trial`，并在独立端口 `18765` 启动，与正式私有数据库 `..\data\finrisk.db` 完全物理隔离。
- 若正式目录已存在 `..\data\.env.local` 且试用目录尚无该文件，脚本仅只读复制模型连接参数 `.env.local`，**不读取、不复制、不写入正式业务数据库**。

### 3. 首次启动后的可视化初始化
1. **配置模型连接**：点击首屏《系统初始化引导》中的“配置模型连接”或右上角模型状态徽标，从**服务端点预设**中选择 `DeepSeek 官方接口`、`阿里云百炼（兼容接口）`、`硅基流动（兼容接口）`、`OpenRouter（兼容接口）`、`OpenAI 官方接口`、`本机 Ollama 离线服务` 或 `自定义 OpenAI 兼容接口`；后端自动清洗多余斜杠及末尾 `/chat/completions`，并提供按状态码分级的连通性诊断。
2. **创建机构档案**：在左栏点击“新建”，按机构实际情况选用初始化模板（`境外单牌照机构（香港 MSO）`、`港新双枢纽持牌机构（香港 MSO + 新加坡 MPI）` 或 `空白机构档案`），系统自动预建法人主体、持牌资质及待核账户骨架；可点击“设为默认档案”以便新建会话时自动挂载。
3. **选用示例场景**：首屏空白会话区提供 3 类典型业务示例卡片，点击即可切换至对应模式并将脱敏示例填入输入框供审阅编辑（不会自动发送）。

---

## 三、数据物理隔离与出站脱敏机制

### 目录物理隔离

| 目录 | 归属 | 存储内容 |
|---|---|---|
| `<repo>/`（本仓库） | Git 版本受控 | 应用代码、只读公开知识包（`knowledge_packs/`）、数据库迁移脚本、测试与文档 |
| `../data/`（正式私有目录，可由 `FINRISK_DATA_DIR` 指定） | **独立于 Git 之外** | 正式私有数据库 `finrisk.db`、模型凭据 `.env.local`、本地热备份与运行日志 |
| `../data-trial/`（隔离试用目录） | **独立于 Git 之外** | 仅由 `start-sandbox-trial.cmd` 使用的独立试用数据库与配置 |

- 启动与打开数据库时强制校验 `FINRISK_DATA_DIR` 不得位于任何 Git 工作树或裸库内部，禁止符号链接与目录联接穿透。
- 运行身份接口 `GET /api/runtime-identity` 仅返回版本号、运行实例标识（`test` / `production`）、隔离布尔标识与目录/库文件基名，不暴露宿主磁盘绝对路径。

### 出站脱敏门控（`EgressGate`）

- 统一兼容 OpenAI 协议端点，自动区分本机回环离线模型（如 Ollama `http://127.0.0.1:11434/v1`）与外部远程 API，顶栏常驻标明当前端点模式，详细数据边界说明展示于模型配置弹窗内。
- 使用外部远程模型时，发送前必须勾选脱敏确认，且在模型配置或所挂载的机构档案发生变更后强制重新确认外发脱敏范围。
- `EgressGate` 在发包前对载荷执行确定性校验，拦截 `local_only` 材料、`confidential` / `restricted_str` 敏感数据、证件号/银行卡号等敏感模式及自定义拦截词，并将放行/拦截决策与载荷摘要记入本地 `egress_audit_log`。

---

## 四、工程治理与开发者验证附录

### 环境要求

- **操作系统**：Windows 10 / 11
- **Python**：3.11 及以上（推荐 3.12，内置支持 FTS5 的 SQLite）
- **Node.js**：20 及以上（仅重新构建前端静态资源与运行浏览器验收脚本时需要；已有 `frontend/dist` 时日常运行不依赖 Node）

### 手动命令行初始化与环境变量

```powershell
# 1. 创建虚拟环境并安装后端依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pip install pytest

# 2. 安装前端依赖并构建静态资源（生成 frontend/dist）
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build

# 3. 初始化同级私有目录 ../data/ 与 SQLite 数据库、公开知识包
.\.venv\Scripts\python.exe -X utf8 scripts/init_workspace.py

# 4. 命令行启动本地服务（可选参数：--port 18761 / --no-browser / --rebuild）
.\.venv\Scripts\python.exe -X utf8 -m backend.app.launcher
```

`../data/.env.local` 支持的主要配置项（同名系统环境变量优先）：

| 配置项 | 说明 |
|---|---|
| `FINRISK_ENDPOINT` | OpenAI 兼容端点根地址（本机 Ollama 如 `http://127.0.0.1:11434/v1`；外部 API 填服务商 HTTPS `/v1` 地址） |
| `FINRISK_MODEL` | 模型标识（本机填 `ollama list` 名称，外部填服务商模型名） |
| `FINRISK_API_KEY` | 外部模型 API Key；本机无鉴权服务留空 |
| `FINRISK_BLACKLIST` | 自定义外发拦截词，多个词用英文逗号分隔，留空表示不额外追加 |
| `FINRISK_DATA_DIR` | （可选环境变量）覆盖默认同级 `../data` 私有目录路径，须位于 Git 仓库之外 |

### 自动化测试与发布门禁命令

```powershell
# 全量后端自动化测试（Windows 建议将 --basetemp 指向仓库外临时目录）
.\.venv\Scripts\python.exe -m pytest backend/tests -q --basetemp "..\data\pytest-tmp"

# 仓库隔离与历史基线锁定校验
.\.venv\Scripts\python.exe scripts/check_isolation.py

# 公开知识包与检索基线回归测试
.\.venv\Scripts\python.exe scripts/measure_retrieval.py

# 前端 TypeScript 校验与生产构建
npm.cmd --prefix frontend run build

# 顶栏模型状态徽标 100% / 80% 缩放验收
node frontend/scripts/audit-endpoint.mjs
```

### 文档导航

- **版本发布说明**：[发版说明.md](发版说明.md)
- **版本变更记录**：[CHANGELOG.md](CHANGELOG.md)
- **盲测与离线评测说明**：[evals/README.md](evals/README.md)
- **阶段验收与历史归档**：[docs/history/](docs/history/)
- **自动化与浏览器验收证据**：[docs/release-evidence/](docs/release-evidence/) 与 [docs/evidence/](docs/evidence/)

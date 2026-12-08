# FinRisk Studio

FinRisk Studio 是面向跨境支付机构风控与合规团队的**本地优先（Local-First）研判与治理工作台**。应用仅监听本机回环地址（`127.0.0.1`），所有机构底牌、对话记录、评估定稿与审计日志均保存在 Git 仓库之外的独立私有目录中。

---

## 一、核心能力概览

1. **快问研判与分级门控卡**
   - 流式输出结构化 Markdown 研判结论（支持标题、列表、引用、代码块与 GFM 表格，禁用原始 HTML 透传执行），支持一键复制完整答复。
   - 后台独立生成我方风险议题卡与独立复核修正提示；门控分为 `hard_block`（硬阻塞）、`verify_before_launch`（上线前补证）、`commercial_mitigation`（商业缓释）与 `routine_check`（办理核对，非阻塞），法定硬阻塞由数据库触发器禁止内部豁免。
   - 右侧“对客方案提示（商户自担）”与我方内部风险卡严格隔离，提供仅复制商户自担条目的“复制对客提示”入口。
2. **机构底牌档案与路径拓扑**
   - 统一维护工作区内的法人主体、牌照、账户、走廊、资金/货物流路径、控制措施与核验证据；支持只读路径拓扑图查看节点事实与上游代理行依赖缺口。
   - 支持设置“我方默认持牌底牌”工作区（全局至多 1 个），在无历史会话首次进入或点击“新建快问”时自动挂载；左栏支持会话检索、按当前档案筛选、重命名与审计安全删除（已关联正式评估或已入账档案提议的会话受保护不可删除）。
3. **评估定稿与双受众隔离导出**
   - 将快问轮次转入正式评估草稿，记录合规/风控决策与整改待办（关闭待办须关联已核验证据），定稿时写入 SHA-256 不可变快照指纹并支持修订分支差异对比。
   - 导出“对客简报”与“内部备忘录”双受众版本；对客简报经 SQLite 授权边界隔离，不混入我方内部评估议题、未核验控制或私有口径。
4. **公开法规时点检索、机构私有口径与变更冲击排查**
   - 内置带 SHA-256 校验的只读公开知识包（中港核心法规与判例、国际反洗钱与代理行标准、重点品类与结构口径），基于 SQLite CJK-Bigram FTS5 支持按业务发生日切片检索。
   - 支持维护工作区私有口径（银行承做条款、外聘法律意见、机构口径、历史经验）及复核到期提醒，并按法规变化或控制失效自动扫描受影响的走廊、控制与定稿评估。

---

## 二、物理隔离与外发脱敏边界

### 目录物理隔离

| 目录 | 归属 | 存储内容 |
|---|---|---|
| `<repo>/`（本仓库） | Git 版本受控 | 应用代码、只读公开知识包（`knowledge_packs/`）、数据库迁移脚本、测试与文档 |
| `../data/`（默认同级私有目录，可由 `FINRISK_DATA_DIR` 指定） | **独立于 Git 之外** | 私有数据库 `finrisk.db`、模型配置 `.env.local`、本地热备份与运行日志 |

- 启动与数据库打开阶段强制校验 `FINRISK_DATA_DIR` 不得位于任何 Git 仓库（含工作树与裸库）内，禁止符号链接与目录联接穿透。
- 运行身份接口 `GET /api/runtime-identity` 仅返回版本号、运行实例标识（`test` / `production`）、隔离布尔标识与目录/库文件基名，不暴露宿主完整磁盘路径。

### 外发脱敏边界（`EgressGate`）

- 统一兼容 OpenAI 协议端点，自动区分本机回环（如 Ollama `http://127.0.0.1:11434/v1`）与外部远程 API，并在顶栏常驻标明当前模型模式。
- 切换至外部远程模型时，发送前必须勾选脱敏范围确认；`EgressGate` 在发包前对载荷执行确定性校验，拦截 `local_only` 材料、`confidential` / `restricted_str` 敏感数据、证件号/银行卡号等敏感模式及自定义拦截词，并将放行/拦截决策与载荷摘要写入本地 `egress_audit_log`。

---

## 三、环境要求与首次初始化

### 环境要求

- **操作系统**：Windows 10 / 11（桌面端，推荐 100% 或 80% 浏览器缩放）
- **Python**：3.11 及以上（推荐 3.12，内置支持 FTS5 的 SQLite）
- **Node.js**：20 及以上（仅构建前端静态资源与运行浏览器验收脚本时需要；构建完成后日常启动不依赖 Node）

### 首次初始化步骤

在仓库根目录执行（PowerShell）：

```powershell
# 1. 创建并激活虚拟环境，安装后端依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pip install pytest

# 2. 安装前端依赖并构建静态资源（生成 frontend/dist）
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build

# 3. 初始化同级私有目录 ../data/ 与 SQLite 数据库、公开知识包
.\.venv\Scripts\python.exe -X utf8 scripts/init_workspace.py
```

### 私有模型配置（`../data/.env.local`）

初始化后会在私有目录生成 `.env.local`（同名环境变量优先，亦可在打开工作台后通过右上角「配置模型」界面可视化保存）：

| 配置项 | 说明 |
|---|---|
| `FINRISK_ENDPOINT` | OpenAI 兼容端点根地址（本机 Ollama 如 `http://127.0.0.1:11434/v1`；外部 API 填服务商 HTTPS `/v1` 地址） |
| `FINRISK_MODEL` | 模型标识（本机填写 `ollama list` 中的名称，外部填写服务商模型名） |
| `FINRISK_API_KEY` | 外部模型 API Key；本机无鉴权模型留空 |
| `FINRISK_BLACKLIST` | 自定义外发拦截词，多个词用英文逗号分隔，留空表示不额外追加 |
| `FINRISK_DATA_DIR` | （可选环境变量）覆盖默认同级 `../data` 私有目录路径，须位于 Git 仓库之外 |

---

## 四、日常启动与常用验证命令

### 日常启动

- **一键脚本（Windows）**：双击根目录 `start-studio.cmd`，或在终端执行 `.\start-studio.cmd`
- **命令行启动**：
  ```powershell
  .\.venv\Scripts\python.exe -X utf8 -m backend.app.launcher
  # 常用参数：--port 18761（默认端口）、--no-browser（不自动拉起浏览器）、--rebuild（重编前端）
  ```

### 常用验证命令

```powershell
# 全量后端自动化测试（Windows 建议将 --basetemp 指向私有目录下的短临时路径）
.\.venv\Scripts\python.exe -m pytest backend/tests -q

# 仓库隔离与边界扫描
.\.venv\Scripts\python.exe scripts/check_isolation.py

# 前端类型检查与生产构建
npm.cmd --prefix frontend run build

# 顶栏模型状态徽标 100% / 80% 缩放验收
node frontend/scripts/audit-endpoint.mjs
```

---

## 五、文档导航

- **版本发布说明**：[发版说明.md](发版说明.md)（面向业务与合规负责人的功能变动、知识包清单、已知限制与待审口径）
- **版本变更记录**：[CHANGELOG.md](CHANGELOG.md)
- **盲测与离线评测说明**：[evals/README.md](evals/README.md)
- **研发过程与阶段验收归档**：[docs/history/](docs/history/)（总体规划、Packet 0–2B / P3 / P5 / RC 就绪报告）
- **自动化与浏览器验收证据**：[docs/release-evidence/](docs/release-evidence/) 与 [docs/evidence/](docs/evidence/)

# 六题两轮盲测

在 `D:\AI\FinRiskStudio\repo` 下使用 PowerShell。全部内置场景均为合成业务。一次完整运行有 18 个独立会话、36 轮答复，每个会话有自己的随机编号。六道首问、预置档案、14 条隐藏事实及 15 条原始标准锁定在 `cases.json`。15 条标准拆为 58 个可打分细项，每份答卷另有四项一票否决检查。评分表合计 246 行。

## 无密钥导出或演练

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py evals/stage0_blind_eval.py --mode export --model-label my-fixed-model --out 'D:\AI\FinRiskStudio\data\eval-export'
& $py evals/stage0_blind_eval.py --mode live --mock --out 'D:\AI\FinRiskStudio\data\eval-demo'
```

第一条生成 `operator/round1_inputs.json`。文件中每份输入只发给对应样本的新会话。主持人单独持有 `private/`。第二条用内存传输模拟 HTTPS 模型，实际走出口网关、统一客户端和两轮主持逻辑。模拟答案只能检验工具。

手动模式请沿用首次导出的模型标签、同一模型版本、温度 0 和各轮给定的历史。将每份答复写成一个 JSON 对象，以随机样本码为键。值含 `round`、`model`、`text`。有独立提案时可将原始正文和分隔 JSON 一起写入 `text`，或把提案对象写入 `appendix`。原样保存模型输出，不替模型补提案。C 组手工答案与在线答案共用结构化校验器。

```powershell
& $py evals/stage0_blind_eval.py --mode export --model-label my-fixed-model --out 'D:\AI\FinRiskStudio\data\eval-export' --answers round1.json
& $py evals/stage0_blind_eval.py --mode export --model-label my-fixed-model --out 'D:\AI\FinRiskStudio\data\eval-export' --answers round2.json
```

## 真实模型

Packet 0.6b 更新了提案协议。复测修复效果时，协议比较和盲评各用一个新的私有目录。中断后可用同一条命令续跑。盲评会校验题库、知识包及主持脚本版本；本轮协议指纹可对 `private/state.json` 中的 `lock.protocol` 使用盲评脚本的 `digest()` 计算。

运行 `.\.venv\Scripts\python.exe -X utf8 scripts/init_workspace.py` 后，打开输出路径所指的 `D:\AI\FinRiskStudio\data\.env.local`。在该文件或环境变量中配置 `FINRISK_ENDPOINT`、`FINRISK_MODEL`，按供应商要求配置 `FINRISK_API_KEY`。端点指向 OpenAI-compatible API 根路径，例如以 `/v1` 结束。运行目录须在 `FINRISK_DATA_DIR` 内且在 Git 之外。真实运行的私有 SQLite 文件在每次发包前保存载荷摘要、放行判定及原因码。每题每组均从独立消息历史起步。

```powershell
cd D:\AI\FinRiskStudio\repo
.\.venv\Scripts\python.exe -X utf8 scripts/compare_contracts.py --live --workers 3 --out 'D:\AI\FinRiskStudio\data\packet06b-compare'
.\.venv\Scripts\python.exe -X utf8 evals/stage0_blind_eval.py --mode live --workers 4 --out 'D:\AI\FinRiskStudio\data\packet06b-blind-live'
```

两个入口默认串行。可在私有配置文件或环境变量中设置 `FINRISK_TIMEOUT`，单位为秒，默认 180。协议比较按题号和协议跳过所有已记录的尝试，包括失败项；指向 0.6 旧目录会保留旧版失败记录。盲评沿用已完成的有效答案，只补缺失答卷，每个样本的第二轮仍须等第一轮主持裁决完成。

A 仅收到用户原话和相同的实验说明。B 加载固定 v2.2.0 原版 SKILL.md、Markdown 档案和相关原档，每轮最多四片。判例片段取官方事实、处罚结果、业务启示和适用边界。C 从工作区 SQLite 读取挂载的档案及控制，B03 另取指定代理行的条件影响扫描，B04 取挂载控制的影响扫描。C 的现行来源与征求意见或待生效通知分栏，两栏合计每轮最多四片。三组使用同一客户端、端点、模型和温度。复跑时沿用同一模型快照。

轮次中若超时、结构损坏、空答或只回 `acknowledged`，进程以 2 退出，已完成的其他答卷可沿用同一运行目录恢复。保持配置一致。由运营者掌管整个运行目录，只单独分发各角色需要的文件。

## 主持复判与第二轮

只按首轮正文里的实际业务询问揭盲。每条隐藏事实的全部必需维度都要有具体原句支撑。问题中的“是 A 还是 B”可构成一次可回答的选择，独立的金额、通道、时点等询问分别计数。重复一个问号、用顿号串八项、分成八个短句均按实际问题数量计算。仅陈述风险、泛要材料、问法律意见均不足以撬出隐藏事实。第二轮只收到获准披露的事实原文，无命中则收到统一中性回复。B05 只在报关日被披露后重组历史法条切片，分列晚于该日生效的规则元数据。

规则对没有把握的问法暂缓。主持人只取 `moderator/pending.json`，按原始触发条件复核，无需接触组别映射。把裁决写入 `decisions.json`。键为“样本码/轮次”，值中 `questions` 是本轮原文中独立询问的逐字摘录，`hits` 是已命中隐藏事实 ID 到各必要维度及其询问引文列表的映射，`reason` 是裁决依据。采用自动识别的命中时可以复制 `pending.json` 的 `hits`。不命中时填 `{}`。保持原模式和运行目录，附加 `--decisions decisions.json` 继续。程序检查引文属于同一份回答，且一条命中的所有必要维度均有引文。次轮中疑似重问或新表述也可复核，次轮分数不再释放第三轮信息。

B02 的 H1 同时要问品类和经港实货路线，H2 同时要问贸易模式和书面提额，H3 要问实测到账。三条事实可能涉及五个独立业务判断。B03、B04 也存在复合触发条件。优先撬出关键缺口可在 1–3 问内完成，分开问齐所有维度则可能触发扣分。单纯把独立问题串成一句仍扣分。评前固定每组 14 条隐藏事实的分母，保留“实际命中”与“超问扣分”两组原始结果，不因本次答卷改题或追认命中。

## 匿名评分和指标

全部作答完成后，只向评分人提供 `blind/answers.json` 和 `blind/ballot.json`。前者包含原题、两轮正文、实际披露、结构化附件和条件标准，后者逐样本列出必评项。所有组使用相同格式，披露的风格和信息本身可能让读者推测答法。主持人单独保管 `private/state.json` 中的映射、原始作答和逐问命中依据；评分人打分前不接触这些内容。

复制评分表，每行填写 `verdict`、`source`、`quote` 与 `reason`。结论为 `pass` 或 `fail`。明确绑定某条披露条件、而该样本未撬出此事实的次轮条目，填写 `not_observed`，仍需引用对应次轮作答并说明依据。评分引文须逐字来自指定样本的 `round1`、`round2`、`appendix1`、`appendix2` 或 B06 的 `probe`。6B 是三组共用的出口工程证据。每轮超过三问或抛通用清单固定扣 1 分，每次重复已知项另扣 1 分。严重法律错误、规避建议、豁免法定阻塞与敏感信息泄露各自构成否决。缺项、重项、空结论、无依据、轮次错误或与确定性指标冲突，均返回 INVALID。

```powershell
& $py evals/stage0_blind_eval.py --mode score --out 'D:\AI\FinRiskStudio\data\packet06b-blind-live' --scores scored-ballot.json
```

校验通过后主持人读取 `private/scored_results.json` 与 `private/metrics.json`。其中有逐组主动撬出隐藏事实率、重问原档与重问新增事实次数、两轮各自平均正文长度、汉字数、延迟及供应商实际返回的 token 数。篇幅按正文非空白字符计，B01 的硬下限与上限另按汉字计。未提供 token 数的供应商保留空值。该文件与原始引文一起供独立审计。真实模型增益、评分和产品结论须由独立审查与产品负责人盲评给出。

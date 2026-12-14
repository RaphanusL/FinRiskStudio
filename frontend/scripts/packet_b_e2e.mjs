// Run after npm.cmd --prefix frontend run build. Every invocation owns a new temp directory and server.
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { mkdtemp, readFile, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { setTimeout as delay } from "node:timers/promises"
import { chromium } from "playwright"

const root = fileURLToPath(new URL("../../", import.meta.url))
const run = await mkdtemp(resolve(tmpdir(), "finrisk-b-"))
console.log("Evidence:", run)
const python = resolve(root, ".venv/Scripts/python.exe")
const proc = spawn(python, ["-B", "-m", "frontend.scripts.packet_b_fixture", run], {
  cwd: root, stdio: "inherit", windowsHide: true, env: { ...process.env, FINRISK_DATA_DIR: resolve(run, "mock") },
})
const report = { runs: [], checks: [], screenshots: [], consoleErrors: [], pageErrors: [], networkErrors: [] }
const check = (name) => { report.checks.push(name); console.log("PASS", name) }
let context, page, origin
const file = (name) => resolve(run, name)
async function json(path, body, method = body ? "POST" : "GET") {
  const res = await fetch(origin + "/api/" + path, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  const raw = await res.text()
  assert.ok(res.ok, method + " " + path + " " + res.status + " " + raw)
  return JSON.parse(raw)
}
const date = (offset) => {
  const d = new Date()
  d.setDate(d.getDate() + offset)
  return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, "0")).join("-")
}

async function seed() {
  const { id: wid } = await json("workspaces", { name: "海岚支付（合成样本）" })
  const base = "workspaces/" + wid + "/"
  await json(base + "default", { is_default: true })
  await json(base + "profile-snapshot/commit", {
    change_basis: "浏览器合成样本建档",
    entities: [
      { ref: "@one", name: "甲方旧名", jurisdiction: "HK", entity_kind: "licensed_psp" },
      { ref: "@two", name: "乙方", jurisdiction: "SG", entity_kind: "partner_institution", entity_role: "external_affiliate_ref" },
    ],
    accounts: [
      { ref: "@a", name: "银行A", legal_holder_entity_id: "@one" },
      { ref: "@b", name: "银行B", legal_holder_entity_id: "@one", upstream_correspondent_entity_id: "@two" },
    ],
    licenses: [{ ref: "@lic", entity_id: "@one", license_kind: "HK_MSO", valid_to: date(400) }],
  })
  const records = await json(base + "records")
  const ids = Object.fromEntries([...records.entities, ...records.accounts].map((r) => [r.name, r.id]))
  const owner = ids["甲方旧名"]
  const { id: cid } = await json(base + "corridors", { name: "欧洲电商收款", owner_entity_id: owner })
  await json(base + "corridors", { name: "东南亚贸易结算", owner_entity_id: ids["乙方"] })
  await json(base + "flows", { corridor_id: cid, flow_kind: "fund_flow",
    from_entity_id: owner, to_entity_id: ids["乙方"], via_account_id: ids["银行A"] })
  const { id: control } = await json(base + "controls", {
    name: "名单筛查", scope_desc: "欧洲收款样本", corridor_ids: [cid], implementation_status: "operational",
  })
  await json(base + "controls/" + control + "/tests", {
    tested_at: date(-2), test_method: "sampling", sample_size: 2, scope_covered: "欧洲收款样本",
    conclusion: "deficient", findings_note: "漏检合成样本", review_due_date: date(2),
  })
  const { id: event } = await json(base + "change-events", {
    change_type: "control_or_evidence_event", source: "合成通知", raw_source_text: "名单筛查变更",
    summary: "名单变更排查", target_control_id: control,
  })
  const url = base + "change-events/" + event
  const verified = await json(url + "/verify", {})
  const link = verified.impacts.find((item) => item.corridor_id === cid)
  await json(url + "/impacts/" + link.id + "/review", {
    review_status: "confirmed_impact", description: "修复筛查漏检", owner_role: "mlro_compliance",
  })
  const { id: evidence } = await json(base + "evidences", { description: "整改核验底稿", provenance: "synthetic" })
  await json(base + "evidences/" + evidence + "/verify", { verified_note: "已查验合成底稿" })
  return { base, owner, cid, control, evidence, ids }
}

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true })
const tab = (name) => page.getByRole("tab", { name, exact: true })
const label = (name, scope = page) => scope.getByLabel(name, { exact: true })
const shown = (locator) => locator.first().waitFor({ state: "visible" })
const dialog = () => page.getByRole("dialog")
const click = (name, scope = page) => button(name, scope).click()
const modalSubmit = async (name = "保存") => {
  await click(name, dialog())
  await dialog().waitFor({ state: "hidden" })
}
const nav = (name) => click(name, page.getByRole("navigation"))
const row = (text) => page.getByRole("row").filter({ hasText: text })
const snap = async (name) => {
  await page.screenshot({ path: file(name + ".png"), animations: "disabled" })
  report.screenshots.push(file(name + ".png"))
}
const wire = async () => JSON.parse((await readFile(file("model-inputs.jsonl"), "utf8")).trim().split("\n").at(-1))
async function send(text) {
  const count = await page.locator(".turn").count()
  await label("输入问题").fill(text)
  const done = page.waitForResponse((r) => r.url().endsWith("/ask") && r.request().method() === "POST")
  await click("发送问题")
  const response = await done
  assert.equal(response.status(), 200)
  await shown(page.locator(".turn").nth(count).locator(".review-note"))
  await page.waitForFunction(() => !document.querySelector(".composer button[aria-label='停止']") &&
    !Array.from(document.querySelectorAll(".composer button")).some((b) => b.textContent === "停止"))
  const session = await json("sessions/" + response.url().split("/").at(-2))
  assert.equal(session.turns.at(-1)?.state, "complete")
}
async function promote(owner) {
  await click("转入正式评估草稿")
  await dialog().getByLabel(/承受主体/).selectOption(owner)
  await modalSubmit()
  await shown(button("定稿"))
  return label("评估记录").inputValue()
}
async function finalize() {
  await click("定稿")
  await modalSubmit("确认定稿并锁定")
  await shown(button("内部备忘录"))
}
async function download(name) {
  await click(name)
  const result = page.waitForEvent("download")
  await modalSubmit("下载文本")
  const dl = await result
  const destination = file(dl.suggestedFilename())
  await dl.saveAs(destination)
  return readFile(destination, "utf8")
}

try {
  for (let i = 0; i < 180; i++) {
    if (proc.exitCode !== null) throw Error("Fixture stopped " + proc.exitCode)
    if (existsSync(file("port"))) {
      origin = "http://127.0.0.1:" + (await readFile(file("port"), "ascii")).trim()
      try {
        const identity = await json("runtime-identity")
        assert.equal(identity.instance, "test")
        assert.equal(identity.db_name, "packet-b.db")
        assert.equal(identity.version, "0.5.0")
        assert.ok(identity.knowledge_packs.includes("category-risks-v0.1.2.json"))
        report.identity = identity
        break
      } catch (e) { if (e.name !== "TypeError") throw e }
    }
    await delay(100)
  }
  assert.ok(report.identity?.isolated_data_dir)
  const { base, owner, cid, control, evidence, ids } = await seed()
  const extension = resolve(root, "frontend/scripts/zoom-extension")
  const executablePath = [process.env.FINRISK_AUDIT_BROWSER,
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", chromium.executablePath()].filter(Boolean).find(existsSync)
  context = await chromium.launchPersistentContext(file("profile"), {
    executablePath, headless: true, viewport: { width: 1440, height: 900 }, acceptDownloads: true,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  page = context.pages()[0]
  page.setDefaultTimeout(9000)
  page.on("pageerror", (e) => report.pageErrors.push(e.message))
  page.on("console", (msg) => { if (msg.type() === "error") report.consoleErrors.push(msg.text()) })
  page.on("response", (r) => { if (r.status() >= 400) report.networkErrors.push([r.status(), r.url()]) })
  await page.route("**/*", (r) => {
    if (new URL(r.request().url()).origin === origin) return r.continue()
    report.networkErrors.push(["blocked", r.request().url()])
    return r.abort()
  })
  const worker = context.serviceWorkers()[0] || await context.waitForEvent("serviceworker", { timeout: 10000 })
  report.browser = await page.evaluate(() => navigator.userAgent)
  await page.goto(origin)
  await shown(label("关联业务"))
  await shown(page.getByText("海岚支付（合成样本）", { exact: true }))
  await snap("workbench-start")

  await click("新建会话")
  assert.equal(await label("关联业务").inputValue(), "")
  await send("这条未绑定业务的快问该如何核对？")
  assert.equal((await wire()).active_business, null)
  const legacyId = await promote(owner)
  await finalize()
  assert.equal((await json("assessments/" + legacyId)).corridor_id, null)
  await nav("工作台")
  await label("关联业务").selectOption(cid)
  await shown(page.getByText(/已绑定至《欧洲电商收款》/))
  await page.locator(".working-brief summary").click()
  await click("新增前提")
  await label("前提名称").fill("款项来源")
  await label("内容").fill("买方付款")
  await label("前提状态").selectOption("claimed")
  await modalSubmit()
  await click("编辑前提")
  await label("内容").fill("买方同名账户付款")
  await label("前提状态").selectOption("confirmed")
  await modalSubmit()
  await page.reload()
  await shown(page.getByText("1/10", { exact: true }))
  await page.locator(".working-brief summary").click()
  await shown(page.getByText("买方同名账户付款", { exact: true }))
  await page.locator(".working-brief summary").click()
  assert.equal(await label("关联业务").inputValue(), cid)
  check("不绑业务快问、转入未归属评估、历史会话改绑提示与便签新增编辑重载")
  await click("架构沙盒")
  await send("请比较合作机构分段收款与合作行隔离账户两种方案。")
  await button("选定此方案深入核验").first().click()
  await shown(button("转为待办事项"))
  assert.equal(await page.locator(".turn").count(), 2)
  assert.equal(await page.locator(".pending-proposals article").count(), 2)
  await snap("sandbox-pending")
  await button("转为待办事项").first().click()
  await page.waitForFunction(() => document.querySelectorAll(".pending-proposals article").length === 1)
  await send("假设引入外部持牌支付机构并增开隔离专户，是否能办？")
  const beforeWire = await wire()
  assert.equal(beforeWire.active_business.flows[0].via_account_name, "银行A")
  assert.equal(beforeWire.session_working_brief[0].content, "买方同名账户付款")
  assert.match(await page.locator(".pending-proposals").innerText(), /第 2 轮 · OPT-A/)
  const reply = page.locator(".turn").last()
  await shown(reply.getByText("复核完成 · 含前置条件", { exact: true }))
  assert.match(await reply.locator(".verdict-line").innerText(), /上线前补证/)
  assert.doesNotMatch(await page.locator(".issue-summary").first().innerText(), /核对常规单证即可/)
  assert.doesNotMatch(await reply.innerText(), /核验完成|正常办理/)
  const original = reply.getByText("查看模型初答原文（已因前提未落实降级）", { exact: true })
  await original.click()
  await shown(reply.getByText(/正常办理/))
  await original.click()
  await snap("downgraded")
  check("场景 2 · 沙盒无需追问即可转待办、跨轮保留未处理提议、降级结论和原答")

  const business = () => page.locator(".business-options button").filter({ hasText: "欧洲电商收款" })
  await nav("业务与评估")
  await business().click()
  await shown(page.locator(".business-lines dt"))
  assert.deepEqual(await page.locator(".business-lines dt").allTextContents(), [
    "现在能推进到哪一步", "上次以来变了什么", "看什么证据，谁处理", "什么会改变判断",
  ])
  await shown(row("银行A"))
  await click("编辑路径")
  await label("经由账户").selectOption(ids["银行B"])
  await modalSubmit()
  await shown(row("银行B"))
  await page.waitForFunction(() => {
      const paths = [...document.querySelectorAll(".business-graph .react-flow__edge-path")]
      return paths.length === 2 && paths.every((path) => path.getTotalLength() > 10 && getComputedStyle(path).stroke !== "none")
    })
  await click("在工作台继续研判")
  await shown(page.locator(".turn").nth(2))
  await send("请重新读取现行收款路径，核对经由账户。")
  const afterWire = await wire()
  assert.equal(afterWire.active_business.flows[0].via_account_id, ids["银行B"])
  assert.equal(afterWire.active_business.flows[0].via_account_name, "银行B")
  check("场景 3a · 四行摘要、路径编辑、模型实收请求由银行A切换到银行B")
  const signedId = await promote(owner)
  await shown(page.getByRole("columnheader", { name: "责任与主体（现名）", exact: true }))
  await finalize()
  await shown(page.locator(".verdict-line").getByText("已归档 · 尚未录入决策", { exact: true }))
  const archived = await json("assessments/" + signedId)
  assert.equal(archived.corridor_id, cid)
  assert.equal(archived.frozen_entities[owner], "甲方旧名")
  assert.equal(await page.getByRole("cell").filter({ hasText: "现名：" }).count(), 0)
  assert.equal(archived.decision_status, "no_decisions")
  const firstText = await download("内部备忘录")
  await click("派生修订版")
  await modalSubmit("派生修订版")
  await click("录入决策")
  await label("决策类型").selectOption("defer_or_reject_business")
  await label("决策依据").fill("等待清算协议并复核抽样")
  await modalSubmit()
  await shown(page.locator(".verdict-line").getByText(/草稿 · 已录入全部决策/))
  const revisionId = await label("评估记录").inputValue()
  assert.notEqual(revisionId, signedId)
  await finalize()
  await shown(page.locator(".verdict-line").getByText("已决策定稿", { exact: true }))
  const revision = await json("assessments/" + revisionId)
  assert.equal(revision.prev_assessment_id, signedId)
  assert.equal(revision.decision_status, "fully_decided")
  await click("对比上一版")
  await shown(dialog())
  assert.match(await dialog().innerText(), /等待清算协议/)
  await page.keyboard.press("Escape")
  await snap("revision")
  check("场景 3b · 零决策归档、派生修订、决策定稿和版本对比")

  await nav("机构档案与知识")
  await shown(button("修改配置"))
  assert.equal(await page.getByRole("button", { name: /^(新增主体|编辑|新增账户|新增牌照)$/ }).count(), 0)
  assert.equal(await page.locator(".registry").count(), 0)
  await tab("风控基线与自报概况").click()
  await shown(page.getByRole("radio"))
  assert.equal(await page.getByRole("radiogroup").count(), 5)
  for (const group of await page.getByRole("radiogroup").all()) {
    assert.deepEqual(await group.getByRole("radio").allTextContents(), ["已上线待验证", "人工审核", "尚未具备"])
  }
  assert.doesNotMatch(await page.locator("main").innerHTML(), /已验证有效|verified_effective/)
  await shown(row("整改核验底稿"))
  await snap("self-reported")
  await tab("法规与机构口径").click()
  await shown(label("法规关键词"))
  await click("机构私有口径")
  await shown(button("新增内部口径"))
  check("场景 5 · 五组自报均只提供三种建设状态、档案无直改入口、证据和法规口径可访问")
  await tab("主体、牌照与通道").click()
  await click("修改配置")
  await click("编辑", row("甲方旧名").first())
  await dialog().getByLabel(/主体简称/).fill("甲方新名")
  await modalSubmit("保存至草稿（待保存复核）")
  await click("保存并复核")
  await shown(dialog().getByText("甲方新名", { exact: true }))
  await dialog().getByLabel(/变更依据/).fill("合成机构名称变更")
  await snap("profile-diff")
  await modalSubmit("确认生效并生成快照")
  await shown(row("甲方新名"))
  await nav("业务与评估")
  await tab("评估与决策").click()
  await label("评估记录").selectOption(signedId)
  await shown(page.locator(".verdict-line").getByText("已归档 · 尚未录入决策", { exact: true }))
  await shown(page.getByRole("columnheader", { name: "责任与主体", exact: true }))
  await shown(page.getByRole("cell").filter({ hasText: "甲方旧名（现名：甲方新名）" }))
  const frozen = await download("内部备忘录")
  const archive = (s) => s.split("截至导出日")[0]
  assert.equal(archive(frozen), archive(firstText))
  assert.match(archive(frozen), /承受主体：甲方旧名/)
  assert.match(archive(frozen), /经由账户：银行B/)
  assert.doesNotMatch(archive(frozen), /甲方新名/)
  assert.equal((await json("assessments/" + signedId)).snapshot_sha256, archived.snapshot_sha256)
  await snap("frozen")
  check("场景 3c · 旧定稿议题表显示甲方旧名（现名：甲方新名），内部备忘录保留旧名和银行B，冻结段与摘要值不变")

  await click("未归属业务 / 快问评估（1）")
  await shown(button("内部备忘录"))
  assert.equal(await label("评估记录").inputValue(), legacyId)
  assert.match(await download("内部备忘录"), /甲方旧名/)
  await snap("unbound")
  check("场景 4 · corridor_id=null 的已归档快问可打开并导出")
  await business().click()
  await tab("适用控制与抽样").click()
  await shown(page.getByText("实测结论优先于机构自报概况"))
  await shown(row("名单筛查"))
  await snap("controls")
  await tab("会话与未决事项").click()
  await shown(page.getByText(/整改待办 · 修复筛查漏检/))
  await page.getByRole("button", { name: /查看待办与复核/ }).click()
  await shown(label("按业务筛选"))
  assert.equal(await label("按业务筛选").inputValue(), cid)
  await label("按业务筛选").selectOption("none")
  assert.equal(await row("名单筛查").count(), 0)
  await label("按业务筛选").selectOption("")
  await shown(row("修复筛查漏检"))

  const counts = [
    ["待审提议", "pending_proposals"], ["计划前提", "planned_todos"], ["变更排查", "regwatch_impacts"],
    ["整改待办", "remediation_actions"], ["控制复测与到期", "control_retests_and_expiries"],
  ]
  const pending = await json(base + "inbox")
  const originalCount = pending.counts.total
  assert.equal(Number(await page.locator(".inbox-count").innerText()), originalCount)
  assert.equal(await page.locator("tbody tr").count(), originalCount)
  for (const [name, key] of counts) {
    assert.ok(pending.counts[key] > 0)
    await shown(button(name + " " + pending.counts[key]))
  }
  for (const item of pending.items) {
    const line = page.locator("#inbox-" + item.id)
    assert.equal(await line.locator("td").nth(4).innerText(), item.close_condition)
    assert.equal(await line.locator(".overdue").count(), Number(item.overdue))
  }
  report.counts = pending.counts
  check("场景 6a · 五类真实计数、业务预筛选、逐条关闭条件与逾期标记一致")

  async function zoom(factor) {
    const actual = await worker.evaluate(async ({ origin, factor }) => {
      const tabs = await chrome.tabs.query({ url: origin + "/*" })
      if (tabs.length !== 1) throw Error("Expected one isolated browser tab")
      await chrome.tabs.setZoom(tabs[0].id, factor)
      return chrome.tabs.getZoom(tabs[0].id)
    }, { origin, factor })
    assert.ok(Math.abs(actual - factor) < .001)
    await page.waitForFunction((z) => Math.abs(devicePixelRatio - z) < .005, factor)
  }
  async function measure(name, factor) {
    await page.evaluate(async () => {
      await document.fonts.ready
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    })
    const sizes = await page.evaluate(() => {
      const $ = (s) => document.querySelector(s)
      const rect = (s) => $(s)?.getBoundingClientRect()
      const issues = []
      const nodes = [document.documentElement, ...document.querySelectorAll(
        "body, .shell, .topbar, .body, main, .sidebar, .conversation, .transcript, .studio-rail, .business-main, .document, .gov-table, .section-tabs, .partition-tabs")]
      for (const el of nodes) if (el.scrollWidth > el.clientWidth) issues.push(
        [el.className || el.tagName, el.scrollWidth, el.clientWidth])
      for (const [a, b, direction] of [
        [".brand", "nav"], ["nav", ".topbar-right"], [".sidebar", ".conversation"], [".conversation", ".studio-rail"],
        [".business-list", ".business-main"], [".thread-head", ".transcript", "y"], [".transcript", ".composer", "y"],
      ]) {
        const x = rect(a), y = rect(b)
        if (x && y && (direction === "y" ? x.bottom > y.top + 1 : x.right > y.left + 1)) issues.push([a, b])
      }
      const conversation = rect(".conversation")
      if (conversation && (conversation.width < innerWidth * .43 || rect(".transcript").height < 260)) issues.push("conversation")
      for (const table of document.querySelectorAll(".gov-table table")) {
        const header = Array.from(table.querySelectorAll("thead th"), (el) => el.getBoundingClientRect())
        for (const row of table.querySelectorAll("tbody tr")) {
          if (row.cells.length === 1 && row.cells[0].colSpan === header.length) continue
          if (row.cells.length !== header.length || Array.from(row.cells).some((el, i) =>
            Math.abs(el.getBoundingClientRect().left - header[i].left) > 1)) issues.push(["table", row.innerText])
        }
      }
      return { zoom: devicePixelRatio, width: innerWidth, height: innerHeight,
        document: document.documentElement.scrollWidth, main: $("main").scrollWidth,
        mainClient: $("main").clientWidth, conversation: conversation?.width, issues }
    })
    report.runs.push({ name, ...sizes })
    await snap(name + "-" + Math.round(factor * 100))
    assert.deepEqual(sizes.issues, [], JSON.stringify(sizes))
  }
  for (const factor of [1, .8]) {
    await zoom(factor)
    await nav("工作台")
    await shown(page.locator(".turn").nth(3))
    await page.waitForFunction(() => {
      const line = [...document.querySelectorAll(".turn")].at(-1)?.querySelector(".verdict-line")?.getBoundingClientRect()
      const area = document.querySelector(".transcript").getBoundingClientRect()
      return line && line.top >= area.top && line.bottom <= area.bottom
    })
    await measure("workbench", factor)
    await nav("业务与评估")
    await tab("路径与拓扑").click()
    await shown(row("银行B"))
    await page.waitForFunction(() => {
      const paths = [...document.querySelectorAll(".business-graph .react-flow__edge-path")]
      return paths.length === 2 && paths.every((path) => path.getTotalLength() > 10 && getComputedStyle(path).stroke !== "none")
    })
    await measure("business", factor)
    await tab("评估与决策").click()
    await shown(button("内部备忘录"))
    await measure("assessments", factor)
    await nav("待办与复核")
    await shown(row("修复筛查漏检"))
    await measure("inbox", factor)
    await nav("机构档案与知识")
    await shown(row("甲方新名"))
    await shown(page.locator(".studio-graph .react-flow__node"))
    await measure("profile", factor)
    await tab("风控基线与自报概况").click()
    await shown(row("整改核验底稿"))
    await measure("baseline", factor)
    await tab("法规与机构口径").click()
    await shown(label("法规关键词"))
    await measure("knowledge", factor)
  }
  await zoom(1)
  check("场景 1 · 四大分区与子页 100% / 80% 原生缩放、容器宽度、表格对齐和主对话区")

  await nav("待办与复核")
  await click("标记处理中", row("修复筛查漏检"))
  await modalSubmit()
  await shown(row("修复筛查漏检").getByText("处理中", { exact: true }))
  await click("证据结项", row("修复筛查漏检"))
  await label("已核验证据").selectOption(evidence)
  await label("结项说明").fill("合成样本整改已完成，底稿已核验")
  await modalSubmit()
  await row("修复筛查漏检").waitFor({ state: "hidden" })
  await shown(row("关联整改已有结项，仍须复测"))
  const afterClose = await json(base + "inbox")
  assert.equal(afterClose.counts.total, originalCount - 1)
  assert.ok(afterClose.items.find((i) => i.id === control)?.remediation_closed)
  await click("控制复测与到期 1")
  await snap("retest-required")
  await click("录入复测抽样")
  await click("测试日", dialog())
  await click("今天")
  await label("测试方法").selectOption("sampling")
  await label("样本数").fill("2")
  await label("结论").selectOption("verified_effective_in_scope")
  await label("支持证据").selectOption(evidence)
  await label("测试发现").fill("两个合成样本均通过")
  await modalSubmit()
  await shown(button("控制复测与到期 0"))
  await shown(page.getByText("当前筛选下没有待处理事项"))
  assert.equal((await json(base + "inbox")).counts.control_retests_and_expiries, 0)
  const done = (await json(base + "businesses/" + cid)).controls.find((c) => c.id === control)
  assert.equal(done.latest_test.conclusion, "verified_effective_in_scope")
  assert.equal(done.needs_retest, false)
  assert.equal(Number(await page.locator(".inbox-count").innerText()), originalCount - 2)
  await snap("retest-cleared")
  check("场景 6b · 凭已核验证据结项后缺陷保留，录入复测抽样通过后清零")

  await click("全部 " + (originalCount - 2))
  await click("排查变更", row("名单变更排查"))
  await shown(page.locator(".event-facts"))
  await click("返回收件箱")
  await click("变更记录")
  await shown(page.locator(".event-facts"))
  await click("返回收件箱")
  await click("登记外部/通道变更")
  await shown(dialog().getByText("录入变更", { exact: true }))
  await label("变化类型").selectOption("correspondent_or_rail_policy")
  await label("来源").fill("合成通道通知")
  await label("来源原文（待核验）").fill("合成样本通道通知，核实适用范围。")
  await label("变更摘要").fill("通道通知复核")
  await label("目标业务").selectOption(cid)
  await modalSubmit()
  await click("核验并扫描")
  await modalSubmit("核验并扫描")
  await shown(button("排除误报"))
  await snap("regwatch")
  for (let count = await button("排除误报").count(); count > 0; count--) {
    await button("排除误报").first().click()
    await label("排除理由").fill("合成通知不涉及该项服务")
    await modalSubmit("排除误报")
    await page.waitForFunction((n) => [...document.querySelectorAll(".impact-entry button")]
      .filter((b) => b.textContent === "排除误报").length === n, count - 1)
  }
  await click("关闭事件")
  await label("关闭说明").fill("合成通知逐项核对完毕")
  await modalSubmit("关闭事件")
  await shown(page.getByText("合成通知逐项核对完毕", { exact: true }))
  await click("返回收件箱")
  assert.equal((await json(base + "inbox")).counts.regwatch_impacts, 1)
  check("原变更与变更记录可回看，新增通知可核验、扫描、逐项复核和关闭")

  await nav("业务与评估")
  await business().click()
  await tab("评估与决策").click()
  await label("评估记录").selectOption(signedId)
  await shown(button("内部备忘录"))
  const clientText = await download("对客简报")
  assert.ok(clientText.length > 10)
  assert.doesNotMatch(clientText, /甲方旧名|甲方新名|内部备忘录/)
  await click("建待办")
  await label("整改事项").fill("补交清算协议")
  await click("截止日期", dialog())
  const due = label("手动输入日期 YYYY-MM-DD")
  await due.fill(date(-2))
  await due.press("Enter")
  await modalSubmit()
  await nav("待办与复核")
  const overdue = row("补交清算协议")
  await shown(overdue.locator(".overdue"))
  assert.match(await overdue.innerText(), /已超期/)
  await snap("overdue")
  await click("查看原评估", overdue)
  await shown(button("内部备忘录"))
  assert.equal(await label("评估记录").inputValue(), signedId)
  await nav("待办与复核")
  await click("取消待办", overdue)
  await label("取消原因").fill("合成样本重复登记")
  await modalSubmit()
  await overdue.waitFor({ state: "hidden" })
  check("对客简报下载、评估新建逾期待办、回看原评估、按原因取消")

  await nav("工作台")
  await page.locator(".working-brief summary").click()
  await click("删除前提")
  await modalSubmit("确认删除")
  await shown(page.getByText("0/10", { exact: true }))
  await nav("业务与评估")
  await click("新建业务")
  await label("业务名称").fill("通道自测业务")
  await label("负责主体").selectOption(owner)
  await modalSubmit()
  await shown(page.locator(".business-main h1").filter({ hasText: "通道自测业务" }))
  await click("新增路径")
  await label("起始主体").selectOption(owner)
  await label("目标主体").selectOption(ids["乙方"])
  await label("经由账户").selectOption(ids["银行A"])
  await modalSubmit()
  await shown(row("银行A"))
  await click("删除", row("银行A"))
  await modalSubmit("确认删除")
  await shown(page.getByText("尚未登记路径", { exact: true }))
  await click("在工作台继续研判")
  const bound = (title) => page.waitForFunction((name) =>
    document.querySelector(".business-binding option:checked")?.textContent === name, title)
  await bound("通道自测业务")
  await click("新建会话")
  await label("关联业务").selectOption("new")
  await label("业务名称").fill("快捷创建业务")
  await label("负责主体").selectOption(owner)
  await modalSubmit()
  await bound("快捷创建业务")
  check("删除便签、创建业务、增删路径、无会话时自动关联、快问快捷新建业务")

  async function switchMenu() {
    await click("机构档案标识与摘要")
    await click("切换或新建机构档案")
  }
  await switchMenu()
  await label("新机构简称").fill("新机构（隔离）")
  await click("新建", page.locator(".org-create-inline"))
  await shown(page.getByRole("heading", { name: "机构档案初始配置" }))
  assert.equal(await page.locator(".inbox-count").count(), 0)
  assert.doesNotMatch(await page.locator("body").innerText(), /欧洲电商收款|快捷创建业务/)
  await snap("onboarding")
  await switchMenu()
  await page.locator(".org-switcher-item").filter({ hasText: "海岚支付" }).click()
  await shown(label("关联业务"))
  await shown(page.locator(".inbox-count"))
  assert.equal(Number(await page.locator(".inbox-count").innerText()), originalCount - 2)
  check("新机构向导与切回原机构后的收件箱计数隔离")

  await nav("机构档案与知识")
  await tab("风控基线与自报概况").click()
  await click("新增证据")
  await label("证据说明").fill("补充抽样底稿")
  await label("材料来源").selectOption("synthetic")
  await modalSubmit()
  await shown(row("补充抽样底稿"))
  const extra = (await json(base + "records")).evidences.find((r) => r.description === "补充抽样底稿")
  await nav("业务与评估")
  await business().click()
  await tab("适用控制与抽样").click()
  await click("核验证据")
  await label("证据底稿").selectOption(extra.id)
  await label("核验说明").fill("已核实补充抽样底稿")
  await modalSubmit()
  await click("新增控制")
  await label("控制名称").fill("付款指令双人核对")
  await label("适用范围").fill("欧洲电商收款合成样本")
  await label("实施状态").selectOption("operational")
  await modalSubmit()
  const added = row("付款指令双人核对")
  await shown(added)
  assert.match(await added.innerText(), /本业务/)
  await click("录入抽样/复测", added)
  await click("测试日", dialog())
  await click("今天")
  await label("测试方法").selectOption("sampling")
  await label("样本数").fill("3")
  await label("结论").selectOption("verified_effective_in_scope")
  await label("支持证据").selectOption(extra.id)
  await label("测试发现").fill("三项合成样本通过")
  await modalSubmit()
  await shown(added.getByText(/三项合成样本通过/))
  check("从证据库新增底稿，到业务页核验底稿、新增控制和提交抽样")

  await nav("机构档案与知识")
  await click("修改配置")
  await click("编辑", row("MSO").first())
  await click("证照到期日（选填）", dialog())
  await due.fill(date(15))
  await due.press("Enter")
  await modalSubmit("保存至草稿（待保存复核）")
  await click("编辑", row("银行B").first())
  await click("协议年审 / 通道复核日", dialog())
  await due.fill(date(20))
  await due.press("Enter")
  await modalSubmit("保存至草稿（待保存复核）")
  await click("保存并复核")
  await dialog().getByLabel(/变更依据/).fill("合成样本有效期缩短")
  await dialog().getByLabel(/同步为受影响评估生成复核待办/).uncheck()
  await modalSubmit("确认生效并生成快照")
  await nav("业务与评估")
  await business().click()
  await tab("评估与决策").click()
  await label("评估记录").selectOption(signedId)
  await shown(page.locator(".assessment-stale-banner"))
  assert.equal((await json("assessments/" + signedId)).profile_updated_since_finalized, 1)
  await snap("review-warning")
  check("缩短牌照有效期后，受影响的旧定稿显示档案变更复核提醒")

  await nav("待办与复核")
  await click("前往差异复核", row("牌照续期"))
  await shown(button("修改配置"))
  await nav("待办与复核")
  await click("前往差异复核", row("通道年审"))
  await shown(row("银行B"))
  await tab("法规与机构口径").click()
  await click("机构私有口径")
  await click("新增内部口径")
  await label("类别").selectOption("org_house_view")
  await label("标题").fill("合成通道复核口径")
  await label("口径正文").fill("复核更新后的通道协议")
  await label("适用前提与事实边界").fill("仅合成样本")
  await label("适用法域").fill("HK")
  await label("材料来源").selectOption("synthetic")
  await click("复核日", dialog())
  await due.fill(date(-3))
  await due.press("Enter")
  await modalSubmit()
  await shown(row("合成通道复核口径"))
  await nav("待办与复核")
  await shown(row("合成通道复核口径").locator(".overdue"))
  await snap("expiries")
  await click("前往复核口径")
  await shown(row("合成通道复核口径"))
  assert.equal(await tab("法规与机构口径").getAttribute("aria-selected"), "true")
  check("牌照、通道、私有口径到期项分别直达相应复核入口")
  await nav("待办与复核")
  await click("忽略", row("待审提议"))
  await modalSubmit("忽略提议")
  await shown(button("待审提议 0"))
  await click("原会话", row("计划前提"))
  await shown(page.locator(".turn").nth(3))
  assert.equal(await page.locator(".pending-proposals").count(), 0)
  check("收件箱就地忽略提议后，原会话同步移除该提议")

  // Simulate only the settings response for this UI guard. Never submit to an external model.
  const endpointStatus = await json("settings/model")
  let sent = 0
  page.on("request", (request) => { if (request.url().endsWith("/ask")) sent++ })
  await page.route("**/api/settings/model*", (route) => route.fulfill({
    json: { ...endpointStatus, mode: "external", masked_key: "mock", disclosure_scope: "test-consent" },
  }))
  await page.reload()
  const consent = page.locator(".composer-consent input")
  await shown(consent)
  await shown(page.locator(".inbox-count"))
  await click("新建会话")
  await label("关联业务").selectOption(cid)
  await bound("欧洲电商收款")
  await label("输入问题").fill("仅核对确认状态，不提交")
  const confirmScope = async () => {
    await page.waitForFunction(() => !document.querySelector(".business-binding select").disabled)
    await consent.check()
    await page.waitForFunction(() => !document.querySelector(".composer [aria-label='发送问题']").disabled)
  }
  await confirmScope()
  await label("关联业务").selectOption({ label: "东南亚贸易结算" })
  await bound("东南亚贸易结算")
  assert.equal(await consent.isChecked(), false)
  assert.equal(await button("发送问题").isDisabled(), true)
  await confirmScope()
  await page.locator(".working-brief summary").click()
  await click("新增前提")
  await label("前提名称").fill("待核事项")
  await label("内容").fill("核实合同")
  await modalSubmit()
  assert.equal(await consent.isChecked(), false)
  assert.equal(await button("发送问题").isDisabled(), true)
  assert.equal(sent, 0)
  check("模拟外部模式的界面验证，改绑业务与更改前提均重置外发确认，全程未提问")

  assert.deepEqual(report.consoleErrors, [])
  assert.deepEqual(report.pageErrors, [])
  assert.deepEqual(report.networkErrors, [])
  console.log(JSON.stringify(report, null, 2))
} catch (err) {
  report.failure = String(err)
  if (page) {
    console.log((await page.locator("body").innerText()).slice(-1800))
    await snap("failure").catch(() => {})
  }
  console.error(report.consoleErrors, report.pageErrors, report.networkErrors)
  throw err
} finally {
  await writeFile(file("report.json"), JSON.stringify(report, null, 2))
  await context?.close()
  proc.kill()
}

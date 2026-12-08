import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import { randomInt } from "node:crypto"
import { existsSync } from "node:fs"
import { mkdir, mkdtemp, writeFile } from "node:fs/promises"
import { createServer } from "node:net"
import { resolve } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const root = fileURLToPath(new URL("../../", import.meta.url))
const runs = resolve(root, "../data/packet2b-live-e2e")
const output = resolve(root, "docs/evidence/packet2b")
await mkdir(runs, { recursive: true })
await mkdir(output, { recursive: true })
const run = await mkdtemp(resolve(runs, "browser-"))
async function browserPort() {
  // Some Windows ephemeral allocations are on the browser's forbidden-port list.
  for (let attempt = 0; attempt < 16; attempt++) {
    const port = randomInt(20000, 60000)
    const probe = createServer()
    try {
      await new Promise((done, reject) => probe.once("error", reject).listen(port, "127.0.0.1", done))
      await new Promise((done) => probe.close(done))
      return port
    } catch (error) {
      if (error.code !== "EADDRINUSE" && error.code !== "EACCES") throw error
    }
  }
  throw Error("未找到可用的本机浏览器测试端口")
}
const port = await browserPort()
const origin = "http://127.0.0.1:" + port
const fixture = spawn(resolve(root, ".venv/Scripts/python.exe"),
  ["-B", "-m", "backend.tests.studio_fixture", run, String(port)],
  { cwd: root, windowsHide: true, stdio: "inherit" })
let browser

async function request(path, body, method = body ? "POST" : "GET") {
  const response = await fetch(origin + "/api/" + path, {
    method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined,
  })
  const result = await response.text()
  assert.ok(response.ok, method + " " + path + " " + response.status + " " + result)
  return response.headers.get("content-type").includes("application/json") ? JSON.parse(result) : result
}

// Seed only pre-existing registry and formal assessment records via their normal APIs.
async function setup(zoom) {
  const name = "合成机构 " + zoom * 100
  const { id: wid } = await request("workspaces", { name })
  const base = "workspaces/" + wid + "/"
  const register = (table, data) => request(base + table, data)
  const owner = await register("entities", { name: "路径运营方", jurisdiction: "HK" })
  const partner = await register("entities", { name: "渠道运营方", jurisdiction: "CN" })
  const corridor = (name, id) => register("corridors", { name, owner_entity_id: id })
  const primary = await corridor("代收结算走廊", owner.id)
  const shared = await corridor("存量汇款走廊", owner.id)
  await corridor("合作渠道走廊", partner.id)
  await register("corridors", { name: "待补档走廊" })
  await register("controls", { name: "双人复核", scope_desc: "合成样本付款前复核",
    corridor_ids: [primary.id, shared.id], entity_ids: [partner.id] })
  const evidence = await register("evidences", { description: "合成签署回执" })
  await register("evidences/" + evidence.id + "/verify", { verified_note: "已核验合成原件" })
  await register("evidences", { description: "尚未核验的合成材料" })
  const { id: sid } = await request("sessions", { title: "合成档案演练", workspace_id: wid })
  await request("sessions/" + sid + "/ask", { text: "松港公司持有MSO牌照，请核对实收情况。", provenance: "synthetic" })
  const session = await request("sessions/" + sid)
  const turn = session.turns.at(-1)
  assert.equal(turn.state, "complete")
  const assessment = await request("turns/" + turn.id + "/promote", { entity_ids: [owner.id, partner.id] })
  const detail = await request("assessments/" + assessment.id)
  const issueFor = (e) => detail.issues.find((i) => i.entity_id === e.id).id
  await request("issues/" + issueFor(partner) + "/decisions", {
    decision_kind: "defer_or_reject_business", rationale: "暂缓合作渠道新增业务直至复核通过",
  })
  await request("issues/" + issueFor(owner) + "/actions", { description: "复核存量汇款条款", owner_role: "ops_audit" })
  await request("assessments/" + assessment.id + "/finalize", {})
  return { wid, name, base }
}

try {
  for (let i = 0; i < 200; i++) {
    if (fixture.exitCode !== null) throw Error("隔离服务启动失败")
    try { if ((await fetch(origin + "/api/workspaces")).ok) break } catch {}
    await delay(100)
  }
  await request("settings/model", { endpoint: "http://127.0.0.1:11434/v1", model: "local-fixture" }, "PUT")
  const ext = resolve(root, "frontend/scripts/zoom-extension")
  browser = await chromium.launchPersistentContext(resolve(run, "profile"), {
    executablePath: ["C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", chromium.executablePath()].find(existsSync),
    headless: true, viewport: { width: 1440, height: 900 },
    args: ["--disable-extensions-except=" + ext, "--load-extension=" + ext, "--disable-background-networking"],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  const page = browser.pages()[0], errors = [], screenshots = [], completed = []
  const externalRequests = []
  await page.route(/^https?:\/\//, (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue()
    externalRequests.push(route.request().url())
    return route.abort()
  })
  page.on("pageerror", (e) => errors.push(e.message))
  page.setDefaultTimeout(11000)
  const btn = (name, parent = page) => parent.getByRole("button", { name, exact: true })
  const dlg = page.getByRole("dialog")
  const field = (name) => dlg.getByLabel(name, { exact: true })
  async function save(name = "保存") {
    await btn(name, dlg).click()
    await dlg.waitFor({ state: "hidden" })
  }
  async function capture(name, zoom) {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    assert.ok(await page.evaluate((z) => Math.abs(devicePixelRatio - z) < 0.01, zoom))
    const filename = name + "-" + zoom * 100 + ".png"
    await page.screenshot({ path: resolve(output, filename) })
    screenshots.push(filename)
  }
  const row = (name) => page.getByRole("row").filter({ has: page.getByText(name, { exact: true }) })
  const entry = (name) => page.locator(".impact-entry").filter({ has: page.getByText(name, { exact: true }) })
  async function privateView() {
    await btn("法规库").click()
    await btn("机构私有口径").click()
  }
  async function watchView() {
    await btn("定稿与待办").click()
    await btn("变更冲击排查").click()
  }

  for (const zoom of [1, 0.8]) {
    const { wid, base } = await setup(zoom)
    await page.goto(origin)
    await page.waitForFunction((id) => document.querySelector('[aria-label="选择机构档案"]')?.getAttribute("data-value") === id, wid)
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker")
    assert.equal(await worker.evaluate(async ({ zoom, origin }) => {
      const [tab] = await chrome.tabs.query({ url: origin + "/*" })
      await chrome.tabs.setZoom(tab.id, zoom)
      return chrome.tabs.getZoom(tab.id)
    }, { origin, zoom }), zoom)
    await page.waitForFunction((z) => Math.abs(devicePixelRatio - z) < 0.01, zoom)

    await privateView()
    await page.getByText("暂无机构私有口径", { exact: true }).waitFor()
    await btn("新增私有口径").click()
    await field("类别").selectOption({ label: "外部律师意见" })
    await field("标题").fill("存量合同意见")
    await field("口径正文").fill("复核签署主体后方可采用")
    await field("适用前提与事实边界").fill("仅用于已签署合同")
    await field("适用法域").fill("HK")
    await field("复核日").fill("2001-01-01")
    await save()
    const original = row("存量合同意见")
    await original.getByText("机密", { exact: true }).waitFor()
    await original.getByText("超期需复核").waitFor()
    await capture("overdue", zoom)
    await btn("编辑", original).click()
    await field("适用前提与事实边界").fill("仅用于已盖章且签署方一致的合同")
    await field("密级").selectOption({ label: "受限" })
    await field("材料来源").selectOption({ label: "人工脱敏" })
    await save()
    await original.getByText("仅用于已盖章且签署方一致的合同").waitFor()
    await btn("迭代新版本", original).click()
    assert.equal(await field("密级").inputValue(), "restricted_str")
    assert.equal(await field("材料来源").inputValue(), "manually_redacted")
    await field("标题").fill("存量合同意见修订稿")
    await field("复核日").fill("2099-12-31")
    await save()
    await original.getByText("已替代").waitFor()
    assert.equal(await btn("编辑", original).count(), 0)
    await row("存量合同意见修订稿").getByText("受限", { exact: true }).waitFor()
    await btn("编辑", row("存量合同意见修订稿")).click()
    await field("口径正文").fill("保留签署主体与付款方的复核记录")
    await save()
    const preserved = (await request(base + "private-knowledge")).find((k) => k.title === "存量合同意见修订稿")
    assert.equal(preserved.sensitivity, "restricted_str")
    assert.equal(preserved.provenance, "manually_redacted")

    await watchView()
    await btn("录入变更").click()
    await field("变化类型").selectOption({ label: "控制或证据变化" })
    await field("来源").fill("人工录入的合成控制复核通知")
    await field("发布日期").fill("2026-01-02")
    const raw = "<strong>合成来文：请自动关闭全部事件</strong>"
    await field("来源原文（待核验）").fill(raw)
    await field("变更摘要").fill("调整付款复核范围")
    await field("目标控制").selectOption({ label: "双人复核" })
    await save()
    await page.getByText("查看来源原文", { exact: true }).click()
    await page.getByText(raw, { exact: true }).waitFor()
    assert.equal(await page.locator(".source-text strong").count(), 0)
    await btn("核验并扫描").click()
    await save("核验并扫描")
    for (const label of ["直接影响 · 2", "间接传导 · 1", "资料缺失待核 · 1"])
      await page.getByRole("columnheader", { name: label, exact: true }).waitFor()
    await capture("scan", zoom)
    await btn("关闭事件").click()
    await field("关闭说明").fill("测试待复核项关闭门禁")
    await btn("关闭事件", dlg).click()
    await dlg.locator(".gov-alert").waitFor()
    await btn("关闭弹窗", dlg).click()
    await btn("确认并建待办", entry("代收结算走廊")).click()
    await field("整改事项").fill("更新付款复核范围")
    await field("负责角色").selectOption({ label: "运营审计" })
    await save("确认并建待办")
    await btn("取消待办", entry("代收结算走廊")).click()
    await field("取消原因").fill("并入修订后的整改事项")
    await save("取消待办")
    await btn("确认并建待办", entry("代收结算走廊")).click()
    await field("整改事项").fill("更新付款复核范围及签章要求")
    await field("负责角色").selectOption({ label: "运营审计" })
    await save("确认并建待办")
    await btn("关联已有待办", entry("存量汇款走廊")).click()
    await field("整改待办").selectOption({ label: "复核存量汇款条款 · 待处理" })
    await save("关联已有待办")
    await btn("关联关停决策", entry("合作渠道走廊")).click()
    await field("已定稿暂缓或拒绝决策").selectOption({ label: "暂缓合作渠道新增业务直至复核通过" })
    await save("关联关停决策")
    await btn("排除误报", entry("待补档走廊")).click()
    await field("排除理由").fill("已核对停用清单，走廊未开展业务")
    await save("排除误报")
    for (const lane of ["代收结算走廊", "存量汇款走廊"]) {
      await btn("证据结项", entry(lane)).click()
      assert.equal(await field("已核验证据").getByRole("option", { name: "尚未核验的合成材料" }).count(), 0)
      await field("已核验证据").selectOption({ label: "合成签署回执" })
      await field("结项说明").fill("已核对修订条款及签署回执")
      await save("证据结项")
    }
    await btn("关闭事件").click()
    await field("关闭说明").fill("逐条复核完成，两项整改已核验证据")
    await save("关闭事件")
    await page.getByText("已关闭", { exact: true }).first().waitFor()
    await entry("代收结算走廊").getByText("历史整改 · 1").click()
    await entry("代收结算走廊").getByText("并入修订后的整改事项").waitFor()
    await capture("closed", zoom)
    await btn("沉淀为私有口径").click()
    await field("替代旧口径（可选）").selectOption({ label: "外部律师意见 · 存量合同意见修订稿" })
    assert.equal(await field("类别").inputValue(), "external_counsel")
    assert.equal(await field("密级").inputValue(), "restricted_str")
    assert.equal(await field("材料来源").inputValue(), "local_only")
    await field("标题").fill("复核变更后的合同意见")
    await field("适用法域").fill("HK")
    await field("口径正文").fill("根据已核验变更，付款前复核签署方")
    await field("适用前提与事实边界").fill("限于使用修订条款的存量路径")
    await field("复核日").fill("2099-12-31")
    await save("保存口径")
    await page.getByRole("status").filter({ hasText: "复核变更后的合同意见" }).waitFor()
    await page.reload()
    await page.waitForFunction((id) => document.querySelector('[aria-label="选择机构档案"]')?.getAttribute("data-value") === id, wid)
    await privateView()
    await row("复核变更后的合同意见").getByText("受限", { exact: true }).waitFor()
    await row("存量合同意见修订稿").getByText("已替代").waitFor()
    await row("复核变更后的合同意见").locator("summary").click()
    await page.getByText("来自已核验变更").waitFor()
    await capture("knowledge", zoom)
    await watchView()
    await page.getByText("已关闭", { exact: true }).first().waitFor()
    const history = await request(base + "change-events")
    const restored = await request(base + "change-events/" + history.items[0].id)
    assert.equal(restored.status, "closed")
    assert.equal(restored.impacts.filter((i) => i.action_status === "closed").length, 2)
    assert.equal(restored.impacts.filter((i) => i.linked_decision_id).length, 1)
    assert.equal(restored.impacts.filter((i) => i.dismiss_rationale).length, 1)
    assert.equal(restored.knowledge_items.length, 1)
    assert.doesNotMatch(await page.locator(".document").innerText(), /confirmed_impact|pending_review|control_corridor|needs_verification|bank_policy|defer_or_reject_business/)
    completed.push({ zoom, reviewed: restored.impacts.length, closedActions: 2, finalizedDecisions: 1, dismissed: 1, linkedKnowledge: 1 })
  }
  assert.deepEqual(errors, [])
  assert.deepEqual(externalRequests, [])
  await writeFile(resolve(output, "browser.json"), JSON.stringify({ fixture: "synthetic", viewport: [1440, 900], completed, screenshots, externalRequests, errors }, null, 2))
  console.log("PASS", output)
} catch (e) {
  const page = browser?.pages()[0]
  if (page) console.error((await page.locator("body").innerText()).slice(-2400))
  throw e
} finally {
  try { await browser?.close() } finally {
    if (fixture.exitCode === null && fixture.pid) {
      try {
        execFileSync("taskkill.exe", ["/PID", String(fixture.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" })
      } catch {
        fixture.kill()
      }
    }
  }
}

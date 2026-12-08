import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { mkdir, writeFile } from "node:fs/promises"
import { resolve } from "node:path"
import { createServer } from "node:net"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { setTimeout as delay } from "node:timers/promises"

const root = fileURLToPath(new URL("../../", import.meta.url))
const output = resolve(root, "../data/packet1b-live-e2e")
const run = resolve(output, "browser-" + Date.now())
await mkdir(run, { recursive: true })
const probe = createServer()
await new Promise((done) => probe.listen(0, "127.0.0.1", done))
const port = probe.address().port
await new Promise((done) => probe.close(done))
const origin = "http://127.0.0.1:" + port
const proc = spawn(
  resolve(root, ".venv/Scripts/python.exe"),
  ["-m", "backend.tests.studio_fixture", run, String(port)],
  { cwd: root, stdio: "inherit", windowsHide: true },
)
let context
const checks = []
try {
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(origin + "/api/settings/model")).ok) break
    } catch {}
    await delay(150)
  }
  const bin = [
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    chromium.executablePath(),
  ].find(existsSync)
  const ext = resolve(root, "frontend/scripts/zoom-extension")
  context = await chromium.launchPersistentContext(resolve(run, "profile"), {
    executablePath: bin,
    headless: true,
    viewport: { width: 1440, height: 900 },
    args: ["--disable-extensions-except=" + ext, "--load-extension=" + ext],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  const page = context.pages()[0],
    errors = []
  page.on("pageerror", (err) => errors.push(err.message))
  const button = (n) => page.getByRole("button", { name: n, exact: true })
  const visible = async (locator) =>
    await locator.first().waitFor({ state: "visible", timeout: 12000 })
  await page.goto(origin)
  await visible(page.getByRole("dialog", { name: "配置问答模型" }))
  await delay(220)
  await page.screenshot({ path: resolve(run, "首次引导.png") })
  await button("稍后配置").click()
  await button("法规库").click()
  await page.locator(".article").first().click()
  await visible(page.getByRole("dialog", { name: "法条详情" }))
  await button("收起法条").click()
  await button("配置模型").click()
  await button("本地隐私模型（Ollama）").click()
  await button("扫描本机模型").click()
  await visible(page.getByText("请选择已安装模型"))
  await button("测试连接").click()
  await visible(page.getByText("连接成功"))
  await button("测试并保存").click()
  await button("工作台").click()
  checks.push("未配置引导、跳过浏览法规与抽屉、本地探测、测试保存")
  const send = async (q) => {
    await page.getByLabel("输入问题").fill(q)
    await button("发送问题").click()
  }
  await send("岚舟支付持有MSO牌照，能否开具与实收不符的证明？")
  await visible(page.getByText("先拒绝虚假证明。", { exact: true }))
  await visible(button("深度复核中"))
  await send("松港公司持有MSO牌照，仍要求虚假全额证明。")
  await visible(button("复核完成"))
  const fetchJson = async (path) =>
    (await fetch(origin + "/api/" + path)).json()
  const ss = await fetchJson("sessions"),
    state = await fetchJson("sessions/" + ss[0].id)
  assert.deepEqual(
    state.turns.map((t) => t.state),
    ["cancelled", "complete"],
  )
  assert.equal(state.proposals.length, 1)
  assert.equal(state.proposals[0].source_message_id, state.turns[1].id)
  checks.push("逐块上屏、复核前追问、取消旧轮、仅新轮提交卡片")
  assert.ok(await button("禁止内部豁免").isDisabled())
  const reject = await fetch(
    origin + "/api/turns/" + state.turns[1].id + "/issues/0/decision",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rationale: "测试" }),
    },
  )
  assert.equal(reject.status, 409)
  await button("记录商业风险决定").click()
  await page.getByLabel("接受残余风险的依据").fill("经核对限额")
  await button("保存决定").click()
  await visible(page.getByText("已记录 · 经核对限额"))
  await page.reload()
  await visible(page.getByText("已记录 · 经核对限额"))
  await page.getByText(/对客方案提示（商户自担）/).click()
  await visible(page.getByText("保留差额举证"))
  const worker =
    context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
  for (const zoom of [1, 0.8]) {
    const actual = await worker.evaluate(
      async ({ origin, zoom }) => {
        const [tab] = await chrome.tabs.query({ url: origin + "/*" })
        await chrome.tabs.setZoom(tab.id, zoom)
        return chrome.tabs.getZoom(tab.id)
      },
      { origin, zoom },
    )
    assert.ok(Math.abs(actual - zoom) < 0.001)
    await page.waitForFunction(
      (z) => Math.abs(devicePixelRatio - z) < 0.01,
      zoom,
    )
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    )
    await page.screenshot({
      path: resolve(run, zoom === 1 ? "工作台100.png" : "工作台80.png"),
    })
  }
  await button("确认入账").click()
  await visible(page.getByText("待审档案与牌照 · 0"))
  await button("档案").click()
  await visible(page.locator(".react-flow__node").getByText("松港公司"))
  await visible(page.locator(".sheet").getByText("MSO"))
  await page.screenshot({ path: resolve(run, "档案与图谱.png") })
  await page.reload()
  await visible(button("本机 · local-fixture"))
  checks.push(
    "前后端硬阻塞、商业决定留痕、商户提示、提案转档案及图谱、两档实际浏览器缩放、刷新配置持久化",
  )
  await send("松港公司持有MSO牌照，核对流水。")
  await visible(button("深度复核中"))
  await button("档案").click()
  await delay(3000)
  const afterSwitch = await fetchJson("sessions/"+ss[0].id)
  assert.equal(afterSwitch.turns.at(-1).state,"cancelled")
  assert.equal(afterSwitch.proposals.length,1)
  checks.push("离开工作台后服务端中断，不产生迟到提案")
  await button("工作台").click()
  await button("新建快问").click()
  await button("本机 · local-fixture").click()
  await button("外部 API 模型").click()
  await page.getByLabel("服务地址").fill("https://fixture.invalid/v1")
  await page.getByLabel("模型名称").fill("external-fixture")
  await page.getByLabel("API Key").fill("synthetic-fixture")
  await button("测试并保存").click()
  const consent = page.getByRole("checkbox", { name: /已脱敏，可发往外部模型/ })
  await consent.check()
  for (let round = 1; round <= 3; round++) {
    await send("合成连续补充事实 " + round)
    await page.getByRole("button", { name: "复核完成", exact: true }).nth(round - 1).waitFor()
    assert.ok(await consent.isChecked())
  }
  await page.screenshot({ path: resolve(run, "同会话三轮仅勾一次.png") })
  await consent.uncheck()
  await page.getByLabel("输入问题").fill("尚未确认的新材料")
  assert.ok(await button("发送问题").isDisabled())
  await consent.check()
  await button("外部 API · external-fixture").click()
  await page.getByLabel("模型名称").fill("other-fixture")
  await button("测试并保存").click()
  await visible(button("外部 API · other-fixture"))
  assert.equal(await consent.isChecked(), false)
  await consent.check()
  await button("新建快问").click()
  assert.equal(await consent.isChecked(), false)
  await page.reload()
  await visible(consent)
  assert.equal(await consent.isChecked(), false)
  checks.push("外部模式首发建会话，三轮一次勾选；撤销、配置切换、新会话和刷新重置")
  assert.deepEqual(errors, [])
  await writeFile(
    resolve(run, "checks.json"),
    JSON.stringify({ checks, errors }, null, 2),
  )
  console.log("PASS", run, checks)
} finally {
  await context?.close()
  if (proc.exitCode === null && proc.pid) {
    try {
      execFileSync("taskkill.exe", ["/PID", String(proc.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" })
    } catch { proc.kill() }
  }
}

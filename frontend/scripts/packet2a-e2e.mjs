import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises"
import { createServer } from "node:net"
import { resolve } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const root = fileURLToPath(new URL("../../", import.meta.url))
const runs = resolve(root, "../data/packet2a-live-e2e")
await mkdir(runs, { recursive: true })
const run = await mkdtemp(resolve(runs, "browser-"))
const output = process.env.FINRISK_E2E_OUTPUT || resolve(root, "docs/evidence/packet2a")
await mkdir(output, { recursive: true })
const probe = createServer()
await new Promise((done) => probe.listen(0, "127.0.0.1", done))
const port = probe.address().port
await new Promise((done) => probe.close(done))
const origin = "http://127.0.0.1:" + port
const fixture = spawn(
  resolve(root, ".venv/Scripts/python.exe"),
  ["-B", "-m", "backend.tests.studio_fixture", run, String(port)],
  { cwd: root, windowsHide: true, stdio: "inherit" },
)
let browser
try {
  for (let n = 0; n < 100; n++) {
    try {
      if ((await fetch(origin + "/api/workspaces")).ok) break
    } catch {}
    await delay(100)
  }
  const settings = await fetch(origin + "/api/settings/model", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      endpoint: "http://127.0.0.1:11434/v1",
      model: "local-fixture",
    }),
  })
  assert.equal(settings.status, 200)
  const ext = resolve(root, "frontend/scripts/zoom-extension")
  browser = await chromium.launchPersistentContext(resolve(run, "profile"), {
    executablePath: [
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
      chromium.executablePath(),
    ].find(existsSync),
    headless: true,
    viewport: { width: 1440, height: 900 },
    args: ["--disable-extensions-except=" + ext, "--load-extension=" + ext],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  const page = browser.pages()[0],
    errors = []
  page.setDefaultTimeout(9000)
  page.on("pageerror", (e) => errors.push(e.message))
  const btn = (name, parent = page) =>
    parent.getByRole("button", { name, exact: true })
  const dlg = page.getByRole("dialog")
  const save = async (name = "保存") => {
    await btn(name, dlg).click()
    await dlg.waitFor({ state: "hidden" })
  }
  const field = (name) => dlg.getByLabel(name, { exact: true })
  const screenshots = []
  async function capture(name) {
    const worker =
      browser.serviceWorkers()[0] ??
      (await browser.waitForEvent("serviceworker"))
    for (const zoom of [1, 0.8]) {
      const actual = await worker.evaluate(
        async ({ origin, zoom }) => {
          const [tab] = await chrome.tabs.query({ url: origin + "/*" })
          await chrome.tabs.setZoom(tab.id, zoom)
          return chrome.tabs.getZoom(tab.id)
        },
        { origin, zoom },
      )
      assert.equal(actual, zoom)
      await page.waitForFunction(
        (z) => Math.abs(devicePixelRatio - z) < 0.01,
        zoom,
      )
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
      )
      const path = name + "-" + zoom * 100 + ".png"
      await page.screenshot({ path: resolve(output, path) })
      screenshots.push(path)
    }
  }
  await page.goto(origin)
  await page
    .getByLabel("输入问题")
    .fill("松港公司持有MSO牌照，请核对实收情况。")
  await btn("发送问题").click()
  await btn("复核完成").waitFor()
  await capture("workbench")
  await btn("新建").click()
  await field("档案名称").fill("合成支付机构")
  await save()
  await btn("绑定当前会话").click()
  await field("机构档案").selectOption({ label: "合成支付机构" })
  await save()
  await btn("档案").click()
  await btn("新增机构主体").click()
  await field("名称").fill("合成持牌主体")
  await save()
  await btn("证据").click()
  await btn("新增证据").click()
  await field("证据说明").fill("合成抽样核对记录")
  await save()
  await btn("核验").click()
  await field("核验说明").fill("已比对本次抽样底稿")
  await save("核验")
  await btn("控制", page.locator(".gov-tabs")).click()
  await btn("新增控制").click()
  await field("名称").fill("付款前双人复核")
  await field("适用范围").fill("抽查两笔模拟付款")
  await save()
  await btn("录入抽样").click()
  await field("测试日").fill("2026-12-03")
  await field("测试方法").selectOption("sampling")
  await field("样本数").fill("2")
  await field("结论").selectOption("verified_effective_in_scope")
  await field("支持证据").selectOption({ label: "合成抽样核对记录" })
  await field("测试发现").fill("两笔均与原件相符")
  await save()
  const sampleHistoryTab = page
    .locator(".gov-tabs")
    .getByRole("button", { name: /^抽样历史/ })
  await sampleHistoryTab.click()
  await page.getByRole("cell", { name: "两笔均与原件相符" }).waitFor()
  await sampleHistoryTab.scrollIntoViewIfNeeded()
  await capture("registry")
  await btn("工作台").click()
  await btn("转入研判草稿").click()
  await save()
  await btn("录入决策").last().click()
  await field("决策类型").selectOption("accept_lawful_residual_risk")
  await field("决策依据").fill("测试限额内人工接受")
  await save()
  await btn("建待办").last().click()
  await field("整改事项").fill("核对差额承担条款")
  await save()
  await btn("定稿").click()
  await save("确认定稿并锁定")
  await page.getByRole("heading", { name: "已定稿 · 快照校验通过" }).waitFor()
  await btn("证据结项").click()
  await field("已核验证据").selectOption({ label: "合成抽样核对记录" })
  await field("结项说明").fill("已取得签署原件")
  await save()
  await page.getByRole("cell", { name: "已取得签署原件" }).waitFor()
  await capture("assessment")
  async function download(button, fill) {
    await btn(button).click()
    if (fill) {
      const input = field("需商户配合提交单证清单（每行一项）")
      await input.fill("名单命中")
      await btn("下载文本", dlg).click()
      await dlg.getByRole("alert").filter({hasText: "导出已拦截"}).waitFor()
      await capture("merchant-block")
      await input.fill(fill)
    }
    const event = page.waitForEvent("download")
    await save("下载文本")
    const download = await event
    return readFile(await download.path(), "utf8")
  }
  assert.match(await download("内部备忘录"), /测试限额内人工接受/)
  const brief = await download("对客简报", "请提供合同副本")
  assert.match(brief, /请提供合同副本/)
  assert.doesNotMatch(brief, /测试限额内人工接受|核对差额承担条款/)
  await btn("派生修订版").click()
  await save("派生修订版")
  await btn("编辑索证清单").click()
  await field("需商户配合提交单证清单（每行一项）").fill("运输凭证")
  await save()
  await btn("对比上一版").click()
  await dlg.getByText(/运输凭证/).waitFor()
  await btn("关闭弹窗", dlg).click()
  await btn("数据库热备份").click()
  await save("校验并热备份")
  await page.getByRole("status").filter({ hasText: "备份已校验" }).waitFor()
  await btn("法规库").click()
  await page.locator(".article").first().waitFor()
  await capture("library")
  assert.deepEqual(errors, [])
  await writeFile(
    resolve(output, "browser.json"),
    JSON.stringify(
      {
        fixture: "synthetic",
        viewport: [1440, 900],
        screenshots,
        errors,
        completed: [
          "工作区绑定",
          "主体建档",
          "证据核验",
          "控制抽样",
          "草稿晋升",
          "正式决策",
          "定稿",
          "证据结项",
          "双受众下载与文本核对",
          "修订对比",
          "热备份",
        ],
      },
      null,
      2,
    ),
  )
  console.log("PASS", output)
} catch (error) {
  const failed = browser?.pages()[0]
  if (failed)
    console.error((await failed.locator("body").innerText()).slice(-1800))
  throw error
} finally {
  await browser?.close()
  if (fixture.exitCode === null && fixture.pid) {
    if (process.platform === "win32") {
      execFileSync("taskkill.exe", ["/PID", String(fixture.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" })
    } else {
      fixture.kill()
    }
  }
}

import { chromium } from "playwright"
import { mkdir, writeFile, readFile } from "node:fs/promises"
import { existsSync } from "node:fs"
import { resolve, dirname } from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"

import { startLocal, appURL, baselineURL } from "./local-preview.mjs"
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..")
const output = resolve(root, "../docs/evidence/ui")
const extension = resolve(root, "scripts/zoom-extension")
const candidates = [
  process.env.FINRISK_AUDIT_BROWSER,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  chromium.executablePath(),
].filter(Boolean)
const executablePath = candidates.find((path) => existsSync(path))
if (!executablePath)
  throw new Error(
    "Set FINRISK_AUDIT_BROWSER to an extension-capable Chromium executable.",
  )
const app = appURL,
  baseline = baselineURL
const report = {
  browser: "",
  method:
    "chrome.tabs.setZoom and getZoom in an isolated extension; same physical 1440 × 900 browser viewport",
  at: new Date().toISOString(),
  runs: [],
}
await mkdir(output, { recursive: true })
const servers = []
process.once("exit", () => servers.forEach((p) => p?.kill()))
for (const url of [app, baseline]) servers.push(await startLocal(url))
const context = await chromium.launchPersistentContext("", {
  executablePath,
  headless: true,
  viewport: { width: 1440, height: 900 },
  acceptDownloads: true,
  args: [
    "--disable-extensions-except=" + extension,
    "--load-extension=" + extension,
  ],
  ignoreDefaultArgs: ["--disable-extensions"],
})
const page = context.pages()[0]
const cdp = await context.newCDPSession(page)
await cdp.send("DOM.enable")
await cdp.send("CSS.enable")
const previous = JSON.parse(await readFile(resolve(output, "packet05-before/browser-results.json"), "utf8"))
async function fontsUsed(selector) {
  const { root } = await cdp.send("DOM.getDocument")
  const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector })
  const { fonts } = await cdp.send("CSS.getPlatformFontsForNode", { nodeId })
  return fonts.map(({ familyName, glyphCount }) => ({ familyName, glyphCount }))
}
async function checkWidth() {
  const width = await page.evaluate(() => ({
    viewport: innerWidth, document: document.documentElement.scrollWidth,
    content: document.querySelector("main").scrollWidth, main: document.querySelector("main").clientWidth,
  }))
  assert(width.document <= width.viewport + 1 && width.content <= width.main + 1)
  return width
}
function checkGeometry(actual, reference) {
  assert(actual.nodeLabelPhysicalPx >= reference.nodeLabelPhysicalPx - 0.03)
  for (const pair of actual.pairs) {
    const old = reference.pairs.find(p => p.pair.join("/") === pair.pair.join("/"))
    assert(old && pair.minimumCssPx >= old.minimumCssPx - 0.1 && !pair.samplesWithin2Px)
  }
}
const browserErrors = [],
  requests = new Set()
page.on("pageerror", (err) => browserErrors.push(err.message))
page.on("request", (r) => {
  const u = new URL(r.url())
  if (["http:", "https:"].includes(u.protocol)) requests.add(u.origin)
})
page.setDefaultTimeout(6500)
const worker =
  context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
const button = (name, scope = page) =>
  scope.getByRole("button", { name, exact: true })
const tab = (name) => page.getByRole("tab", { name, exact: true })
const snap = async (name) => {
  await page.screenshot({
    path: resolve(output, name + ".png"),
    animations: "disabled",
  })
}
const click = async (name) => button(name).click()
async function load(origin, factor) {
  await page.goto(origin)
  await page.waitForLoadState("networkidle")
  const zoom = await worker.evaluate(
    async ({ origin, factor }) => {
      const tabs = await chrome.tabs.query({ url: origin + "/*" })
      if (tabs.length !== 1)
        throw Error("Expected one matching local audit tab")
      await chrome.tabs.setZoom(tabs[0].id, factor)
      return await chrome.tabs.getZoom(tabs[0].id)
    },
    { origin, factor },
  )
  assert(Math.abs(zoom - factor) < 0.001)
  await page.waitForFunction(
    (z) => Math.abs(devicePixelRatio - z) < 0.005,
    factor,
  )
  return {
    zoom,
    ...(await page.evaluate(() => ({
      cssViewport: [innerWidth, innerHeight],
      dpr: devicePixelRatio,
      railWidth: document.querySelector(".rail").getBoundingClientRect().width,
      bodyOverflows: document.documentElement.scrollWidth > innerWidth + 1,
    }))),
  }
}
async function graph() {
  await tab("路径拓扑").click()
  await page.waitForFunction(
    () => document.querySelectorAll(".react-flow__edge-path").length >= 1,
  )
}
const layer = (name) =>
  page.locator(".layer-row").getByRole("button", { name, exact: true })
async function allLayers() {
  for (const l of ["资金", "货流", "控制"]) {
    if ((await layer(l).getAttribute("aria-pressed")) !== "true")
      await layer(l).click()
  }
  await page.waitForFunction(
    () => document.querySelectorAll(".react-flow__edge-path").length === 5,
  )
}
async function measure() {
  await page.evaluate(async () => {
    await new Promise((resolve) =>
      requestAnimationFrame(() => requestAnimationFrame(resolve)),
    )
  })
  return page.evaluate(() => {
    const ids = ["b2-pay", "b2-goods", "b2-match"]
    const paths = ids.map((id) =>
      document.querySelector('[data-id="' + id + '"] .react-flow__edge-path'),
    )
    const traces = paths.map((p) =>
      Array.from({ length: 21 }, (_, i) => {
        const a = p
          .getPointAtLength((p.getTotalLength() * i) / 20)
          .matrixTransform(p.getScreenCTM())
        return [a.x, a.y]
      }),
    )
    const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1])
    const pairs = []
    for (let i = 0; i < 3; i++)
      for (let j = i + 1; j < 3; j++) {
        const a = traces[i],
          b = [...traces[j]]
        if (dist(a[0], b.at(-1)) < dist(a[0], b[0])) b.reverse()
        const gaps = a.map((p, k) => dist(p, b[k]))
        pairs.push({
          pair: [ids[i], ids[j]],
          midpointCssPx: +gaps[10].toFixed(2),
          minimumCssPx: +Math.min(...gaps).toFixed(2),
          samplesWithin2Px: gaps.filter((x) => x < 2).length,
          outOf: 21,
        })
      }
    const party = document.querySelector(".party"),
      view = document.querySelector(".react-flow__viewport")
    const cssScale = new DOMMatrix(getComputedStyle(view).transform).a
    return {
      railWidthCss: document.querySelector(".rail").getBoundingClientRect()
        .width,
      graphWidthCss: document
        .querySelector(".graph-box")
        .getBoundingClientRect().width,
      nodeWidthCss: party.getBoundingClientRect().width,
      nodeLabelPhysicalPx: +(
        parseFloat(getComputedStyle(party.querySelector("strong")).fontSize) *
        cssScale *
        devicePixelRatio
      ).toFixed(2),
      pairs,
    }
  })
}
try {
  report.browser = await page.evaluate(() => navigator.userAgent)
  for (const z of [1, 0.8]) {
    const pct = Math.round(z * 100),
      checks = [],
      run = { percent: pct, checks }
    run.baseViewport = await load(baseline, z)
    assert(!run.baseViewport.bodyOverflows)
    await graph()
    await allLayers()
    run.before = await measure()
    await snap("graph-before-" + pct)
    run.viewport = await load(app, z)
    assert(!run.viewport.bodyOverflows)
    run.firstAnswers = {}
    for (const [caseId, label] of [
      ["B02", "工业配件出口"],
      ["B03", "电子品类清算"],
      ["B04", "珠宝商尽调"],
    ]) {
      await page.locator(".corridor").filter({ hasText: label }).click()
      const counts = await page
        .locator(".reply")
        .first()
        .evaluate((el) => {
          const parts = [...el.querySelectorAll("p")].map((p) => {
            const copy = p.cloneNode(true)
            copy.querySelectorAll(".cite").forEach((c) => c.remove())
            return copy.textContent.trim()
          })
          const text = parts.join("")
          return {
            paragraphs: parts.length,
            han: [...text].filter((c) => /\p{Script=Han}/u.test(c)).length,
            characters: [...text].length,
          }
        })
      assert(counts.han >= 400 && counts.han <= 900)
      run.firstAnswers[caseId] = counts
    }
    await page.locator(".corridor").filter({ hasText: "工业配件出口" }).click()
    await page.evaluate(() => document.fonts.ready.then(() => true))
    run.pageWidths = { workspace: await checkWidth() }
    run.type = await page.locator(".reply").first().evaluate(el => {
      const [first, second] = el.querySelectorAll("p")
      return { firstWeight: getComputedStyle(first).fontWeight, firstColor: getComputedStyle(first).color,
        secondColor: getComputedStyle(second).color, cssFontPx: parseFloat(getComputedStyle(first).fontSize),
        lineWidth: first.getBoundingClientRect().width, paragraphGap: getComputedStyle(first).marginBottom }
    })
    assert.equal(run.type.firstWeight, "500")
    assert.equal(run.type.firstColor, "rgb(29, 27, 24)")
    assert.equal(run.type.secondColor, "rgb(52, 48, 43)")
    assert(run.type.lineWidth <= 740.1 && run.type.paragraphGap === "11px")
    run.fonts = { answer: await fontsUsed(".reply p"), heading: await fontsUsed(".title-line h1"),
      navigation: await fontsUsed(".topbar nav button"), citation: await fontsUsed(".cite") }
    await snap("workspace-" + pct)
    checks.push("Live tab zoom, viewport and horizontal overflow verified")
    await click("本机模型")
    assert(await button("外部API·仅脱敏").isVisible())
    const endpoint = button("外部API·仅脱敏")
    assert.equal(await endpoint.evaluate(el => getComputedStyle(el).borderTopColor), "rgb(154, 97, 24)")
    await page.mouse.move(1, 1)
    await endpoint.hover()
    await page.getByRole("tooltip").filter({ hasText: "仅允许脱敏材料" }).waitFor()
    const railToggle = await button("收起右轨").boundingBox()
    await page.mouse.move(railToggle.x + railToggle.width / 2, railToggle.y + railToggle.height / 2, { steps: 6 })
    await page.locator('[data-slot="tooltip-content"][data-state="instant-open"]').waitFor()
    await click("外部API·仅脱敏")
    await page.locator(".cite").first().click()
    assert(
      await page
        .locator(".ref-panel")
        .getByText(/核验 2026-12-02/)
        .isVisible(),
    )
    run.referenceMotion = await page.locator(".ref-panel").evaluate(async panel => {
      const neighbor = panel.nextElementSibling
      const positions = [neighbor.getBoundingClientRect().top]
      const start = performance.now()
      do {
        await new Promise(requestAnimationFrame)
        positions.push(neighbor.getBoundingClientRect().top)
      } while (performance.now() - start < 220)
      const style = getComputedStyle(panel)
      return { duration: style.animationDuration, finalTransform: style.transform,
        finalOpacity: style.opacity, neighborTravelCssPx: Math.max(...positions) - Math.min(...positions) }
    })
    assert.deepEqual(run.referenceMotion, { duration: "0.18s", finalTransform: "none",
      finalOpacity: "1", neighborTravelCssPx: 0 })
    await click("收起引用")
    await button("走廊关键事实").click()
    assert(await page.getByText("协议限额 · USD 50,000").isVisible())
    await button("走廊关键事实").press("Space")
    await page.getByText("协议限额 · USD 50,000").waitFor({ state: "hidden" })
    await click("一句话快问")
    assert.equal(await page.locator(".rail").count(), 0)
    await page.locator("textarea").evaluate(el => {
      el.addEventListener("input", () => {
        const start = performance.now()
        requestAnimationFrame(() => {
          el.dataset.nextFrame = JSON.stringify({
            ms: +(performance.now() - start).toFixed(1),
            canSend: !document.querySelector('[aria-label="发送问题"]').disabled,
          })
        })
      }, { once: true })
    })
    await page
      .getByRole("textbox", { name: "输入演练问题" })
      .fill("这条模拟路径需要先核实什么？")
    await page.waitForFunction(() => document.querySelector("textarea").dataset.nextFrame)
    run.inputNextFrame = JSON.parse(await page.locator("textarea").getAttribute("data-next-frame"))
    assert(run.inputNextFrame.canSend)
    await click("发送问题")
    assert(await page.getByText(/这是无走廊的静态快问演练/).isVisible())
    await snap("quick-" + pct)
    await page.locator(".corridor").filter({ hasText: "工业配件出口" }).click()
    await graph()
    assert.equal(await page.locator(".react-flow__edge-path").count(), 2)
    await allLayers()
    run.after = await measure()
    const old = previous.runs.find(r => r.percent === pct)
    checkGeometry(run.after, old.after)
    await snap("graph-after-" + pct)
    console.log(
      "Geometric measurements",
      pct,
      JSON.stringify({ before: run.before, after: run.after }),
    )
    assert(
      run.before.pairs.every((p) => p.midpointCssPx < 2) &&
        run.before.pairs.some((p) => p.samplesWithin2Px === 21),
      "baseline triple path does not overlap",
    )
    assert(
      run.after.pairs.every(
        (p) => p.samplesWithin2Px === 0 && p.midpointCssPx > 10,
      ),
      "optimized lanes are not distinct",
    )
    await click("展开半屏")
    await page.waitForFunction(
      () => document.querySelector(".rail").getBoundingClientRect().width > 500,
    )
    run.expanded = await measure()
    checkGeometry(run.expanded, old.expanded)
    await snap("graph-expanded-" + pct)
    await click("收回")
    const node = page.locator('.react-flow__node[data-id="seller"]')
    await node.click()
    assert(await page.getByRole("dialog").getByText("银行抵销权").isVisible())
    assert(await page.getByRole("dialog").getByText("控制验证态").isVisible())
    await snap("node-detail-" + pct)
    await page.keyboard.press("Escape")
    await page.getByRole("dialog").waitFor({ state: "hidden" })
    const position = await page
      .locator('[data-id="b2-match"] .react-flow__edge-path')
      .evaluate((p) => {
        const point = p
          .getPointAtLength(p.getTotalLength() / 2)
          .matrixTransform(p.getScreenCTM())
        return { x: point.x, y: point.y }
      })
    await page.mouse.click(position.x, position.y)
    assert(await page.getByRole("dialog").getByText("路径证据").isVisible())
    await click("关闭弹窗")
    const beforePrefs = await page.evaluate(() =>
      sessionStorage.getItem("ui_layout_prefs:B02"),
    )
    const bounds = await node.boundingBox(),
      x = bounds.x + bounds.width / 2,
      y = bounds.y + bounds.height / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + 22, y + 18, { steps: 10 })
    const moved = await node.boundingBox()
    assert(Math.abs(moved.x - bounds.x) > 5, "node must follow pointer before release")
    run.drag = { dxBeforeRelease: +(moved.x - bounds.x).toFixed(2),
      transitionDuration: await node.evaluate(el => getComputedStyle(el).transitionDuration) }
    assert.equal(run.drag.transitionDuration, "0s")
    await page.mouse.up()
    const afterPrefs = await page.evaluate(() =>
      sessionStorage.getItem("ui_layout_prefs:B02"),
    )
    assert.notEqual(afterPrefs, beforePrefs)
    assert(JSON.parse(afterPrefs).seller)
    await click("复位")
    assert.equal(
      await page.evaluate(() => sessionStorage.getItem("ui_layout_prefs:B02")),
      null,
    )
    await tab("事实与变更").click()
    assert.equal(await button("确认入账").count(), 2)
    await button("确认入账").first().click()
    await page.locator('.toast[data-visible="true"]').filter({ hasText: "已确认，可在事实与控制账本查看" }).waitFor()
    await button("编辑").first().click()
    await page.getByLabel("修改拟记值").fill("口头 8 万美元（需书面确认）")
    await click("保存并入账")
    await click("档案")
    run.pageWidths.archive = await checkWidth()
    for (const n of [
      "法人与牌照",
      "账户与资金路径",
      "公开法理与私有备注",
      "事实与极简控制账本",
    ])
      await tab(n).click()
    const actual = page.locator("table").last()
    assert.equal(await actual.evaluate(el => getComputedStyle(el).fontVariantNumeric), "tabular-nums")
    const tabTextFits = await page.locator(".doc-tabs button").evaluateAll(tabs =>
      tabs.every(tab => tab.scrollWidth <= tab.clientWidth + 1))
    assert(tabTextFits, "archive tab labels overlap")
    assert(await actual.getByText("6 天", { exact: true }).isVisible())
    assert(await actual.getByText("口头 8 万美元（需书面确认）").isVisible())
    await snap("archive-" + pct)
    await tab("公开法理与私有备注").click()
    assert.equal(await page.getByText("2026-11-30", { exact: true }).count(), 2)
    await button("补充证据").first().click()
    await page.getByRole("textbox").fill("合成核对备注")
    await click("保存备注")
    assert(await button("合成核对备注").isVisible())
    await click("工作台")
    await click("研判草稿")
    await click("定稿归档")
    await click("主备通道压力排查")
    assert(
      await page
        .getByRole("heading", { name: "美元代理行收紧审查" })
        .isVisible(),
    )
    await button("忽略").first().click()
    assert(await page.getByText("已忽略", { exact: true }).isVisible())
    await click("受益人穿透控制复核")
    assert(
      await page.getByText("穿透核查验证结论", { exact: true }).isVisible(),
    )
    await tab("路径拓扑").click()
    assert.equal(await layer("控制").getAttribute("aria-pressed"), "true")
    await click("历史与待办")
    run.pageWidths.history = await checkWidth()
    const latest = await page.getByLabel("对比版本").inputValue()
    assert.equal(latest, "3")
    const downloading = page.waitForEvent("download")
    await click("导出右侧版本")
    const download = await downloading
    const content = await readFile(await download.path(), "utf8")
    assert(content.includes("口头 8 万美元（需书面确认）"))
    await page.locator(".check-action input").first().check()
    assert(await page.getByText("已完成", { exact: true }).isVisible())
    for (const k of [
      "accept_lawful_residual_risk",
      "approve_internal_policy_exception",
      "reassess_with_new_facts",
      "correct_ai_error",
      "defer_or_reject_business",
    ]) {
      await page.getByLabel("决策类型筛选").selectOption(k)
      assert.equal(
        await page.locator(".sheet").last().locator("tbody tr").count(),
        1,
      )
    }
    await page.getByLabel("决策类型筛选").selectOption("全部")
    for (const b of ["接受合法剩余风险", "批准内部政策例外"])
      assert(await button(b).isDisabled())
    const decisionRows = page.locator(".sheet").last().locator("tbody tr")
    const countBefore = await decisionRows.count()
    await page.getByLabel("决定理由").fill("禁止放行的合成测试")
    const disabledHint = page.locator(".disabled-action").first()
    await disabledHint.focus()
    await page.getByRole("tooltip").filter({ hasText: "法定尽调缺口须先补证" }).waitFor()
    await button("批准内部政策例外").scrollIntoViewIfNeeded()
    for (const name of ["接受合法剩余风险", "批准内部政策例外"]) {
      const box = await button(name).boundingBox()
      await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
    }
    assert.equal(await decisionRows.count(), countBefore)
    await page.getByLabel("决定理由").fill("")
    assert.equal(
      await page
        .locator(
          ".snapshot input,.snapshot textarea,.snapshot [contenteditable=true]",
        )
        .count(),
      0,
    )
    assert(await page.getByText(/法定尽调义务未履行/).isVisible())
    await page.locator(".decide").scrollIntoViewIfNeeded()
    await snap("history-block-" + pct)
    await page.getByLabel("当前议题").selectOption("内部日报延迟")
    await page.getByLabel("决定理由").fill("仅合成演练，次日复核")
    await click("接受合法剩余风险")
    assert(
      await page.getByText("仅合成演练，次日复核", { exact: true }).isVisible(),
    )
    await click("存储工具")
    await click("生成演示备份")
    await click("恢复并校验")
    assert(await page.getByText("逐字段恢复校验通过").isVisible())
    await click("关闭弹窗")
    await page.emulateMedia({ reducedMotion: "reduce" })
    await click("存储工具")
    run.reducedMotion = await page.getByRole("dialog").evaluate(el => ({
      animation: getComputedStyle(el).animationName, transform: getComputedStyle(el).transform,
      transitionDuration: getComputedStyle(el.querySelector("button")).transitionDuration,
    }))
    assert.deepEqual(run.reducedMotion, { animation: "none", transform: "none", transitionDuration: "0s" })
    await page.keyboard.press("Escape")
    await page.waitForFunction(() => document.activeElement?.textContent?.trim() === "存储工具")
    await page.emulateMedia({ reducedMotion: "no-preference" })
    checks.push(
      "Quick mode and canned send; endpoint toggle; citations and known facts",
      "B02/B03/B04 corridor and session navigation; confirm/edit/ignore Diff and inspect ledger",
      "Three graph layers; node legal name/set-off/control details; edge detail; drag only changed UI coordinates; reset; expanded drawer",
      "Four archive tabs, conflicting sources, control states, legal verification date, evidence note",
      "Immutable two-version snapshots and Markdown download; action completion; five decision filters; both statutory exemptions disabled; lawful decision recorded",
      "In-memory prototype backup restore and compare",
      "Font faces, answer hierarchy, archive label fit, immediate typing/drag, tooltip skip-delay, keyboard collapse, disabled reason, reduced motion and dialog focus return",
    )
    run.boundaries = []
    for (const [widthCss, expected] of [
      [1240, 380],
      [1600, 440],
    ]) {
      await page.setViewportSize({
        width: Math.round(widthCss * z),
        height: 900,
      })
      const result = { expectedRailCss: expected }
      for (const [origin, label] of [
        [baseline, "before"],
        [app, "after"],
      ]) {
        await load(origin, z)
        await graph()
        await allLayers()
        result[label] = await measure()
        assert(Math.abs(result[label].railWidthCss - expected) < 0.1)
        assert(
          label === "before"
            ? result[label].pairs.every((p) => p.midpointCssPx < 2)
            : result[label].pairs.every((p) => p.minimumCssPx > 10),
        )
      }
      run.boundaries.push(result)
      checkGeometry(result.after, old.boundaries.find(b => b.expectedRailCss === expected).after)
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    report.runs.push(run)
  }
  assert.equal(browserErrors.length, 0, browserErrors.join("\n"))
  assert.deepEqual([...requests].sort(), [app, baseline].sort())
  report.browserErrors = browserErrors
  report.httpOrigins = [...requests].sort()
  report.status = "passed"
  await writeFile(
    resolve(output, "browser-results.json"),
    JSON.stringify(report, null, 2) + "\n",
  )
  console.log(
    JSON.stringify(
      {
        status: report.status,
        runs: report.runs.map((r) => ({
          percent: r.percent,
          viewport: r.viewport,
          before: r.before.pairs,
          after: r.after.pairs,
        })),
      },
      null,
      2,
    ),
  )
} finally {
  await context.close()
  servers.forEach((p) => p?.kill())
}

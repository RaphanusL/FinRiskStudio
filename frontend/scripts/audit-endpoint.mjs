import assert from "node:assert/strict"
import { existsSync } from "node:fs"
import { mkdir, writeFile } from "node:fs/promises"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { appURL, startLocal } from "./local-preview.mjs"

const output = new URL("../../docs/evidence/ui/", import.meta.url)
const extension = fileURLToPath(new URL("./zoom-extension", import.meta.url))
await mkdir(output, { recursive: true })
const server = await startLocal(appURL)
let context
try {
  const executablePath = [
    process.env.FINRISK_AUDIT_BROWSER,
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    chromium.executablePath(),
  ]
    .filter(Boolean)
    .find((p) => existsSync(p))

  context = await chromium.launchPersistentContext("", {
    executablePath,
    headless: true,
    viewport: { width: 1440, height: 900 },
    args: [
      "--disable-extensions-except=" + extension,
      "--load-extension=" + extension,
    ],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  const page = context.pages()[0]
  const pageErrors = []
  const consoleErrors = []
  page.on("pageerror", (err) => pageErrors.push(err.message))
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text())
  })

  let rev = 1
  let currentStatus = {
    configured: true,
    mode: "ollama",
    endpoint: "http://127.0.0.1:11434/v1",
    model: "local-audit",
    masked_key: "",
    revision: "rev-1",
  }

  await page.route("**/api/**", async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const json = (data, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(data),
      })

    if (path === "/api/runtime-identity") {
      return json({
        app: "FinRisk Studio",
        version: "0.4.0",
        instance: "test",
        isolated_data_dir: true,
        data_dir_name: "audit-endpoint",
        db_name: "finrisk.db",
        knowledge_packs: [
          "cn-hk-v0.1.0.json",
          "psp-intl-v0.2.1.json",
          "category-risks-v0.1.1.json",
        ],
      })
    }
    if (path === "/api/sessions" || path === "/api/workspaces") {
      return json([])
    }
    if (path === "/api/settings/ollama/models") {
      return json({ models: ["local-audit"] })
    }
    if (path === "/api/settings/model" && req.method() === "GET") {
      return json(currentStatus)
    }
    if (path === "/api/settings/model/test" && req.method() === "POST") {
      return json({ ok: true })
    }
    if (path === "/api/settings/model" && req.method() === "PUT") {
      const body = JSON.parse(req.postData() || "{}")
      const isLocal = /^https?:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(
        body.endpoint || "",
      )
      rev += 1
      currentStatus = {
        configured: true,
        mode: isLocal ? "ollama" : "external",
        endpoint: body.endpoint,
        model: body.model,
        masked_key: body.api_key ? "sk-***" : "",
        revision: "rev-" + rev,
      }
      return json(currentStatus)
    }
    return json({ detail: "unmocked: " + path }, 404)
  })

  await page.goto(appURL)
  const worker =
    context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
  const badge = page.locator(".endpoint.studio-endpoint")
  await badge.waitFor({ state: "visible" })
  const read = async () => [
    (await badge.innerText()).trim(),
    await badge.evaluate((el) => getComputedStyle(el).borderTopColor),
    await badge.evaluate((el) => el.classList.contains("endpoint-external")),
  ]
  const button = (name) => page.getByRole("button", { name, exact: true })
  const runs = []

  for (const factor of [1, 0.8]) {
    const zoom = await worker.evaluate(
      async ({ factor, appURL }) => {
        const [tab] = await chrome.tabs.query({ url: appURL + "/*" })
        await chrome.tabs.setZoom(tab.id, factor)
        return chrome.tabs.getZoom(tab.id)
      },
      { factor, appURL },
    )
    assert.ok(Math.abs(zoom - factor) < 0.001)
    await page.waitForFunction(
      (z) => Math.abs(devicePixelRatio - z) < 0.01,
      factor,
    )
    const local = await read()
    assert.deepEqual(local, ["本机 · local-audit", "rgb(174, 197, 183)", false])
    const capture = (state) => {
      const path = fileURLToPath(
        new URL(`endpoint-${Math.round(factor * 100)}-${state}.png`, output),
      )
      return factor === 1
        ? page.locator(".topbar").screenshot({ path })
        : page.screenshot({ path })
    }
    await capture("local")

    await badge.click()
    await page.getByRole("dialog", { name: "配置问答模型" }).waitFor()
    await button("外部 API 模型").click()
    await page.getByLabel("服务地址").fill("https://api.example.invalid/v1")
    await page.getByLabel("模型名称").fill("external-audit")
    await page.getByLabel("API Key").fill("synthetic-audit-key")
    await button("测试并保存").click()
    await page.getByRole("dialog", { name: "配置问答模型" }).waitFor({
      state: "hidden",
    })
    const external = await read()
    assert.deepEqual(external, [
      "外部 API · external-audit",
      "rgb(154, 97, 24)",
      true,
    ])
    await capture("external")

    await badge.click()
    await page.getByRole("dialog", { name: "配置问答模型" }).waitFor()
    await button("本地隐私模型（Ollama）").click()
    await button("扫描本机模型").click()
    await page.getByText("请选择已安装模型").waitFor()
    await button("测试并保存").click()
    await page.getByRole("dialog", { name: "配置问答模型" }).waitFor({
      state: "hidden",
    })
    assert.deepEqual(await read(), local)
    runs.push({ zoom, local, external, switched_back: true })
  }

  assert.deepEqual(pageErrors, [])
  assert.deepEqual(consoleErrors, [])
  const browser = await page.evaluate(() => navigator.userAgent)
  await writeFile(
    new URL("endpoint.json", output),
    JSON.stringify({ browser, runs }, null, 2) + "\n",
  )
  console.log(JSON.stringify({ browser, runs }))
} finally {
  await context?.close()
  server?.kill()
}

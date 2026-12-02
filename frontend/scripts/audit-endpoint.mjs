import assert from "node:assert/strict"
import { mkdir, writeFile } from "node:fs/promises"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { appURL, startLocal } from "./local-preview.mjs"

const output = new URL("../../evidence/packet05/", import.meta.url)
const extension = fileURLToPath(new URL("./zoom-extension", import.meta.url))
await mkdir(output, { recursive: true })
const server = await startLocal(appURL)
let context
try {
  context = await chromium.launchPersistentContext("", {
    channel: "msedge", headless: true, viewport: { width: 1440, height: 900 },
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension],
    ignoreDefaultArgs: ["--disable-extensions"],
  })
  const page = context.pages()[0]
  await page.goto(appURL)
  const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker")
  const badge = page.getByTitle("切换模拟端点状态")
  const read = async () => [await badge.innerText(), await badge.evaluate(el => getComputedStyle(el).borderTopColor)]
  const runs = []
  for (const factor of [1, 0.8]) {
    const zoom = await worker.evaluate(async ({ factor, appURL }) => {
      const [tab] = await chrome.tabs.query({ url: appURL + "/*" })
      await chrome.tabs.setZoom(tab.id, factor)
      return chrome.tabs.getZoom(tab.id)
    }, { factor, appURL })
    assert.equal(zoom, factor)
    await page.waitForFunction(z => Math.abs(devicePixelRatio - z) < 0.005, factor)
    const local = await read()
    assert.deepEqual(local, ["本机模型", "rgb(203, 220, 204)"])
    const capture = state => {
      const path = fileURLToPath(new URL(`endpoint-${factor * 100}-${state}.png`, output))
      return factor === 1 ? page.locator(".meta").screenshot({ path }) : page.screenshot({ path })
    }
    await capture("local")
    await badge.click()
    const external = await read()
    assert.deepEqual(external, ["外部API·仅脱敏", "rgb(184, 154, 101)"])
    await capture("external")
    await badge.click()
    assert.deepEqual(await read(), local)
    runs.push({ zoom, local, external, switched_back: true })
  }
  const browser = await page.evaluate(() => navigator.userAgent)
  await writeFile(new URL("endpoint.json", output), JSON.stringify({ browser, runs }, null, 2) + "\n")
  console.log(JSON.stringify({ browser, runs }))
} finally {
  await context?.close()
  server?.kill()
}

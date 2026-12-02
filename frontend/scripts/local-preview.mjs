import { spawn } from "node:child_process"
import { resolve, dirname } from "node:path"
import { fileURLToPath } from "node:url"
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..")
export const appURL = "http://127.0.0.1:4176"
export const baselineURL = "http://127.0.0.1:4177"
async function ready(url) {
  try {
    const r = await fetch(url, { signal: AbortSignal.timeout(1000) })
    if (!r.ok) return false
    const html = await r.text()
    return (
      html.includes("<title>FinRisk Studio") &&
      (url === baselineURL
        ? html.includes("/@vite/client")
        : html.includes("/assets/"))
    )
  } catch {
    return false
  }
}
export async function startLocal(url) {
  if (await ready(url)) return null
  const base = url === baselineURL
  const args = base ? ["--config", "scripts/baseline.config.ts"] : ["preview"]
  const proc = spawn(
    process.execPath,
    [
      "node_modules/vite/bin/vite.js",
      ...args,
      "--host",
      "127.0.0.1",
      "--port",
      new URL(url).port,
      "--strictPort",
    ],
    { cwd: root, windowsHide: true, stdio: "inherit" },
  )
  try {
    for (let i = 0; i < 80; i++) {
      if (proc.exitCode !== null)
        throw Error("Vite exited before it could serve " + url)
      if (await ready(url)) return proc
      await new Promise((resolve) => setTimeout(resolve, 125))
    }
    throw Error("Local preview startup timed out: " + url)
  } catch (error) {
    proc.kill()
    throw error
  }
}
if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  const server = await startLocal(appURL)
  console.log("FinRisk Studio  " + appURL)
  if (process.platform === "win32" && !process.argv.includes("--no-browser")) {
    spawn("rundll32.exe", ["url.dll,FileProtocolHandler", appURL], {
      detached: true,
      stdio: "ignore",
      windowsHide: true,
    }).unref()
  }
  if (server) process.once("SIGINT", () => server.kill())
}

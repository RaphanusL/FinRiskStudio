import { useState } from "react"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { api, type Status } from "./studio-api"

export function ModelDialog({
  status,
  close,
  saved,
}: {
  status: Status
  close: () => void
  saved: (s: Status) => void
}) {
  const [local, mode] = useState(status.mode === "ollama"),
    [endpoint, url] = useState(status.endpoint || "https://api.deepseek.com"),
    [model, name] = useState(status.model || "deepseek-flash"),
    [key, secret] = useState(""),
    [models, list] = useState<string[]>([]),
    [message, note] = useState(""),
    [busy, setBusy] = useState(false)
  function preset(base: string, id: string, isLocal = false) {
    mode(isLocal)
    url(base)
    name(id)
    secret("")
    note("")
  }
  async function scan() {
    setBusy(true)
    try {
      const r = await api<{ models: string[] }>("settings/ollama/models")
      list(r.models)
      name(r.models[0] || "")
      note(
        r.models.length
          ? "请选择已安装模型"
          : "未检测到模型。安装 Ollama，启动 ollama serve，并用 ollama pull 下载模型。",
      )
    } catch {
      note("本机探测失败")
    } finally {
      setBusy(false)
    }
  }
  async function submit(save: boolean) {
    setBusy(true)
    try {
      const result = await api<Status>(
        "settings/model" + (save ? "" : "/test"),
        save ? "PUT" : "POST",
        { endpoint, model, api_key: key || null },
      )
      if (save) {
        secret("")
        saved(result)
      } else note("连接成功")
    } catch (err) {
      note(String(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="配置问答模型" close={close}>
      <div className="studio-form">
        <div className="mode-tabs">
          <Button
            disabled={busy}
            variant={local ? "outline" : "default"}
            onClick={() => preset("https://api.deepseek.com", "deepseek-flash")}
          >
            外部 API 模型
          </Button>
          <Button
            disabled={busy}
            variant={local ? "default" : "outline"}
            onClick={() => preset("http://127.0.0.1:11434/v1", "", true)}
          >
            本地隐私模型（Ollama）
          </Button>
        </div>
        {local ? (
          <Button variant="outline" disabled={busy} onClick={scan}>
            扫描本机模型
          </Button>
        ) : (
          <label>
            服务商预设
            <select
              defaultValue=""
              onChange={(e) => {
                if (e.target.value === "deepseek")
                  preset("https://api.deepseek.com", "deepseek-flash")
                if (e.target.value === "openai")
                  preset("https://api.openai.com/v1", "gpt-4.1-mini")
              }}
            >
              <option value="">自定义 / 已配置</option>
              <option value="deepseek">DeepSeek</option>
              <option value="openai">OpenAI</option>
            </select>
          </label>
        )}
        <label>
          服务地址
          <input
            readOnly={local}
            value={endpoint}
            onChange={(e) => {
              url(e.target.value)
              secret("")
            }}
          />
        </label>
        <label>
          模型名称
          {local && models.length ? (
            <select value={model} onChange={(e) => name(e.target.value)}>
              {models.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          ) : (
            <input value={model} onChange={(e) => name(e.target.value)} />
          )}
        </label>
        {!local && (
          <label>
            API Key
            <input
              type="password"
              autoComplete="off"
              value={key}
              placeholder={
                endpoint === status.endpoint ? status.masked_key : ""
              }
              onChange={(e) => secret(e.target.value)}
            />
          </label>
        )}
        {message && <p role="status">{message}</p>}
        <div className="form-actions">
          <Button variant="outline" onClick={close}>
            稍后配置
          </Button>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => submit(false)}
          >
            测试连接
          </Button>
          <Button disabled={busy} onClick={() => submit(true)}>
            测试并保存
          </Button>
        </div>
      </div>
    </Modal>
  )
}

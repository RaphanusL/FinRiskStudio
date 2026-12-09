import { useState } from "react"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { api, errText, type Status } from "./studio-api"

type EndpointPreset = {
  id: string
  label: string
  endpoint: string
  model: string
  local: boolean
}

const ENDPOINT_PRESETS: EndpointPreset[] = [
  {
    id: "deepseek",
    label: "DeepSeek 官方接口",
    endpoint: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
    local: false,
  },
  {
    id: "dashscope",
    label: "阿里云百炼（兼容接口）",
    endpoint: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
    local: false,
  },
  {
    id: "siliconflow",
    label: "硅基流动（兼容接口）",
    endpoint: "https://api.siliconflow.cn/v1",
    model: "deepseek-ai/DeepSeek-V3",
    local: false,
  },
  {
    id: "openrouter",
    label: "OpenRouter（兼容接口）",
    endpoint: "https://openrouter.ai/api/v1",
    model: "deepseek/deepseek-chat-v3-0324",
    local: false,
  },
  {
    id: "openai",
    label: "OpenAI 官方接口",
    endpoint: "https://api.openai.com/v1",
    model: "gpt-4.1-mini",
    local: false,
  },
  {
    id: "ollama",
    label: "本机 Ollama 离线服务",
    endpoint: "http://127.0.0.1:11434/v1",
    model: "",
    local: true,
  },
  {
    id: "custom",
    label: "自定义 OpenAI 兼容接口",
    endpoint: "",
    model: "",
    local: false,
  },
]

function detectPresetId(endpoint: string, isLocal: boolean): string {
  if (isLocal) return "ollama"
  const normalized = endpoint.trim().replace(/\/+$/, "").toLowerCase()
  const matched = ENDPOINT_PRESETS.find(
    (p) => !p.local && p.endpoint && normalized === p.endpoint.toLowerCase(),
  )
  return matched ? matched.id : "custom"
}

export function ModelDialog({
  status,
  close,
  saved,
}: {
  status: Status
  close: () => void
  saved: (s: Status) => void
}) {
  const initialLocal = status.mode === "ollama"
  const initialEndpoint = status.endpoint || "https://api.deepseek.com/v1"
  const initialModel = status.model || (initialLocal ? "" : "deepseek-chat")
  const [local, mode] = useState(initialLocal),
    [presetId, setPresetId] = useState(() =>
      detectPresetId(initialEndpoint, initialLocal),
    ),
    [endpoint, url] = useState(initialEndpoint),
    [model, name] = useState(initialModel),
    [key, secret] = useState(""),
    [models, list] = useState<string[]>([]),
    [message, note] = useState(""),
    [busy, setBusy] = useState(false)

  function applyPreset(
    base: string,
    id: string,
    isLocal = false,
    nextPresetId?: string,
  ) {
    mode(isLocal)
    setPresetId(nextPresetId || detectPresetId(base, isLocal))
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
          : "未检测到本机模型。请确认已安装 Ollama、启动 ollama serve 并拉取所需模型。",
      )
    } catch {
      note("本机模型探测失败，请确认 Ollama 服务已在本机启动。")
    } finally {
      setBusy(false)
    }
  }

  function handlePresetChange(selectedId: string) {
    setPresetId(selectedId)
    const found = ENDPOINT_PRESETS.find((p) => p.id === selectedId)
    if (!found) return
    if (found.id === "custom") {
      mode(false)
      if (/^https?:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/i.test(endpoint)) {
        url("")
        name("")
      }
      secret("")
      note("")
      return
    }
    applyPreset(found.endpoint, found.model, found.local, found.id)
    if (found.local) {
      void scan()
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
      note(errText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="配置问答模型" close={close}>
      <div className="studio-form">
        <div className="mode-tabs" role="group" aria-label="模型部署模式">
          <Button
            type="button"
            disabled={busy}
            variant={local ? "outline" : "default"}
            onClick={() =>
              applyPreset(
                "https://api.deepseek.com/v1",
                "deepseek-chat",
                false,
                "deepseek",
              )
            }
          >
            外部 API 模型
          </Button>
          <Button
            type="button"
            disabled={busy}
            variant={local ? "default" : "outline"}
            onClick={() =>
              applyPreset("http://127.0.0.1:11434/v1", "", true, "ollama")
            }
          >
            本地隐私模型（Ollama）
          </Button>
        </div>
        <div
          className={
            "model-boundary-note" + (local ? " local" : " external")
          }
        >
          {local
            ? "本地推理边界：请求仅发往本机回环地址（127.0.0.1），机构档案与研判内容均不出本机。"
            : "外部接口边界：仅限传输经人工脱敏处理的内容，发送前将执行出站脱敏门控校验；API 凭据仅保存在仓库外本地私有目录（.env.local）。"}
        </div>
        <label>
          服务端点预设
          <select
            name="endpoint_preset"
            disabled={busy}
            value={presetId}
            onChange={(e) => handlePresetChange(e.target.value)}
          >
            {ENDPOINT_PRESETS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        {local && (
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => void scan()}
          >
            扫描本机模型
          </Button>
        )}
        <label>
          服务地址
          <input
            name="endpoint"
            spellCheck={false}
            autoCapitalize="none"
            autoCorrect="off"
            placeholder="例如 https://api.deepseek.com/v1"
            value={endpoint}
            onChange={(e) => {
              const nextUrl = e.target.value
              url(nextUrl)
              setPresetId(detectPresetId(nextUrl, local))
              secret("")
            }}
          />
        </label>
        <label>
          模型名称
          {local && models.length ? (
            <select
              name="model"
              value={model}
              onChange={(e) => name(e.target.value)}
            >
              {models.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          ) : (
            <input
              name="model"
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
              placeholder={local ? "请先扫描或输入本机模型名" : "例如 deepseek-chat"}
              value={model}
              onChange={(e) => name(e.target.value)}
            />
          )}
        </label>
        {!local && (
          <label>
            API Key
            <input
              name="api_key"
              type="password"
              autoComplete="off"
              value={key}
              placeholder={
                endpoint.trim().replace(/\/+$/, "") === status.endpoint
                  ? status.masked_key
                  : "填写模型服务商 API Key"
              }
              onChange={(e) => secret(e.target.value)}
            />
          </label>
        )}
        {message && (
          <p role="status" className="model-status-msg">
            {message}
          </p>
        )}
        <div className="form-actions">
          <Button type="button" variant="outline" onClick={close}>
            稍后配置
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => void submit(false)}
          >
            测试连接
          </Button>
          <Button
            type="button"
            disabled={busy}
            onClick={() => void submit(true)}
          >
            测试并保存
          </Button>
        </div>
      </div>
    </Modal>
  )
}

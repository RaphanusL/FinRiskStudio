import original from "../vite.config"
import { fileURLToPath } from "node:url"
export default {
  ...original,
  plugins: [
    {
      name: "audit-original-dagre",
      enforce: "pre" as const,
      resolveId(id: string) {
        if (id === "./graph-layout")
          return fileURLToPath(new URL("./baseline-layout.ts", import.meta.url))
      },
    },
    ...(original.plugins ?? []),
  ],
}

import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"
import { fileURLToPath, URL } from "node:url"
export default defineConfig({
  server: { proxy: { "/api": "http://127.0.0.1:18761" } },
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    rollupOptions: {
      output: { manualChunks: { graph: ["@xyflow/react", "@dagrejs/dagre"] } },
    },
  },
})

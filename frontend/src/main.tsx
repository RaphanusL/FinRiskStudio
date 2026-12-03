import { createRoot } from "react-dom/client"
import "@xyflow/react/dist/style.css"
import "./style.css"
import { App } from "./Studio"
import { TooltipProvider } from "./components/ui/tooltip"

createRoot(document.getElementById("root")!).render(
  <TooltipProvider delayDuration={320} skipDelayDuration={450}>
    <App />
  </TooltipProvider>,
)
import "./studio.css"

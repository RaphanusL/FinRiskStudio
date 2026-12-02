// Playwright calls chrome.tabs.setZoom/getZoom inside this isolated audit worker.
chrome.runtime.onInstalled.addListener(() => {})
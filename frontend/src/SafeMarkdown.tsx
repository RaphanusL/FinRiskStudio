import { Fragment, type ReactNode } from "react"

type Align = "left" | "center" | "right" | undefined

const SAFE_URL = /^https?:\/\/[^\s<>]+$/i
const HEADING_RE = /^(#{1,4})\s+(.+?)\s*#*$/
const HR_RE = /^(?:-\s*){3,}$|^(?:\*\s*){3,}$|^(?:_\s*){3,}$/
const UL_RE = /^(\s*)[-*+]\s+(.*)$/
const OL_RE = /^(\s*)\d+[.)]\s+(.*)$/
const QUOTE_RE = /^>\s?(.*)$/
const FENCE_RE = /^```([a-zA-Z0-9_-]*)\s*$/
const TABLE_SEP_RE = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$/

function splitTableRow(line: string): string[] {
  let trimmed = line.trim()
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1)
  if (trimmed.endsWith("|") && !trimmed.endsWith("\\|")) {
    trimmed = trimmed.slice(0, -1)
  }
  const cells: string[] = []
  let current = ""
  for (let i = 0; i < trimmed.length; i++) {
    const ch = trimmed[i]
    if (ch === "\\" && trimmed[i + 1] === "|") {
      current += "|"
      i++
    } else if (ch === "|") {
      cells.push(current.trim())
      current = ""
    } else {
      current += ch
    }
  }
  cells.push(current.trim())
  return cells
}

function isTableStart(lines: string[], index: number): boolean {
  if (index + 1 >= lines.length) return false
  const header = lines[index].trim()
  const sep = lines[index + 1].trim()
  if (!header.includes("|") || !sep.includes("-")) return false
  if (!TABLE_SEP_RE.test(sep)) return false
  const headerCells = splitTableRow(header)
  const sepCells = splitTableRow(sep)
  return headerCells.length >= 2 && sepCells.length >= 2
}

function parseAlignments(sepLine: string): Align[] {
  return splitTableRow(sepLine).map((cell) => {
    const c = cell.trim()
    const left = c.startsWith(":")
    const right = c.endsWith(":")
    if (left && right) return "center"
    if (right) return "right"
    if (left) return "left"
    return undefined
  })
}

function isWordChar(ch: string | undefined): boolean {
  return Boolean(ch && /[A-Za-z0-9_]/.test(ch))
}

function renderInline(text: string, keyPrefix = "in"): ReactNode[] {
  const nodes: ReactNode[] = []
  let buf = ""
  let i = 0
  let tokenIndex = 0

  const flush = () => {
    if (buf) {
      nodes.push(buf)
      buf = ""
    }
  }

  while (i < text.length) {
    // Escaped markdown punctuation
    if (text[i] === "\\" && i + 1 < text.length && /[\\`*_{}[\]()#+\-.!|>]/.test(text[i + 1])) {
      buf += text[i + 1]
      i += 2
      continue
    }

    // Inline code: `...`
    if (text[i] === "`") {
      const end = text.indexOf("`", i + 1)
      if (end > i + 1) {
        flush()
        nodes.push(
          <code key={`${keyPrefix}-c-${tokenIndex++}`}>
            {text.slice(i + 1, end)}
          </code>,
        )
        i = end + 1
        continue
      }
      buf += text[i]
      i++
      continue
    }

    // Bold + Italic: ***...***
    if (text.startsWith("***", i)) {
      const end = text.indexOf("***", i + 3)
      if (end > i + 3) {
        const inner = text.slice(i + 3, end)
        if (inner.trim()) {
          flush()
          const k = `${keyPrefix}-bi-${tokenIndex++}`
          nodes.push(
            <strong key={k}>
              <em>{renderInline(inner, k)}</em>
            </strong>,
          )
          i = end + 3
          continue
        }
      }
    }

    // Bold: **...**
    if (text.startsWith("**", i)) {
      const end = text.indexOf("**", i + 2)
      if (end > i + 2) {
        const inner = text.slice(i + 2, end)
        if (inner.trim()) {
          flush()
          const k = `${keyPrefix}-b-${tokenIndex++}`
          nodes.push(<strong key={k}>{renderInline(inner, k)}</strong>)
          i = end + 2
          continue
        }
      }
      buf += "**"
      i += 2
      continue
    }

    // Italic: *...*
    if (text[i] === "*" && text[i + 1] !== "*" && text[i + 1] !== " " && text[i + 1] !== "\t") {
      let end = -1
      for (let j = i + 1; j < text.length; j++) {
        if (text[j] === "\\" && j + 1 < text.length) {
          j++
          continue
        }
        if (text[j] === "*" && text[j + 1] !== "*" && text[j - 1] !== " " && text[j - 1] !== "\t") {
          end = j
          break
        }
      }
      if (end > i + 1) {
        flush()
        const k = `${keyPrefix}-i-${tokenIndex++}`
        nodes.push(<em key={k}>{renderInline(text.slice(i + 1, end), k)}</em>)
        i = end + 1
        continue
      }
    }

    // Italic: _..._ (word-boundary guarded so snake_case stays literal)
    if (
      text[i] === "_" &&
      text[i + 1] !== "_" &&
      text[i + 1] !== " " &&
      !isWordChar(text[i - 1])
    ) {
      let end = -1
      for (let j = i + 1; j < text.length; j++) {
        if (
          text[j] === "_" &&
          text[j + 1] !== "_" &&
          text[j - 1] !== " " &&
          !isWordChar(text[j + 1])
        ) {
          end = j
          break
        }
      }
      if (end > i + 1) {
        flush()
        const k = `${keyPrefix}-u-${tokenIndex++}`
        nodes.push(<em key={k}>{renderInline(text.slice(i + 1, end), k)}</em>)
        i = end + 1
        continue
      }
    }

    // Safe link: [label](https://...)
    if (text[i] === "[") {
      const closeBracket = text.indexOf("]", i + 1)
      if (closeBracket > i + 1 && text[closeBracket + 1] === "(") {
        const closeParen = text.indexOf(")", closeBracket + 2)
        if (closeParen > closeBracket + 2) {
          const label = text.slice(i + 1, closeBracket)
          const href = text.slice(closeBracket + 2, closeParen).trim()
          if (SAFE_URL.test(href)) {
            flush()
            const k = `${keyPrefix}-a-${tokenIndex++}`
            nodes.push(
              <a key={k} href={href} target="_blank" rel="noopener noreferrer">
                {renderInline(label, k)}
              </a>,
            )
            i = closeParen + 1
            continue
          }
        }
      }
    }

    buf += text[i]
    i++
  }

  flush()
  return nodes
}

function isBlockBoundary(lines: string[], index: number): boolean {
  const line = lines[index]
  const trimmed = line.trim()
  if (!trimmed) return true
  if (FENCE_RE.test(trimmed)) return true
  if (HEADING_RE.test(trimmed)) return true
  if (HR_RE.test(trimmed)) return true
  if (QUOTE_RE.test(trimmed)) return true
  if (UL_RE.test(line) || OL_RE.test(line)) return true
  if (isTableStart(lines, index)) return true
  return false
}

function renderLinesWithBreaks(lines: string[], keyPrefix: string): ReactNode[] {
  return lines.map((line, idx) => (
    <Fragment key={`${keyPrefix}-l-${idx}`}>
      {idx > 0 && <br />}
      {renderInline(line, `${keyPrefix}-l-${idx}`)}
    </Fragment>
  ))
}

function renderBlocks(lines: string[], keyPrefix = "md"): ReactNode[] {
  const blocks: ReactNode[] = []
  let i = 0
  let blockIndex = 0

  while (i < lines.length) {
    const raw = lines[i]
    const trimmed = raw.trim()
    if (!trimmed) {
      i++
      continue
    }

    // Fenced code block (supports unclosed fences while streaming)
    const fence = trimmed.match(FENCE_RE)
    if (fence) {
      const lang = fence[1]
      const codeLines: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i])
        i++
      }
      if (i < lines.length && lines[i].trim().startsWith("```")) {
        i++
      }
      blocks.push(
        <pre key={`${keyPrefix}-pre-${blockIndex++}`} className="md-code">
          <code data-lang={lang || undefined}>{codeLines.join("\n")}</code>
        </pre>,
      )
      continue
    }

    // Headings # - ####
    const heading = trimmed.match(HEADING_RE)
    if (heading) {
      const level = heading[1].length
      const content = renderInline(heading[2], `${keyPrefix}-h-${blockIndex}`)
      const key = `${keyPrefix}-h-${blockIndex++}`
      if (level === 1) blocks.push(<h1 key={key}>{content}</h1>)
      else if (level === 2) blocks.push(<h2 key={key}>{content}</h2>)
      else if (level === 3) blocks.push(<h3 key={key}>{content}</h3>)
      else blocks.push(<h4 key={key}>{content}</h4>)
      i++
      continue
    }

    // Horizontal rule
    if (HR_RE.test(trimmed)) {
      blocks.push(<hr key={`${keyPrefix}-hr-${blockIndex++}`} />)
      i++
      continue
    }

    // GFM Table
    if (isTableStart(lines, i)) {
      const headers = splitTableRow(lines[i])
      const aligns = parseAlignments(lines[i + 1])
      const colCount = Math.max(headers.length, aligns.length)
      i += 2
      const bodyRows: string[][] = []
      while (i < lines.length) {
        const rowLine = lines[i].trim()
        if (!rowLine || !rowLine.includes("|") || FENCE_RE.test(rowLine)) break
        bodyRows.push(splitTableRow(rowLine))
        i++
      }
      const tableKey = `${keyPrefix}-tbl-${blockIndex++}`
      blocks.push(
        <div key={tableKey} className="md-table-wrap">
          <table>
            <thead>
              <tr>
                {Array.from({ length: colCount }, (_, col) => (
                  <th key={col} style={aligns[col] ? { textAlign: aligns[col] } : undefined}>
                    {renderInline(headers[col] || "", `${tableKey}-th-${col}`)}
                  </th>
                ))}
              </tr>
            </thead>
            {bodyRows.length > 0 && (
              <tbody>
                {bodyRows.map((cells, rIdx) => (
                  <tr key={rIdx}>
                    {Array.from({ length: colCount }, (_, col) => (
                      <td key={col} style={aligns[col] ? { textAlign: aligns[col] } : undefined}>
                        {renderLinesWithBreaks(
                          (cells[col] || "").split(/<br\s*\/?>/i),
                          `${tableKey}-td-${rIdx}-${col}`,
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>,
      )
      continue
    }

    // Blockquote
    if (QUOTE_RE.test(trimmed)) {
      const quoteLines: string[] = []
      while (i < lines.length) {
        const m = lines[i].trim().match(QUOTE_RE)
        if (!m) break
        quoteLines.push(m[1])
        i++
      }
      const qKey = `${keyPrefix}-q-${blockIndex++}`
      blocks.push(
        <blockquote key={qKey}>{renderBlocks(quoteLines, qKey)}</blockquote>,
      )
      continue
    }

    // Unordered or Ordered list
    const ulMatch = raw.match(UL_RE)
    const olMatch = ulMatch ? null : raw.match(OL_RE)
    if (ulMatch || olMatch) {
      const ordered = Boolean(olMatch)
      const baseIndent = (ulMatch || olMatch)![1].length
      const listRe = ordered ? OL_RE : UL_RE
      const listItems: { textLines: string[]; subLines: string[] }[] = []

      while (i < lines.length) {
        const line = lines[i]
        if (!line.trim()) {
          // Stop list on blank line unless the next non-blank line continues this same list
          if (i + 1 < lines.length) {
            const nextMatch = lines[i + 1].match(listRe)
            if (nextMatch && nextMatch[1].length === baseIndent) {
              i++
              continue
            }
          }
          break
        }
        const sameMatch = line.match(listRe)
        if (sameMatch && sameMatch[1].length === baseIndent) {
          listItems.push({ textLines: [sameMatch[2]], subLines: [] })
          i++
          continue
        }
        const indent = line.length - line.trimStart().length
        if (indent > baseIndent && listItems.length > 0) {
          const item = listItems[listItems.length - 1]
          if (UL_RE.test(line) || OL_RE.test(line) || item.subLines.length > 0) {
            item.subLines.push(line.slice(Math.min(indent, baseIndent + 2)))
          } else {
            item.textLines.push(line.trim())
          }
          i++
          continue
        }
        break
      }

      const listKey = `${keyPrefix}-${ordered ? "ol" : "ul"}-${blockIndex++}`
      const renderedItems = listItems.map((item, idx) => (
        <li key={`${listKey}-li-${idx}`}>
          {renderLinesWithBreaks(item.textLines, `${listKey}-li-${idx}`)}
          {item.subLines.length > 0 && renderBlocks(item.subLines, `${listKey}-sub-${idx}`)}
        </li>
      ))
      blocks.push(
        ordered ? (
          <ol key={listKey}>{renderedItems}</ol>
        ) : (
          <ul key={listKey}>{renderedItems}</ul>
        ),
      )
      continue
    }

    // Paragraph
    const paraLines: string[] = [raw]
    i++
    while (i < lines.length && !isBlockBoundary(lines, i)) {
      paraLines.push(lines[i])
      i++
    }
    const pKey = `${keyPrefix}-p-${blockIndex++}`
    blocks.push(<p key={pKey}>{renderLinesWithBreaks(paraLines, pKey)}</p>)
  }

  return blocks
}

const STRUCTURED_MD_CUE = /(?:^|\n)\s*(?:#{1,4}\s+|>\s+|[-*+]\s+|\d+[.)]\s+|\|.+\|)/

function autoSegmentWallOfText(rawText: string): string {
  const trimmed = rawText.trim()
  if (trimmed.length < 150 || STRUCTURED_MD_CUE.test(trimmed)) {
    return rawText
  }
  const paragraphs = trimmed.split(/\n{2,}/).filter((p) => p.trim())
  if (paragraphs.length >= 3) {
    return rawText
  }

  const sentences = trimmed
    .split(/(?<=[。！？!?])\s*/)
    .map((s) => s.trim())
    .filter(Boolean)
  if (sentences.length < 3) {
    return rawText
  }

  let verdict = ""
  const risks: string[] = []
  const checks: string[] = []
  const questions: string[] = []

  sentences.forEach((sent, idx) => {
    if (idx === 0) {
      const cleanedLead = sent.replace(/^(?:核心结论|定性结论|结论)[：:]\s*/, "")
      verdict = `> **定性结论**：${cleanedLead}`
      return
    }
    if (/[？?]$/.test(sent) || /^(?:请补充|请确认|待确认|需进一步确认)/.test(sent)) {
      questions.push(sent)
      return
    }
    if (
      /^(?:上线前核对|逐笔核对|办理时核对|常规核对|核对|须先|需先|前提是)/.test(
        sent,
      )
    ) {
      checks.push(`- ${sent}`)
      return
    }
    if (
      /主要风险|核心风险|风险是|风险在于|垫资|退汇|追索|止付|冻结|不得代签|不得经手|承做边界/.test(
        sent,
      )
    ) {
      risks.push(`- ${sent}`)
      return
    }
    if (checks.length > 0 && risks.length === 0) {
      checks.push(`- ${sent}`)
    } else {
      risks.push(`- ${sent}`)
    }
  })

  const out: string[] = []
  if (verdict) out.push(verdict)
  if (risks.length > 0) {
    out.push("### 承做边界与主要风险\n" + risks.join("\n"))
  }
  if (checks.length > 0) {
    out.push("### 办理核对要点\n" + checks.join("\n"))
  }
  if (questions.length > 0) {
    out.push(
      "### 待确认关键问题\n" + questions.map((q) => `- ${q}`).join("\n"),
    )
  }
  return out.length >= 2 ? out.join("\n\n") : rawText
}

export function SafeMarkdown({
  text,
  className = "prose-answer",
  autoStructure = false,
}: {
  text: string
  className?: string
  autoStructure?: boolean
}) {
  if (!text) return <div className={className} />
  const normalized = text.replace(/\r\n?/g, "\n")
  const prepared = autoStructure
    ? autoSegmentWallOfText(normalized)
    : normalized
  return <div className={className}>{renderBlocks(prepared.split("\n"))}</div>
}

// Agent sidebar: header, scrolling transcript and composer. Drawing only; the
// editor owns input routing and the AgentSession.
import { slice, visibleWidth } from "./ansi.js";

export const BUSY_LABEL = "Codex is working";
const MIN_WIDTH = 30;
const KIND_STYLE = {
  prompt: "bold",
  text: "plain",
  tool: "dim",
  error: "red",
  success: "green",
};

/** Sidebar width for a given screen width: 40%, never below 30 cells. */
export function sidebarWidth(columns) {
  return Math.max(MIN_WIDTH, Math.min(Math.max(0, columns - 20), Math.round(columns * 0.4)));
}

/** Flatten the transcript into wrapped display lines. */
export function transcriptLines(session, width) {
  const limit = Math.max(4, width);
  const lines = [];
  for (const entry of session.transcript) {
    const style = KIND_STYLE[entry.kind] || "plain";
    const marker = entry.kind === "tool" ? "  " : "";
    const room = Math.max(1, limit - marker.length);
    for (const piece of wrapText(entry.text, room)) {
      lines.push({ text: marker + piece, style });
    }
  }
  if (session.busy) lines.push({ text: BUSY_LABEL, style: "dim" });
  return lines;
}

export function wrapText(text, width) {
  const limit = Math.max(1, width | 0);
  const out = [];
  for (const paragraph of String(text ?? "").split("\n")) {
    if (!paragraph) {
      out.push("");
      continue;
    }
    let rest = paragraph;
    while (visibleWidth(rest) > limit) {
      let cut = 0;
      let used = 0;
      for (const char of rest) {
        const size = visibleWidth(char);
        if (used + size > limit) break;
        used += size;
        cut += 1;
      }
      const body = rest.slice(0, cut);
      const space = body.lastIndexOf(" ");
      const take = space > limit / 2 ? space : body.length;
      out.push(rest.slice(0, take));
      rest = rest.slice(take).replace(/^\s+/, "");
    }
    out.push(rest);
  }
  return out.length ? out : [""];
}

/** Draw the sidebar into [row, row+height) at [col, col+width). */
export function drawSidebar(screen, { row, col, width, height, session, draft, focused, scroll }) {
  if (width < 4 || height < 3) return;
  const inner = width - 2;
  screen.put(row, col, width, ` Agent: codex-cpp`, focused ? "bold cyan" : "dim");
  const lines = transcriptLines(session, inner);
  const body = height - 2;
  const start = Math.max(0, Math.min(lines.length - body, scroll));
  for (let index = 0; index < body; index += 1) {
    const line = lines[start + index];
    screen.put(row + 1 + index, col, width, line ? ` ${line.text}` : "", line ? line.style : "plain");
  }
  const prompt = " > " + draft;
  const composer = slice(prompt, Math.max(0, visibleWidth(prompt) - width + 1), width - 1);
  screen.put(row + height - 1, col, width, focused ? composer : " ", focused ? "bold" : "plain");
  return { lines, body, start };
}

/** Clamp the transcript scroll so the newest output stays reachable. */
export function clampScroll(scroll, session, width, height) {
  const lines = transcriptLines(session, Math.max(4, width - 2));
  return Math.max(0, Math.min(scroll, Math.max(0, lines.length - (height - 2))));
}

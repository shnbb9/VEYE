/* What Sprout wrote, as things to draw: paragraphs, lists and small tables.
   The model may set a reply out with a few plain marks (api/app/companion/
   prompt.py): "- " and "1. " at the start of a line, | a | b | for a table and
   **two stars** for a key word. Nothing else means anything, so whatever else
   it writes is shown as it stands, and it can never become markup of its own:
   the screen draws these blocks as text (components/reply-text.tsx). */

export type Piece = { text: string; strong: boolean };
export type Block =
  | { kind: "text"; lines: Piece[][] }
  | { kind: "list"; ordered: boolean; start: number; items: Piece[][] }
  | { kind: "table"; head: Piece[][]; rows: Piece[][][] };

const BULLET = /^\s*[-*•]\s+(?=\S)/;
const NUMBER = /^\s*(\d{1,2})[.)]\s+(?=\S)/;
const ROW = /^\s*\|/;
const RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const HEADING = /^\s*#{1,6}\s+/;

export function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  let at = 0;
  for (const found of text.matchAll(/\*\*(\S(?:.*?\S)?)\*\*/g)) {
    if (found.index > at) out.push({ text: text.slice(at, found.index), strong: false });
    out.push({ text: found[1], strong: true });
    at = found.index + found[0].length;
  }
  // Two stars left over are a mark that was never closed, not something to read.
  const rest = text.slice(at).replace(/\*\*/g, "");
  if (rest) out.push({ text: rest, strong: false });
  return out;
}

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => pieces(cell.trim()));

/** `partial`: it is still being typed out, so a mark that has only half
 *  arrived waits for the rest instead of flashing past. */
export function blocksOf(reply: string, partial = false): Block[] {
  const lines = reply.replace(/\r/g, "").split("\n");
  if (partial) {
    const last = lines[lines.length - 1];
    if ((ROW.test(last) && !/\|\s*$/.test(last.slice(1))) || /^\s*([-*•]|\d{1,2}[.)]?|\|)?\s*$/.test(last)) lines.pop();
  }
  const out: Block[] = [];
  let open: Block | null = null;
  const into = <K extends Block["kind"]>(kind: K, made: () => Extract<Block, { kind: K }>, same: (block: Extract<Block, { kind: K }>) => boolean = () => true) => {
    if (open?.kind === kind && same(open as Extract<Block, { kind: K }>)) return open as Extract<Block, { kind: K }>;
    const block = made();
    out.push(block);
    open = block;
    return block;
  };
  for (const line of lines) {
    const number = NUMBER.exec(line);
    if (!line.trim()) { if (open && (open as Block).kind === "text") open = null; continue; }
    if (ROW.test(line)) {
      if (RULE.test(line)) continue;
      const row = cells(line);
      const table = into("table", () => ({ kind: "table", head: [], rows: [] }));
      if (table.head.length) table.rows.push(table.head.map((_, i) => row[i] ?? []));
      else table.head = row;
    } else if (BULLET.test(line)) {
      into("list", () => ({ kind: "list", ordered: false, start: 1, items: [] }), (list) => !list.ordered).items.push(pieces(line.replace(BULLET, "")));
    } else if (number) {
      into("list", () => ({ kind: "list", ordered: true, start: Number(number[1]), items: [] }), (list) => list.ordered).items.push(pieces(line.replace(NUMBER, "")));
    } else {
      into("text", () => ({ kind: "text", lines: [] })).lines.push(pieces(line.replace(HEADING, "").trim()));
    }
  }
  return out;
}

/** The same reply without its marks, for the Copy button. */
export function plainReply(reply: string): string {
  const said = (parts: Piece[]) => parts.map((part) => part.text).join("");
  return blocksOf(reply).map((block) => {
    if (block.kind === "text") return block.lines.map(said).join("\n");
    if (block.kind === "list") return block.items.map((item, i) => `${block.ordered ? `${block.start + i}.` : "-"} ${said(item)}`).join("\n");
    return [block.head, ...block.rows].map((row) => row.map(said).join("\t")).join("\n");
  }).join("\n\n");
}

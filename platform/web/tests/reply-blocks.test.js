/* How a reply of Sprout's is taken apart to be drawn (lib/reply-blocks.ts):
 * lists, small tables and a bold word, and everything else as it was written.
 *
 * Runs with `node tests/reply-blocks.test.js` (Node 22.18 or later, which reads
 * the TypeScript file as it is). Non-zero on failure.
 */

const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

(async () => {
  const { blocksOf, plainReply } = await import(pathToFileURL(path.join(__dirname, "..", "lib/reply-blocks.ts")).href);
  let count = 0;
  const same = (actual, expected, what) => { count += 1; assert.deepEqual(actual, expected, what); };
  const words = (parts) => parts.map((part) => (part.strong ? `<${part.text}>` : part.text)).join("");
  const drawn = (text, partial) => blocksOf(text, partial).map((block) => block.kind === "text" ? block.lines.map(words)
    : block.kind === "list" ? { [block.ordered ? `ol${block.start}` : "ul"]: block.items.map(words) } : { head: block.head.map(words), rows: block.rows.map((row) => row.map(words)) });

  same(drawn("Hey! How's your day?"), [["Hey! How's your day?"]], "ordinary talk is one line of text");
  same(drawn("Two ideas:\n\n- **Eggs** with spinach\n- Tofu\n\nWhich one?"), [["Two ideas:"], { ul: ["<Eggs> with spinach", "Tofu"] }, ["Which one?"]], "a list between two sentences");
  same(drawn("1. Get up\n2. Eat"), [{ ol1: ["Get up", "Eat"] }], "steps");
  same(drawn("| Food | Rated |\n|---|:---:|\n| Pasta | Now and then |\n| Tofu |"), [{ head: ["Food", "Rated"], rows: [["Pasta", "Now and then"], ["Tofu", ""]] }], "a table, and a short row filled up");
  same(drawn("5 * 3 and a - b, 7.5 at 10"), [["5 * 3 and a - b, 7.5 at 10"]], "a star, a dash and a number inside a sentence mean nothing");
  same(drawn("<b>hi</b> <script>x</script>"), [["<b>hi</b> <script>x</script>"]], "markup is words like any other");
  same(drawn("## Lunch\nEggs **now"), [["Lunch", "Eggs now"]], "no headings, and no mark left open");
  // While it is typed out, nothing flashes past as a mark.
  same(drawn("Look:\n| Food | Ra", true), [["Look:"]], "half a table row waits");
  same(drawn("Look:\n-", true), [["Look:"]], "a dash alone waits");
  same(drawn("| Food | Rated |", true), [{ head: ["Food", "Rated"], rows: [] }], "a whole row is shown");
  same(plainReply("So:\n- **Eggs**\n- Tofu\n| A | B |\n|---|---|\n| 1 | 2 |"), "So:\n\n- Eggs\n- Tofu\n\nA\tB\n1\t2", "copied without its marks");
  console.log(`reply blocks: ${count} checks passed`);
})().catch((error) => { console.error(error.message); process.exit(1); });

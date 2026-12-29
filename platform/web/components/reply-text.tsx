import { blocksOf, type Piece } from "@/lib/reply-blocks";
import styles from "./reply-text.module.css";

const said = (parts: Piece[]) => parts.map((part, i) => part.strong ? <strong key={i}>{part.text}</strong> : <span key={i}>{part.text}</span>);

/** A reply of Sprout's, with its lists and tables drawn as such: in the
 *  member's chat and in the console. Every word is text, never markup. */
export function ReplyText({ text, partial = false }: { text: string; partial?: boolean }) {
  const blocks = blocksOf(text, partial);
  if (blocks.length === 1 && blocks[0].kind === "text" && blocks[0].lines.length === 1) return <>{said(blocks[0].lines[0])}</>;
  return (
    <div className={styles.reply}>
      {blocks.map((block, at) => {
        if (block.kind === "text") return <div key={at}>{block.lines.map((line, i) => <p key={i} className={styles.line}>{said(line)}</p>)}</div>;
        if (block.kind === "list") {
          const items = block.items.map((item, i) => <li key={i}>{said(item)}</li>);
          return block.ordered ? <ol key={at} className={styles.list} start={block.start}>{items}</ol> : <ul key={at} className={styles.list}>{items}</ul>;
        }
        return (
          // Wide tables scroll inside the bubble, and by keyboard too.
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling area has to be reachable without a mouse
          <div key={at} className={styles.wide} tabIndex={0} role="region" aria-label="Table">
            <table className={styles.table}>
              <thead><tr>{block.head.map((cell, i) => <th key={i} scope="col">{said(cell)}</th>)}</tr></thead>
              <tbody>{block.rows.map((row, r) => <tr key={r}>{row.map((cell, i) => <td key={i}>{said(cell)}</td>)}</tr>)}</tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}

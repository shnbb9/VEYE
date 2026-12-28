import type { SharingTerms, SproutTerms } from "@/lib/member-api";

/* What a member reads before each of the two choices, drawn in one place: the
   member's own screens and the preview in the console (Settings -> Safety and
   permission words) use the same component, so the preview cannot drift from
   what is really shown. */

/** One text. `html` only exists for words published from the console: the API
 *  made it from a checked document, every word escaped. */
export function WordsText({ html, text, className }: { html?: string; text: string; className?: string }) {
  return html
    ? <div className={className} dangerouslySetInnerHTML={{ __html: html }} />
    : <p className={className}>{text}</p>;
}

export function SproutTermsText({ terms, on }: { terms: SproutTerms; on: boolean }) {
  const html = terms.html ?? {};
  return (
    <>
      <h4>Why</h4>
      <p>{terms.purpose} <b>{terms.recipient}</b></p>
      <h4>{on ? "What Sprout uses" : "What Sprout would use"}</h4>
      <ul>{terms.information.map((item) => <li key={item}>{item}</li>)}</ul>
      <WordsText html={html.never} text={terms.never} />
      <h4>An outside AI company</h4>
      <WordsText html={html.outside_ai} text={terms.outside_ai} />
      <h4>For how long</h4>
      {html.withdrawal
        ? <><p>{terms.expiry_rule}</p><WordsText html={html.withdrawal} text={terms.withdrawal} /></>
        : <p>{terms.expiry_rule} {terms.withdrawal}</p>}
      <h4>When it is off</h4>
      <WordsText html={html.without} text={terms.without} />
    </>
  );
}

/** Every part of the sharing terms on one grid: what it is on the left, the
 *  words on the right, so each line starts where the last one did. */
export function SharingTermsFacts({ terms }: { terms: SharingTerms }) {
  const html = terms.html ?? {};
  const words = (name: "withdrawal" | "not_covered" | "decline_effect") =>
    html[name] ? <div className="consent__rich" dangerouslySetInnerHTML={{ __html: html[name] }} /> : terms[name];
  return (
    <dl className="consent__facts">
      <div>
        <dt className="consent__heading">What would be shared</dt>
        <dd>
          <ul className="consent__list" data-testid="sharing-request-categories">
            {terms.categories.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <WordsText className="consent__aside" html={html.companion_use} text={terms.companion_use} />
        </dd>
      </div>
      <div><dt className="consent__heading">Who receives it, and why</dt><dd><b>{terms.recipient}.</b> {terms.purpose}</dd></div>
      <div><dt className="consent__heading">For how long</dt><dd>{terms.expiry_rule} {words("withdrawal")}</dd></div>
      <div><dt className="consent__heading">What is not covered</dt><dd>{words("not_covered")}</dd></div>
      <div><dt className="consent__heading">If you don&rsquo;t allow it</dt><dd>{words("decline_effect")}</dd></div>
    </dl>
  );
}

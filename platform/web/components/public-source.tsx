import { ScreenStyles } from "@/components/screen-styles";
import fs from "node:fs";
import path from "node:path";
import Link from "next/link";
import { PublicHeader } from "@/components/public-header";
import { PublicInteractions } from "@/components/public-interactions";

type PublicPage = "home" | "why" | "about" | "help" | "pricing" | "terms" | "privacy";

const sourceFile: Record<PublicPage, string> = {
  home: "index.html", why: "why-veye.html", about: "about.html", help: "help.html", pricing: "pricing.html", terms: "terms.html", privacy: "privacy.html",
};

function href(value: string) {
  return value
    .replaceAll("index.html#how-it-works", "/#how-it-works")
    .replaceAll("index.html", "/")
    .replaceAll("why-veye.html", "/why-veye")
    .replaceAll("about.html", "/about")
    .replaceAll("help.html", "/help")
    .replaceAll("pricing.html", "/pricing")
    .replaceAll("terms.html", "/terms")
    .replaceAll("privacy.html", "/privacy")
    .replaceAll("onboarding.html", "/onboarding")
    .replaceAll("login.html", "/login")
    .replaceAll("signup.html", "/signup");
}

/* The Help FAQ is editable in the console (Content → Help / FAQ). The page
   renders the PUBLISHED entries; if the API is unreachable at render time it
   falls back to the approved static list so the page never goes blank. */
const FAQ_CATEGORY_KEYS: Record<string, string> = {
  "About Veye": "about", "Subscription and My Account": "subscription", "Diet and Nutrition Terminology": "diet",
  "Using the Platform": "platform", "Technical Issues": "technical",
};
const escapeHtml = (value: string) => value.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c);

async function publishedFaq(): Promise<{ key: string; category: string | null; title: string; body: string }[] | null> {
  const base = (process.env.VEYE_INTERNAL_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
  if (!base) return null;
  try {
    const response = await fetch(`${base}/api/v1/content/help_faq`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!response.ok) return null;
    return (await response.json()) as { key: string; category: string | null; title: string; body: string }[];
  } catch {
    return null;
  }
}

function faqMarkup(entries: { key: string; category: string | null; title: string; body: string }[]): string {
  const columns: string[][] = [[], []];
  entries.forEach((entry, index) => {
    const cat = FAQ_CATEGORY_KEYS[entry.category ?? ""] ?? "about";
    columns[index % 2].push(`<div class="faq__item" data-cat="${cat}" data-key="${escapeHtml(entry.key)}"><h4 class="faq__q">${escapeHtml(entry.title)}</h4><p class="faq__a">${escapeHtml(entry.body)}</p></div>`);
  });
  return `<div class="faq" data-source="published">${columns.map((items) => `<div class="faq__col">${items.join("")}</div>`).join("")}</div>`;
}

const ASK_ROW = `<div class="help-ask__row"><input class="help-ask__input" id="helpAskInput" type="text" placeholder="Type your question&hellip;" autocomplete="off"><input class="help-ask__input help-ask__email" id="helpAskEmail" type="email" placeholder="Your email (optional, so we can reply)" autocomplete="email"><button type="button" class="help-ask__submit" id="helpAskSubmit">Submit</button></div>`;

/* The Privacy Policy and Terms as published from the console
   (api/app/policies/legal.py). The HTML is the API's own rendering of a
   validated tree with every text node escaped; no submitted markup reaches it.
   Nothing published, or the API unreachable: the page keeps its built-in words. */
async function publishedLegal(page: "privacy" | "terms"): Promise<{ title: string; html: string } | null> {
  const base = (process.env.VEYE_INTERNAL_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
  if (!base) return null;
  try {
    const response = await fetch(`${base}/api/v1/legal/${page}`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!response.ok) return null;
    return (await response.json()) as { title: string; html: string };
  } catch {
    return null;
  }
}

async function sourceMarkup(page: PublicPage) {
  const file = path.join(process.cwd(), "content", "public", sourceFile[page]);
  const raw = fs.readFileSync(file, "utf8");
  let body = raw.match(/<body[^>]*>([\s\S]*?)<\/body>/i)?.[1] ?? "";
  if (page === "help") {
    const entries = await publishedFaq();
    if (entries && entries.length) {
      // The static block runs from <div class="faq"> to the empty-state paragraph that follows it.
      const start = body.indexOf('<div class="faq">');
      const end = body.indexOf('<p class="faq__empty"', start);
      if (start !== -1 && end !== -1) body = `${body.slice(0, start)}${faqMarkup(entries)}
    ${body.slice(end)}`;
    }
    body = body.replace(/<div class="help-ask__row">[\s\S]*?<\/div>/i, ASK_ROW);
  }
  if (page === "privacy" || page === "terms") {
    const published = await publishedLegal(page);
    const start = body.indexOf('<div class="terms">');
    const end = start === -1 ? -1 : body.indexOf("</div>", start);
    if (published && start !== -1 && end !== -1) {
      body = `${body.slice(0, start)}<div class="terms" data-source="published">${published.html}${body.slice(end)}`;
      if (page === "privacy") body = body.replace(/(<div class="privacy-head">\s*<h1>)[\s\S]*?(<\/h1>)/i, (_m, open: string, close: string) => `${open}${escapeHtml(published.title)}${close}`);
    }
  }
  // A page may carry its own <style> block in <head> (privacy.html styles its
  // typographic title there); keep it with the page markup.
  const headStyles = (raw.match(/<head[^>]*>([\s\S]*?)<\/head>/i)?.[1] ?? "").match(/<style[\s\S]*?<\/style>/gi)?.join("\n") ?? "";
  return href(
    headStyles + body
      .replace(/<script[\s\S]*?<\/script>/gi, "")
      .replace(/<div id="site-nav"><\/div>/gi, "")
      .replace(/<div id="site-footer"><\/div>/gi, "")
      .replace(/<header class="nav"[\s\S]*?<\/header>/i, "")
      .replace(/<footer class="footer"[\s\S]*?<\/footer>/i, "")
      .replace(/<!-- Announcement marquee -->[\s\S]*?<\/div>\s*<!-- Header -->/i, "")
      .replaceAll("assets/web/", "/assets/web/")
      .replaceAll('src="veye-intro.mp4"', 'src="/veye-intro.mp4"'),
  );
}

/* The approved pages carry dozens of large pictures (the home page about
   4 MB, Why Veye about 6.5 MB), all fetched at once. Every picture after the
   first (the hero, which should arrive at once) waits until it is near the
   screen. Nothing about how a page looks changes. */
export function lazyImages(markup: string): string {
  let seen = 0;
  return markup.replace(/<img\b(?![^>]*\bloading=)/gi, (tag) => (seen++ === 0 ? tag : `${tag} loading="lazy" decoding="async"`));
}

function PublicFooter() {
  return <footer className="footer"><div className="container"><div className="footer__top">
    <div className="footer__brand"><img className="footer__logo" src="/assets/web/svg/veye-logo-footer.svg" alt="Veye" /></div>
    <div className="footer__col"><ul><li><Link href="/#how-it-works">How it works</Link></li><li><Link href="/pricing">Pricing</Link></li><li><Link href="/why-veye">Why Veye</Link></li><li><span className="footer__soon" aria-disabled="true">Treatments <small>Coming soon</small></span></li><li><span className="footer__soon" aria-disabled="true">Gift Cards <small>Coming soon</small></span></li></ul></div>
    <div className="footer__col"><ul><li><Link href="/about">About</Link></li><li><Link href="/help">Resources</Link></li><li><span className="footer__soon" aria-disabled="true">Partnerships <small>Coming soon</small></span></li><li><span className="footer__soon" aria-disabled="true">Affiliates <small>Coming soon</small></span></li><li><Link href="/about">Corporate</Link></li></ul></div>
    <div className="footer__col"><ul><li><span className="footer__soon" aria-disabled="true">LinkedIn <small>Coming soon</small></span></li><li><span className="footer__soon" aria-disabled="true">Facebook <small>Coming soon</small></span></li><li><span className="footer__soon" aria-disabled="true">Instagram <small>Coming soon</small></span></li></ul></div>
    <div className="footer__connect"><p>Stay connected with health tips, specials and the latest,<br />100% natural treatments from Veye.</p><Link className="footer__signup" href="/onboarding">Sign up <span className="nav__cta-box" /></Link><p className="footer__fine">By clicking “Sign up,” you acknowledge that you have read, understood, and accepted the Privacy Policy (including sensitive data processing) and Terms of Use.</p><div className="footer__stores"><span className="footer__store" aria-disabled="true" title="Coming soon"><img src="/assets/web/svg/badge-appstore.svg" alt="App Store — coming soon" /></span><span className="footer__store" aria-disabled="true" title="Coming soon"><img src="/assets/web/svg/badge-playstore.svg" alt="Google Play — coming soon" /></span></div><p className="footer__stores-note">App Store and Google Play listings coming soon.</p></div>
  </div><hr className="footer__divider" /><p className="footer__copy">©2024 Veye LLC. All rights reserved. <Link href="/terms">Terms</Link>. <Link href="/privacy">Privacy</Link>.<br />This website is for informational purpose and should not be used as medical advice.</p></div></footer>;
}

export async function PublicSourcePage({ page }: { page: PublicPage }) {
  const markup = lazyImages(await sourceMarkup(page));
  // `site` is the prototype's own body class; its scoped rules (.site a.btn--…) must still apply.
  const sheets = ["/marketing-css/website.css", ...(page !== "home" ? ["/marketing-css/pages.css"] : []), ...(page === "why" ? ["/marketing-css/why.css"] : [])];
  return <ScreenStyles sheets={sheets} fonts="https://fonts.googleapis.com/css2?family=Jost:wght@100;200&family=Kumbh+Sans:wght@100;200;300;400;500;600;700&family=Teachers:wght@400;500;600&family=Outfit:wght@500&display=swap"><div className="public-site site">
    <PublicHeader active={page} />
    <div dangerouslySetInnerHTML={{ __html: markup }} />
    <PublicFooter />
    <PublicInteractions />
  </div></ScreenStyles>;
}

/* The "are you human" check on the public forms (Cloudflare Turnstile).
 *
 * What nothing else would notice if it slipped:
 *   - off, the page loads no script, draws nothing and sends no extra header,
 *     and no page's policy names Cloudflare;
 *   - on, the policy gains exactly the two places Turnstile needs, and only
 *     when the API says the check is on (proxy.ts);
 *   - a token is sent once and a new one is asked for after every attempt;
 *   - a script that did not load is said to the API, never passed off as fine.
 *
 * Cloudflare is played by a stand-in; nothing leaves this machine.
 * Runs with `node tests/human-check.test.js` (Node 22.18 or later, which reads
 * the TypeScript files as they are). Non-zero on failure.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { registerHooks } = require("node:module");
const { pathToFileURL } = require("node:url");

const web = path.join(__dirname, "..");
const file = (rel) => pathToFileURL(path.join(web, rel)).href;
// lib/api.ts as this file needs it: Node cannot read one line of the real one.
const API = `data:text/javascript,${encodeURIComponent(`
  export class ApiError extends Error { constructor(status, message, code) { super(message); this.status = status; this.code = code; } }
  export const apiJson = async (path) => (await fetch(path)).json();`)}`;
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "@/lib/api") return { url: API, format: "module", shortCircuit: true };
    if (specifier.startsWith("@/")) return next(file(`${specifier.slice(2)}.ts`), context);
    if (specifier === "./lib/csp") return next(file("lib/csp.ts"), context);
    if (specifier === "next/server") return next(file("node_modules/next/server.js"), context);
    return next(specifier, context);
  },
});

const tick = () => new Promise((go) => setImmediate(go));
const settle = async () => { for (let i = 0; i < 12; i += 1) await tick(); };

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.hidden = false; this.clientWidth = 0; }
  setAttribute(name, value) { this.attrs[name] = value; }
  replaceChildren(...children) { this.children = children; }
  appendChild(child) { this.children.push(child); child.parent = this; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); }
}

/** A pretend page. `cloudflare`: what the script does when it is added. */
function pretend({ siteKey, theme = "light", cloudflare = "loads" }) {
  const seen = { api: [], scripts: [], rendered: [], resets: 0, removed: 0 };
  const head = new Element("head");
  global.window = {};
  global.document = {
    cookie: "",
    documentElement: { dataset: { theme } },
    createElement: (tag) => new Element(tag),
    head: {
      appendChild(script) {
        head.appendChild(script);
        seen.scripts.push(script.src);
        setImmediate(() => {
          if (seen.cloudflare === "blocked") { script.onerror(); return; }
          window.turnstile = {
            render: (host, options) => { seen.rendered.push(options); return `widget-${seen.rendered.length}`; },
            reset: () => { seen.resets += 1; },
            remove: () => { seen.removed += 1; },
          };
          script.onload();
        });
      },
    },
  };
  seen.cloudflare = cloudflare;
  seen.head = head;
  global.fetch = async (url) => {
    seen.api.push(String(url));
    return new Response(JSON.stringify({ site_key: siteKey }), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  const host = new Element("div");
  host.hidden = true;
  return { seen, host };
}

(async () => {
  const quiet = process.emitWarning;
  process.emitWarning = () => {};
  const { startHumanCheck, sendWithHumanCheck, humanCheckRefused, HumanCheckWaiting, HUMAN_CHECK_HEADER, NOT_LOADED, TURNSTILE_SCRIPT } =
    await import(file("lib/human-check.ts"));
  const { ApiError } = await import(API);
  process.emitWarning = quiet;

  /* 1. Off. */
  {
    const { seen, host } = pretend({ siteKey: null });
    const check = startHumanCheck(host);
    assert.deepEqual(await sendWithHumanCheck(check, async (headers) => headers), {}, "no header is sent");
    await settle();
    assert.deepEqual([seen.scripts, seen.rendered, host.hidden, host.children], [[], [], true, []], "nothing is loaded or drawn");
    assert.deepEqual(seen.api, ["/api/v1/human-check"], "the API is asked once and Cloudflare never");
    assert.deepEqual(await sendWithHumanCheck(null, async (headers) => headers), {}, "a form that never started one still sends");
    check.stop();
  }

  /* 2. The script did not load: said to the API, and tried again for the next attempt. */
  {
    const { seen, host } = pretend({ siteKey: "0xSITE", cloudflare: "blocked" });
    const check = startHumanCheck(host);
    assert.deepEqual(await sendWithHumanCheck(check, async (headers) => headers), { [HUMAN_CHECK_HEADER]: NOT_LOADED });
    seen.cloudflare = "loads";
    await settle();
    assert.equal(seen.scripts.length, 2, "asked for again");
    assert.equal(seen.head.children.length, 1, "the script that failed is not left behind");
    seen.rendered[0].callback("late-token");
    assert.deepEqual(await check.headers(), { [HUMAN_CHECK_HEADER]: "late-token" }, "and then it works");
    check.stop();
  }

  /* 3. On: one token, one submission. */
  {
    const { seen, host } = pretend({ siteKey: "0xSITE", theme: "dark" });
    host.clientWidth = 260;
    const check = startHumanCheck(host);
    const first = sendWithHumanCheck(check, async (headers) => headers);     // pressed before the check was ready
    await settle();
    assert.deepEqual(seen.scripts, [TURNSTILE_SCRIPT]);
    const [options] = seen.rendered;
    assert.deepEqual([options.sitekey, options.theme, options.size, options.appearance], ["0xSITE", "dark", "compact", "interaction-only"]);
    assert.equal(host.attrs["aria-label"], "Check that you are a person");
    options.callback("token-1");
    assert.deepEqual(await first, { [HUMAN_CHECK_HEADER]: "token-1" }, "the submission waited for it");
    assert.equal(seen.resets, 1, "a new one is asked for");

    options.callback("token-2");
    await assert.rejects(sendWithHumanCheck(check, async () => { throw new ApiError(403, "Please try again.", "human_check"); }), humanCheckRefused);
    assert.equal(seen.resets, 2, "after a refusal too");

    options.callback("token-3");
    options["expired-callback"]();
    options.callback("token-4");
    assert.deepEqual(await check.headers(), { [HUMAN_CHECK_HEADER]: "token-4" }, "one that ran out is not sent");

    /* Cloudflare wants a tick. */
    const [ask] = host.children;
    options["before-interactive-callback"]();
    assert.deepEqual([ask.hidden, ask.attrs.role, ask.textContent], [false, "status", "Please tick the box to show that you are a person."]);
    let sent = false;
    await assert.rejects(sendWithHumanCheck(check, async () => { sent = true; }), HumanCheckWaiting);
    assert.equal(sent, false, "nothing is sent without it");
    check.renew();
    assert.equal(seen.resets, 2, "and their box is not taken away");
    options.callback("token-5");
    assert.deepEqual([ask.hidden, ask.textContent], [true, ""]);

    options["error-callback"]("300010");
    assert.deepEqual(await check.headers(), { [HUMAN_CHECK_HEADER]: NOT_LOADED }, "a check that broke is said to the API");
    check.stop();
    assert.deepEqual([seen.removed, host.children], [1, []], "nothing is left when the form goes");
    assert.deepEqual(await check.headers(), {});
  }

  /* 4. A form that went away while the API was being asked starts nothing. */
  {
    const { seen, host } = pretend({ siteKey: "0xSITE" });
    startHumanCheck(host).stop();
    await settle();
    assert.deepEqual([seen.scripts, host.hidden], [[], true]);
  }

  /* 5. The policy. */
  const { contentSecurityPolicy, HUMAN_CHECK_HOST } = await import(file("lib/csp.ts"));
  const rules = (policy) => Object.fromEntries(policy.split("; ").map((rule) => [rule.split(" ")[0], rule]));
  const off = rules(contentSecurityPolicy());
  const on = rules(contentSecurityPolicy(true));
  assert.ok(!contentSecurityPolicy().includes("cloudflare"), "off, no page may load anything from Cloudflare");
  assert.deepEqual(Object.keys(on).filter((name) => on[name] !== off[name]).sort(), ["frame-src", "script-src"]);
  for (const name of ["frame-src", "script-src"]) assert.equal(on[name], `${off[name]} ${HUMAN_CHECK_HOST}`);
  assert.match(fs.readFileSync(path.join(web, "next.config.ts"), "utf8"), /value: contentSecurityPolicy\(\)/, "the built-in policy is the one without it");

  /* 6. proxy.ts: the switch is the API's. */
  process.env.VEYE_INTERNAL_API_URL = "http://api.test";
  global.AsyncLocalStorage = require("node:async_hooks").AsyncLocalStorage;   // as Next sets it
  const { proxy, config } = await import(file("proxy.ts"));
  const { unstable_doesMiddlewareMatch: matches } = require("next/experimental/testing/server");
  const covers = (url, headers) => matches({ config, url, headers });
  for (const url of ["/", "/signup", "/help", "/saved-result?token=a.b", "/app/progress/health-number", "/admin/login"]) assert.ok(covers(url), url);
  for (const url of ["/_next/static/chunks/a.js", "/auth-css/auth.css", "/veye-intro.mp4", "/api/v1/human-check"]) assert.ok(!covers(url), url);
  assert.ok(!covers("/signup", { rsc: "1" }), "moving about inside the site is not a new document");
  const now = Date.now;
  const later = (minutes) => { Date.now = () => now() + minutes * 60_000; };
  const asked = [];
  let answer = async () => new Response(JSON.stringify({ site_key: null }));
  global.fetch = async (url) => { asked.push(String(url)); return answer(); };
  const policy = async () => (await proxy()).headers.get("content-security-policy");

  assert.equal(await policy(), null, "off: the response is left as it is");
  assert.equal(await policy(), null);
  assert.deepEqual(asked, ["http://api.test/api/v1/human-check"], "asked once a minute, not for every page");
  answer = async () => new Response(JSON.stringify({ site_key: "0xSITE" }));
  later(2); await policy(); await settle();
  assert.equal(await policy(), contentSecurityPolicy(true), "switched on: within about a minute");
  answer = async () => { throw new Error("down"); };
  later(4); await policy(); await settle();
  assert.equal(await policy(), contentSecurityPolicy(true), "an API that does not answer changes nothing");
  answer = async () => new Response(JSON.stringify({ site_key: null }));
  later(6); await policy(); await settle();
  assert.equal(await policy(), null, "switched off again");
  Date.now = now;

  console.log("human check behavior: PASS");
})().catch((error) => { console.error(error); process.exit(1); });

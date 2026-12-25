import type { NextConfig } from "next";

/* Security headers for the pages themselves. The API sets its own on every
   JSON answer; these cover the HTML a browser actually renders.

   What this buys, plainly:
     * frame-ancestors / X-Frame-Options — the console and the member
       application cannot be framed, so no clickjacking of a signed-in page;
     * object-src none, base-uri self, form-action self — a reflected tag
       cannot load a plugin, move the base URL, or post the session somewhere;
     * no-referrer — a reset or invitation token in a URL never leaks to a
       third party through the Referer header.

   What it does NOT buy, stated plainly because a header that implies more
   than it delivers is worse than none:

   * script-src still allows inline script. Locking that down needs a
     per-request nonce, and Next 16 can only apply a nonce while rendering
     dynamically (node_modules/next/dist/docs/01-app/02-guides/content-security-policy.md:
     "Static pages are generated at build time, when no request or response
     headers exist — so no nonce can be injected"). Every public page here is
     statically prerendered on purpose, so nonces would mean rendering the
     whole approved marketing site per request. That is an architecture
     decision, not a security tidy-up, and it is left visible rather than
     taken quietly.
   * style-src still allows inline style, because the approved prototype
     markup carries inline style attributes throughout.

   unsafe-eval, by contrast, is gone from production builds. Next's own guide
   says it is needed only in development, where React uses eval to rebuild
   server-side error stacks: "unsafe-eval is not required for production.
   Neither React nor Next.js use eval in production by default." Nothing in
   this application calls eval or Function either. */

const api = process.env.NEXT_PUBLIC_API_URL ?? "";
const isDevelopment = process.env.NODE_ENV !== "production";
const connect = ["'self'", api].filter(Boolean).join(" ");

const csp = [
  "default-src 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "frame-ancestors 'none'",
  "form-action 'self'",
  // Member photos and console avatars come from the API origin; the approved
  // prototype also uses data: URIs for small inline artwork. The Fitness
  // library's video stills come from the two providers' image hosts.
  `img-src 'self' data: blob: ${api} https://i.ytimg.com https://i.vimeocdn.com`.trim(),
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
  "font-src 'self' data: https://fonts.gstatic.com",
  // The Fitness screens embed the client's approved YouTube videos, and the
  // library's YouTube or Vimeo videos (15 Nov 2026) on their privacy domains.
  "frame-src https://www.youtube-nocookie.com https://www.youtube.com https://player.vimeo.com",
  "media-src 'self'",
  `connect-src ${connect}`,
  // Development only: React's error-stack reconstruction evaluates code.
  // A production bundle needs neither, so a production bundle does not get it.
  `script-src 'self' 'unsafe-inline'${isDevelopment ? " 'unsafe-eval'" : ""}`,
].join("; ");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  /* The Docker web service bind-mounts ./web, so its `next dev` writes into
     the same .next as a build started on the host. A host build then reads
     type files the container is still writing and fails on a half-written
     one. The acceptance suite therefore builds into its own directory and
     leaves the running 3012 development server entirely alone — the same rule
     that keeps it off port 3012. */
  distDir: process.env.NEXT_DIST_DIR || ".next",
  /* The production image builds standalone: a self-contained server plus only
     the dependencies it imports, rather than the whole node_modules tree. Read
     from the environment so the local build, `next dev` and the acceptance
     suite are completely unaffected by it. */
  ...(process.env.NEXT_OUTPUT === "standalone" ? { output: "standalone" as const } : {}),
  /* The public pages read their approved HTML from content/public at request
     time (/help renders on every request). The standalone image copies only
     what the build traced; named here so the files are in it for certain and
     /help cannot answer 500 in production for a file the trace missed. */
  outputFileTracingIncludes: { "/*": ["./content/public/**/*"] },
  // The Docker preview is intentionally reachable on the local loopback host
  // as well as localhost; permit its development client to hydrate there.
  allowedDevOrigins: ["127.0.0.1"],
  /* The development server's "N" button is not part of the approved design,
     and reviewers open the 3012 development server, not a production build.
     Compile and runtime errors are still shown (devIndicators.md). */
  devIndicators: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "no-referrer" },
          /* camera=(self) since 15 Nov 2026: the Food Diary's "Snap a photo"
             opens the webcam on a computer. It has to be on every page, not
             just /app/food-diary — the member area moves between pages
             without a reload, and a document keeps the policy it was loaded
             with (/login, /app, …). Only this origin may ask, the browser
             still asks the person, and embedded third parties (the YouTube
             players) stay refused; microphone, location and payment stay off. */
          { key: "Permissions-Policy", value: "camera=(self), microphone=(), geolocation=(), payment=()" },
          { key: "Content-Security-Policy", value: csp },
        ],
      },
    ];
  },
};

export default nextConfig;

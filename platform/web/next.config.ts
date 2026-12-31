import type { NextConfig } from "next";
import { contentSecurityPolicy } from "./lib/csp";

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
          { key: "Content-Security-Policy", value: contentSecurityPolicy() },
        ],
      },
      /* The approved pictures. Without this a browser asks about every one of
         them again on every page. A picture that changes gets a new name or a
         new ?v=, like the styles. */
      { source: "/assets/web/:path*", headers: [{ key: "Cache-Control", value: "public, max-age=604800" }] },
    ];
  },
};

export default nextConfig;

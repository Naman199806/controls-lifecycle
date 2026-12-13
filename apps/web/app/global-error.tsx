"use client";
/** Last resort: the root layout itself failed. Plain HTML, no app styles or providers (they may be what broke). */
export default function GlobalError({ retry, reset }: { error: Error & { digest?: string }; retry?: () => void; reset?: () => void }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: 0, padding: "4rem 1.5rem" }}>
        <main data-route-error style={{ maxWidth: "36rem", margin: "0 auto" }}>
          <h1 style={{ fontSize: "1.25rem" }}>This page hit a problem</h1>
          <p>Nothing you saved was lost. Try again, or go back to the start.</p>
          <button type="button" onClick={() => (retry ?? reset)?.()} style={{ marginRight: "0.5rem", padding: "0.5rem 0.9rem" }}>Try again</button>
          {/* A plain link: the router may be what failed. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/">Go to Home</a>
        </main>
      </body>
    </html>
  );
}

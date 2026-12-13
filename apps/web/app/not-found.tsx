import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl space-y-3 py-10">
      <h1 className="text-lg font-semibold text-ink">We could not find that page</h1>
      <p className="text-ink-muted">The link may be old or mistyped.</p>
      <Link href="/" className="inline-flex h-10 items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken md:h-9">Go to Home</Link>
    </div>
  );
}

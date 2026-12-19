# Integration notes for the lead (brief 276)

`/it-review` (signed-in self-check) ships as `apps/web/app/it-review/page.tsx`: it adds no route the nav tests object to,
because `/it-review` was already a known folder.

`/trust` (public) is **not** committed as a route: a new top-level `app/` folder fails three lead-owned nav tests until
these edits are made. They were applied locally and `npm test` passed (1846 tests), then reverted.

1. Add `apps/web/app/trust/page.tsx`:

```tsx
/** /trust: public security page (brief 276). */
import { TrustPage } from "@/features/it-review";

export const metadata = { title: "Trust and security" };

export default function Page() {
  return <TrustPage />;
}
```

2. `apps/web/components/shell/nav-items.ts`: append `"trust"` to `PUBLIC_FOLDERS`.
3. `apps/web/lib/auth/paths.ts`: add `"/trust"` to `PUBLIC_PREFIXES` (the page is public; no login).
4. `apps/web/features/machines/tabs.test.ts`: append `"/trust"` to `CHROME_FREE`.
5. Downloads: run `node features/it-review/copy-pack.mjs` (from `apps/web`) before `next build` (add to the `build`
   script); it copies `docs/security/**/*.md` to `public/trust-pack/` (git-ignore that folder).

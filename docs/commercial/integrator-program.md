# System integrator program

Plants ask their system integrator before trying a tool. The program makes the integrator part of the pilot.

- **Landing page** `apps/landing/integrators.html`: how it works (refer, run the pilot together, co-branded
  report) and a Netlify form `integrators` to ask for a referral code.
- **Referral link**: `https://racklore.ai/?ref=<CODE>` fills the waitlist's hidden `referral` field
  (`apps/landing/main.js`, code pattern `[A-Za-z0-9-]{3,40}`), so the sign-up arrives attributed.
- **In the app** (Settings > Plan > Your system integrator): the plant records its integrator and code
  (`PUT /plants/{id}/referral`; one per plant). The plan page shows "Referred by ..." and the integrator's
  referral link, and links the program page so a plant can invite its integrator.
- **Co-branded copy**: `GET /plans/{id}/results.pdf?cobrand=true` adds "Prepared with <integrator>, your system
  integrator, and Racklore" to the pilot results. When brief 107's line health report is merged, it takes the
  same `integrator` argument (see the PR's integration notes).
- Referral status (`referred`, `pilot`, `customer`, `closed`) is kept in `referral.status` for our follow-up.

Commission or revenue share is a commercial agreement outside the product and is not modelled here.

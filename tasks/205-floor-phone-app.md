# 205 The floor phone app: works with gloves and bad Wi-Fi

Why: technicians, operators and quality techs live on the floor with a phone, patchy Wi-Fi and dirty hands. Racklore already has a manifest and service worker; it needs to be a real installable app for the work they do there.

Own: `public/manifest.webmanifest`, `public/sw.js`, new `features/floor/**` and `app/floor/**`, `features/teams/my-phone.tsx`, browser specs under your own names. Other agents run in parallel: stay in your files.

1. **Install:** proper icons, name "Racklore", opens to `/floor` for maintenance, quality and controls roles; install prompt shown once, dismissable.
2. **Floor home:** big buttons (min 56px): My work, Scan machine (QR, camera via the browser's barcode API with a manual code fallback), New ticket with photo, Shift board, Line book for this machine.
3. **Offline:** last-loaded My work, machine pages scanned today and line book pages stay readable offline; new tickets, comments and photos queue offline and send when back online with a visible "3 waiting to send" badge; conflicts resolved last-write-wins on fields with a note in history.
4. **Scan flow:** scan QR on a machine → machine card with open tickets, key facts, Take / Comment / New ticket.
5. **Readable in the plant:** high-contrast mode toggle, text size toggle, works in landscape on a tablet.
6. **Web push** for assigned and escalated items when 204's channel is on (permission asked only after the person taps "Notify me").
7. Tests first: unit tests for the offline queue and conflict rule; browser specs with offline emulation (queue, reconnect, send), QR manual fallback, 390px and tablet landscape.

Done means: web tests, tsc, lint, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.

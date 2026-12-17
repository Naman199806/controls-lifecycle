# 251 Made for the floor: gloves, glare and the line-side screen

Why: the floor phone (205), operator rounds (218), stop reasons (211) and changeovers (216) are used on the shop floor. There, people wear gloves, screens are in sunlight or under sodium lights, hands are full, and a TV hangs by the line. The desktop UI shrunk down isn't enough.

Own: `features/floor/**`, the floor views of stop-reasons, rounds and changeovers (UI only), a new `features/line-screen/**` (`/screen/{line}` TV mode), the floor CSS layer in `globals.css`, and specs under your own names. Use 248 tokens; don't change module logic.

1. **Glove mode** (automatic on the floor phone, switchable elsewhere): targets at least 56 px with 12 px gaps, no hover-only actions, swipe alternatives for every tap sequence, and confirm-by-hold for destructive actions instead of small dialogs.
2. **High-contrast sunlight theme:** contrast at least 7:1 and status shown by shape and word as well as colour. It can follow the device's light sensor where the browser allows, or be a one-tap switch.
3. **Line-side screen** (`/screen/{line}`), for a TV or tablet:
   - big andon status stripe, current shift output against plan, downtime minutes this shift, the current stop with a timer and reason, and the next changeover;
   - readable from 5 m (type at least 48 px for the main numbers);
   - auto-refresh and burn-in safe (slow layout shift every 10 min);
   - kiosk mode with no navigation, and sign-in by a screen token an admin creates (read-only).
4. **One-hand reach:** the primary action sits at the bottom of the phone screen, with a bottom sheet instead of top dialogs and a thumb-zone layout for the 3 floor tasks (tag a stop, do a round, start a changeover).
5. **Offline honesty:** a clear offline banner, queued actions counted ("3 waiting to send"), and nothing pretends to be saved.
6. **Tests:** target sizes (an automated check on floor pages), contrast in the sunlight theme, line-screen render at 1920×1080 and 1280×800, the token sign-in being read-only, and offline queue counts.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR with photos-style screenshots at phone and TV sizes. Keep your report under 200 words.

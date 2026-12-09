# Where techs work (brief 117)

Racklore shows up inside the tools techs already open, **without writing to any of them**:

| Where | What the tech sees | How it gets there |
|---|---|---|
| CMMS asset or work order (MaintainX, Fiix, UpKeep, Limble, Maximo, SAP PM) | The machine's fault-to-fix panel | An engineer pastes a **panel link** into the CMMS using that tool's own documented way to show a link or web page |
| Microsoft Teams channel | A line panel tab, and a bot that answers "F214 on robot 4" in the thread | Website tab + the Racklore app ([teams.md](teams.md)) |
| Slack channel | The same bot | The Racklore app ([slack.md](slack.md)) |
| HMI / line PC browser | The panel, full screen | Open the panel link in the HMI's browser |
| The machine's QR label (brief 110) | Phone: the floor card. CMMS tablet: the panel | One label, both ([below](#one-label-both)) |
| A work order the tech writes | A link back to the machine or fault | **Copy Racklore link** on the machine and each fault; the tech pastes it |

## Panel links

Racklore > Where techs work (`/embed/setup`) > **Panel links**:

1. Choose one machine or a whole line.
2. List the sites that may show it (each `https://host`, no paths, no wildcards), e.g.
   `https://yourplant.maintainx.com`. Leave empty if the link is only opened on its own (a tablet, an HMI).
3. Create. The link (`/embed/machine/<id>?t=emb_...`) is shown **once**. Paste it into the CMMS.

What protects it:

- **View only.** The panel has no control that changes anything. The API routes behind it are GET only.
- **Scoped.** A machine link shows that machine; a line link shows the line and its machines. Nothing else.
- **Allowed sites.** The web app sends `Content-Security-Policy: frame-ancestors 'self' <your sites>`, so a
  browser refuses to show the panel inside any other site. The panel also tells the API which site frames it,
  and the API refuses a site not on the list.
- **Revocable, expiring.** Revoke a link at any time; links expire (default 365 days, at most 730). A link
  stops working when the engineer who made it leaves the company.
- Only a SHA-256 of the token is stored. The panel reads as the engineer who made the link (row-level security).

## Copy Racklore link

On the machine page and each open fault: **Copy Racklore link** copies
`https://<racklore>/machines/<id>?fault=<code>`. The tech pastes it into the work order themselves. The link
needs a Racklore login; it carries no token.

## One label, both

The QR label printed in brief 110 encodes `/floor/t/<label token>` and nothing else.

- On a **phone** it opens the floor card, as before.
- On a **CMMS tablet**, open the tablet link once (`/embed/tablet?t=<a line panel token>`). From then on, a
  scanned label on that device opens the machine's panel (`/embed/scan/<label>` checks the label's machine is
  on the tablet's line). "Forget on this device" switches it back.

## Guides

[MaintainX](maintainx.md) · [Fiix](fiix.md) · [UpKeep](upkeep.md) · [Limble](limble.md) · [IBM Maximo](maximo.md) ·
[SAP PM](sap-pm.md) · [Microsoft Teams](teams.md) · [Slack](slack.md)

Each guide uses only the tool's documented features for showing a link or web content, and each step is
done by the plant's own admin in that tool. Menu names change between versions: if a step does not match
your screen, look up the named feature in the vendor's help.

## What we never do

- Write into a CMMS (no API calls to any CMMS from these features), a PLC, an MES or a historian.
- Post in a chat channel unless a person @mentioned the bot there; and then only one reply, in that thread.
- Say a part is compatible or safe to install. Answers cite the manual page, fault table or work order they
  came from; a person confirms.

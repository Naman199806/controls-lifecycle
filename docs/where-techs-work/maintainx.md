# MaintainX

MaintainX shows links in text fields, descriptions and attachments; on the web and in the mobile app, tapping
a link opens it in the browser. Racklore uses only that: **no MaintainX API call, nothing written by Racklore.**

## Asset: a link to the machine's panel

1. In Racklore, create a **machine** panel link. Allowed sites: your MaintainX web address
   (for example `https://app.getmaintainx.com`) if you will open it inside MaintainX's web app; otherwise leave empty.
2. In MaintainX, open the asset > **Edit** > add the link to the asset's description, or to a custom field
   of a text/link type your admin has added (e.g. "Racklore panel").
3. Save. Techs open the asset and tap the link.

## Work orders

- Recurring work orders created from the asset show the asset's fields, so the link is one tap away.
- For a one-off work order the tech uses **Copy Racklore link** on the machine or fault in Racklore and pastes
  it into the work order description or a comment.

## Check

Revoking the panel link in Racklore makes the MaintainX link show "This Racklore link no longer works". Nothing
in MaintainX needs to change.

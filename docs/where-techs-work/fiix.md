# Fiix (Rockwell Automation)

Fiix assets carry custom fields and a **Files** tab, and work orders have a description. Racklore uses only
those to show a link: **no Fiix API call, nothing written by Racklore.**

## Asset

1. In Racklore, create a **machine** panel link (allowed sites: leave empty unless you open it framed).
2. In Fiix, open the asset and either add the link to a custom field your administrator has set up for links
   (for example "Racklore panel"), or add it on the asset's **Files** tab as a link/URL if your Fiix
   configuration allows URL entries there.
3. Techs open the asset in Fiix (web or mobile) and tap the link.

## Work orders

The tech copies the machine or fault link with **Copy Racklore link** and pastes it into the work order's
description or a note.

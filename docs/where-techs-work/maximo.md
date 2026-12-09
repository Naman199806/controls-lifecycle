# IBM Maximo (Manage)

Maximo documents two standard ways to show an outside web page from a record, both configured by your Maximo
administrator inside Maximo: **Attachments** (a web page / URL attachment on the asset or work order) and
**Launch in Context** (an action that opens a URL built from the record). Racklore writes nothing to Maximo
and calls no Maximo API.

## Option A: attachment on the asset (per machine, no admin setup)

1. In Racklore, create a **machine** panel link.
2. In Maximo, open the asset > **Attachments** > add a new web page / URL attachment, paste the link, name it
   "Racklore panel".
3. Work orders for the asset show it through the asset's attachments, depending on your attachment settings.

## Option B: Launch in Context (one setup, every asset)

A Launch in Context entry opens a URL with the record's values substituted. Because each panel link carries
its own token, this works best with **line** panel links kept in an asset attribute:

1. Add an asset attribute (for example `RACKLORE_URL`) and fill it with the machine's or line's panel link.
2. In **Launch in Context**, create an entry whose URL is that attribute, and add a signature option /
   action to the Assets application so it appears in the action menu.

## Work orders

**Copy Racklore link** on the machine or fault; paste into the work order's long description or a worklog.

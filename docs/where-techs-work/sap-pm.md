# SAP PM / SAP S/4HANA Plant Maintenance

SAP's **Generic Object Services (GOS)** let a user attach an external document (a URL) to an equipment,
functional location, notification or order: *Services for Object > Create > Create External Document (URL)*.
Racklore uses only that, done by your SAP users: **no RFC, BAPI or OData call, nothing written by Racklore.**

## Equipment

1. In Racklore, create a **machine** panel link.
2. In SAP, open the equipment (IE02) > **Services for Object** > **Create** > **Create External Document (URL)**,
   title "Racklore panel", paste the link.
3. Techs open the equipment (IE03), **Services for Object** > **Attachment list**, and open the link.
   In SAP Fiori apps for equipment, attachments with URLs show in the attachments section.

## Notifications and orders

The tech copies the machine or fault link with **Copy Racklore link** and adds it to the notification or order
the same way (GOS URL), or pastes it into the long text.

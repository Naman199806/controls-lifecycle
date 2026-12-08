# SPARETECH integration (brief 114)

Read-only: Racklore reads cleaned material data from SPARETECH. It never creates, changes, extends, confirms or rejects anything there.

## Source
- **Published API docs:** SPARETECH Sync API, version 0.2.0, at https://docs.sparetech.io/v1/.
- **Endpoint list:** every endpoint detail lives in `packages/integrations/sparetech/src/integrations/sparetech/endpoints.py`, which links back to the docs.

From the docs:

- **Hosts:** `https://sync.sparetech.io/v1` (production) and `https://sync.sandbox.sparetech.io/v1` (sandbox).
- **Token:** `POST /oauth/token` with HTTP Basic `client_id:client_secret`, which returns `{access_token, expires_in, token_type}`.
  - Tokens are limited per day, and a 403 means the quota is used up.
  - We request one token per sync.
- **Paging:** `limit` runs from 1 to 99, and `page` starts at 0. Lists return `hasMore` and `totalCount`.

## Endpoints used
| Endpoint | Why |
|---|---|
| `POST /oauth/token` | Gets the access token. This is the only POST, and it writes nothing |
| `GET /schema/export` | Gets the attribute names in the organization's export mapping (used for the field map) |
| `GET /creation-intents` (`created.gt`, `limit`, `page`) | Reads cleaned new materials |
| `GET /change-intents` (`changes.only=false`) | Reads cleaned changes to existing materials, with their material number and plant |
| `GET /extension-intents` | Reads materials extended to more plants |

**Endpoints not used:** POST/PUT material, extend, confirm or reject intents, and the deprecated `POST /auth`. The transport refuses every request that is not one of the reads above or the token POST, and a test checks this.

## How it works
1. **Connect.** An admin picks production or sandbox, and enters credentials as `client_id:client_secret` (stored in Vault, or as a `PARTNER_*` host secret).
   - Plant codes are optional.
   - The field map is optional. It tells us which export attributes hold manufacturer, part number, description, classification and lifecycle. The documented samples are `MANU`, `ART_NUM` and `DESC`.
2. **Sync.** Each sync reads the intents created since the last sync's date (inclusive), merges them per catalog number, and matches them to storeroom parts.
3. **Match: rule `SPARETECH-MATCH-1`.** The `normalize_catalog_number` bases must be equal. A match is a conflict that goes to review if any of these hold:
   - the series letter differs;
   - the manufacturer differs (folded, prefix allowed);
   - SPARETECH has more than one record for the catalog number.

   Storeroom parts are never changed. A confirmed match goes back to review when SPARETECH's values change, and a rejected one stays rejected.
4. **Show.** `GET /storeroom-items/{id}/partner-facts` returns SPARETECH's values with a citation (intent kind, id and date) and the doc link. The note on each says "our own rules decide lifecycle and compatibility".
   - `features/partners/sparetech-facts.tsx` renders it as "Source: SPARETECH".
   - Lifecycle text is never used as a verdict.

## Open questions for SPARETECH
- **Material master read.** The Sync API documents no GET for material records, only intents. Records therefore cover materials that went through an intent. Is a read endpoint for the cleaned master available?
- **Lifecycle and classification fields.** Neither is a documented field. We read them only from export-mapping attributes the admin names. Which attribute names do customers use?
- **Storerooms and webhooks.** Neither is documented, so we sync on a schedule.
- **Token quota.** The daily token limit is not published. We use one token per sync.

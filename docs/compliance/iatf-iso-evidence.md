# IATF 16949 / ISO 9001 evidence map

Each line has an evidence view (`/lines/{id}/evidence` in the app, `GET /lines/{id}/evidence` in the API)
and an evidence pack for an audit (`GET /lines/{id}/evidence.zip`). The mapping is a fixed table
(`store.audit.EVIDENCE_CLAUSES`); no AI. Only **approved** records count as evidence; drafts are listed so
gaps are visible. Auditors decide conformity; the pack shows where the records are.

| Record | Where it comes from | IATF 16949:2016 | ISO 9001:2015 |
|---|---|---|---|
| 8D / 3D problem-solving report (approved) | incidents -> problem reports (brief 89) | 10.2.3 Problem solving; 10.2.4 Error-proofing | 10.2 Nonconformity and corrective action |
| SOP / one-point lesson (approved version) | SOPs (brief 95) | 8.5.1.2 Standardised work - operator instructions and visual standards | 7.5.2 Creating and updating; 7.5.3 Control of documented information; 8.5.1 Control of production |
| PFMEA item (approved version) | PM optimiser + PFMEA (brief 94) | 6.1.2.1 Risk analysis; 8.3.5.2 Manufacturing process design output | 6.1 Actions to address risks and opportunities |
| Training sign-off on an SOP | skills matrix (brief 95) | 7.2.1 Competence - supplemental; 7.2.2 On-the-job training | 7.2 Competence |
| Audit trail (supporting) | this brief | 7.5.3.2.1 Record retention | 7.5.3 Control of documented information |

When a source module is not installed yet, the view says "not installed" for it instead of showing zero
records as if nothing existed.

## The evidence pack (zip)
| File | Contents |
|---|---|
| `README.txt` | line, export time, what each file is |
| `index.csv` | one row per record and clause: kind, id, title, status, version, approved, approved_at, standard, clause |
| `clauses.csv` | every mapped clause and the number of approved records behind it |
| `evidence.json` | the same, as JSON, with source availability |
| `audit.csv` | the line's audit trail for the last 365 days |

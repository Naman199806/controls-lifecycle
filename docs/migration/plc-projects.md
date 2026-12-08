# PLC, robot and HMI projects

**What we take:** Hardware lists and logic from L5X, AML, GX Works CSV, robot backups and HMI alarm lists.

**How:** Export from the engineering tool (or a backup folder) and upload; parsed on our side.

**Never:** We never connect to or write to a PLC, robot or HMI: exported copies only.

## Export steps (typical; verify on your version)

Studio 5000: File > Save As > L5X. TIA Portal: AutomationML export. GX Works: CSV export. Robot backups and HMI alarm lists: as exported.

## Known pitfalls

- Uploaded on Add data; parsed on our side. We never connect to a controller.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).

---
name: visio-to-p6
description: >
  Convert a Visio Time-Scaled Logic Diagram (.vsdx) into a Primavera Cloud-ready
  import workbook (.xlsx). Use this skill whenever the user has a Visio TSLD schedule
  and wants to get it into Primavera Cloud (P6), or asks to extract activities,
  relationships, or WBS from a .vsdx file for any scheduling tool. Trigger on any
  mention of "Visio schedule", ".vsdx", "TSLD", "P6 import", "Primavera import",
  or "convert schedule to Excel". The skill handles the complete workflow: parsing
  the Visio XML, asking the user to confirm key parameters, extracting activities
  and relationships, and producing a formatted workbook ready for P6 Cloud import.
---
 
# Visio TSLD → Primavera Cloud Import
 
## What this skill produces
A four-sheet Excel workbook:
1. **Instructions** – Project summary, WBS legend with colour coding, import steps, flags
2. **Activities** – P6-format activity data (row-coloured by WBS section)
3. **' Relationships'** – Predecessor/successor relationships (explicit + inferred, colour-coded by source)
4. **Assignments** – Empty (required by P6 for import validation)
## Bundled assets
- `assets/ActivitiesImportTemplate.xlsx` – Official Primavera Cloud import template (base for output)
- `scripts/extract_vsdx.py` – Extracts activities + relationships from .vsdx XML
- `scripts/build_workbook.py` – Builds the formatted Excel workbook from extracted JSON
- `references/p6_import_guide.md` – P6 import column specs and valid values
- `references/calibration_guide.md` – Time-scale calibration details
---
 
## Workflow
 
### Step 1 — Run detection and ask the user to confirm parameters
 
First, run the extractor in detect-only mode to see what's in the file:
 
```bash
python3 <skill_dir>/scripts/extract_vsdx.py "<vsdx_path>" \
    --detect-only \
    --num-sections 1 \
    --out-dir /tmp/p6_extract
```
 
Read `detection_report.json` from the output directory. The report includes:
- `year_range` – detected timescale span
- `activity_count` – number of activity shapes found
- `data_date_guess` – null if not found in filename
- `long_text_shapes` – shapes with text >60 chars (possible notes)
Now ask the user to confirm all of the following in **one combined message** (don't split into separate rounds):
 
1. **Time scale range** — "I detected years XXXX–XXXX. Does that look right?"
2. **Data date** — "The filename suggests [date] — is that the data date for this schedule?"
3. **Project number** — "What project number/ID should I use? (e.g. `CCWPB 2026-06-22`)"
4. **Number of WBS sections** — "How many sections does this schedule have?"
5. **Section names** — "What are the section names, in order from top to bottom on the diagram?"
6. **WBS codes** — "What short codes should I use for each section in the WBS path? (e.g. D, S, C, ST, B, BD)"
7. **Long-text shapes** — For any shape with text >60 chars: "Is this an activity or a note/legend to exclude?"
Present this as a concise summary so the user can approve or correct at a glance.
 
### Step 2 — Run full extraction with confirmed parameters
 
Use `|` (pipe) as the separator for section names and WBS codes (section names often contain commas):
 
```bash
python3 <skill_dir>/scripts/extract_vsdx.py "<vsdx_path>" \
    --project-num   "CCWPB 2026-06-22" \
    --data-date     "2026-06-16" \
    --note-ids      "5794,5823,5822" \
    --num-sections  6 \
    --section-names "Design, Price, Permit, & Procure|Site|Central Utility Plant|Structure|Buildout|Buildout / Delivery" \
    --wbs-codes     "D|S|C|ST|B|BD" \
    --out-dir       /tmp/p6_extract
```
 
**How section boundaries are detected:** The script uses the `--num-sections N` count to find the N−1 largest vertical gaps between activity rows. This works well when sections have clear visual separation on the diagram. If the section count or assignments look wrong in the output, the user can provide explicit boundary y-values with `--section-boundaries "12.2,14.3,16.9,22.3,33.0"` (in Visio inches, measured from bottom).
 
This writes `activities.json`, `relationships.json`, and an updated `detection_report.json`.
 
### Step 3 — Build the workbook
 
```bash
python3 <skill_dir>/scripts/build_workbook.py \
    /tmp/p6_extract/activities.json \
    /tmp/p6_extract/relationships.json \
    --template  "<skill_dir>/assets/ActivitiesImportTemplate.xlsx" \
    --out       "<output_path>/<ProjectNum>_P6_Import.xlsx" \
    --source-vsdx "<original_filename>.vsdx"
```
 
Save the output to the user's workspace folder. After delivering it, remind the user to:
- Confirm/correct the DATA DATE in the Instructions tab before importing
- Verify the WBS paths exist in Primavera Cloud before import
- Review all yellow-highlighted (inferred) relationships in the Relationships tab
---
 
## Clarifying question guidelines
 
The most common issues that cause P6 import failures:
 
- **Wrong data date** — always confirm; it drives `ACTIVITY_STATUS` (Not_Started / In_Progress / Completed)
- **Note shapes as activities** — shapes with long text (>60 chars) are often category labels or descriptive annotations, not schedulable tasks. Flag them and ask the user to exclude any notes.
- **Wrong year range** — confirm before full extraction, especially if the file has multiple background pages with different timescales
- **WBS path mismatch** — the WBS paths must exactly match existing WBS nodes in Primavera Cloud. Remind the user that sub-WBS nodes must be created in P6 before the import will succeed.
- **Wrong section count** — if the user says "6 sections" but you detect 5 gaps, ask for the section names explicitly so you can assign boundaries manually via `--section-boundaries`
---
 
## Instructions tab format
 
The Instructions tab matches this structure (v3 format):
 
| Section | Content |
|---------|---------|
| Row 1 (title) | `{project_num} – P6 Import Workbook` (dark blue header, white text) |
| KEY ASSUMPTIONS | Project #, source file, extracted date, data date (with confirmation note), project start (with activity name), activity count, relationship count, name limit note |
| IMPORT STEPS | Numbered import procedure; colour legend for relationship sources (green=explicit, blue=inferred FS, yellow=SS+Lag) |
| WBS / SECTIONS | Two-column: full WBS path | Section name; each row coloured with its section fill |
| ATTENTION | Activity names >120 chars flagged in yellow with char count and shape ID |
| COLOUR LEGEND | Section names with background colour swatches |
 
---
 
## Activity row colouring
 
Each row in the Activities sheet is filled by its WBS section. Default colours:
 
| Section | Excel fill hex |
|---------|---------------|
| Design, Price, Permit, & Procure | EBF3FB (light blue) |
| Site | E2F0D9 (light green) |
| Central Utility Plant | FFF2CC (light yellow) |
| Structure | FCE4D6 (light orange) |
| Buildout | F2CEEF (light purple) |
| Buildout / Delivery | DEEAF1 (light steel blue) |
 
For sections not in this list the script cycles through pastel fallback colours.
 
---
 
## Relationship colouring
 
Rows in the Relationships sheet are coloured by source:
 
| Source type | Colour | Meaning |
|-------------|--------|---------|
| (empty) | Green D9F0D4 | Extracted from an explicit Visio connector line |
| `prox:same-row` / `prox:adj-rows` | Blue DAEAF8 | FS inferred from spatial proximity |
| `prox:adj-overlap` | Yellow FFF9C4 | SS+Lag inferred from temporal overlap on adjacent rows |
 
Always include a `SOURCE` column (extra beyond P6 required columns) so the user knows which relationships need review.
 
---
 
## Relationship inference rules
 
When no explicit connector exists, relationships are inferred from bar positions:
 
1. **Same-row FS**: Two bars on the same horizontal row, end of A within 0.4" of start of B → `Finish_to_Start`
2. **Adjacent-row FS**: Same rule, bars on adjacent rows (within one row-height)
3. **Adjacent-row SS+Lag**: Bars on adjacent rows that overlap in time by >14 calendar days → `Start_to_Start` with lag = (B.start − A.start) in hours
The direction of Visio connector arrowheads does NOT determine relationship direction — direction is inferred from which activity's end/start aligns with the connector endpoints.
 
---
 
## P6 import column requirements
 
Read `references/p6_import_guide.md` for full column specs. Key points:
 
- `PLANNED_HOURS` must be in `Xd` format (e.g. `42d`), not raw hours
- `ACTIVITY_STATUS`: `Not_Started`, `In_Progress`, or `Completed` — exact case
- `WBS_ID`: full dot-separated path must match existing nodes in P6
- `PREDECSSOR_ACTIVITY_ID`: note the intentional typo — matches the P6 template exactly
- Sheet name is `' Relationships'` with a leading space — required by P6
- Sheet order must be: Instructions, Activities, ' Relationships', Assignments
---
 
## Troubleshooting common P6 import errors
 
| Error | Cause | Fix |
|-------|-------|-----|
| "Invalid WBS" | WBS path doesn't exist in P6 | Create sub-WBS nodes in P6 first, or adjust WBS codes |
| "Activity Status format" | Status value wrong | Must be exactly `Not_Started`, `In_Progress`, or `Completed` |
| "Duration format" | Duration is a number, not `Xd` | Ensure `PLANNED_HOURS` uses `Xd` format |
| "Date not recognised" | Date stored as text | Dates must be Excel date values in `MM/DD/YYYY` format |
| Sheet not found | Wrong sheet name or order | Check names and order match template exactly |
| Long activity name error | Name > 255 chars | Truncate at 255 chars; check if it's a note shape |
| Wrong section assignment | Boundary gaps don't match sections | Re-run with `--section-boundaries "y1,y2,..."` using actual y-values |
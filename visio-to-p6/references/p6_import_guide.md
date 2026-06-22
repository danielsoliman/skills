# Primavera Cloud – Activities Import Reference

## Sheet requirements
All sheets must exist **in this order** for a successful import:
1. **Instructions** (can be any content or empty)
2. **Activities**
3. **' Relationships'** (note the leading space — this is required)
4. **Assignments** (can be empty)

The top **two rows** of Activities and Relationships are reserved header rows. Data starts at row 3.

---

## Activities sheet — key columns

| Column | Notes |
|--------|-------|
| `ACTIVITY_ID` | Required when updating; generated automatically on create |
| `ACTIVITY_NAME` | Required. Max 255 chars. Flag names >120 chars for readability. |
| `ACTIVITY_STATUS` | `Not_Started`, `In_Progress`, or `Completed` (exact, case-sensitive) |
| `WBS_ID` | Full dot-separated path: `ProjectNum.WBSCode` e.g. `CCWPB 2026-06-22.D` |
| `ACTIVITY_TYPE` | `Activity`, `Resource_Dependent`, `Level_Of_Effort`, `Start_Milestone`, `Finish_Milestone`, `WBS_Summary` |
| `DURATION_TYPE` | `Fixed_Duration_And_Units` (most common), `Fixed_Rate`, `Fixed_Quantity`, `Fixed_Duration` |
| `PLANNED_HOURS` | Duration in `Xd` format (e.g. `42d`). If only a number is given, P6 treats it as hours. |
| `PLANNED_START_DATE` | Must be a date value Excel recognises (not a text string). Format: `MM/DD/YYYY` |
| `PLANNED_FINISH_DATE` | Same as above |
| `PERCENT_COMPLETE_TYPE` | `Physical`, `Duration`, `Units`, or `Scope` |

---

## Relationships sheet — key columns

| Column | Notes |
|--------|-------|
| `PREDECSSOR_ACTIVITY_ID` | Note the typo — matches the template exactly |
| `SUCCESSOR_ACTIVITY_ID` | |
| `RELATIONSHIP_TYPE` | `Finish_to_Start`, `Start_to_Start`, `Start_to_Finish`, `Finish_to_Finish` |
| `LAG_HOURS` | In hours (e.g. `8h` = 1 day lag). Can be negative. |

---

## Valid Activity Status values
- `Not_Started`
- `In_Progress`
- `Completed`

## Valid Relationship Type values
- `Finish_to_Start`
- `Start_to_Start`
- `Start_to_Finish`
- `Finish_to_Finish`

## WBS path format
Use a `.` to separate nodes:  `ParentWBS.ChildWBS`

If a node value itself contains a `.`, wrap it in double quotes:  `WBS A."WBS.B".WBS C`

If the `WBS_ID` column is empty, P6 assigns the activity to the root WBS level.

---

## Import procedure (Primavera Cloud)
1. In Primavera Cloud: **Admin → Import → Activities (Spreadsheet)**
2. Select the workbook file
3. Follow the import wizard — map columns on the Activities tab, then the Relationships tab
4. Review error log if any rows fail; fix in the spreadsheet and re-import
5. Review and publish imported activities

---

## Tips
- Dates must be Excel date values, not text strings.
- Delete unused columns is allowed; do NOT modify or delete header rows 1–2.
- Set the `Delete` column to `D` or `Delete` to delete a row on import.
- Security privileges required: user must have import permissions in the target project.
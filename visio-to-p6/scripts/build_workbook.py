#!/usr/bin/env python3
"""
build_workbook.py  –  Build a Primavera Cloud import workbook from extracted JSON.

Usage:
  python3 build_workbook.py <activities.json> <relationships.json> \
      --template <ActivitiesImportTemplate.xlsx> \
      --out      <output.xlsx>

The output has four sheets (in order):
  Instructions   – Custom project summary + import guidance + color legend
  Activities     – Primavera Cloud Activities import format (2 header rows)
  ' Relationships' – P6 Relationships sheet (leading space, 2 header rows)
  Assignments    – Empty assignments sheet (required for import)
"""

import argparse, json, os, sys
from datetime import date, datetime
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side, numbers
from openpyxl.utils import get_column_letter
import shutil

# ─── Section colours (used for row-banding in Activities + legend in Instructions) ──
# Keys match section names; values are Excel hex fill colours.
# If a section name isn't listed, a neutral light-grey is used.
SECTION_FILL_DEFAULTS = {
    'Design, Price, Permit, & Procure': 'EBF3FB',
    'Site':                             'E2F0D9',
    'Central Utility Plant':            'FFF2CC',
    'Structure':                        'FCE4D6',
    'Buildout':                         'F2CEEF',
    'Buildout / Delivery':              'DEEAF1',
}
FALLBACK_FILLS = [
    'E8F4FD', 'E9F7EF', 'FEF9E7', 'FDEDEC',
    'F4ECF7', 'EAF2FF', 'FFF3E0', 'F0FFF4',
]
NEUTRAL_FILL = 'F5F5F5'

# Row highlight colours for relationship source types
REL_SRC_FILLS = {
    '':              'D9F0D4',   # explicit connector  → green
    'prox:same-row': 'DAEAF8',  # same-row inferred   → blue
    'prox:adj-rows': 'DAEAF8',  # adj-row inferred    → blue
    'prox:adj-overlap': 'FFF9C4', # SS+Lag inferred  → yellow
}

# ─── Helpers ─────────────────────────────────────────────────────────────────

def make_fill(hex_color):
    return PatternFill(patternType='solid', fgColor=hex_color)

def bold_font(size=10):
    return Font(bold=True, size=size)


def format_long_date(dt):
    """
    Format a date or datetime as 'January 5, 2025'.

    Uses day/month/year fields instead of strftime('%-d'), which is POSIX-only
    and raises ValueError on Windows.

    Example:
        format_long_date(date(2025, 1, 5))  # -> 'January 5, 2025'
    """
    return f"{dt.strftime('%B')} {dt.day}, {dt.year}"


def _section_fill(section_name, section_list):
    """Return hex fill string for a section name."""
    if section_name in SECTION_FILL_DEFAULTS:
        return SECTION_FILL_DEFAULTS[section_name]
    # Assign from fallback list based on position in section_list
    idx = section_list.index(section_name) if section_name in section_list else 0
    return FALLBACK_FILLS[idx % len(FALLBACK_FILLS)]


def _build_wbs_path(proj_num, section, wbs_map):
    """
    Build a WBS path from section name and optional project number.

    When proj_num is set, returns '{proj_num}.{code}'; otherwise just the code.

    Example:
        _build_wbs_path('PRJ001', 'Site', {'Site': '2.1'})  # -> 'PRJ001.2.1'
    """
    code = wbs_map.get(section, section)
    return f'{proj_num}.{code}' if proj_num else code


def _determine_status(a, data_date_str):
    try:
        dd = date.fromisoformat(data_date_str)
        start = date.fromisoformat(a['start_dt'])
        finish = date.fromisoformat(a['finish_dt'])
        if finish <= dd:
            return 'Completed'
        elif start <= dd:
            return 'In_Progress'
    except Exception:
        pass
    return 'Not_Started'


# ─── Instructions tab ─────────────────────────────────────────────────────────

def build_instructions_tab(ws, acts_data, rels_data, source_vsdx):
    """Write custom Instructions sheet (v3 format)."""
    acts      = acts_data['activities']
    proj_num  = acts_data.get('project_num', '')
    data_date = acts_data.get('data_date', '')
    sections  = acts_data.get('section_names', [])
    wbs_map   = acts_data.get('wbs_map', {})
    rels      = rels_data['relationships']

    explicit_count = sum(1 for r in rels if not r.get('source', ''))
    inferred_count = len(rels) - explicit_count

    # Year bounds — define before use
    year_bounds = {int(k): v for k, v in acts_data.get('year_bounds', {}).items()}

    # Project start = earliest activity that falls within (or just before) the timescale.
    # Activities that start before the schedule x-axis (section labels, title bars)
    # get assigned a Jan-1 fallback date — skip those for the "project start" display.
    yr_min = min(year_bounds) if year_bounds else None
    year_x_min = min(v[0] for v in year_bounds.values()) if year_bounds else 0

    def _is_schedule_act(a):
        """True if the activity's x-position is within the timescale (not a label to the left)."""
        xs = a.get('xs', 0)
        start = a.get('start_dt', '')
        # Exclude shapes whose x is clearly left of the timescale AND assigned the fallback Jan-1
        if xs < year_x_min and yr_min and start == f"{yr_min}-01-01":
            return False
        return True

    sched_acts = [a for a in acts if _is_schedule_act(a)]
    if sched_acts:
        sorted_sa = sorted(sched_acts, key=lambda a: a['start_dt'])
        proj_start_dt = date.fromisoformat(sorted_sa[0]['start_dt'])
        proj_start    = format_long_date(proj_start_dt)
        first_act     = sorted_sa[0]['text']
    elif acts:
        proj_start_dt = date.fromisoformat(min(acts, key=lambda a: a['start_dt'])['start_dt'])
        proj_start    = format_long_date(proj_start_dt)
        first_act     = min(acts, key=lambda a: a['start_dt'])['text']
    else:
        proj_start = 'Unknown'
        first_act  = ''

    # Long-name flags
    long_acts = [a for a in acts if len(a['text']) > 120]

    # Fill helpers
    header_fill  = make_fill('1F3864')
    subhdr_fill  = make_fill('2E75B6')
    label_fill   = make_fill('D6E4F0')
    warn_fill    = make_fill('FFF2CC')
    white_fill   = make_fill('FFFFFF')

    header_font  = Font(bold=True, color='FFFFFF', size=11)
    subhdr_font  = Font(bold=True, color='FFFFFF', size=10)
    label_font_  = Font(bold=True, size=10)
    normal_font  = Font(size=10)

    ws.column_dimensions['A'].width = 28
    ws.column_dimensions['B'].width = 65

    def write(row, col, val, font=None, fill=None, wrap=False, bold=False):
        cell = ws.cell(row, col, val)
        cell.font  = font or (Font(bold=bold, size=10) if bold else Font(size=10))
        if fill:
            cell.fill = fill
        if wrap:
            cell.alignment = Alignment(wrap_text=True)

    # ── Row 1: Title ──
    ws.merge_cells('A1:B1')
    title = ws.cell(1, 1, f'{proj_num} – P6 Import Workbook')
    title.font  = Font(bold=True, color='FFFFFF', size=13)
    title.fill  = header_fill
    title.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 24

    # ── Row 3: KEY ASSUMPTIONS header ──
    ws.merge_cells('A3:B3')
    h = ws.cell(3, 1, 'KEY ASSUMPTIONS')
    h.font = subhdr_font; h.fill = subhdr_fill

    row = 4
    assumptions = [
        ('Project #:',      proj_num),
        ('Source file:',    source_vsdx),
        ('Extracted:',      format_long_date(datetime.today())),
        ('Data date:',      f'{data_date}  (confirm with project team before import)'),
        ('Project start:',  f'{proj_start}  (from: {first_act[:60]}{"…" if len(first_act)>60 else ""})'),
        ('Activities:',     str(len(acts))),
        ('Relationships:',  f'{len(rels)}  ({explicit_count} from explicit diagram connectors; {inferred_count} proximity-inferred — see SOURCE column in Relationships tab)'),
        ('Name limit:',     '255 characters (P6 hard limit). Names over 120 characters are flagged below for attention.'),
    ]
    for label, val in assumptions:
        write(row, 1, label, fill=label_fill, bold=True)
        write(row, 2, val,   wrap=True)
        ws.row_dimensions[row].height = 18
        row += 1

    row += 1  # blank row

    # ── IMPORT STEPS header ──
    ws.merge_cells(f'A{row}:B{row}')
    h = ws.cell(row, 1, 'IMPORT STEPS')
    h.font = subhdr_font; h.fill = subhdr_fill
    row += 1

    steps = [
        '1. Confirm the DATA DATE above with the project team.',
        '2. Confirm the PROJECT START DATE; set this as the P6 project planned start.',
        '3. In Primavera Cloud: Admin → Import → Activities (Spreadsheet).',
        '4. Select this workbook and follow the import wizard.',
        '5. Review all inferred relationships before publishing (see SOURCE column in Relationships tab).',
        '   • Green rows  = extracted from explicit connector lines on the diagram.',
        '   • Blue rows   = FS inferred from end-to-start proximity (same or adjacent rows).',
        '   • Yellow rows = SS+Lag inferred from temporal overlap on adjacent rows.',
        '6. Review the flagged long-name activities in the ATTENTION section below before import.',
    ]
    for step in steps:
        ws.merge_cells(f'A{row}:B{row}')
        write(row, 1, step, wrap=True)
        ws.row_dimensions[row].height = 16
        row += 1

    row += 1  # blank row

    # ── WBS / SECTIONS ──
    ws.merge_cells(f'A{row}:B{row}')
    h = ws.cell(row, 1, 'WBS / SECTIONS')
    h.font = subhdr_font; h.fill = subhdr_fill
    row += 1

    proj = acts_data.get('project_num', '')
    for sec in sections:
        full_path = _build_wbs_path(proj, sec, wbs_map)
        hex_fill   = _section_fill(sec, sections)
        write(row, 1, full_path, fill=make_fill('DDEBF7'), bold=True)
        write(row, 2, sec,       fill=make_fill(hex_fill))
        ws.row_dimensions[row].height = 16
        row += 1

    row += 1  # blank row

    # ── ATTENTION: long-name activities ──
    ws.merge_cells(f'A{row}:B{row}')
    h = ws.cell(row, 1, 'ATTENTION')
    h.font = subhdr_font; h.fill = subhdr_fill
    row += 1

    if long_acts:
        write(row, 1, 'Names > 120 chars\n(verify not notes):', fill=label_fill, bold=True, wrap=True)
        for i, a in enumerate(long_acts):
            txt = a['text']
            note = f'{txt[:100]}…  ({len(txt)} chars, ID {a["shape_id"]})'
            write(row + i, 2, note, fill=warn_fill, wrap=True)
            ws.row_dimensions[row + i].height = 20
        row += max(1, len(long_acts))
    else:
        ws.merge_cells(f'A{row}:B{row}')
        write(row, 1, 'No activity names exceed 120 characters.', fill=make_fill('E2EFDA'))
        row += 1

    row += 1

    # ── COLOR LEGEND for section banding in Activities sheet ──
    ws.merge_cells(f'A{row}:B{row}')
    h = ws.cell(row, 1, 'ACTIVITY ROW COLOUR LEGEND')
    h.font = subhdr_font; h.fill = subhdr_fill
    row += 1

    for sec in sections:
        hex_fill = _section_fill(sec, sections)
        write(row, 1, sec, fill=make_fill(hex_fill))
        write(row, 2, '')
        ws.row_dimensions[row].height = 16
        row += 1


# ─── Activities sheet ─────────────────────────────────────────────────────────

def fill_activities_sheet(ws, acts_data):
    acts      = acts_data['activities']
    proj_num  = acts_data.get('project_num', '')
    data_date = acts_data.get('data_date', '')
    sections  = acts_data.get('section_names', [])
    wbs_map   = acts_data.get('wbs_map', {})

    # Read column name → index from row 1
    col_idx = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v:
            col_idx[v] = c

    def set_col(row, name, val):
        c = col_idx.get(name)
        if c:
            ws.cell(row, c).value = val

    thin = Side(style='thin', color='D0D0D0')
    thin_border = Border(top=thin, bottom=thin)

    for i, a in enumerate(acts, start=1):
        r = i + 2  # data starts at row 3

        section  = a.get('section', '')
        wbs_path = _build_wbs_path(proj_num, section, wbs_map)
        status   = _determine_status(a, data_date)
        dur_days = a.get('dur_days', 0)
        start_dt = date.fromisoformat(a['start_dt'])
        fin_dt   = date.fromisoformat(a['finish_dt'])

        set_col(r, 'ACTIVITY_ID',           a['activity_id'])
        set_col(r, 'ACTIVITY_NAME',         a['text'])
        set_col(r, 'ACTIVITY_STATUS',       status)
        set_col(r, 'WBS_ID',                wbs_path)
        set_col(r, 'ACTIVITY_TYPE',         'Activity')
        set_col(r, 'DURATION_TYPE',         'Fixed_Duration_And_Units')
        set_col(r, 'PLANNED_HOURS',         f'{max(1, dur_days)}d')
        set_col(r, 'PLANNED_START_DATE',    start_dt)
        set_col(r, 'PLANNED_FINISH_DATE',   fin_dt)
        set_col(r, 'PERCENT_COMPLETE_TYPE', 'Duration')

        # Row colour (by section)
        hex_fill = _section_fill(section, sections)
        row_fill = make_fill(hex_fill)
        for c in range(1, ws.max_column + 1):
            if ws.cell(r, c).value is not None or c <= 6:
                ws.cell(r, c).fill = row_fill
                ws.cell(r, c).border = thin_border

        # Date format
        for col_name in ('PLANNED_START_DATE', 'PLANNED_FINISH_DATE'):
            c = col_idx.get(col_name)
            if c:
                ws.cell(r, c).number_format = 'MM/DD/YYYY'

    # Freeze panes below header rows
    ws.freeze_panes = 'A3'


# ─── Relationships sheet ──────────────────────────────────────────────────────

def fill_relationships_sheet(ws, rels_data):
    rels = rels_data['relationships']

    col_idx = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v:
            col_idx[v] = c

    # Add SOURCE column (for reference; P6 ignores extra columns)
    source_col = ws.max_column + 1

    thin = Side(style='thin', color='D0D0D0')
    thin_border = Border(top=thin, bottom=thin)

    for i, r in enumerate(rels, start=1):
        row = i + 2

        src = r.get('source', '')
        hex_fill = REL_SRC_FILLS.get(src, REL_SRC_FILLS.get('', 'D9F0D4'))

        pred = r['pred_activity_id']
        succ = r['succ_activity_id']
        rtype = r['rel_type']
        lag   = r.get('lag_hours', 0)

        def setc(name, val):
            c = col_idx.get(name)
            if c:
                ws.cell(row, c).value = val
                ws.cell(row, c).fill = make_fill(hex_fill)

        setc('PREDECSSOR_ACTIVITY_ID', pred)   # note template typo
        setc('SUCCESSOR_ACTIVITY_ID',  succ)
        setc('RELATIONSHIP_TYPE',      rtype)
        if lag:
            setc('LAG_HOURS', f'{lag}h')

        ws.cell(row, source_col).value = src or 'explicit'
        ws.cell(row, source_col).fill  = make_fill(hex_fill)

    # Header for source column
    ws.cell(1, source_col).value = 'SOURCE (for reference)'
    ws.cell(1, source_col).font  = Font(bold=True)

    ws.freeze_panes = 'A3'


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser()
    p.add_argument('activities_json')
    p.add_argument('relationships_json')
    p.add_argument('--template', required=True, help='Path to ActivitiesImportTemplate.xlsx')
    p.add_argument('--out',      required=True, help='Output .xlsx path')
    p.add_argument('--source-vsdx', default='')
    args = p.parse_args()

    with open(args.activities_json)    as f: acts_data = json.load(f)
    with open(args.relationships_json) as f: rels_data = json.load(f)

    shutil.copy(args.template, args.out)
    wb = load_workbook(args.out)

    # Insert Instructions sheet at position 0
    ws_instr = wb.create_sheet('Instructions', 0)
    build_instructions_tab(ws_instr, acts_data, rels_data, args.source_vsdx or os.path.basename(args.activities_json))

    # Fill Activities
    if 'Activities' in wb.sheetnames:
        fill_activities_sheet(wb['Activities'], acts_data)

    # Fill Relationships (' Relationships' with leading space)
    rel_sheet_name = ' Relationships'
    if rel_sheet_name in wb.sheetnames:
        fill_relationships_sheet(wb[rel_sheet_name], rels_data)
    elif 'Relationships' in wb.sheetnames:
        fill_relationships_sheet(wb['Relationships'], rels_data)

    wb.save(args.out)

    acts  = acts_data['activities']
    rels  = rels_data['relationships']
    print(f'Workbook saved: {args.out}')
    print(f'  {len(acts)} activities, {len(rels)} relationships')

if __name__ == '__main__':
    main()

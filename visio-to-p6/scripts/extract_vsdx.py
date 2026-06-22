#!/usr/bin/env python3
"""
extract_vsdx.py  –  Visio TSLD (Time-Scaled Logic Diagram) extractor
Parses a .vsdx file and produces activities.json + relationships.json.

Usage:
  python3 extract_vsdx.py <file.vsdx> [options]

Options:
  --detect-only          Print detected parameters and exit (no extraction).
  --project-num  TEXT    Project number/ID  (e.g. "CCWPB 2026-06-22")
  --data-date    DATE    Data date override (YYYY-MM-DD)
  --note-ids     ID,ID   Comma-separated shape IDs to exclude as notes
  --out-dir      PATH    Output directory (default: same dir as .vsdx)
  --section-names TEXT   Comma-separated section names (bottom-to-top order)
  --wbs-codes    TEXT    Comma-separated WBS codes matching section names
"""

import argparse, json, os, re, shutil, sys, zipfile
from datetime import date
from xml.etree import ElementTree as ET

NS = {'v': 'http://schemas.microsoft.com/office/visio/2012/main'}
DAYS_PER_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def _month_fracs_for_year(yr):
    days = list(DAYS_PER_MONTH)
    if yr % 4 == 0 and (yr % 100 != 0 or yr % 400 == 0):
        days[1] = 29
    total = sum(days)
    fracs, cum = [], 0
    for d in days:
        fracs.append(cum / total)
        cum += d
    return fracs, days, total


def x_to_date(x_in, year_bounds):
    for yr in sorted(year_bounds, reverse=True):
        ys, ye = year_bounds[yr]
        if x_in >= ys:
            rel = (x_in - ys) / (ye - ys)
            month_fracs, days, _ = _month_fracs_for_year(yr)
            for mi in range(11, -1, -1):
                if rel >= month_fracs[mi]:
                    mo = mi + 1
                    nf = month_fracs[mi + 1] if mi < 11 else 1.0
                    frac_in_month = (rel - month_fracs[mi]) / (nf - month_fracs[mi])
                    day = max(1, min(days[mi], int(frac_in_month * days[mi]) + 1))
                    return date(yr, mo, day)
            return date(yr, 1, 1)
    return date(sorted(year_bounds)[0], 1, 1)


def _get_cell(shape, name):
    for cell in shape.findall('v:Cell', NS):
        if cell.get('N') == name:
            return cell.get('V')
    return None


def _get_text(shape):
    """Extract visible text from a Visio shape.

    Visio often stores label text as the .tail of a child element like <cp IX="0" />,
    not as direct .text of <Text>. We collect both .text and .tail from every node
    under each <Text> element.
    """
    parts = []
    for t in shape.findall('.//v:Text', NS):
        for item in t.iter():
            if item.text and item.text.strip():
                parts.append(item.text.strip())
            if item.tail and item.tail.strip():
                parts.append(item.tail.strip())
    return ' '.join(parts).strip()


def _parse_color(v):
    if v and v.startswith('#'):
        return v.lower()
    return ''


def unzip_vsdx(vsdx_path, work_dir):
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir)
    with zipfile.ZipFile(vsdx_path, 'r') as z:
        z.extractall(work_dir)
    return work_dir


def load_page_xml(work_dir, page_num):
    path = os.path.join(work_dir, 'visio', 'pages', f'page{page_num}.xml')
    if not os.path.exists(path):
        return None, None
    return ET.parse(path).getroot(), path


def detect_year_bounds(work_dir):
    """
    Auto-detect year band x-positions from all pages of the .vsdx.

    Visio TSLD templates often include multiple background pages — an older grid page
    and the actual schedule timescale page. We collect year labels from every page,
    then pick the set with the highest minimum year (i.e. the most current/future
    schedule range). In case of a tie, we prefer the page with more unique years.
    """
    per_page = {}
    for pn in range(1, 10):
        root, _ = load_page_xml(work_dir, pn)
        if root is None:
            break
        labels = {}
        for shape in root.findall('.//v:Shape', NS):
            txt = _get_text(shape)
            if re.fullmatch(r'20\d{2}', txt):
                yr = int(txt)
                px = _get_cell(shape, 'PinX')
                if px and yr not in labels:   # first occurrence per year per page
                    labels[yr] = float(px)
        if len(labels) >= 2:
            per_page[pn] = labels

    if not per_page:
        return None

    # Pick the page whose year range is most recent (highest min year; break ties by count)
    best_page = max(per_page, key=lambda pn: (min(per_page[pn]), len(per_page[pn])))
    year_labels = per_page[best_page]

    # Derive band edges from midpoints between label center positions
    years_sorted = sorted(year_labels)
    xs_list = [year_labels[yr] for yr in years_sorted]
    bounds = {}
    for i, yr in enumerate(years_sorted):
        cx   = xs_list[i]
        half = (xs_list[1] - xs_list[0]) / 2  # half-width of first year band
        band_start = cx - half if i == 0 else (xs_list[i-1] + cx) / 2
        band_end   = cx + half if i == len(years_sorted)-1 else (cx + xs_list[i+1]) / 2
        bounds[yr] = (band_start, band_end)
    return bounds


def detect_section_boundaries(shapes):
    dividers = []
    for shape in shapes:
        h   = _get_cell(shape, 'Height')
        bx  = _get_cell(shape, 'BeginX')
        ex  = _get_cell(shape, 'EndX')
        by_ = _get_cell(shape, 'BeginY')
        ey_ = _get_cell(shape, 'EndY')
        if h is None or bx is None:
            continue
        try:
            hf = abs(float(h))
            bxf, exf = float(bx), float(ex)
            byf, eyf = float(by_), float(ey_)
            x_span = abs(exf - bxf)
            y_span = abs(eyf - byf)
        except (TypeError, ValueError):
            continue
        if hf == 0 and x_span > 15 and y_span < 0.5:
            dividers.append(round(byf, 2))
    return sorted(set(dividers))


def detect_data_date_from_filename(filename):
    m = re.search(r'(\d{2})\.(\d{2})\.(\d{2,4})', os.path.basename(filename))
    if m:
        mm, dd, yy = m.group(1), m.group(2), m.group(3)
        yr = int(yy) if len(yy) == 4 else (2000 + int(yy))
        try:
            return date(yr, int(mm), int(dd))
        except ValueError:
            pass
    return None


def build_section_map(divider_ys, section_names=None):
    bounds = [0.0] + sorted(divider_ys) + [999.0]
    sections = []
    for i in range(len(bounds) - 1):
        name = section_names[i] if section_names and i < len(section_names) else f'Section {i+1}'
        sections.append((bounds[i], bounds[i+1], name))
    return sections


def extract_activities(root, year_bounds, section_boundaries, note_ids=None):
    note_set = set(str(x) for x in (note_ids or []))
    activities = []

    for shape in root.findall('.//v:Shape', NS):
        sid = shape.get('ID', '')
        if sid in note_set:
            continue

        px = _get_cell(shape, 'PinX')
        py = _get_cell(shape, 'PinY')
        w  = _get_cell(shape, 'Width')
        h  = _get_cell(shape, 'Height')

        if any(v is None for v in [px, py, w, h]):
            continue

        try:
            pxf, pyf, wf, hf = float(px), float(py), float(w), float(h)
        except ValueError:
            continue

        # Handle circle-bar (program summary): h=0, but BeginArrow=42 and has x-extent
        is_circle_bar = False
        bx  = _get_cell(shape, 'BeginX')
        ex  = _get_cell(shape, 'EndX')
        by_ = _get_cell(shape, 'BeginY')
        ey_ = _get_cell(shape, 'EndY')
        ba  = _get_cell(shape, 'BeginArrow')

        if hf == 0:
            if bx and ex and by_ and ey_:
                try:
                    bxf2, exf2 = float(bx), float(ex)
                    byf2, eyf2 = float(by_), float(ey_)
                    x_span = abs(exf2 - bxf2)
                    y_span = abs(eyf2 - byf2)
                    if ba == '42' and x_span > 0.1 and y_span < 0.1:
                        is_circle_bar = True
                        wf  = x_span
                        pxf = (bxf2 + exf2) / 2
                        pyf = (byf2 + eyf2) / 2
                    else:
                        continue  # skip non-circle 1D shapes
                except ValueError:
                    continue
            else:
                continue

        if wf < 0.05:
            continue

        txt = _get_text(shape)
        if not txt:
            continue

        xs = pxf - wf / 2
        xe = pxf + wf / 2
        fill = _parse_color(_get_cell(shape, 'FillForegnd') or '')
        lc   = _parse_color(_get_cell(shape, 'LineColor') or '')

        start_dt  = x_to_date(xs, year_bounds)
        finish_dt = x_to_date(xe, year_bounds)
        dur_days  = (finish_dt - start_dt).days

        section = _assign_section(pyf, section_boundaries)

        activities.append({
            'shape_id':      sid,
            'py':            round(pyf, 4),
            'xs':            round(xs, 4),
            'xe':            round(xe, 4),
            'w':             round(wf, 4),
            'h':             round(hf, 4),
            'text':          txt,
            'fill':          fill,
            'line_color':    lc,
            'is_circle_bar': is_circle_bar,
            'section':       section,
            'start_dt':      start_dt.isoformat(),
            'finish_dt':     finish_dt.isoformat(),
            'dur_days':      dur_days,
        })

    activities.sort(key=lambda a: (a['py'], a['xs']))
    return activities


def _assign_section(py, section_boundaries):
    for y_low, y_high, name in section_boundaries:
        if y_low <= py < y_high:
            return name
    return 'Uncategorized'


def extract_relationships(root, activities):
    # ── Explicit connectors ──
    explicit_rels = []
    for shape in root.findall('.//v:Shape', NS):
        h   = _get_cell(shape, 'Height')
        bx  = _get_cell(shape, 'BeginX')
        ex  = _get_cell(shape, 'EndX')
        by_ = _get_cell(shape, 'BeginY')
        ey_ = _get_cell(shape, 'EndY')
        lc  = _get_cell(shape, 'LineColor')

        if h is None or bx is None:
            continue
        try:
            hf = abs(float(h))
            bxf, exf = float(bx), float(ex)
            byf, eyf = float(by_), float(ey_)
        except (TypeError, ValueError):
            continue

        if hf != 0:
            continue

        color = _parse_color(lc or '')
        if color not in ('#000000', '#ff0000', ''):
            continue

        # Skip section dividers (very wide horizontal lines)
        if abs(exf - bxf) > 15 and abs(eyf - byf) < 0.5:
            continue

        pred_id, succ_id = _find_connector_endpoints(bxf, byf, exf, eyf, activities)
        if pred_id and succ_id and pred_id != succ_id:
            explicit_rels.append({
                'pred_id': pred_id, 'succ_id': succ_id,
                'rel_type': 'Finish_to_Start', 'lag_hours': 0, 'source': '',
            })

    # Deduplicate
    seen = set()
    uniq = []
    for r in explicit_rels:
        key = (r['pred_id'], r['succ_id'])
        if key not in seen:
            seen.add(key)
            uniq.append(r)

    # ── Proximity ──
    prox = _infer_proximity_rels(activities)
    explicit_pairs = {(r['pred_id'], r['succ_id']) for r in uniq}
    for r in prox:
        key = (r['pred_id'], r['succ_id'])
        if key not in explicit_pairs:
            uniq.append(r)
            explicit_pairs.add(key)

    return uniq


def _find_connector_endpoints(bxf, byf, exf, eyf, activities, x_tol=0.5, y_tol=2.0):
    def score(ax, ay, cx, cy):
        dx, dy = abs(ax - cx), abs(ay - cy)
        return dx + dy * 0.5 if dx <= x_tol and dy <= y_tol else None

    best_score = None
    best_pred = best_succ = None

    for end_a, end_b in [((bxf, byf), (exf, eyf)), ((exf, eyf), (bxf, byf))]:
        best_p = best_s = None
        best_ps = best_ss = float('inf')
        for act in activities:
            s = score(act['xe'], act['py'], end_a[0], end_a[1])
            if s is not None and s < best_ps:
                best_ps, best_p = s, act['shape_id']
            s = score(act['xs'], act['py'], end_b[0], end_b[1])
            if s is not None and s < best_ss:
                best_ss, best_s = s, act['shape_id']
        if best_p and best_s and best_p != best_s:
            total = best_ps + best_ss
            if best_score is None or total < best_score:
                best_score = total
                best_pred, best_succ = best_p, best_s

    return best_pred, best_succ


def _infer_proximity_rels(activities, x_tol=0.4, y_tol=0.45, overlap_days=14):
    rels = []
    seen = set()
    rows = {}
    for a in activities:
        rk = round(a['py'] / y_tol) * y_tol
        rows.setdefault(rk, []).append(a)
    row_keys = sorted(rows.keys())

    def add(pred, succ, rel_type, lag_hours, source):
        key = (pred['shape_id'], succ['shape_id'])
        if key not in seen:
            seen.add(key)
            rels.append({'pred_id': pred['shape_id'], 'succ_id': succ['shape_id'],
                         'rel_type': rel_type, 'lag_hours': lag_hours, 'source': source})

    for rk, acts in rows.items():
        sorted_acts = sorted(acts, key=lambda x: x['xs'])
        for i, a in enumerate(sorted_acts):
            for b in sorted_acts[i + 1:]:
                if abs(b['xs'] - a['xe']) <= x_tol:
                    add(a, b, 'Finish_to_Start', 0, 'prox:same-row')

    for i in range(len(row_keys) - 1):
        for a in rows[row_keys[i]]:
            for b in rows[row_keys[i+1]]:
                a_s = date.fromisoformat(a['start_dt'])
                a_f = date.fromisoformat(a['finish_dt'])
                b_s = date.fromisoformat(b['start_dt'])
                b_f = date.fromisoformat(b['finish_dt'])
                if abs(b['xs'] - a['xe']) <= x_tol:
                    add(a, b, 'Finish_to_Start', 0, 'prox:adj-rows')
                elif (min(a_f, b_f) - max(a_s, b_s)).days >= overlap_days:
                    lag_days = (b_s - a_s).days
                    if lag_days >= 0:
                        add(a, b, 'Start_to_Start', lag_days * 8, 'prox:adj-overlap')
                    else:
                        add(b, a, 'Start_to_Start', abs(lag_days) * 8, 'prox:adj-overlap')

    return rels


def main():
    p = argparse.ArgumentParser()
    p.add_argument('vsdx')
    p.add_argument('--detect-only', action='store_true')
    p.add_argument('--project-num',   default='')
    p.add_argument('--data-date',     default='')
    p.add_argument('--note-ids',      default='')
    p.add_argument('--out-dir',       default='')
    p.add_argument('--section-names',      default='',
                   help='Comma-separated section names (bottom-to-top Visio order = top-to-bottom schedule order)')
    p.add_argument('--wbs-codes',          default='',
                   help='Comma-separated WBS codes matching section names')
    p.add_argument('--section-boundaries', default='',
                   help='Comma-separated y-values for section boundaries (overrides auto-detection)')
    p.add_argument('--num-sections',       type=int, default=0,
                   help='Number of sections (auto-detects boundaries using the N-1 largest gaps)')
    args = p.parse_args()

    vsdx_path = os.path.abspath(args.vsdx)
    out_dir   = args.out_dir or os.path.dirname(vsdx_path)
    os.makedirs(out_dir, exist_ok=True)

    note_ids = [x.strip() for x in args.note_ids.split(',') if x.strip()]

    work_dir = '/tmp/_vsdx_extract_skill'
    unzip_vsdx(vsdx_path, work_dir)

    year_bounds = detect_year_bounds(work_dir)
    if not year_bounds:
        sys.exit('ERROR: Could not detect year bounds. Verify the .vsdx has year labels on a background page.')

    # Find main schedule page: the page with the most shapes that have meaningful text
    # (activity labels), not background year/month grids which have few labeled shapes.
    main_root = None
    best_score = 0
    for pn in range(1, 8):
        root, _ = load_page_xml(work_dir, pn)
        if root is None:
            break
        score = sum(1 for s in root.findall('.//v:Shape', NS)
                    if len(_get_text(s)) > 5 and not _get_text(s).isdigit())
        if score > best_score:
            best_score = score
            main_root  = root
    if main_root is None or best_score < 5:
        sys.exit('ERROR: Could not identify main schedule page (no labeled activity shapes found).')

    shapes = main_root.findall('.//v:Shape', NS)
    sep = '|' if '|' in args.section_names else ','
    sec_names = [s.strip() for s in args.section_names.split(sep) if s.strip()] or None

    if args.section_boundaries:
        # User-provided boundaries
        divider_ys = sorted(float(y) for y in args.section_boundaries.split(',') if y.strip())
    elif args.num_sections > 1:
        # Auto-detect using the N-1 largest activity-row gaps
        dummy_secs = [(0, 999, 'All')]
        _tmp_acts  = extract_activities(main_root, year_bounds, dummy_secs)
        _pys = sorted(set(round(a['py'], 3) for a in _tmp_acts))
        _all_gaps = sorted(
            [(((_pys[i]+_pys[i-1])/2), _pys[i]-_pys[i-1]) for i in range(1,len(_pys))],
            key=lambda x: -x[1]
        )
        divider_ys = sorted(mid for mid,_ in _all_gaps[:args.num_sections-1])
    else:
        # Fall back to looking for explicit 1D divider lines
        divider_ys = detect_section_boundaries(shapes)

    section_boundaries = build_section_map(divider_ys, sec_names)

    data_date = detect_data_date_from_filename(vsdx_path)
    if args.data_date:
        try:
            data_date = date.fromisoformat(args.data_date)
        except ValueError:
            pass

    activities = extract_activities(main_root, year_bounds, section_boundaries, note_ids)

    # Detection report
    long_text = [{'id': a['shape_id'], 'text': a['text'], 'chars': len(a['text'])}
                 for a in activities if len(a['text']) > 60]

    # Build activity y-range summary so Claude can show the user section groups
    section_summary = {}
    for a in activities:
        sec = a['section']
        if sec not in section_summary:
            section_summary[sec] = {'count': 0, 'examples': [], 'py_min': 999, 'py_max': 0}
        section_summary[sec]['count'] += 1
        section_summary[sec]['py_min'] = min(section_summary[sec]['py_min'], a['py'])
        section_summary[sec]['py_max'] = max(section_summary[sec]['py_max'], a['py'])
        if len(section_summary[sec]['examples']) < 3:
            section_summary[sec]['examples'].append(a['text'][:60])

    report = {
        'vsdx_file':         os.path.basename(vsdx_path),
        'year_range':        f"{min(year_bounds)} – {max(year_bounds)}",
        'year_bounds':       {str(k): list(v) for k, v in year_bounds.items()},
        'sections_detected': [s[2] for s in section_boundaries],
        'divider_y_values':  divider_ys,
        'section_summary':   section_summary,
        'activity_count':    len(activities),
        'data_date_guess':   data_date.isoformat() if data_date else None,
        'long_text_shapes':  long_text,
    }
    with open(os.path.join(out_dir, 'detection_report.json'), 'w') as f:
        json.dump(report, f, indent=2)

    if args.detect_only:
        print(json.dumps(report, indent=2))
        return

    # ── Full extraction ──
    relationships = extract_relationships(main_root, activities)

    sep_wbs = '|' if '|' in args.wbs_codes else ','
    wbs_codes = [w.strip() for w in args.wbs_codes.split(sep_wbs) if w.strip()]
    sec_to_wbs = {}
    for i, sb in enumerate(section_boundaries):
        code = wbs_codes[i] if i < len(wbs_codes) else sb[2]
        sec_to_wbs[sb[2]] = code

    for a in activities:
        a['wbs_code'] = sec_to_wbs.get(a['section'], a['section'])

    for idx, a in enumerate(activities, 1):
        a['activity_id'] = f'A{idx:04d}'

    sid_to_aid = {a['shape_id']: a['activity_id'] for a in activities}
    final_rels = []
    for r in relationships:
        p_aid = sid_to_aid.get(r['pred_id'])
        s_aid = sid_to_aid.get(r['succ_id'])
        if p_aid and s_aid:
            final_rels.append({
                'pred_activity_id': p_aid,
                'succ_activity_id': s_aid,
                'rel_type':  r['rel_type'],
                'lag_hours': r['lag_hours'],
                'source':    r['source'],
            })

    with open(os.path.join(out_dir, 'activities.json'), 'w') as f:
        json.dump({'project_num': args.project_num,
                   'data_date':   data_date.isoformat() if data_date else '',
                   'year_bounds': {str(k): list(v) for k, v in year_bounds.items()},
                   'section_names': [s[2] for s in section_boundaries],
                   'wbs_map':     {s[2]: sec_to_wbs.get(s[2], '') for s in section_boundaries},
                   'activities':  activities}, f, indent=2)

    with open(os.path.join(out_dir, 'relationships.json'), 'w') as f:
        json.dump({'relationships': final_rels}, f, indent=2)

    print(f'Extracted {len(activities)} activities, {len(final_rels)} relationships')
    print(f'Outputs written to: {out_dir}')


if __name__ == '__main__':
    main()
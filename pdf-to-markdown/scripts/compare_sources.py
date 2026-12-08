#!/usr/bin/env python3
"""Compare the values that matter between two independent readings of the same pages.

Takes the PDF's embedded text (WORK_DIR/layout.txt, often an older OCR layer) and the new OCR
(WORK_DIR/ocr/page-NNN.txt) and lists, page by page, the clause labels, dollar amounts,
percentages, dates and parenthesized numbers that appear in one reading but not the other.
Two OCR engines rarely make the same mistake, so each disagreement is a place to look at the
page image. Neither source is assumed right: resolve every item against the image.

  python3 compare_sources.py WORK_DIR [--furniture REGEX ...] [--pages 2-37,41-124]
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

LABEL = re.compile(r"^\s*(?:§\s*)?(\d{1,2}(?:\s?\.\s?\d{1,3}){1,4})\b")
VALUE = re.compile(
    r"\$\s?[\d,]+(?:\.\d\d)?"            # amounts
    r"|\d+(?:\.\d+)?\s?%"                # percentages
    r"|\b\d{1,2}/\d{1,2}/\d{2,4}\b"      # dates
    r"|\(\d{1,4}\)"                      # "(30)" days, "(5)" years
    r"|\b\d{1,3}(?:,\d{3})+\b"           # large numbers
)


def values(text: str, furniture: list[re.Pattern]) -> Counter:
    found: Counter = Counter()
    for line in text.splitlines():
        if any(rx.search(line) for rx in furniture):
            continue
        match = LABEL.match(line)
        if match:
            found["label " + re.sub(r"\s", "", match.group(1))] += 1
        for value in VALUE.findall(line):
            found[re.sub(r"\s", "", value)] += 1
    return found


def page_set(spec: str | None, total: int) -> list[int]:
    if not spec:
        return list(range(1, total + 1))
    pages: list[int] = []
    for part in spec.split(","):
        first, _, last = part.partition("-")
        pages.extend(range(int(first), int(last or first) + 1))
    return pages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--ocr-dir", type=Path, help="Default: WORK_DIR/ocr")
    parser.add_argument("--furniture", action="append", default=[], help="Regex for lines to ignore (footers etc.)")
    parser.add_argument("--pages", help="Pages to compare, e.g. 2-37,41-124 (skip hand-transcribed pages)")
    args = parser.parse_args()

    ocr_dir = args.ocr_dir or args.work_dir / "ocr"
    native_pages = (args.work_dir / "layout.txt").read_text(encoding="utf-8", errors="replace").split("\f")
    furniture = [re.compile(p, re.I) for p in args.furniture]
    report = []
    for page in page_set(args.pages, len(native_pages)):
        ocr_files = sorted(ocr_dir.glob(f"*-{page:0{3}d}.txt")) or sorted(ocr_dir.glob(f"*-{page}.txt"))
        if not ocr_files or page > len(native_pages):
            continue
        native = values(native_pages[page - 1], furniture)
        ocr = values(ocr_files[0].read_text(encoding="utf-8"), furniture)
        only_native, only_ocr = sorted((native - ocr).elements()), sorted((ocr - native).elements())
        if only_native or only_ocr:
            report.append({"page": page, "only_in_native_text": only_native, "only_in_ocr": only_ocr})
    out = args.work_dir / "source-disagreements.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in report:
        print(f"p.{item['page']}: native {item['only_in_native_text']}  ocr {item['only_in_ocr']}")
    print(f"{len(report)} pages with disagreements -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Render PDF pages to PNG at a fixed resolution, named by original page number.

  python3 render_pages.py INPUT.pdf --out-dir WORK_DIR/ocr-images --dpi 240 --pages 1-20

Uses Poppler if installed, otherwise pypdfium2. Render in batches (e.g. 20 pages) on hosted
sandboxes, where a single long-running command can time out.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_backend import backend_name, page_count, render_pages  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--dpi", type=int, default=240)
    parser.add_argument("--pages", help="Range such as 5-12; default is every page")
    parser.add_argument("--prefix", default="page")
    args = parser.parse_args()

    total = page_count(args.pdf)
    first, last = 1, total
    if args.pages:
        start, _, end = args.pages.partition("-")
        first, last = int(start), int(end or start)
    paths = render_pages(args.pdf, args.out_dir, args.dpi, first, last, args.prefix)
    print(f"Rendered {len(paths)} page(s) at {args.dpi} DPI with {backend_name()} -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

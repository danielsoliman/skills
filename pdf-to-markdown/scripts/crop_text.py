#!/usr/bin/env python3
"""Crop the region of a page image around OCR'd text, so it can be inspected at zoom.

Finds TEXT in a tesseract TSV (case-insensitive, matched across consecutive words) and
saves a padded, optionally enlarged crop of the same-named page image. Use this instead of
estimating pixel coordinates by eye, which is unreliable.

  python3 crop_text.py WORK_DIR/ocr/page-026.tsv WORK_DIR/ocr-images/page-026.png "Date:" \
      --out WORK_DIR/zoom/p26-date.png --pad 120 --scale 2
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from PIL import Image


def words(tsv: Path) -> list[tuple[str, tuple[int, int, int, int]]]:
    out = []
    with tsv.open(encoding="utf-8", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
            text = (row.get("text") or "").strip()
            if row.get("level") == "5" and text:
                left, top = int(row["left"]), int(row["top"])
                out.append((text, (left, top, left + int(row["width"]), top + int(row["height"]))))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tsv", type=Path)
    parser.add_argument("image", type=Path)
    parser.add_argument("text", help="Text to locate; spaces separate consecutive words")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pad", type=int, default=100, help="Padding in pixels around the match")
    parser.add_argument("--full-width", action="store_true", help="Keep the full page width (whole lines)")
    parser.add_argument("--scale", type=float, default=1.0, help="Enlarge the crop, e.g. 2 for small print")
    parser.add_argument("--occurrence", type=int, default=1)
    args = parser.parse_args()

    target = args.text.lower().split()
    found = words(args.tsv)
    hits = []
    for index in range(len(found) - len(target) + 1):
        window = found[index:index + len(target)]
        if all(t in w[0].lower() for t, w in zip(target, window)):
            hits.append(window)
    if len(hits) < args.occurrence:
        print(f"'{args.text}' found {len(hits)} time(s) in {args.tsv.name}", file=sys.stderr)
        return 1
    boxes = [box for _, box in hits[args.occurrence - 1]]
    image = Image.open(args.image)
    left = 0 if args.full_width else max(0, min(b[0] for b in boxes) - args.pad)
    right = image.width if args.full_width else min(image.width, max(b[2] for b in boxes) + args.pad)
    top = max(0, min(b[1] for b in boxes) - args.pad)
    bottom = min(image.height, max(b[3] for b in boxes) + args.pad)
    crop = image.crop((left, top, right, bottom))
    if args.scale != 1:
        crop = crop.resize((int(crop.width * args.scale), int(crop.height * args.scale)), Image.LANCZOS)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    crop.save(args.out)
    print(f"{args.out} ({len(hits)} match(es); box {left},{top},{right},{bottom})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

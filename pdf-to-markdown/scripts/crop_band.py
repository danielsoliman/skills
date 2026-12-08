#!/usr/bin/env python3
"""Crop a horizontal band of a page image, by fraction of page height, and optionally enlarge it.

For pages without OCR word boxes (visual transcription), where crop_text.py can't locate text.
Reading a page as two or three bands keeps small print legible; a whole page at full resolution
is downscaled when viewed.

  python3 crop_band.py WORK_DIR/ocr-images/page-003.png --top 0.35 --bottom 0.55 --out WORK_DIR/zoom/p3-sig.png
  python3 crop_band.py WORK_DIR/ocr-images/page-003.png --bands 2 --out-dir WORK_DIR/zoom   # halves
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("--top", type=float, help="Top edge as a fraction of page height (0-1)")
    parser.add_argument("--bottom", type=float, help="Bottom edge as a fraction of page height (0-1)")
    parser.add_argument("--left", type=float, default=0.0)
    parser.add_argument("--right", type=float, default=1.0)
    parser.add_argument("--bands", type=int, help="Split the whole page into N equal bands with a small overlap")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--out", type=Path, help="Output file for a single band")
    parser.add_argument("--out-dir", type=Path, help="Output folder for --bands")
    args = parser.parse_args()

    image = Image.open(args.image)
    width, height = image.size
    if args.bands:
        boxes = []
        step = 1 / args.bands
        for n in range(args.bands):
            boxes.append((max(0.0, n * step - 0.02), min(1.0, (n + 1) * step + 0.02)))
        out_dir = args.out_dir or args.image.parent
        targets = [out_dir / f"{args.image.stem}-band{n + 1}.png" for n in range(args.bands)]
    else:
        if args.top is None or args.bottom is None or args.out is None:
            parser.error("give --top, --bottom and --out, or --bands")
        boxes, targets = [(args.top, args.bottom)], [args.out]
    for (top, bottom), target in zip(boxes, targets):
        crop = image.crop((int(width * args.left), int(height * top), int(width * args.right), int(height * bottom)))
        if args.scale != 1:
            crop = crop.resize((int(crop.width * args.scale), int(crop.height * args.scale)), Image.LANCZOS)
        target.parent.mkdir(parents=True, exist_ok=True)
        crop.save(target)
        print(f"{target} ({top:.2f}-{bottom:.2f} of page height)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

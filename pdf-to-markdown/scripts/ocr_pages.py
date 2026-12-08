#!/usr/bin/env python3
"""OCR rendered page images with the tesseract CLI and record a reproducible manifest.

For each PNG this writes PAGE.tsv (word boxes and confidences) and PAGE.txt (words
regrouped into lines), then manifest.json with engine version, settings, image hashes,
and per-page low-confidence words so review can go straight to the risky spots.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path, help="Page PNGs, e.g. WORK_DIR/ocr-images/page-*.png")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--lang", default="eng")
    parser.add_argument("--dpi", type=int, default=240, help="DPI the images were rendered at")
    parser.add_argument("--psm", type=int, default=3, help="Page segmentation mode (3 full page, 6 single block)")
    parser.add_argument("--low-confidence", type=float, default=70.0)
    parser.add_argument("--max-flags", type=int, default=40, help="Low-confidence words listed per page")
    return parser.parse_args()


def read_words(tsv_path: Path) -> list[dict]:
    words = []
    with tsv_path.open(encoding="utf-8", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
            text = (row.get("text") or "").strip()
            if row.get("level") != "5" or not text:
                continue
            words.append(
                {
                    "text": text,
                    "conf": float(row["conf"]),
                    "line": (int(row["block_num"]), int(row["par_num"]), int(row["line_num"])),
                    "box": [int(row["left"]), int(row["top"]), int(row["width"]), int(row["height"])],
                }
            )
    return words


def words_to_text(words: list[dict]) -> str:
    """Rebuild lines in tesseract's reading order, with a blank line between paragraphs."""
    lines: dict[tuple, list[str]] = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word["text"])
    out: list[str] = []
    previous_paragraph = None
    for key, parts in sorted(lines.items()):
        paragraph = key[:2]
        if previous_paragraph is not None and paragraph != previous_paragraph:
            out.append("")
        out.append(" ".join(parts))
        previous_paragraph = paragraph
    return "\n".join(out) + "\n"


def noise_lines(words: list[dict]) -> list[str]:
    """Short lines (<= 3 words) where no word reaches 60% confidence: specks, faint stamps,
    initials. Dot-leader TOC lines are exempt because leaders depress confidence. Confirm each
    against the image before dropping it."""
    lines: dict[tuple, list[dict]] = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word)
    noisy = []
    for line in lines.values():
        text = " ".join(w["text"] for w in line)
        if len(line) <= 3 and max(w["conf"] for w in line) < 60 and "..." not in text:
            noisy.append(text)
    return noisy


def rebuild_text(out_dir: Path) -> int:
    """Regenerate PAGE.txt files from saved TSVs without re-running OCR."""
    tsvs = sorted(out_dir.glob("*.tsv"))
    for tsv in tsvs:
        tsv.with_suffix(".txt").write_text(words_to_text(read_words(tsv)), encoding="utf-8")
    print(f"Rebuilt {len(tsvs)} text files in {out_dir}")
    return 0 if tsvs else 1


def main() -> int:
    if "--rebuild-text" in sys.argv:
        parser = argparse.ArgumentParser(description="Rebuild .txt files from saved OCR TSVs")
        parser.add_argument("--rebuild-text", action="store_true")
        parser.add_argument("--out-dir", required=True, type=Path)
        return rebuild_text(parser.parse_args().out_dir.resolve())
    args = parse_args()
    if shutil.which("tesseract") is None:
        print("tesseract not found. If you can install packages: brew install tesseract (macOS) or apt-get install tesseract-ocr. Otherwise transcribe the pages from their images (Route B in references/ocr-and-layout.md).", file=sys.stderr)
        return 2
    images = sorted(path.resolve() for path in args.images)
    if any(path.suffix.lower() != ".png" or not path.is_file() for path in images):
        print("All inputs must be existing .png files", file=sys.stderr)
        return 2
    if len({path.stem for path in images}) != len(images):
        print("Page images need unique file names", file=sys.stderr)
        return 2

    version = subprocess.run(["tesseract", "--version"], capture_output=True, text=True).stdout.splitlines()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for image in images:
        base = out_dir / image.stem
        subprocess.run(
            [
                "tesseract", str(image), str(base),
                "-l", args.lang, "--oem", "1", "--psm", str(args.psm), "--dpi", str(args.dpi), "tsv",
            ],
            check=True,
            capture_output=True,
        )
        tsv_path = base.with_suffix(".tsv")
        words = read_words(tsv_path)
        base.with_suffix(".txt").write_text(words_to_text(words), encoding="utf-8")
        confidences = [word["conf"] for word in words if word["conf"] >= 0]
        low = sorted((w for w in words if 0 <= w["conf"] < args.low_confidence), key=lambda w: w["conf"])
        pages.append(
            {
                "image": image.name,
                "image_sha256": sha256(image),
                "tsv": tsv_path.name,
                "text": base.with_suffix(".txt").name,
                "words": len(words),
                "mean_confidence": round(sum(confidences) / len(confidences), 1) if confidences else None,
                "low_confidence_words": [
                    {"text": w["text"], "conf": w["conf"], "box": w["box"]} for w in low[: args.max_flags]
                ],
                "low_confidence_total": len(low),
                "likely_noise_lines": noise_lines(words),
            }
        )

    # Merge with earlier runs (batches, or pages redone with another --psm) so the manifest keeps
    # every page's hash, confidence flags and the settings that produced it.
    run_settings = {
        "engine": "tesseract",
        "version": version[0] if version else "unknown",
        "language": args.lang,
        "oem": 1,
        "psm": args.psm,
        "dpi": args.dpi,
        "low_confidence_threshold": args.low_confidence,
    }
    merged: dict[str, dict] = {}
    manifest_path = out_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            previous = {}
        legacy = previous.get("settings", {})  # older manifests kept settings only at the top level
        for entry in previous.get("pages", []):
            entry.setdefault("settings", legacy)
            merged[entry["image"]] = entry
    for page in pages:
        page["settings"] = run_settings
        merged[page["image"]] = page
    manifest = {"pages": [merged[name] for name in sorted(merged)]}
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for page in pages:
        print(f"{page['image']}: {page['words']} words, mean conf {page['mean_confidence']}, "
              f"{page['low_confidence_total']} below {args.low_confidence}")
    print(f"Manifest: {manifest_path} ({len(manifest['pages'])} pages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

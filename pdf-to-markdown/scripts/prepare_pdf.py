#!/usr/bin/env python3
"""Prepare deterministic PDF extraction, edge cleanup, and page renders."""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_backend import backend_name, extract_text, metadata, page_count, render_pages, scanned_pages  # noqa: E402


def normalized(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


# Headings like "ARTICLE 3" or "Section 12" must never collapse to a shared key,
# or a heading that sits near the top of every page is mistaken for a running header.
STRUCTURAL_PREFIX = re.compile(
    r"^(?:article|section|part|chapter|division|title|exhibit|schedule|appendix|"
    r"annex|attachment|addendum|rider|clause|item|step|phase|volume|book)\b",
    re.I,
)


def edge_key(line: str) -> str:
    text = normalized(line)
    if re.fullmatch(r"(?:\d+|[ivxlcdm]+)", text, flags=re.I):
        return "<PAGE_NUMBER>"
    match = re.match(r"^(.+?)\s+((?:\d{1,3})|(?:[ivxlcdm]+))$", text, flags=re.I)
    if match and not (match.group(2).isdigit() and len(match.group(2)) == 4):
        prefix = match.group(1)
        if STRUCTURAL_PREFIX.match(prefix) and len(prefix.split()) <= 3:
            return text
        return prefix
    return text


CONFUSABLE = str.maketrans({"l": "1", "i": "1", "!": "1", "|": "1", "o": "0"})


def fuzzy_form(text: str) -> str:
    """Spelling-insensitive form of an edge line: OCR spells the same footer differently on every
    page ("Docusign Envelope ID", "Docusign Envetope !D"), so compare letters and digits only,
    with common OCR confusions folded together, and digits dropped (page numbers, dates)."""
    folded = re.sub(r"[^a-z0-9]", "", text.lower()).translate(CONFUSABLE)
    letters = re.sub(r"\d", "", folded)
    return letters if len(letters) >= 5 else folded


class EdgeClusters:
    """Assign edge lines to clusters of near-identical text (similarity >= ratio).

    Candidates are found through a 4-gram index, so each line is compared in full only with the
    few earlier lines that share most of its fragments; this keeps long documents fast."""

    def __init__(self, ratio: float) -> None:
        self.ratio = ratio
        self.reps: list[tuple[str, str]] = []  # (fuzzy form, display text)
        self.index: dict[str, list[int]] = {}
        self.cache: dict[str, str] = {}

    @staticmethod
    def grams(form: str) -> set[str]:
        return {form[i:i + 4] for i in range(max(1, len(form) - 3))}

    def key(self, line: str) -> str:
        exact = edge_key(line)
        if exact == "<PAGE_NUMBER>" or self.ratio >= 1:
            return exact
        form = fuzzy_form(exact)
        if len(form) < 5 or STRUCTURAL_PREFIX.match(normalized(line)):
            return exact
        if form in self.cache:
            return self.cache[form]
        grams = self.grams(form)
        shared: Counter[int] = Counter()
        for gram in grams:
            for rep_id in self.index.get(gram, ()):
                shared[rep_id] += 1
        for rep_id, count in shared.most_common(5):
            if count < 0.5 * len(grams):
                break
            rep_form, rep_text = self.reps[rep_id]
            # Lengths must be close: OCR misspells a footer, it doesn't add words. This keeps a
            # cover title ("GENERAL CONDITIONS") out of a footer's cluster ("MHS General Conditions").
            if abs(len(rep_form) - len(form)) > max(2, len(form) // 10):
                continue
            if difflib.SequenceMatcher(None, rep_form, form, autojunk=False).ratio() >= self.ratio:
                self.cache[form] = rep_text
                return rep_text
        rep_id = len(self.reps)
        self.reps.append((form, exact))
        for gram in grams:
            self.index.setdefault(gram, []).append(rep_id)
        self.cache[form] = exact
        return exact


def edge_indexes(lines: list[str], width: int) -> tuple[set[int], set[int]]:
    nonempty = [i for i, line in enumerate(lines) if normalized(line)]
    return set(nonempty[:width]), set(nonempty[-width:])


def repeated_candidates(
    pages: list[list[str]], width: int, minimum: int, ratio: float, clusters: "EdgeClusters"
) -> tuple[Counter[str], Counter[str], int]:
    top: Counter[str] = Counter()
    bottom: Counter[str] = Counter()
    for lines in pages:
        top_indexes, bottom_indexes = edge_indexes(lines, width)
        top.update({clusters.key(lines[i]) for i in top_indexes})
        bottom.update({clusters.key(lines[i]) for i in bottom_indexes})
    threshold = max(minimum, math.ceil(len(pages) * ratio))
    return top, bottom, threshold


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_pdf", type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--edge-lines", type=int, default=6)
    parser.add_argument("--min-repeats", type=int, default=3)
    parser.add_argument("--repeat-ratio", type=float, default=0.25)
    parser.add_argument("--render-dpi", type=int, default=110)
    parser.add_argument("--skip-render", action="store_true")
    parser.add_argument("--keep-page-numbers", action="store_true")
    parser.add_argument("--keep-line", action="append", default=[])
    parser.add_argument(
        "--fuzzy-ratio", type=float, default=0.85,
        help="Similarity at which differently-spelled edge lines count as the same furniture (1 = exact only)",
    )
    parser.add_argument("--exclude-edge-regex", action="append", default=[])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.input_pdf.is_file():
        print(f"Input PDF not found: {args.input_pdf}", file=sys.stderr)
        return 2
    if args.edge_lines < 1 or args.min_repeats < 2 or not 0 < args.repeat_ratio <= 1:
        print("Invalid edge detection settings", file=sys.stderr)
        return 2

    work_dir = args.work_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    layout_path = work_dir / "layout.txt"
    raw_path = work_dir / "raw.txt"
    cleaned_path = work_dir / "cleaned_layout.txt"
    report_path = work_dir / "extraction_report.json"

    try:
        page_texts = extract_text(args.input_pdf, layout=True)
        raw_pages = extract_text(args.input_pdf, layout=False)
        total_pages = page_count(args.input_pdf)
        info = metadata(args.input_pdf)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 2
    layout_path.write_text("\f".join(page_texts) + "\f", encoding="utf-8")
    raw_path.write_text("\f".join(raw_pages) + "\f", encoding="utf-8")
    pages = [page.splitlines() for page in page_texts]
    clusters = EdgeClusters(args.fuzzy_ratio)
    top_counts, bottom_counts, threshold = repeated_candidates(
        pages, args.edge_lines, args.min_repeats, args.repeat_ratio, clusters
    )
    keep = {normalized(value) for value in args.keep_line}
    detected_top = {
        value for value, count in top_counts.items() if count >= threshold and value not in keep
    }
    detected_bottom = {
        value for value, count in bottom_counts.items() if count >= threshold and value not in keep
    }
    edge_regexes = [re.compile(pattern) for pattern in args.exclude_edge_regex]

    cleaned_pages: list[str] = []
    removed: Counter[str] = Counter()
    for lines in pages:
        top_indexes, bottom_indexes = edge_indexes(lines, args.edge_lines)
        kept_lines: list[str] = []
        for index, line in enumerate(lines):
            key = clusters.key(line) if line.strip() else ""
            at_edge = index in top_indexes or index in bottom_indexes
            remove = (
                (index in top_indexes and key in detected_top)
                or (index in bottom_indexes and key in detected_bottom)
                or (
                    index in bottom_indexes
                    and key == "<PAGE_NUMBER>"
                    and not args.keep_page_numbers
                )
                or (at_edge and any(pattern.search(normalized(line)) for pattern in edge_regexes))
            ) and normalized(line) not in keep  # --keep-line always wins, matched on the line itself
            if remove:
                removed[normalized(line)] += 1
            else:
                kept_lines.append(line.rstrip())
        while kept_lines and not kept_lines[-1].strip():
            kept_lines.pop()
        cleaned_pages.append("\n".join(kept_lines))
    cleaned_path.write_text("\f\n".join(cleaned_pages) + "\n", encoding="utf-8")

    # One file per page so Claude (or a subagent) can read only the pages it needs.
    text_dir = work_dir / "page-text"
    text_dir.mkdir(exist_ok=True)
    digits = max(3, len(str(len(cleaned_pages))))
    for number, page in enumerate(cleaned_pages, start=1):
        (text_dir / f"page-{number:0{digits}d}.txt").write_text(page + "\n", encoding="utf-8")
    page_stats = [
        {"page": number, "chars": len(page.strip())}
        for number, page in enumerate(cleaned_pages, start=1)
    ]
    near_empty_pages = [stat["page"] for stat in page_stats if stat["chars"] < 40]

    scans = scanned_pages(args.input_pdf) or []

    rendered_pages = 0
    pages_dir = work_dir / "pages"
    if not args.skip_render:
        rendered_pages = len(render_pages(args.input_pdf, pages_dir, args.render_dpi))

    report = {
        "input_pdf": str(args.input_pdf.resolve()),
        "backend": backend_name(),
        "pages_in_pdf": total_pages,
        "producer": info.get("Producer", ""),
        "creator": info.get("Creator", ""),
        "pages_extracted": len(pages),
        "rendered_pages": rendered_pages,
        "repeat_threshold": threshold,
        "edge_lines_examined": args.edge_lines,
        "detected_repeated_headers": [
            {"text": value, "pages": top_counts[value]} for value in sorted(detected_top)
        ],
        "detected_repeated_footers": [
            {"text": value, "pages": bottom_counts[value]} for value in sorted(detected_bottom)
        ],
        "removed_lines": [
            {"text": value, "occurrences": count} for value, count in sorted(removed.items())
        ],
        "near_empty_pages": near_empty_pages,
        "scanned_pages": scans,
        "text_layer_warning": (
            "Every page is a scanned image, so any text here comes from an OCR layer. Check it against the images, "
            "and expect furniture to survive the exact-match cleanup (see references/ocr-and-layout.md)."
            if scans and len(scans) == len(pages) else
            f"{len(scans)} page(s) are scanned images; their text comes from an OCR layer, so check it against the images."
            if scans else None
        ),
        "page_chars": page_stats,
        "outputs": {
            "layout": str(layout_path),
            "raw": str(raw_path),
            "cleaned_layout": str(cleaned_path),
            "page_text_directory": str(text_dir),
            "pages_directory": str(pages_dir) if not args.skip_render else None,
        },
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # Print a compact summary; the full per-page detail stays in the report file.
    summary = {key: value for key, value in report.items() if key not in ("page_chars", "removed_lines")}
    summary["removed_line_kinds"] = len(removed)
    summary["report"] = str(report_path)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

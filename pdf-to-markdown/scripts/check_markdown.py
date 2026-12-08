#!/usr/bin/env python3
"""Check structural-label retention, token coverage, and forbidden page furniture."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path


TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[’'][A-Za-z0-9]+)?")
ARTICLE_RE = re.compile(
    r"(?m)^[ \t]*(?:[-*+][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?"
    r"(?:ARTICLE|(?i:article)(?=[ \t]+\d+\.))[ \t]+(\d+)\b"
)
CLAUSE_RE = re.compile(
    r"(?m)^[ \t]*(?:[-*+][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?(?:§[ \t]*)?"
    r"(\d+(?:[ \t]*\.[ \t]*\d+)+)(?=[ \t*]|$|\.(?:[ \t*]|$))"
)


def tokens(text: str) -> Counter[str]:
    return Counter(match.group(0).lower().replace("’", "'") for match in TOKEN_RE.finditer(text))


def clauses(text: str) -> set[str]:
    return {re.sub(r"[ \t]+", "", label) for label in CLAUSE_RE.findall(text)}


SEQUENCE_LABEL = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?(?:§[ \t]*)?(\d{1,3}(?:\.\d{1,3}){1,4})\.?(?:\*\*)?[ \t]"
)


def sequence_breaks(markdown: str) -> list[list[str]]:
    """Clause labels that don't follow from the one before (not a first child, next sibling, or
    next sibling of an ancestor). Usually an OCR misread (7.1.8 for 7.1.5); sometimes real (a
    renumbered or deleted article, or a second document restarting at 1.1). Each needs a look."""
    labels = []
    for line in markdown.splitlines():
        match = SEQUENCE_LABEL.match(re.sub(r"<!--.*?-->", "", line))
        if match:
            labels.append(match.group(1))
    breaks = []
    for previous, current in zip(labels, labels[1:]):
        a = tuple(int(x) for x in previous.split("."))
        b = tuple(int(x) for x in current.split("."))
        ok = len(b) == len(a) + 1 and b[:-1] == a and b[-1] == 1
        ok = ok or (len(b) == 2 and b[1] == 1 and b[0] == a[0] + 1)
        for depth in range(1, len(a) + 1):
            if len(b) == depth and b[:-1] == a[: depth - 1] and b[-1] == a[depth - 1] + 1:
                ok = True
        if not ok:
            breaks.append([previous, current])
    return breaks


# ---------- numbered lists: gaps and OCR-damaged labels ----------
LIST_ITEM = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?"
    r"(?:(?P<num>\d{1,2})[.)]|\.(?P<aia>\d{1,2})|\(?(?P<let>[a-z])\)|(?P<letdot>[a-z])\.)"
    r"(?:\*\*)?[ \t]+\S"
)
LIST_RESET = re.compile(r"^[ \t]*(?:#|(?:\*\*)?§|(?:\*\*)?\d{1,2}(?:\.\d{1,3})+\.?(?:\*\*)?[ \t])")
DAMAGED_LABEL = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?(?P<label>-[0-9SIl]|[Il]\.|\.[lIS]|0\.|Ir|[Il]\)|\.\d_+|-\+\d)(?:\*\*)?[ \t]+[A-Z“\"(—]"
)


def list_problems(markdown: str) -> dict[str, list]:
    """Numbered-list items whose number doesn't follow the previous item (5 -> 7 usually means
    an item was lost), and line-initial labels that look like OCR damage ("-1", "I.", "0.")."""
    gaps, damaged = [], []
    previous: dict[str, int] = {}
    for number, line in enumerate(markdown.splitlines(), start=1):
        clean = re.sub(r"<!--.*?-->", "", line)
        bad = DAMAGED_LABEL.match(clean)
        if bad and bad.group("label") in ("l)", "I)") and previous.get("let") == 11:
            bad = None  # a genuine "l)" following "k)"
        if bad:
            damaged.append([number, bad.group("label"), clean.strip()[:70]])
        match = LIST_ITEM.match(clean)
        if not match:
            if LIST_RESET.match(clean):
                previous.clear()
            continue
        if match.group("num"):
            style, value = "num", int(match.group("num"))
        elif match.group("aia"):
            style, value = "aia", int(match.group("aia"))
        else:
            style, value = "let", ord((match.group("let") or match.group("letdot"))) - 96
            if (match.group("letdot") or "") in ("i", "v", "x") and previous.get("let") not in (value - 1,):
                continue  # roman numeral, not a letter label
        last = previous.get(style)
        if last is not None and value not in (last + 1, 1):   # a skip (5 -> 7) or a misread (.8 -> .3)
            label = (lambda v: f"{v}" if style != "let" else chr(v + 96))
            gaps.append([number, f"{label(last)} -> {label(value)}", clean.strip()[:70]])
        previous[style] = value
    return {"gaps": gaps, "damaged_labels": damaged}


# ---------- unfinished output ----------
PLACEHOLDER = re.compile(
    r"\{\{.*?\}\}|\bTODO\b|\bFIXME\b|\bXXX\b|\[\s*(?:INSERT|PLACEHOLDER|TBD)\b[^\]]*\]|lorem ipsum", re.I
)


def placeholders(markdown: str) -> list[list]:
    return [[n, m.group(0)] for n, line in enumerate(markdown.splitlines(), start=1)
            for m in PLACEHOLDER.finditer(line)]


# ---------- likely OCR misspellings ----------
WORD = re.compile(r"[A-Za-z]{2,}")


THIN = set("liftj")
# Real words that look like OCR slips of other words; skipped when no dictionary is available.
COMMON_LOOKALIKES = set("""
into onto unto within without whereas whereby wherein whereof hereby herein hereof hereto thereby therein thereof
thereto forthwith underwriting otherwise however therefore notwithstanding moreover furthermore nevertheless
our ask fine rest rare alter formal identity verity tile tilt lift life file five line lime list lost test text
fact face fade fail fall fell felt fill film find fire firm fit flat flow fold foot fore form fort full later
latter little title total taste tasks liens lien lieu tied tide time tire tone tool cite site sole sore rate rite
""".split())
OCR_CONFUSABLE = {frozenset(pair) for pair in ("li", "lt", "it", "ft", "lf", "fi", "ij", "ce", "rt")}


def ocr_like(word: str, candidate: str) -> bool:
    """Is WORD one high-confidence OCR slip away from CANDIDATE? Used only when no dictionary is
    available, where precision matters more than recall: a swap between letters OCR confuses
    (l/i/t/f/j, c/e, r/t) or a thin letter that vanished ("shal", "personne", "tems"). Ordinary
    words that differ by other letters ("she"/"the", "manage"/"managed") are not flagged."""
    if len(word) < 4 and not (len(word) == 3 and len(candidate) == 4):
        return False
    if len(word) == len(candidate):
        diffs = [(a, b) for a, b in zip(word, candidate) if a != b]
        return len(diffs) == 1 and frozenset(diffs[0]) in OCR_CONFUSABLE
    if len(word) == len(candidate) - 1:
        for i in range(len(candidate)):
            if candidate[:i] + candidate[i + 1:] == word:
                return candidate[i] in THIN
    return False


def likely_misspellings(markdown: str, rare: int = 2, common: int = 5, limit: int = 300) -> list[dict]:
    """Words used at most RARE times that are one edit away from a word used at least COMMON
    times ("shal" -> "shall", "tisk" -> "risk"), or that split into two common words ("Atthe").
    The document is its own dictionary, so domain terms and names are judged against how the
    document spells them. If pyspellchecker is installed, real English words are dropped from the
    list. These are leads to check against the page image, not corrections to apply blindly."""
    body = re.sub(r"<!--.*?-->", " ", markdown, flags=re.S)
    counts = Counter(w.lower() for w in WORD.findall(body))
    frequent = {w for w, c in counts.items() if c >= common}
    try:
        from spellchecker import SpellChecker
        english = SpellChecker()
    except Exception:
        english = None
    letters = "abcdefghijklmnopqrstuvwxyz"
    findings = []
    for word, count in counts.items():
        if len(word) < 3 or (english is not None and word in english):
            continue
        # A misspelling OCR repeats ("shal" x12) is still rare next to the real word ("shall" x900).
        recurring = count > rare
        if recurring:
            near = max((counts[c] for c in frequent if abs(len(c) - len(word)) <= 1), default=0)
            halves = max((min(counts[word[:i]], counts[word[i:]]) for i in range(2, len(word) - 1)
                          if word[:i] in frequent and word[i:] in frequent), default=0)
            if count * 20 > max(near, halves):
                continue
        splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
        edits = {a + b[1:] for a, b in splits if b}
        edits |= {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1}
        edits |= {a + c + b[1:] for a, b in splits if b for c in letters}
        edits |= {a + c + b for a, b in splits for c in letters}
        candidates = sorted((c for c in edits if c in frequent and c != word), key=lambda c: -counts[c])
        if english is None:   # no dictionary: accept only the edits OCR typically makes
            if word in COMMON_LOOKALIKES:
                continue
            candidates = [c for c in candidates if ocr_like(word, c)]
        if recurring:
            candidates = [c for c in candidates if counts[c] >= 20 * count]
        suggestion = candidates[0] if candidates else None
        if suggestion is None:
            for i in range(2, len(word) - 1):
                left, right = word[:i], word[i:]
                if left in frequent and right in frequent and len(right) >= 2 and (
                        not recurring or min(counts[left], counts[right]) >= 20 * count) and (
                        english is not None or min(counts[left], counts[right]) >= 50):
                    suggestion = f"{left} {right}"
                    break
        if suggestion:
            findings.append({"word": word, "count": count, "suggestion": suggestion, "suggestion_count": counts.get(suggestion, 0)})
    findings.sort(key=lambda f: (-f["suggestion_count"], f["word"]))
    return findings[:limit]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("markdown", type=Path)
    parser.add_argument("--reference", type=Path, help="Independently reviewed body text for OCR conversions")
    parser.add_argument("--forbid", action="append", default=[])
    parser.add_argument(
        "--furniture", action="append", default=[],
        help="Regex for reference lines to ignore (footers the edge cleanup missed); repeatable",
    )
    parser.add_argument("--minimum-token-coverage", type=float, default=0.97)
    parser.add_argument(
        "--ignore-label",
        action="append",
        default=[],
        help="Article number or clause label confirmed to be page furniture (e.g. a running header), repeatable",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source_path = args.reference if args.reference is not None else args.work_dir / "cleaned_layout.txt"
    if not source_path.is_file() or not args.markdown.is_file():
        print(f"Expected reference text at {source_path} and Markdown at {args.markdown}", file=sys.stderr)
        return 2
    if not 0 <= args.minimum_token_coverage <= 1:
        print("Token coverage must be between 0 and 1", file=sys.stderr)
        return 2

    source = source_path.read_text(encoding="utf-8", errors="replace")
    if args.furniture:
        furniture = [re.compile(pattern, re.I) for pattern in args.furniture]
        source = "\n".join(l for l in source.splitlines() if not any(rx.search(l) for rx in furniture))
    markdown = args.markdown.read_text(encoding="utf-8", errors="replace")
    source_tokens = tokens(source)
    markdown_tokens = tokens(markdown)
    missing_tokens = source_tokens - markdown_tokens
    source_total = sum(source_tokens.values())
    coverage = 1.0 if not source_total else 1 - (sum(missing_tokens.values()) / source_total)

    source_articles = set(ARTICLE_RE.findall(source))
    markdown_articles = set(ARTICLE_RE.findall(markdown))
    source_clauses = clauses(source)
    markdown_clauses = clauses(markdown)
    missing_articles = sorted(source_articles - markdown_articles, key=int)
    missing_clauses = sorted(
        source_clauses - markdown_clauses,
        key=lambda value: tuple(int(part) for part in value.split(".")),
    )
    forbidden_hits = [value for value in args.forbid if value and value in markdown]

    # Coverage is measured against cleaned text, which cannot reveal content the cleanup
    # itself removed. Compare structural labels with the uncleaned extraction as well.
    ignored = {re.sub(r"[ \t]+", "", value) for value in args.ignore_label}
    missing_articles = [value for value in missing_articles if value not in ignored]
    missing_clauses = [value for value in missing_clauses if value not in ignored]
    removed_by_cleanup_articles: list[str] = []
    removed_by_cleanup_clauses: list[str] = []
    layout_path = args.work_dir / "layout.txt"
    if layout_path.is_file():
        layout = layout_path.read_text(encoding="utf-8", errors="replace")
        removed_by_cleanup_articles = sorted(
            set(ARTICLE_RE.findall(layout)) - markdown_articles - source_articles - ignored, key=int
        )
        removed_by_cleanup_clauses = sorted(
            clauses(layout) - markdown_clauses - source_clauses - ignored,
            key=lambda value: tuple(int(part) for part in value.split(".")),
        )

    lists = list_problems(markdown)
    spelling = likely_misspellings(markdown)
    unfinished = placeholders(markdown)
    report = {
        "reference": str(source_path),
        "token_coverage": round(coverage, 6),
        "minimum_token_coverage": args.minimum_token_coverage,
        "missing_token_count": sum(missing_tokens.values()),
        "most_common_missing_tokens": missing_tokens.most_common(30),
        "missing_article_labels": missing_articles,
        "missing_clause_labels": missing_clauses,
        "labels_removed_by_cleanup": {
            "articles": removed_by_cleanup_articles,
            "clauses": removed_by_cleanup_clauses,
        },
        "forbidden_text_found": forbidden_hits,
        "label_sequence_breaks (review, not a failure)": sequence_breaks(markdown),
        "list_gaps (review, not a failure)": lists["gaps"],
        "damaged_list_labels (review, not a failure)": lists["damaged_labels"],
        "likely_misspellings (review, not a failure)": spelling,
        "placeholders_found": unfinished,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    failed = bool(
        coverage < args.minimum_token_coverage
        or missing_articles
        or missing_clauses
        or removed_by_cleanup_articles
        or removed_by_cleanup_clauses
        or forbidden_hits
        or unfinished
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

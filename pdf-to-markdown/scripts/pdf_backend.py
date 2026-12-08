#!/usr/bin/env python3
"""PDF text extraction and page rendering that work with or without Poppler.

Uses Poppler's command-line tools (pdftotext, pdftoppm, pdfinfo) when they're on PATH, and
falls back to the Python libraries pdfplumber, pypdfium2 and pypdf otherwise. The fallback
matters on hosted sandboxes, where system packages may be missing but these libraries are
usually preinstalled (or installable with pip).

Run directly to see which backend this environment will use:

  python3 pdf_backend.py
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

POPPLER = all(shutil.which(tool) for tool in ("pdfinfo", "pdftotext", "pdftoppm"))


def backend_name() -> str:
    return "poppler" if POPPLER else "python (pdfplumber + pypdfium2)"


def _missing(package: str) -> RuntimeError:
    return RuntimeError(
        f"Neither Poppler nor the Python package '{package}' is available. "
        f"Install one: pip install {package}  (or brew install poppler / apt-get install poppler-utils)"
    )


def page_count(pdf: Path) -> int:
    if POPPLER:
        info = subprocess.run(["pdfinfo", str(pdf)], check=True, text=True, capture_output=True).stdout
        for line in info.splitlines():
            if line.startswith("Pages:"):
                return int(line.split(":", 1)[1])
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise _missing("pypdf") from error
    return len(PdfReader(str(pdf)).pages)


def metadata(pdf: Path) -> dict[str, str]:
    """Producer/Creator and similar, to spot scans that already carry an OCR text layer."""
    if POPPLER:
        info = subprocess.run(["pdfinfo", str(pdf)], check=True, text=True, capture_output=True).stdout
        return {k.strip(): v.strip() for k, _, v in (l.partition(":") for l in info.splitlines()) if v}
    try:
        from pypdf import PdfReader
        meta = PdfReader(str(pdf)).metadata or {}
        return {str(k).lstrip("/"): str(v) for k, v in meta.items()}
    except Exception:
        return {}


def extract_text(pdf: Path, layout: bool) -> list[str]:
    """One string per page. layout=True keeps columns and indentation; False gives reading order."""
    if POPPLER:
        mode = "-layout" if layout else "-raw"
        text = subprocess.run(
            ["pdftotext", mode, str(pdf), "-"], check=True, text=True, capture_output=True
        ).stdout
        pages = text.split("\f")
        if pages and pages[-1] == "":
            pages.pop()
        return pages
    try:
        import pdfplumber
    except ImportError as error:
        raise _missing("pdfplumber") from error
    with pdfplumber.open(str(pdf)) as document:
        return [(page.extract_text(layout=layout) or "") for page in document.pages]


def scanned_pages(pdf: Path, threshold: float = 0.6) -> list[int] | None:
    """Pages where one image covers most of the page: scans, even when an OCR text layer sits on
    top (near_empty_pages misses those, because the layer has text). None if pdfplumber is missing."""
    try:
        import pdfplumber
    except ImportError:
        return None
    pages: list[int] = []
    with pdfplumber.open(str(pdf)) as document:
        for number, page in enumerate(document.pages, start=1):
            area = float(page.width * page.height) or 1.0
            largest = max(
                ((float(i["x1"]) - float(i["x0"])) * (float(i["bottom"]) - float(i["top"])) for i in page.images),
                default=0.0,
            )
            if largest / area >= threshold:
                pages.append(number)
    return pages


def render_pages(pdf: Path, out_dir: Path, dpi: int, first: int | None = None, last: int | None = None,
                 prefix: str = "page") -> list[Path]:
    """Render pages to PNG as OUT_DIR/PREFIX-NNN.png, numbered by their page in the original PDF."""
    out_dir.mkdir(parents=True, exist_ok=True)
    total = page_count(pdf)
    first, last = first or 1, min(last or total, total)
    digits = max(3, len(str(total)))
    if POPPLER:
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), "-f", str(first), "-l", str(last), str(pdf), str(out_dir / prefix)],
            check=True, capture_output=True,
        )
        # pdftoppm pads to the page count's width; normalize to the common width.
        for path in out_dir.glob(f"{prefix}-*.png"):
            number = int(path.stem.rsplit("-", 1)[1])
            target = out_dir / f"{prefix}-{number:0{digits}d}.png"
            if path != target:
                path.replace(target)
    else:
        try:
            import pypdfium2 as pdfium
        except ImportError as error:
            raise _missing("pypdfium2") from error
        document = pdfium.PdfDocument(str(pdf))
        try:
            for number in range(first, last + 1):
                image = document[number - 1].render(scale=dpi / 72).to_pil()
                image.save(out_dir / f"{prefix}-{number:0{digits}d}.png")
        finally:
            document.close()
    return [out_dir / f"{prefix}-{n:0{digits}d}.png" for n in range(first, last + 1)]


if __name__ == "__main__":
    print(f"PDF backend: {backend_name()}")
    print(f"tesseract CLI: {'yes' if shutil.which('tesseract') else 'no (use visual transcription for scanned pages)'}")

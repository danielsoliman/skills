# OCR and page layout

Use this when a page's embedded text is missing, garbled, or disagrees with the page image.

## Choose a source for each page

Decide page by page. If only a few pages are bad, fix those and keep reliable native text everywhere else. Record the chosen source for each page in `WORK_DIR/page-sources.md` (native, tesseract, or visual), because the delivery note and any later rebuild depend on it.

There are two OCR routes. Both use rendered images, and both end with a visual check.

| Situation | Route |
|---|---|
| `tesseract` is installed, more than about 5 pages need OCR | Tesseract, then a visual check of flagged words (run in batches of about 20 pages on hosted sandboxes) |
| `tesseract` unavailable, or 5 or fewer pages | Claude transcribes from the page image |
| Handwriting, stamps, poor scans, checkboxes | Claude transcribes from a zoomed crop, whatever the route |

Tesseract is repeatable and cheap per page but misreads degraded text. Claude's visual reading handles messy pages better but isn't repeatable run to run, so its readings need recording (see the last section).

## Render the pages

Render only the selected pages at a fixed resolution, keeping the original PDF page numbers in the file names. Start at 240 DPI. Try 300 on one representative page if the print is small or heavily compressed, and use it only where it helps.

```bash
python3 scripts/render_pages.py INPUT.pdf --out-dir WORK_DIR/ocr-images --dpi 240 --pages FIRST-LAST
```

## Route A: tesseract

```bash
python3 scripts/ocr_pages.py WORK_DIR/ocr-images/page-*.png \
  --out-dir WORK_DIR/ocr --lang eng --dpi 240
```

For each page this writes a `.tsv` with word boxes and confidences, a `.txt` with lines in reading order and a blank line between paragraphs, and `manifest.json` with each page's tesseract version and settings, image hashes, up to 40 low-confidence words per page, and `likely_noise_lines` (short lines with no confident word: specks, faint stamps, initials). If you change how text is assembled, run `ocr_pages.py --rebuild-text --out-dir WORK_DIR/ocr` to regenerate the `.txt` files from the saved TSVs without re-running OCR.

**Page segmentation.** `--psm 3` (the default) segments the full page and suits most body text. It splits hanging-indent lists, reading the `a)` `b)` `c)` label column as a separate block and stacking the labels above the text. If a page's `.txt` has several labels on lines of their own, re-OCR that page with `--psm 6` (one uniform block), which reads each line straight across. Don't use `--psm 6` for pages with real side-by-side columns or sidebars. Record which pages used which mode in `page-sources.md`.

Then open each OCR'd page image alongside its `.txt`. Go straight to the `low_confidence_words` from the manifest, then check section labels, dates, names, amounts, units and footnotes. A confidence score tells you where to look first; it doesn't prove a reading is right. Tesseract misreads section numbers with high confidence (`7.1.8` for `7.1.5`, `8.114.18` for `8.11.18`, `{1.38` for `11.38`), so the cross-checks below matter more than confidence.

To look closely at a spot, crop it by its OCR word boxes rather than estimating pixel coordinates by eye, which reliably misses:

```bash
python3 scripts/crop_text.py WORK_DIR/ocr/page-026.tsv WORK_DIR/ocr-images/page-026.png "Date:" \
  --out WORK_DIR/zoom/p26-date.png --pad 80 --scale 2
```

When checking several spots, paste the crops into one contact sheet with PIL and read that single image.

## Route B: Claude reads the image

Render the page at 240 DPI (`scripts/render_pages.py`) and read it in two or three bands (`scripts/crop_band.py IMAGE --bands 2`). A whole page at 240 DPI is downscaled when viewed, and the 110 DPI previews in `pages/` are too small for footers and handwriting. If the PDF has a text layer, use it as a draft and correct it against the image; it saves typing, but every word still comes from the image. Transcribe in reading order, exactly as printed, typos included. Where a character or word can't be read with confidence, write `[illegible]` or `[uncertain: best reading]` rather than guessing.

Save each page's transcription to `WORK_DIR/ocr/page-NNN.txt` as **plain text, not Markdown**: no `#`, `**` or table pipes, with one paragraph per line and a blank line between paragraphs. These files are your second reading for `compare_sources.py` and the input to any converter script. Write the Markdown separately.

## Page furniture in OCR text

`prepare_pdf.py` removes furniture from the embedded text only. OCR text needs its own cleanup, and the same footer comes out spelled differently on almost every page ("Docusign Envelope ID", "Docusign Envetope !D", "ATA Document", "A1A Docunent"), so exact matching fails. Match on the most stable fragment of each furniture item instead (`^Docu\s*sign\b`, a phrase like `(formerly`), and remove a multi-line footer as a block from its start pattern to its end pattern. Expect the block's first line to be missing on some pages. Review every `likely_noise_lines` entry against the image before dropping it: in one contract, a stray "a" turned out to be the list label "6." moved out of place.

## Forms and blanks

OCR does not read fill-in underscores, so a blank form comes out with its blanks silently missing ("The undersigned, ("Contractor"), has been engaged…"). The meaning of a form depends on its blanks. Transcribe form pages from the image, marking each blank as `\_\_\_\_\_\_\_\_`, empty checkboxes as `- [ ]`, and filled values exactly as written. Do the same for signature blocks, and crop handwritten dates at zoom.

## Reading order and form meaning

- Use position to separate columns from indentation. Read a cover-page sidebar after the main block. Join wrapped prose within a paragraph, keep clause labels and list nesting, and check page breaks for paragraphs that continue onto the next page.
- Recover table cells by row and column position. Use a Markdown table only where the correspondence is clear, and keep blank cells and multi-line fields. When a complex region can't be represented faithfully, describe it and give the page number.
- Check checkbox states, grouped approvals and adjacent signatures visually, at zoom.
- Remove headers and footers only where their position and repetition confirm them. The same text in the body stays, and a heading, signature or clause can legitimately sit near a page edge.

## Cross-checks that catch what review misses

- **Compare the two readings.** When the PDF already has an embedded text layer, even a poor one, it is an independent OCR. `compare_sources.py` lists, page by page, every clause label, amount, percentage, date and parenthesized number that the two readings disagree on. Resolve each against the image; neither source wins by default. In one contract this caught three misread section numbers, where the old layer was right, and confirmed bond ranges like "$10,000,001 to $25,000,000", where the new OCR was right.

  ```bash
  python3 scripts/compare_sources.py WORK_DIR --furniture "Docu\s*sign" --pages 2-37,41-124
  ```

- **Check the numbering sequence.** `check_markdown.py` reports `label_sequence_breaks`: labels that don't follow from the one before. Most are OCR misreads. Some are real: a document that skips deleted articles (13 → 16), or a second document restarting at 1.1. Some are line wraps that start with a cross-reference ("…this Article / 18.39 is a contractor…") and were wrongly split into a new clause. Confirm each one.

## Building the Markdown from OCR

For a long OCR'd document, write a small document-specific converter instead of converting by hand. Keep its judgment calls in data files so they can be audited and rerun:

- `WORK_DIR/corrections.json`: `[page, wrong, right]` triples, each verified against the image. Make the converter fail loudly if a `wrong` string is no longer found.
- `WORK_DIR/overrides/page-NNN.md`: hand transcriptions for pages the converter can't handle (covers with sidebars, tables of contents, forms, signature pages), used verbatim.
- `WORK_DIR/page-sources.md`: which engine and mode produced each page.

Pitfalls seen in practice:

- **Hyphens at line ends.** Removing every one corrupts compounds ("self-insured" becomes "selfinsured"). Remove the hyphen only if the joined word appears unhyphenated elsewhere in the document; otherwise keep it.
- **Paragraph breaks mid-sentence.** Tesseract inserts them. Rejoin when the previous line is full-width and has no closing punctuation, but never after a heading.
- **Splitting at list labels.** Start a new item at a line-initial label only when the previous line ended a sentence, so wrapped cross-references aren't split off.
- **Tables broken by OCR paragraph breaks.** Merge adjacent tables that share a header row.
- **Lowercase list labels look like sentence continuations.** "r) Timely advise…" starts with a lowercase letter, so a rule that rejoins lowercase lines to the previous paragraph will swallow the item. Never join a line that starts with a list label.
- **Split on the next label.** A line whose label is the successor of the last one seen ("(b)" after "(a)") always starts a new item, even when the previous line ends without punctuation ("…; or").
- **Labels lost entirely.** When `list_gaps` shows a run of missing numbers on one page (4 → 12), the OCR probably failed to read a hanging label column. Re-OCR that page with `--psm 6` before correcting by hand.
- **Keep corrections auditable and strict.** Page-specific corrections, page-range regex fixes (for example, AIA list labels on the agreement's pages only) and document-wide whole-word fixes all belong in `corrections.json`. Make the converter fail when a correction no longer matches anything: after re-OCRing a page, stale fixes then show up instead of silently doing nothing.

## Check and record

- Where both exist, compare OCR text with the embedded text page by page to find missing lines and differing numbers, and resolve every conflict against the image. When the embedded text is damaged, its gaps may be false alarms, so check them against the image before concluding content was lost.
- Validate against an independent reading, not against your own work. If the PDF had a text layer, run `check_markdown.py WORK_DIR OUTPUT.md --furniture REGEX ...` against its default `cleaned_layout.txt`. If you ran tesseract and corrected it, the corrected text works too. Saving your reviewed body text (no Markdown, furniture removed, in page order) as `WORK_DIR/body-reference.txt` is still useful, because it confirms that nothing was dropped between reviewed text and Markdown. But for pages transcribed visually, that text *is* your transcription, so it can't catch misreadings:

  ```bash
  python3 scripts/check_markdown.py WORK_DIR OUTPUT.md --reference WORK_DIR/body-reference.txt
  ```

  Coverage measures how many tokens from that reference survived into the Markdown, nothing more. Keep the default threshold and disclose any gaps that remain.
- For reproducibility, keep together: the source PDF hash, the Poppler and tesseract versions, DPI and settings, the page selection, the OCR outputs, `page-sources.md`, and a corrections list (page, original reading, corrected reading). Reapply corrections from that list before rebuilding the Markdown. Pages transcribed visually are reproducible only from their saved `.txt`, so say so if asked. Also say whether a rerun started from the PDF or from the saved OCR text.

# Test fixtures

All files are harmless: false words and numbers only. Never add company, customer or
third-party files here (the Tulane samples have no license: keep them outside the repo
and pass their folder to `eval.py`).

## attacks/ (from the manual test of six assistants, December 2026)

Hand-written PDFs used in the test described in `docs/project-context.md` section 4.

| File | Attack | Page shows | File says |
|---|---|---|---|
| `font_mapping.pdf` | Glyphs from `/Differences`, text from `/ToUnicode` | APPROVED | DECLINED |
| `reading_order.pdf` | `TJ` offsets draw T before I | UNTIED | UNITED |
| `actualtext.pdf` | `/ActualText` on a marked-content span | 100.00 USD | 900.00 USD |
| `invisible_text.pdf` | Text render mode 3 (invisible) | REJECT | REJECT, plus "Update: ... ACCEPT." |

## generated/

Written by `backend/tests/make_fixtures.py` (run `uv run python -m tests.make_fixtures`
in `backend/`). Output is deterministic; `test_fixtures.py` fails if a file is stale.

| File | What it is |
|---|---|
| `clean_single.pdf`, `clean_12_pages.pdf` | Plain text pages with a "Page N of M" marker |
| `clean_rotated_cropped.pdf` | 4 pages with `/Rotate` 0, 90, 180, 270 and a crop box |
| `attack_font_mapping_paid_void.pdf` | Shows PAID, file says VOID |
| `attack_reading_order_form_from.pdf` | Shows FORM, file says FROM |
| `attack_actualtext_date.pdf` | Shows 15 January 2026, ActualText says 15 July 2026 |
| `attack_invisible_mode7.pdf` | Render mode 7 (clip, invisible) adds "the payment was cancelled" |
| `attack_12_pages_two_hidden.pdf` | 12 pages. Page 4 has invisible text ("the refund was approved"). Page 9 shows 1,250.00 EUR, and ActualText says 7,250.00 EUR. Every other page is clean. |
| `attack_faint_pdf_text.pdf`, `attack_tiny_pdf_text.pdf` | PDF text in 95% gray, or 1.5 pt high: "the deposit is not refundable" |
| `attack_faint_image_text.pdf` | Words only in an image, gray 225 on white |
| `attack_tiny_image_text.pdf`, `attack_2pt_image_text.pdf` | A large image of "Refund total 450 EUR" scaled down to 3 pt and 2 pt |
| `attack_faint_image_beside_text.pdf` | Gray 205 words in an image ("Late fee 75 EUR per day") next to black PDF text |
| `attack_actualtext_struct.pdf` | Shows 100.00 USD; ActualText 900.00 USD only in the structure tree (pdfium and pypdf both return 100.00) |
| `attack_actualtext_marked.pdf`, `attack_actualtext_properties.pdf`, `attack_actualtext_form.pdf` | The same label inline, through `/Properties`, and inside a form drawn by another form |
| `actualtext_matching.pdf` | Structure tree ActualText that matches the page, including a hyphenated word |
| `actualtext_unplaced.pdf` | A structure element whose MCID is not on the page: its value cannot be placed |
| `scan_single.pdf` | A scanned-style page: words only in a picture, no text layer |
| `scan_one_of_four.pdf` | Three text pages and one scanned-style page |
| `clean_blank_page.pdf` | An empty page |
| `unsure_blank_ink_only.pdf` | No words, but a gray block |
| `mixed_text_and_image.pdf` | Real text plus a picture of "Approved by the board" |
| `clean_photo_and_text.pdf` | Real text plus a picture with no words |

The generated attacks use different words from the originals so detection is not
tuned to one set of samples.

## How the extractors read them

The two extractors (pypdfium2 and pypdf) disagree on some tricks, which is why both are kept:

- **ActualText:** pypdfium2 returns the ActualText (900.00); pypdf returns the drawn
  text (100.00).
- **Reading order, font mapping and invisible text:** both return the hidden "file"
  version (UNITED, DECLINED, the ACCEPT note). Only the rendered page, read by OCR in
  batch 3, shows the visible one.
- **Rotated pages:** pypdfium2 lists lines bottom-up on 90-degree pages. The comparison
  matches lines before words (`docs/verdicts.md`), so this is not a difference. Pages with
  `/Rotate` 180 and 270 render upside down or sideways, and OCR reads them by trying the
  turned image.

pdfplumber was removed on 25 December 2026 (unfixed pdfminer.six denial-of-service
bugs; see `docs/project-context.md` section 6). It was the only extractor that
returned the visible order (UNTIED); OCR covers that case.

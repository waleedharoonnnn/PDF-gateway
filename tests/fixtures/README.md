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

The generated attacks use different words from the originals so detection is not
tuned to one set of samples.

## How the extractors read them (batch 1 findings)

The three extractors disagree, which is why all three are kept:

- **ActualText:** pypdfium2 returns the ActualText (900.00); pdfplumber and pypdf return
  the drawn text (100.00).
- **Reading order:** pdfplumber sorts characters by position and returns the visible
  order (UNTIED); pypdfium2 and pypdf keep the stream order with gaps ("UN IT ED").
- **Font mapping and invisible text:** all three return the hidden version. Only the
  rendered page (OCR, batch 3) shows the visible one.
- **Rotated pages:** pdfplumber reads 90/180/270 degree pages backwards by default
  ("egap"), so the scanner reads them unrotated. pypdfium2 lists lines bottom-up on
  90-degree pages. Batch 3 should align by position, not raw sequence, to avoid false
  "order changed" findings there.

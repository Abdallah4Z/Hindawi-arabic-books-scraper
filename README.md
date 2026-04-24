# Hindawi Arabic Books Scraper & Cleaner

A complete, production-ready pipeline to scrape, clean, deduplicate, and package Arabic books from [Hindawi.org](https://www.hindawi.org) into ML-ready datasets.

## Overview

This repository provides a **9-step pipeline** that goes from catalog scraping to a clean, analyzed Arabic text corpus.

###  Dataset

The pre-processed dataset is available on Hugging Face:
**[nomeda-lab/hindawi-arabic-sections](https://huggingface.co/datasets/nomeda-lab/hindawi-arabic-sections)**


| Step | Script | Purpose |
|------|--------|---------|
| 1 | `01_scrape_catalog.py` | Scrape book metadata (title, URL, category) from Hindawi.org |
| 2 | `02_scrape_books.py` | Download full books as single `.txt` files |
| 3 | `03_scrape_sections.py` | Download books split into individual section files |
| 4 | `04_split_books.py` | Split existing full-book `.txt` files into sections |
| 5 | `05_clean_texts.py` | Clean full-book text files (legacy pipeline) |
| 6 | `06_clean_sections.py` | Clean section-level text files (recommended) |
| 7 | `07_detect_duplicates.py` | Find near-duplicate sections with MinHash + LSH |
| 8 | `08_to_oneline.py` | Collapse cleaned sections into single-line format |
| 9 | `09_analyze.py` | Generate statistics and histograms on the corpus |

## Installation

```bash
# Clone the repository
git clone <repo-url>
cd <repo-folder>

# Create a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Dependencies

- `cloudscraper` — bypasses Cloudflare protection
- `beautifulsoup4` — HTML parsing

## Quick Start

### 1. Build the catalog

```bash
python scripts/01_scrape_catalog.py
```

Produces `books.json` — a JSON list of every book found on Hindawi.org, including `title`, `link`, and `category`.

### 2. Download books

**Option A — Full books (one file per book):**
```bash
python scripts/02_scrape_books.py --json books.json ./raw_books --workers 5
```

**Option B — Section-level (one file per chapter/section):**
```bash
python scripts/03_scrape_sections.py --json books.json ./sections --workers 5
```

> **Tip:** Both scripts support `--limit N` and `--offset N` for resumable batch scraping.

### 3. Clean the text

If you used **Option A** (full books) and want sections:
```bash
python scripts/04_split_books.py ./raw_books ./sections
```

Then clean (recommended pipeline):
```bash
python scripts/06_clean_sections.py ./sections ./cleaned_sections
```

**What cleaning does:**
- Removes English / Latin text
- Strips tashkeel (diacritics) and tatweel (kashida)
- Normalizes Arabic letters: `أإآٱ` → `ا`, `ة` → `ه`, `ى` → `ي`
- Removes scraper artifacts (headers, dividers, legal notices)
- Deduplicates exact lines and near-duplicate paragraphs (فرهس)
- Replaces Eastern Arabic numerals with Western `0-9`
- Collapses each section to a single line

### 4. Remove duplicates

```bash
python scripts/07_detect_duplicates.py ./cleaned_sections --remove
```

Uses **MinHash + LSH** with a 95% similarity threshold. Generates `duplicates_report.json`.

### 5. Analyze the corpus

```bash
python scripts/09_analyze.py ./cleaned_sections
```

Prints character-count statistics, histograms, and saves `short_sections_report.json`.

## Directory Layout (after running the pipeline)

```
.
├── books.json                  # Scraped catalog
├── scripts/
│   ├── 01_scrape_catalog.py
│   ├── 02_scrape_books.py
│   ├── 03_scrape_sections.py
│   ├── 04_split_books.py
│   ├── 05_clean_texts.py
│   ├── 06_clean_sections.py
│   ├── 07_detect_duplicates.py
│   ├── 08_to_oneline.py
│   └── 09_analyze.py
├── raw_books/                  # (generated) full book .txt files
│   └── {category}/
│       └── {title} - {author}.txt
├── sections/                   # (generated) section-level .txt files
│   └── {category}/
│       └── {book_title}/
│           └── {section_title}.txt
│   └── metadata.json
├── cleaned_sections/           # (generated) cleaned single-line sections
│   └── {category}/
│       └── {book_title}/
│           └── {section_title}.txt
│   ├── metadata.json
│   └── short_sections_report.json
├── duplicates_report.json      # (generated) duplicate detection results
├── requirements.txt
├── .gitignore
└── README.md
```

## Advanced Usage

### Resuming interrupted scrapes

`02_scrape_books.py` and `03_scrape_sections.py` skip files that already exist. Just re-run the same command.

### Parallel workers

Most scripts accept `--workers N` (default = CPU count for cleaners, 5 for scrapers):
```bash
python scripts/06_clean_sections.py ./sections ./cleaned_sections --workers 16
```

## Cleaning Pipeline Details

The `06_clean_sections.py` script performs the following transformations in order:

1. **Artifact removal** — strips scraper dividers (`===`, `---`), legal notices, and metadata headers.
2. **Latin removal** — deletes isolated English words and stray Latin characters.
3. **Arabic normalization** — maps all alef variants to `ا`, ta-marbuta `ة` to `ه`, alef-maksura `ى` to `ي`.
4. **Tashkeel & tatweel removal** — removes all diacritics and kashida elongation.
5. **Language filtering** — drops lines with < 60% Arabic alphabetic characters.
6. **Exact line deduplication** — removes repeated identical lines.
7. **Near-duplicate paragraph removal** — sliding-window comparison (85% word-overlap threshold).
8. **Numeral conversion** — Eastern Arabic numerals `٠١٢٣٤٥٦٧٨٩` → Western `0123456789`.
9. **Single-line collapse** — newlines become spaces; multiple spaces collapsed.

## Notes

- **Respect the source.** Hindawi.org provides these books under free-access agreements. Do not hammer their servers — the scrapers include delays and respect the site's structure.
- **Scraper robustness.** `cloudscraper` is used to handle Cloudflare protection. If scraping fails consistently, the site's anti-bot measures may have changed.
- **Dataset.** The pre-processed dataset generated by this pipeline is available on [Hugging Face](https://huggingface.co/datasets/nomeda-lab/hindawi-arabic-sections). This repository contains the *pipeline code* to reproduce or modify the dataset production.

## Citation

If you use this pipeline or the resulting dataset in your research, please cite both Hindawi Foundation and this tool:

```bibtex
@dataset{hindawi_arabic_books,
  title = {Hindawi Arabic Books — Sections Dataset},
  year = {2026},
  publisher = {Hindawi Foundation},
  url = {https://huggingface.co/datasets/nomeda-lab/hindawi-arabic-sections}
}
```

## License

The original books are made available by the Hindawi Foundation under their free-access agreements. This repository (the scraping and cleaning pipeline code) is provided as-is for research and educational purposes.

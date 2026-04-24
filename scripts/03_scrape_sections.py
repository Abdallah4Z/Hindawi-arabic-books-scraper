#!/usr/bin/env python3
"""
Hindawi.org Section Scraper
Scrapes each book section as a separate .txt file.
Outputs:
  sections/{category}/{book_title}/{section_title}.txt
  sections/metadata.json

Usage:
  python 03_scrape_sections.py --json books.json ./sections --workers 5
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import cloudscraper
from bs4 import BeautifulSoup


BASE_URL = "https://www.hindawi.org"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Upgrade-Insecure-Requests": "1",
}

_print_lock = threading.Lock()


def _log(msg: str):
    with _print_lock:
        print(msg)


def _create_scraper():
    return cloudscraper.create_scraper()


def fetch_soup(scraper, url: str, retries: int = 3) -> BeautifulSoup | None:
    for attempt in range(1, retries + 1):
        try:
            resp = scraper.get(url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "html.parser")
        except Exception as exc:
            _log(f"  [attempt {attempt}/{retries}] Error fetching {url}: {exc}")
            if attempt < retries:
                time.sleep(2 ** attempt)
    return None


def clean_text(element) -> str:
    if element is None:
        return ""
    text = element.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def get_book_info(scraper, book_url: str) -> dict:
    soup = fetch_soup(scraper, book_url)
    if soup is None:
        raise RuntimeError(f"Could not fetch book page: {book_url}")

    title_tag = soup.select_one("article.book .details h2")
    title = clean_text(title_tag) or "Unknown Title"

    author_tag = soup.select_one("article.book .details .author a")
    author = clean_text(author_tag) or "Unknown Author"

    desc_tag = soup.select_one("article.book .details .content")
    description = clean_text(desc_tag) or ""

    section_links = []
    index_div = soup.select_one("div.bookIndex")
    if index_div:
        for a in index_div.select("ul.list li a"):
            href = a.get("href", "")
            section_title = clean_text(a) or ""
            if href:
                full_url = urljoin(BASE_URL, href)
                section_links.append({"url": full_url, "title": section_title})

    # Extract book ID from URL
    m = re.search(r"/books/(\d+)/", book_url)
    book_id = m.group(1) if m else ""

    return {
        "book_id": book_id,
        "title": title,
        "author": author,
        "description": description,
        "sections": section_links,
        "url": book_url,
    }


def scrape_section(scraper, section_url: str) -> str:
    soup = fetch_soup(scraper, section_url)
    if soup is None:
        return ""

    article = soup.select_one("article.chapterContent")
    if article is None:
        _log(f"  Warning: no chapterContent found at {section_url}")
        return ""

    for h1 in article.select("h1.title"):
        h1.decompose()
        break

    return clean_text(article)


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.strip("._ ")
    if len(name) > 100:
        name = name[:100]
    return name or "section"


def scrape_book_sections(entry: dict, output_dir: str) -> dict | None:
    """Scrape one book and save each section as a separate file.
    Returns metadata dict or None on failure."""
    title = entry.get("title", "Unknown")
    link = entry.get("link", "")
    category = entry.get("category", "")

    if not link:
        _log(f"SKIPPED (no link): {title}")
        return None

    book_dir_name = sanitize_filename(title)
    cat_dir = sanitize_filename(category) if category else "uncategorized"
    book_dir = os.path.join(output_dir, cat_dir, book_dir_name)

    _log(f"Scraping book: {title}")
    _log(f"  URL: {link}")

    scraper = _create_scraper()
    try:
        info = get_book_info(scraper, link)
    except Exception as exc:
        _log(f"  ERROR fetching book info: {exc}")
        return None

    _log(f"  Title : {info['title']}")
    _log(f"  Author: {info['author']}")
    _log(f"  Sections: {len(info['sections'])}")

    if not info["sections"]:
        _log("  No sections found. Skipping.")
        return None

    section_meta = []
    for idx, sec in enumerate(info["sections"], start=1):
        _log(f"    Section {idx}/{len(info['sections'])}: {sec['title']} ...")
        content = scrape_section(scraper, sec["url"])

        sec_filename = f"{sanitize_filename(sec['title'])}.txt"
        sec_path = os.path.join(book_dir, sec_filename)
        os.makedirs(book_dir, exist_ok=True)

        with open(sec_path, "w", encoding="utf-8") as f:
            f.write(content)

        rel_path = os.path.relpath(sec_path, output_dir)
        section_meta.append({
            "title": sec["title"],
            "filename": sec_filename,
            "path": rel_path,
        })
        time.sleep(0.5)

    return {
        "book_id": info["book_id"],
        "title": info["title"],
        "author": info["author"],
        "category": category,
        "url": info["url"],
        "section_count": len(section_meta),
        "sections": section_meta,
    }


def load_books_json(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("books.json must contain a JSON list")
    return data


def save_metadata(metadata: list[dict], output_dir: str):
    path = os.path.join(output_dir, "metadata.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    _log(f"\nMetadata saved to {path}")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape Hindawi.org books section-by-section"
    )
    parser.add_argument("--json", dest="json_file", nargs="?",
                        const="books.json", default=None,
                        help="Books JSON file (default: books.json)")
    parser.add_argument("output_dir", nargs="?", default="sections",
                        help="Output directory (default: sections)")
    parser.add_argument("--workers", type=int, default=5,
                        help="Parallel threads (default: 5)")
    parser.add_argument("--limit", type=int, default=0,
                        help="Limit books to scrape")
    parser.add_argument("--offset", type=int, default=0,
                        help="Skip first N books")

    args = parser.parse_args()

    if not args.json_file:
        print("Usage: python 03_scrape_sections.py --json [books.json] [output_dir]")
        sys.exit(1)

    if not os.path.exists(args.json_file):
        print(f"Error: JSON file not found: {args.json_file}")
        sys.exit(1)

    books = load_books_json(args.json_file)
    total = len(books)
    _log(f"Loaded {total} books from {args.json_file}")

    if args.offset:
        books = books[args.offset:]
        _log(f"Starting from offset {args.offset} ({len(books)} remaining)")
    if args.limit:
        books = books[:args.limit]
        _log(f"Limited to first {args.limit} books")

    metadata = []
    lock = threading.Lock()

    def task(entry):
        result = scrape_book_sections(entry, args.output_dir)
        if result:
            with lock:
                metadata.append(result)
        return result is not None

    success = 0
    fail = 0

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(task, entry): entry for entry in books}
        for future in as_completed(futures):
            ok = future.result()
            if ok:
                success += 1
            else:
                fail += 1

    save_metadata(metadata, args.output_dir)
    _log(f"\n{'='*50}")
    _log(f"Done!  Success: {success}  Failed: {fail}")


if __name__ == "__main__":
    main()

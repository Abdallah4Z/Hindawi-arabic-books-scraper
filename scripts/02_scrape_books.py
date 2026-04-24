#!/usr/bin/env python3
"""
Hindawi.org Book Content Scraper (threaded)
Scrapes book sections and content from https://www.hindawi.org
Saves each book as a single .txt file.

Usage modes:
  1. Single book:  python 02_scrape_books.py <book_id_or_url> [output_dir]
  2. Batch mode:   python 02_scrape_books.py --json [books.json] [output_dir] [--workers N]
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

# Global stats & lock
_stats = {"success": 0, "fail": 0, "skipped": 0}
_stats_lock = threading.Lock()
_print_lock = threading.Lock()


def _log(msg: str):
    with _print_lock:
        print(msg)


def _create_scraper():
    """Create a fresh cloudscraper instance (one per thread)."""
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

    return {
        "title": title,
        "author": author,
        "description": description,
        "sections": section_links,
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
    if len(name) > 150:
        name = name[:150]
    return name or "book"


def build_book_text(info: dict) -> str:
    lines = []
    lines.append(info["title"])
    lines.append("=" * len(info["title"]))
    lines.append("")
    lines.append(f"المؤلف: {info['author']}")
    lines.append("")
    if info.get("description"):
        lines.append("نبذة عن الكتاب:")
        lines.append(info["description"])
        lines.append("")
        lines.append("-" * 40)
        lines.append("")

    for sec in info["sections"]:
        content = sec.get("content", "")
        if content:
            lines.append(sec["title"])
            lines.append("-" * len(sec["title"]))
            lines.append("")
            lines.append(content)
            lines.append("")
            lines.append("\n" + "=" * 40 + "\n")
        else:
            lines.append(f"[Failed to fetch section: {sec['title']}]")
            lines.append("")

    return "\n".join(lines)


def scrape_single_book(book_url: str, output_dir: str) -> str | None:
    scraper = _create_scraper()
    try:
        info = get_book_info(scraper, book_url)
    except Exception as exc:
        _log(f"  ERROR fetching book info for {book_url}: {exc}")
        return None

    _log(f"  Title : {info['title']}")
    _log(f"  Author: {info['author']}")
    _log(f"  Sections: {len(info['sections'])}")

    if not info["sections"]:
        _log("  No sections found. Skipping.")
        return None

    for idx, sec in enumerate(info["sections"], start=1):
        _log(f"    Scraping section {idx}/{len(info['sections'])}: {sec['title']} ...")
        sec["content"] = scrape_section(scraper, sec["url"])
        time.sleep(0.5)

    text = build_book_text(info)

    os.makedirs(output_dir, exist_ok=True)
    safe_name = sanitize_filename(f"{info['title']} - {info['author']}")
    filepath = os.path.join(output_dir, f"{safe_name}.txt")

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(text)

    _log(f"  Saved: {filepath}")
    return filepath


def load_books_json(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("books.json must contain a JSON list")
    return data


def already_exists(title: str, author: str, output_dir: str) -> bool:
    safe_name = sanitize_filename(f"{title} - {author}")
    filepath = os.path.join(output_dir, f"{safe_name}.txt")
    return os.path.exists(filepath)


def scrape_book_task(entry: dict, output_dir: str) -> str:
    """Wrapper for ThreadPoolExecutor. Returns status string."""
    title = entry.get("title", "Unknown")
    link = entry.get("link", "")
    category = entry.get("category", "")

    if not link:
        _log(f"SKIPPED (no link): {title}")
        with _stats_lock:
            _stats["skipped"] += 1
        return "skipped"

    book_dir = os.path.join(output_dir, sanitize_filename(category)) if category else output_dir

    if already_exists(title, entry.get("author", ""), book_dir):
        _log(f"ALREADY EXISTS: {title}")
        with _stats_lock:
            _stats["skipped"] += 1
        return "skipped"

    _log(f"\nScraping: {title}")
    _log(f"  URL: {link}")

    result = scrape_single_book(link, book_dir)
    if result:
        with _stats_lock:
            _stats["success"] += 1
        return "success"
    else:
        with _stats_lock:
            _stats["fail"] += 1
        return "fail"


def scrape_from_json(json_path: str, output_dir: str, workers: int, limit: int = 0, offset: int = 0):
    books = load_books_json(json_path)
    total = len(books)
    _log(f"Loaded {total} books from {json_path}")

    if offset:
        books = books[offset:]
        _log(f"Starting from offset {offset} ({len(books)} remaining)")
    if limit:
        books = books[:limit]
        _log(f"Limited to first {limit} books")

    _log(f"Using {workers} workers ...\n")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_entry = {
            executor.submit(scrape_book_task, entry, output_dir): entry
            for entry in books
        }
        for future in as_completed(future_to_entry):
            # Exceptions are already caught inside scrape_book_task, but just in case:
            try:
                future.result()
            except Exception as exc:
                entry = future_to_entry[future]
                _log(f"UNEXPECTED ERROR for {entry.get('title')}: {exc}")
                with _stats_lock:
                    _stats["fail"] += 1

    _log(f"\n{'='*50}")
    _log(f"Done!  Success: {_stats['success']}  Failed: {_stats['fail']}  Skipped: {_stats['skipped']}")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape Hindawi.org books and save as .txt files (threaded)"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default=None,
        help="Book ID, URL, or use --json for batch mode",
    )
    parser.add_argument(
        "output_dir",
        nargs="?",
        default=".",
        help="Directory to save .txt files (default: current dir)",
    )
    parser.add_argument(
        "--json",
        dest="json_file",
        nargs="?",
        const="books.json",
        default=None,
        help="Scrape all books from a JSON file (default: books.json)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=5,
        help="Number of parallel threads (default: 5)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit number of books to scrape (batch mode only)",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Skip first N books (batch mode only)",
    )

    args = parser.parse_args()

    if args.json_file:
        json_path = args.json_file
        if not os.path.exists(json_path):
            print(f"Error: JSON file not found: {json_path}")
            sys.exit(1)
        scrape_from_json(json_path, args.output_dir, args.workers, limit=args.limit, offset=args.offset)
        return

    book_input = args.input
    if not book_input:
        parser.print_help()
        sys.exit(1)

    if book_input.startswith("http"):
        book_url = book_input.rstrip("/") + "/"
    else:
        book_url = f"{BASE_URL}/books/{book_input}/"

    result = scrape_single_book(book_url, args.output_dir)
    if result is None:
        sys.exit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
import cloudscraper
from bs4 import BeautifulSoup
import json
import time
import re

BASE_URL = "https://www.hindawi.org"
BOOKS_URL = f"{BASE_URL}/books/"

def get_categories():
    print("Fetching categories...")
    scraper = cloudscraper.create_scraper()
    response = scraper.get(BOOKS_URL)
    soup = BeautifulSoup(response.text, 'html.parser')
    categories = []
    
    # Find category links in the sidebar
    category_links = soup.select('a[href*="/books/categories/"]')
    
    for link in category_links:
        href = link['href']
        name = link.text.strip()
        
        # Clean up the category name (remove book count)
        # Matches patterns like "أدب ٥٤١" and extracts "أدب"
        cleaned_name = re.sub(r'\s*\d+(\.\d+)?\s*[^\w\s]*$', '', name).strip()
        
        # Only add if we got a valid name
        if cleaned_name and not cleaned_name.isdigit():
            categories.append({
                'name': cleaned_name,
                'url': BASE_URL + href if href.startswith('/') else href
            })
    
    return categories

def scrape_category(scraper, category):
    books = []
    page = 1
    
    while True:
        print(f"Scraping {category['name']} - Page {page}...")
        
        # Construct URL with page number
        if page == 1:
            url = category['url']
        else:
            url = f"{category['url']}{page}/"
            
        try:
            response = scraper.get(url)
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Find all book cover links
            book_cover_links = soup.select('a[href^="/books/"] img[alt*="كتاب بعنوان"]')
            
            # Process each book cover
            for img in book_cover_links:
                # Get the parent link element
                link_elem = img.parent
                if not link_elem or not link_elem.name == 'a':
                    continue
                    
                href = link_elem['href']
                
                # Validate that this is a book link (numeric ID)
                if not re.match(r'^/books/\d+/$', href):
                    continue
                
                # Extract title from alt attribute
                title = img['alt'].replace('كتاب بعنوان ', '').strip()
                
                books.append({
                    'title': title,
                    'link': BASE_URL + href,
                    'category': category['name']
                })
            
            # Check pagination to see if we should continue
            pagination = soup.select('.pagination a')
            next_page_exists = False
            
            for p_link in pagination:
                # Look for a page number that is current_page + 1
                if p_link.text.isdigit() and int(p_link.text) == page + 1:
                    next_page_exists = True
                    break
            
            # If no next page found, break
            if not next_page_exists:
                break
                
            page += 1
            # Respectful delay
            time.sleep(1)
            
        except Exception as e:
            print(f"Error scraping page {page} of {category['name']}: {str(e)}")
            break
    
    return books

def main():
    print("Starting Hindawi Books scraper...")
    
    # Create scraper instance
    scraper = cloudscraper.create_scraper()
    
    # Get categories
    categories = get_categories()
    print(f"Found {len(categories)} categories")
    
    if not categories:
        print("No categories found. Check if site layout changed or site is blocking requests.")
        return

    all_books = []
    
    # Scrape all categories
    test_categories = categories[:] 
    # Scrape books from each category
    for i, cat in enumerate(test_categories):
        print(f"\n[{i+1}/{len(test_categories)}] Scraping category: {cat['name']}")
        books = scrape_category(scraper, cat)
        all_books.extend(books)
        print(f"Found {len(books)} books in {cat['name']}")
        
        # Small delay between categories
        if i < len(test_categories) - 1:
            time.sleep(2)
    
    # Remove duplicates by link
    seen = set()
    unique_books = []
    for book in all_books:
        if book['link'] not in seen:
            unique_books.append(book)
            seen.add(book['link'])

    # Save to JSON file
    with open('books.json', 'w', encoding='utf-8') as f:
        json.dump(unique_books, f, ensure_ascii=False, indent=4)
    
    print(f"\nSuccessfully scraped {len(unique_books)} unique books and saved to books.json")

if __name__ == "__main__":
    main()
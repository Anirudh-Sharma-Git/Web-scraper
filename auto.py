#!/usr/bin/env python3
"""Scrape a URL without writing a config: auto-detects the repeating blocks.

Usage:  python auto.py URL [--js] [--pages 3] [-o data.csv|.json|.xlsx]
"""
import argparse
import sys
from collections import defaultdict
from urllib.parse import urljoin

from scraper import Fetcher, save

SKIP = ["script", "style", "noscript", "nav", "header", "footer", "svg"]


def find_blocks(soup):
    """Pick the group of same-looking sibling elements holding the most content."""
    groups = defaultdict(list)
    for el in soup.find_all(["article", "li", "tr", "div", "section"]):
        key = (id(el.parent), el.name, tuple(el.get("class", [])[:2]))
        groups[key].append(el)

    def score(group):
        if len(group) < 3:
            return 0
        text = sum(min(len(e.get_text(" ", strip=True)), 300) for e in group)
        rich = sum(1 for e in group if e.find(["a", "img"]) or e.name == "tr")
        return text * (1 + rich / len(group))

    best = max(groups.values(), key=score, default=[])
    return best if score(best) > 0 else []


def to_row(block, url):
    texts = list(dict.fromkeys(block.stripped_strings))
    row = {f"text_{i}": t for i, t in enumerate(texts[:10], 1)}
    for col, tag, attr in (("link", "a", "href"), ("image", "img", "src")):
        el = block.find(tag, attrs={attr: True})
        row[col] = urljoin(url, el[attr]) if el else ""
    return row


def next_link(soup, url):
    el = soup.select_one('a[rel~="next"], link[rel~="next"], li.next a, a.next')
    if not el:
        el = next((a for a in soup.find_all("a", href=True)
                   if a.get_text(strip=True).lower().strip(" »›→") == "next"), None)
    return urljoin(url, el["href"]) if el and el.get("href") else None


def main():
    ap = argparse.ArgumentParser(description="Auto-detecting web scraper")
    ap.add_argument("url")
    ap.add_argument("--js", action="store_true", help="render JavaScript first")
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("-o", "--output", default="output.csv")
    args = ap.parse_args()

    fetcher = Fetcher({"javascript": args.js})
    url, seen, rows = args.url, set(), []
    try:
        while url and url not in seen and len(seen) < args.pages:
            seen.add(url)
            print(f"Page {len(seen)}: {url}")
            soup = fetcher.get(url)
            if soup is None:
                break
            following = next_link(soup, url)
            for tag in soup(SKIP):
                tag.decompose()
            blocks = find_blocks(soup)
            print(f"  found {len(blocks)} items")
            rows += [to_row(b, url) for b in blocks]
            url = following
    finally:
        fetcher.close()

    if not rows:
        sys.exit("Nothing detected. Try --js, or use scraper.py with a config.")
    columns = list(dict.fromkeys(k for r in rows for k in r))
    save([{c: r.get(c, "") for c in columns} for r in rows], args.output)
    print(f"Saved {len(rows)} rows to {args.output}")


if __name__ == "__main__":
    main()

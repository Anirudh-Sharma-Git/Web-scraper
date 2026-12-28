#!/usr/bin/env python3
"""Config-driven web scraper (a small command-line take on point-and-click scrapers).

Usage:  python scraper.py config.json
        python scraper.py config.json -o data.xlsx
"""
import argparse
import csv
import json
import sys
import time
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

USER_AGENT = "InternScraper/1.0"


class Fetcher:
    def __init__(self, cfg):
        self.delay = cfg.get("delay", 1.0)
        self.respect_robots = cfg.get("respect_robots", True)
        self.wait_for = cfg.get("wait_for")
        self.robots = {}
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.page = self.browser = self.pw = None
        if cfg.get("javascript"):  # render JS-heavy sites in a real browser
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
            self.browser = self.pw.chromium.launch()
            self.page = self.browser.new_page(user_agent=USER_AGENT)

    def allowed(self, url):
        if not self.respect_robots:
            return True
        root = urljoin(url, "/robots.txt")
        if root not in self.robots:
            rp = RobotFileParser()
            try:
                r = self.session.get(root, timeout=10)
                rp.parse(r.text.splitlines() if r.ok else [])
            except requests.RequestException:
                rp.parse([])
            self.robots[root] = rp
        return self.robots[root].can_fetch(USER_AGENT, url)

    def get(self, url, retries=3):
        """Return the page as BeautifulSoup, or None if it can't be fetched."""
        if not self.allowed(url):
            print(f"  blocked by robots.txt: {url}", file=sys.stderr)
            return None
        for attempt in range(1, retries + 1):
            try:
                time.sleep(self.delay)
                if self.page:
                    resp = self.page.goto(url, timeout=30000)
                    if resp and resp.status >= 400:
                        raise RuntimeError(f"HTTP {resp.status}")
                    if self.wait_for:
                        self.page.wait_for_selector(self.wait_for, timeout=15000)
                    return BeautifulSoup(self.page.content(), "html.parser")
                r = self.session.get(url, timeout=20)
                r.raise_for_status()
                return BeautifulSoup(r.content, "html.parser")
            except Exception as e:
                print(f"  attempt {attempt} failed for {url}: {e}", file=sys.stderr)
                time.sleep(attempt)
        return None

    def close(self):
        if self.browser:
            self.browser.close()
            self.pw.stop()


def extract(node, rule, base_url):
    """rule: "css" or {"selector": css, "attr": name, "all": bool}."""
    if isinstance(rule, str):
        rule = {"selector": rule}
    selector, attr = rule.get("selector"), rule.get("attr")
    matches = node.select(selector) if selector else [node]
    values = []
    for el in matches:
        if attr:
            value = el.get(attr, "")
            if isinstance(value, list):
                value = " ".join(value)
            if attr in ("href", "src") and value:
                value = urljoin(base_url, value)
        else:
            value = el.get_text(" ", strip=True)
        values.append(value)
    if rule.get("all"):
        return " | ".join(values)
    return values[0] if values else ""


def scrape(cfg):
    fetcher = Fetcher(cfg)
    rows, seen_rows, seen_pages = [], set(), set()
    url = cfg["start_url"]
    max_pages = cfg.get("max_pages", 5)
    try:
        while url and url not in seen_pages and len(seen_pages) < max_pages:
            seen_pages.add(url)
            print(f"Page {len(seen_pages)}: {url}")
            soup = fetcher.get(url)
            if soup is None:
                break
            items = soup.select(cfg["item_selector"])
            print(f"  found {len(items)} items")
            for item in items:
                row = {k: extract(item, r, url) for k, r in cfg["fields"].items()}
                detail = cfg.get("detail")
                if detail:  # follow each item's link and grab more fields
                    link = extract(item, {"selector": detail["link"], "attr": "href"}, url)
                    print(f"  opening {link}")
                    page = fetcher.get(link) if link else None
                    for k, r in detail["fields"].items():
                        row[k] = extract(page, r, link) if page else ""
                key = tuple(row.values())
                if key not in seen_rows:
                    seen_rows.add(key)
                    rows.append(row)
            nxt = cfg.get("next_page")
            url = extract(soup, {"selector": nxt, "attr": "href"}, url) if nxt else None
    except KeyboardInterrupt:
        print("Stopped early, saving what was collected.")
    finally:
        fetcher.close()
    return rows


def save(rows, path):
    if path.endswith(".json"):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
    elif path.endswith(".xlsx"):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(list(rows[0]))
        for row in rows:
            ws.append(list(row.values()))
            for cell in ws[ws.max_row]:  # keep scraped "=..." text from running as a formula
                cell.data_type = "s"
        wb.save(path)
    else:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description="Config-driven web scraper")
    ap.add_argument("config")
    ap.add_argument("-o", "--output", help="output file: .csv, .json or .xlsx")
    args = ap.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    rows = scrape(cfg)
    if not rows:
        sys.exit("No data found. Check item_selector, or set \"javascript\": true.")
    out = args.output or cfg.get("output", "output.csv")
    save(rows, out)
    print(f"Saved {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()

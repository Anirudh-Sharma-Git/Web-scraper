"""Year + link for every regulation in SEBI's listing table. Run: python sebi.py"""
import re
import sys
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

from scraper import save

URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=3&smid=0"
ROW_LINK = "table tr a[href*='/legal/regulations/']"
NEXT = "a[title='Next'], a:text-matches('^\\\\s*(Next|›|>)\\\\s*$', 'i')"


def read_rows(page):
    return page.eval_on_selector_all(ROW_LINK, """links => links.map(a => ({
        date: a.closest('tr').cells[0].innerText.trim(),
        title: a.innerText.trim(),
        link: a.getAttribute('href')}))""")


def main(url):
    found = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url, timeout=60000)
        try:
            page.wait_for_selector(ROW_LINK, timeout=30000)
        except Exception:
            page.screenshot(path="debug.png", full_page=True)
            sys.exit("No regulation rows found. Saved debug.png to show what loaded.")
        for number in range(1, 101):
            rows = read_rows(page)
            for r in rows:
                year = re.search(r"(19|20)\d{2}", r["date"])
                reg_year = re.search(r"Regulations?,?\s*((?:19|20)\d{2})", r["title"], re.I)
                link = urljoin(page.url, r["link"])
                found[link] = {
                    "year": year.group() if year else "",
                    "regulation_year": reg_year.group(1) if reg_year else "",
                    "title": r["title"],
                    "link": link,
                }
            print(f"Page {number}: {len(rows)} rows, {len(found)} total")
            nxt = page.locator(NEXT)
            if not nxt.count():
                break
            first = rows[0]["link"]
            try:  # the table reloads in place, so wait for the first row to change
                nxt.first.click()
                page.wait_for_function(
                    "([s, old]) => { const a = document.querySelector(s);"
                    " return a && a.getAttribute('href') !== old }",
                    arg=[ROW_LINK, first], timeout=30000)
                page.wait_for_timeout(1500)  # be gentle with the server
            except Exception:
                print("Could not move to the next page, stopping here.")
                break
        browser.close()
    if found:
        save(list(found.values()), "sebi_regulations.xlsx")
        print(f"Saved {len(found)} rows to sebi_regulations.xlsx")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else URL)

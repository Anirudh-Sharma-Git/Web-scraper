"""Point-and-click scraper MVP. Run: uvicorn app:app  then open http://127.0.0.1:8000"""
import ipaddress
import os
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

import scraper

HERE = Path(__file__).parent
app = FastAPI()


def is_public(url):
    """Refuse non-web and internal-network addresses."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    if os.getenv("ALLOW_LOCAL"):
        return True
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except OSError:
        return False
    return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


_allowed = scraper.Fetcher.allowed
scraper.Fetcher.allowed = lambda self, url: is_public(url) and _allowed(self, url)


class Page(BaseModel):
    url: str
    javascript: bool = False


class Job(BaseModel):
    start_url: str
    item_selector: str
    fields: dict
    next_page: str | None = None
    detail: dict | None = None
    javascript: bool = False
    max_pages: int = 3


@app.get("/")
def home():
    return FileResponse(HERE / "static" / "index.html")


@app.post("/load")
def load(page: Page):
    fetcher = scraper.Fetcher({"javascript": page.javascript, "delay": 0})
    try:
        soup = fetcher.get(page.url, retries=1)
    finally:
        fetcher.close()
    if soup is None:
        raise HTTPException(400, "Could not load the page (bad URL, blocked, or robots.txt).")
    for tag in soup(["script", "iframe", "object", "embed", "meta", "base"]):
        tag.decompose()
    for tag in soup.find_all(True):
        for attr in [a for a in tag.attrs if a.lower().startswith("on")]:
            del tag[attr]
    base = soup.new_tag("base", href=page.url)  # so images and CSS resolve
    (soup.head or soup).insert(0, base)
    return {"html": str(soup)}


@app.post("/run")
def run(job: Job):
    cfg = job.model_dump()
    cfg["max_pages"] = max(1, min(job.max_pages, 50))
    try:
        return {"rows": scraper.scrape(cfg)}
    except Exception as e:
        raise HTTPException(400, f"Scrape failed: {e}")


@app.post("/export/{kind}")
def export(kind: str, rows: list[dict]):
    if kind not in ("csv", "xlsx", "json") or not rows:
        raise HTTPException(400, "Nothing to export.")
    fd, path = tempfile.mkstemp(suffix="." + kind)
    os.close(fd)
    scraper.save(rows, path)
    return FileResponse(path, filename="data." + kind, background=BackgroundTask(os.remove, path))

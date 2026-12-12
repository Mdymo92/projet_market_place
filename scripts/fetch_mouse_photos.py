"""Download one photo per mouse of the catalog (198 products), for the web app (tab 3).

Run it once on a machine with Internet (stdlib only, no pip install):

    python scripts/fetch_mouse_photos.py
    python scripts/fetch_mouse_photos.py --missing   # again, for the products left without image

For each product of services/catalog-service/mongo/catalog_mice.json it tries, in order:
  1. the product photo the manufacturer page announces (og:image / twitter:image), when the page still exists;
  2. the image results listed in scripts/mouse_photo_urls.json: the first Bing Images results for
     "<name> gaming mouse", collected once in a browser (Bing answers scripts with unrelated pictures).
Every candidate is saved under ui/mouse-photos-raw/ (not committed), with sources.json saying where each one
came from. scripts/build_mouse_photos.py then turns the chosen one into ui/public/mice/<product_id>.webp.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "services" / "catalog-service" / "mongo" / "catalog_mice.json"
OUT = ROOT / "ui" / "mouse-photos-raw"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 15
SEARCH = json.loads((ROOT / "scripts" / "mouse_photo_urls.json").read_text(encoding="utf-8"))
BAD_HINTS = ("logo", "favicon", "share-default", "default-share", "placeholder", "sprite", ".svg", ".gif")


def get(url: str, accept: str = "*/*") -> tuple[bytes, str]:
    url = urllib.parse.quote(url, safe=":/?&=%#+,;@!~*'()")  # pages with ® or spaces in their path
    parts = urllib.parse.urlsplit(url)
    headers = {"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en"}
    headers["Referer"] = f"{parts.scheme}://{parts.netloc}/"  # some shops send another picture without it
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read(), resp.headers.get("Content-Type", "")


def meta_image(page_url: str) -> str | None:
    body, _ = get(page_url, "text/html")
    text = body.decode("utf-8", "replace")
    for prop in ("og:image", "og:image:secure_url", "twitter:image"):
        for pattern in (
            rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]*content=["\']([^"\']+)',
            rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']{prop}["\']',
        ):
            m = re.search(pattern, text, re.I)
            if m:
                url = urllib.parse.urljoin(page_url, html.unescape(m.group(1)).strip())
                if not any(h in url.lower() for h in BAD_HINTS):
                    return url
    return None


def download(url: str, dest_stem: Path) -> str | None:
    try:
        data, ctype = get(url, "image/avif,image/webp,image/png,image/jpeg,*/*")
    except Exception:
        return None
    if len(data) < 3000 or "html" in ctype:
        return None
    ext = {"image/png": ".png", "image/webp": ".webp", "image/avif": ".avif"}.get(ctype.split(";")[0].strip(), ".jpg")
    path = dest_stem.with_suffix(ext)
    path.write_bytes(data)
    return path.name


def fetch(product: dict) -> dict:
    pid = product["product_id"]
    page = (product.get("attributes") or {}).get("page_produit")
    entry: dict = {"product_id": pid, "name": product["name"], "page_produit": page, "candidates": []}
    if page:
        try:
            img = meta_image(page)
            if img:
                name = download(img, OUT / f"{pid}-maker")
                if name:
                    entry["candidates"].append({"file": name, "url": img, "from": "manufacturer"})
        except Exception as exc:  # dead page, timeout, TLS: try the search
            entry["page_error"] = type(exc).__name__
    for i, img in enumerate(SEARCH.get(str(pid), [])):
        name = download(img, OUT / f"{pid}-bing{i}")
        if name:
            entry["candidates"].append({"file": name, "url": img, "from": "bing"})
    print(f"{pid:>3} {product['name'][:40]:<40} {len(entry['candidates'])} image(s)", flush=True)
    return entry


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    products = json.loads(CATALOG.read_text(encoding="utf-8"))
    sources = OUT / "sources.json"
    if sys.argv[1:] == ["--missing"]:  # second pass: only the products left without any image
        only = {e["product_id"] for e in json.loads(sources.read_text()) if not e["candidates"]}
    else:
        only = {int(a) for a in sys.argv[1:]}
    if only:
        products = [p for p in products if p["product_id"] in only]
    with ThreadPoolExecutor(max_workers=8) as pool:
        entries = sorted(pool.map(fetch, products), key=lambda e: e["product_id"])
    previous = {e["product_id"]: e for e in json.loads(sources.read_text())} if only and sources.exists() else {}
    previous.update({e["product_id"]: e for e in entries})
    sources.write_text(json.dumps(sorted(previous.values(), key=lambda e: e["product_id"]), indent=1), encoding="utf-8")
    missing = [e["product_id"] for e in entries if not e["candidates"]]
    print(f"\n{len(entries) - len(missing)}/{len(entries)} products with at least one image. Missing: {missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

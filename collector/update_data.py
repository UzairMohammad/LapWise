#!/usr/bin/env python3
"""LapWise polite data collector (prototype).

Fetches laptop listings from sources whose robots.txt / terms allow
automated access, and normalizes them into the LapWise dataset schema:

  * Mega.pk   - new laptops   https://www.mega.pk/laptop-price-pakistan/
  * Shophive  - laptops       https://www.shophive.com/laptops-computers/laptops
                (pagination via ?p=2, ?p=3, ...)
  * NN Laptops - used laptops https://nnlaptops.com/shop/used-laptops
                (406 in stock on 2026-12-11, 60/page, ?page=2 pagination;
                robots.txt allows /shop/, terms silent on scraping)
  * ITStock   - used laptops  https://itstock.pk/product-category/used-laptops/
                (~63 products, WooCommerce, /page/2/ pagination;
                robots.txt allows the listing, terms silent on scraping)
  (Mega.pk has no used-laptops section - its Refurbished Laptops page
   showed 0 products on 2026-12-11 - so used stock comes from the two
   specialist used-laptop shops above instead.)
  * Mega.pk   - tablets       https://www.mega.pk/multimediatablets/
  * Shophive  - tablets       https://www.shophive.com/tablets
  * Mega.pk   - accessories   selected laptop-accessory subcategories
  * Shophive  - accessories   capped subset (not all 923 products)

Deliberately NOT targeted:
  * Paklap and Galaxy.pk - behind Cloudflare bot walls. We do not bypass
    bot checks.
  * Daraz and OLX - their terms prohibit automated collection.
  * Techmen - behind a Cloudflare block page (checked 2026-12-11).
  * Mohit Computers - catalogue is JS-rendered, plain HTML has no cards.

Politeness rules baked in:
  * identifiable User-Agent naming the project,
  * at least 2 seconds between requests (enforced, cannot be lowered),
  * configurable page cap, stops a source on HTTP 403/429,
  * validation gate: the live CSV is only replaced when at least
    --min-rows (default 50) valid rows (price + RAM + storage) were
    collected; otherwise the old data is kept and we exit nonzero,
  * atomic writes (temp file + rename) and a timestamped backup of the
    previous live CSV.

Usage:
  python update_data.py --dry-run            # fetch + parse, write nothing
  python update_data.py --limit 20           # cap collected rows (testing)
  python update_data.py --max-pages 3        # cap listing pages per source
  python update_data.py --if-due --months 3  # skip if data is < 3 months old
  python update_data.py                      # full collection + write

Outputs (dataset/processed/):
  lapwise_live.csv            laptops in the lapwise_original.csv schema
  tablets_accessories_live.csv tablets/accessories in the starter schema
  data_meta.json              {last_updated, sources, counts, ...}
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

COLLECTOR_VERSION = "0.3.0"
USER_AGENT = (
    "LapWiseDataCollector/0.1 "
    "(+https://github.com/UzairMohammad/LapWise; educational student project; "
    "polite rate-limited collection, contact via GitHub)"
)
MIN_DELAY_SECONDS = 2.0

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "dataset" / "processed"

# Exact schema of dataset/processed/lapwise_original.csv - do not reorder.
SCHEMA = [
    "Laptop_ID", "Brand", "Model", "Processor_Brand", "Processor_Model",
    "Processor_Generation", "Processor_Cores", "Processor_Threads", "RAM_GB",
    "RAM_Type", "Storage_GB", "Storage_Type", "GPU_Brand", "GPU_Model",
    "GPU_VRAM_GB", "GPU_Type", "Screen_Size_Inches", "Resolution",
    "Refresh_Rate_Hz", "Battery_Capacity_Wh", "Operating_System",
    "Laptop_Condition", "Warranty", "Price_PKR", "Original_Price_PKR",
    "Availability", "Retailer", "Product_URL", "Source_URL",
    "Collection_Date", "Data_Source_Type", "Discount_PKR", "Usage_Category",
]

SOURCES = [
    {
        "name": "Mega.pk (new)",
        "retailer": "Mega.pk",
        "condition": "New",
        "kind": "mega",
        "listing_url": "https://www.mega.pk/laptop-price-pakistan/",
        # page 1 is the base URL, page N is base + "N/"
        "page_url": lambda base, n: base if n == 1 else f"{base}{n}/",
    },
    {
        "name": "Shophive",
        "retailer": "Shophive",
        "condition": "New",
        "kind": "shophive",
        "listing_url": "https://www.shophive.com/laptops-computers/laptops",
        "page_url": lambda base, n: base if n == 1 else f"{base}?p={n}",
    },
    {
        "name": "NN Laptops (used)",
        "retailer": "NN Laptops",
        "condition": "Used",
        "kind": "nn",
        "listing_url": "https://nnlaptops.com/shop/used-laptops",
        "page_url": lambda base, n: base if n == 1 else f"{base}?page={n}",
        "max_pages": 8,        # 60/page -> up to ~480, cap below trims
        "source_cap": 400,
    },
    {
        "name": "ITStock (used)",
        "retailer": "ITStock",
        "condition": "Used",
        "kind": "itstock",
        "listing_url": "https://itstock.pk/product-category/used-laptops/",
        "page_url": lambda base, n: base if n == 1 else f"{base}page/{n}/",
        "max_pages": 6,        # 16/page, ~63 products observed
        "source_cap": 100,
    },
]

BRANDS = [
    "HP", "Lenovo", "Dell", "ASUS", "Acer", "Apple", "MSI", "Infinix",
    "Microsoft", "Samsung", "LG", "Huawei", "Xiaomi", "Razer", "Gigabyte",
    "Toshiba", "Fujitsu", "VAIO", "Honor",
]


# --------------------------------------------------------------------------
# Polite fetching
# --------------------------------------------------------------------------

class PoliteFetcher:
    """requests session with an identifiable UA and a hard rate limit."""

    def __init__(self, delay: float = MIN_DELAY_SECONDS, timeout: int = 30):
        self.delay = max(float(delay), MIN_DELAY_SECONDS)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-PK,en;q=0.9",
        })
        self._last_request_at = 0.0
        self.request_count = 0

    def get(self, url: str) -> str | None:
        """GET a page politely. Returns HTML text, or None on failure.

        HTTP 403/429 means the site does not want us there right now:
        we stop that source instead of retrying harder.
        """
        wait = self.delay - (time.monotonic() - self._last_request_at)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            print(f"  ! request failed for {url}: {exc}", file=sys.stderr)
            return None
        finally:
            self._last_request_at = time.monotonic()
            self.request_count += 1
        if resp.status_code in (403, 429):
            print(f"  ! HTTP {resp.status_code} for {url} - stopping this source.",
                  file=sys.stderr)
            return None
        if resp.status_code != 200:
            print(f"  ! HTTP {resp.status_code} for {url}", file=sys.stderr)
            return None
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text


# --------------------------------------------------------------------------
# Spec extraction helpers (regex fallbacks from titles / bullet text)
# --------------------------------------------------------------------------

def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_price(text: str, min_value: int = 5_000) -> int | None:
    """'507,999 - PKR' / 'Rs 160,999.00' / 'PKR 148,900' -> int rupees."""
    if not text:
        return None
    m = re.search(r"(?:Rs\.?|PKR)\s*([\d,]{3,})", text, re.I)
    if not m:
        m = re.search(r"([\d,]{3,})\s*(?:-|/)?\s*PKR", text, re.I)
    if not m:
        return None
    try:
        value = int(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if min_value <= value <= 5_000_000 else None


def parse_prices(text: str, min_value: int = 5_000) -> list[int]:
    """All Rs/PKR amounts in text, in order (sale cards show two)."""
    values = []
    for m in re.finditer(r"(?:Rs\.?|PKR)\s*([\d,]{3,})", text or "", re.I):
        try:
            v = int(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if min_value <= v <= 5_000_000:
            values.append(v)
    for m in re.finditer(r"([\d,]{3,})\s*(?:-|/)?\s*PKR", text or "", re.I):
        try:
            v = int(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if min_value <= v <= 5_000_000 and v not in values:
            values.append(v)
    return values


def current_price(text: str, min_value: int = 5_000) -> int | None:
    """Current selling price: on sale cards the lower of the two prices."""
    prices = parse_prices(text, min_value)
    return min(prices) if prices else None


def extract_brand_model(title: str) -> tuple[str, str]:
    title = clean_text(title)
    for brand in BRANDS:
        m = re.search(rf"\b{re.escape(brand)}\b", title, re.I)
        if m:
            model = clean_text(title[m.end():])
            # Model is the first chunk before spec separators.
            model = re.split(r"\s[-–|]\s|\s{2,}|,", model)[0].strip()
            # Trim trailing spec words that often follow the model name.
            model = re.split(
                r"\b(?:Intel|AMD|Core|Ryzen|Apple M\d|Celeron|Pentium)\b",
                model, flags=re.I)[0].strip(" -–")
            return ("ASUS" if brand.upper() == "ASUS" else brand.title()
                    if brand not in ("HP", "MSI", "LG") else brand), model
    return "", title


def extract_processor(text: str) -> tuple[str, str]:
    """Return (processor_brand, processor_model)."""
    patterns = [
        (r"Core\s+Ultra\s+[579]\s*\d{3}[A-Z]?", "Intel"),
        (r"Core\s+i[3579][-\s]?\d{4,5}[A-Z]{0,2}", "Intel"),
        (r"Core\s+[357]\s+\d{3}[A-Z]", "Intel"),
        (r"Ryzen\s+[3579]\s*\d{4}[A-Z]{0,2}", "AMD"),
        (r"Ryzen\s+[3579]\s+PRO\s*\d{4}[A-Z]?", "AMD"),
        (r"Apple\s+M[1234](?:\s+(?:Pro|Max|Ultra))?", "Apple"),
        (r"\bM[1234]\s+(?:Pro|Max|Ultra)\b", "Apple"),
        (r"Core\s+i[3579]\b", "Intel"),
        (r"Ryzen\s+[3579]\b", "AMD"),
        (r"\bM[1234]\b", "Apple"),
        (r"Celeron\s+\w+\d+", "Intel"),
        (r"Pentium\s+\w+\d+", "Intel"),
        (r"Athlon\s+\w+\d+", "AMD"),
        (r"Snapdragon\s+\w+\s*\w*", "Qualcomm"),
    ]
    for pattern, brand in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            model = clean_text(m.group(0))
            model = re.sub(r"core\s+i", "Core i", model, flags=re.I)
            return brand, model
    if re.search(r"\bintel\b", text, re.I):
        return "Intel", ""
    if re.search(r"\bamd\b", text, re.I):
        return "AMD", ""
    return "", ""


def extract_ram_gb(text: str) -> int | None:
    m = re.search(r"(\d{1,3})\s*GB\s*(?:LPDDR\dX?|DDR\d)?\s*(?:RAM|Memory)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:RAM|Memory)\s*[:\-]?\s*(\d{1,3})\s*GB", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d{1,3})\s*GB\s+(?:LPDDR\dX?|DDR\d)\b", text, re.I)
    if m:
        return int(m.group(1))
    # Pipe-separated titles: "... | 8GB | 256GB SSD" - first small GB
    # figure that is not the storage drive is the RAM.
    for m in re.finditer(r"\b(4|8|12|16|24|32|64)\s*GB\b(?!\s*(?:SSD|HDD|NVMe|eMMC))",
                         text, re.I):
        return int(m.group(1))
    return None


def extract_ram_type(text: str) -> str:
    m = re.search(r"\b(LPDDR\dX?|DDR\d)\b", text, re.I)
    return m.group(1).upper() if m else ""


def extract_storage(text: str) -> tuple[int | None, str]:
    """Return (storage_gb, storage_type). TB values are converted (1TB=1024)."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB)\s*(NVMe|SSD|HDD|eMMC)?", text, re.I)
    # Avoid matching the RAM figure: prefer a match that mentions a drive type
    # or is clearly large.
    candidates = list(re.finditer(
        r"(\d+(?:\.\d+)?)\s*(TB|GB)\s*(NVMe\s*SSD|NVMe|SSD|HDD|eMMC)?", text, re.I))
    chosen = None
    for cand in candidates:
        value = float(cand.group(1)) * (1024 if cand.group(2).upper() == "TB" else 1)
        drive = (cand.group(3) or "").lower()
        if drive or value >= 128:
            chosen = (int(value), drive)
            break
    if chosen is None:
        return None, ""
    gb, drive = chosen
    if "nvme" in drive:
        return gb, "NVMe SSD"
    if "ssd" in drive:
        return gb, "SSD"
    if "hdd" in drive:
        return gb, "HDD"
    if "emmc" in drive:
        return gb, "eMMC"
    return gb, "SSD"


def extract_gpu(text: str) -> tuple[str, str, int, str]:
    """Return (gpu_brand, gpu_model, vram_gb, gpu_type)."""
    m = re.search(r"\b(RTX|GTX)\s*(\d{4})\s*(Ti)?\b", text, re.I)
    if m:
        model = f"{m.group(1).upper()} {m.group(2)}" + (" Ti" if m.group(3) else "")
        vram_m = re.search(r"(\d{1,2})\s*GB\s*(?:GDDR\dX?|VRAM|Graphics)", text, re.I)
        vram = int(vram_m.group(1)) if vram_m else _default_vram(m.group(2))
        return "NVIDIA", model, vram, "Dedicated"
    m = re.search(r"Radeon\s+RX\s*(\d{4}[A-Z]*)", text, re.I)
    if m:
        return "AMD", f"Radeon RX {m.group(1)}", 8, "Dedicated"
    m = re.search(r"\b(Iris\s+Xe|UHD\s+Graphics|Intel\s+Graphics|"
                  r"Radeon\s+Graphics|Adreno\s+\w+)\b", text, re.I)
    if m:
        name = clean_text(m.group(1))
        brand = "AMD" if "radeon" in name.lower() else (
            "Qualcomm" if "adreno" in name.lower() else "Intel")
        return brand, name, 0, "Integrated"
    return "", "", 0, "Integrated"


def _default_vram(model_number: str) -> int:
    return {"3050": 4, "3060": 6, "3070": 8, "3080": 8, "4050": 6,
            "4060": 8, "4070": 8, "4080": 12, "4090": 16, "5050": 8,
            "5060": 8, "5070": 12, "1650": 4, "1660": 6}.get(model_number, 6)


def extract_screen(text: str) -> float | None:
    m = re.search(r"(\d{2}(?:\.\d)?)\s*(?:\"|inch|inches|”)", text, re.I)
    if m:
        value = float(m.group(1))
        if 10 <= value <= 20:
            return value
    return None


def extract_os(text: str) -> str:
    for pattern, name in [
        (r"Windows\s*11\s*Pro", "Windows 11 Pro"),
        (r"Windows\s*11", "Windows 11 Home"),
        (r"Windows\s*10\s*Pro", "Windows 10 Pro"),
        (r"Windows\s*10", "Windows 10 Home"),
        (r"FreeDOS\s*([\d.]+)?", "FreeDOS 3.0"),
        (r"\bDOS\b", "DOS"),
        (r"macOS|Mac\s*OS", "macOS"),
        (r"Chrome\s*OS", "ChromeOS"),
        (r"\bLinux\b", "Linux"),
    ]:
        if re.search(pattern, text, re.I):
            return name
    return ""


def extract_resolution(text: str) -> str:
    m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", text)
    if m:
        return f"{m.group(1)}x{m.group(2)}"
    if re.search(r"\b(2K|QHD)\b", text, re.I):
        return "2560x1440"
    if re.search(r"\b(4K|UHD)\b", text, re.I):
        return "3840x2160"
    if re.search(r"\bFHD\b", text, re.I):
        return "1920x1080"
    return ""


def estimate_cores_threads(processor_model: str) -> tuple[int, int]:
    """Rough defaults so numeric columns are never blank (app scores on them)."""
    m = processor_model.lower()
    if "i9" in m or "ryzen 9" in m or "ultra 9" in m:
        return 14, 20
    if "i7" in m or "ryzen 7" in m or "ultra 7" in m:
        return 10, 16
    if "i5" in m or "ryzen 5" in m or "ultra 5" in m:
        return 10, 12
    if "i3" in m or "ryzen 3" in m or "core 3" in m:
        return 6, 8
    if re.search(r"\bm[1234]\b", m):
        return 8, 8
    if "celeron" in m or "pentium" in m or "athlon" in m:
        return 4, 4
    return 4, 8


# --------------------------------------------------------------------------
# Listing parsers
# --------------------------------------------------------------------------

def _card_container(anchor, max_levels: int = 6, min_price: int = 5_000):
    """Climb from a product link to the smallest ancestor that has a price."""
    node = anchor
    for _ in range(max_levels):
        if node is None:
            break
        if parse_price(node.get_text(" ", strip=True), min_price):
            return node
        node = node.parent
    return anchor.parent


def parse_mega_listing(html: str, base_url: str) -> list[dict]:
    """Parse a Mega.pk listing page into raw listing dicts.

    Cards link to /laptop_products/{id}/{slug}.html and show the name,
    bullet specs (processor / RAM / screen / OS / storage) and a price
    like "507,999 - PKR".
    """
    soup = BeautifulSoup(html, "html.parser")
    results, seen = [], set()
    for anchor in soup.select('a[href*="/laptop_products/"]'):
        href = urljoin(base_url, anchor.get("href", ""))
        if href in seen:
            continue
        card = _card_container(anchor)
        text = clean_text(card.get_text(" ", strip=True)) if card else ""
        title = clean_text(anchor.get("title") or anchor.get_text(" ", strip=True))
        if not title:
            heading = card.find(["h2", "h3", "h4"]) if card else None
            title = clean_text(heading.get_text(" ", strip=True)) if heading else ""
        price = current_price(text)
        if not title or price is None:
            continue
        seen.add(href)
        results.append({
            "title": title,
            "spec_text": text,
            "price": price,
            "product_url": href,
            "availability": "Out of Stock" if re.search(
                r"out of stock|sold out", text, re.I) else "In Stock",
        })
    return results



def _shophive_card(anchor):
    """The single product card containing this anchor (never a grid)."""
    node = anchor.parent
    for _ in range(6):
        if node is None:
            break
        classes = node.get("class", []) if hasattr(node, "get") else []
        # Exact class token only: "product-item-name" (the h2 title) and
        # "product-items" (the grid) must NOT match - matching the title
        # element was why Shophive returned 0 listings on the first run.
        if "product-item" in classes:
            return node
        node = node.parent
    return anchor.parent

def parse_shophive_listing(html: str, base_url: str,
                           min_price: int = 5_000) -> list[dict]:
    """Parse a Shophive (Magento) listing page into raw listing dicts.

    Observed live 2026-12-11: server-rendered cards with an image link
    plus an h2 name link to a root-level slug (https://www.shophive.com/
    <slug>), price text like "Rs 1,399,999.00"; sale cards show a -12%
    badge and a second, higher Rs price (the current price is the lower
    one). Titles are long and spec-heavy.
    """
    soup = BeautifulSoup(html, "html.parser")
    results, seen = [], set()
    anchors = soup.select("a.product-item-link, .product-item-name a[href], "
                          ".product-item h2 a[href], li.product-item h2 a[href]")
    if not anchors:  # generic fallback: any anchor whose card has an Rs price
        anchors = soup.find_all("a", href=True)
    for anchor in anchors:
        href = urljoin(base_url, anchor.get("href", ""))
        parsed = urlparse(href)
        if parsed.netloc and "shophive.com" not in parsed.netloc:
            continue
        if href in seen or parsed.path in ("", "/"):
            continue
        card = _shophive_card(anchor)
        text = clean_text(card.get_text(" ", strip=True)) if card else ""
        title = clean_text(anchor.get("title") or anchor.get_text(" ", strip=True))
        if len(title) < 8 and card:
            heading = card.find("h2")
            if heading:
                title = clean_text(heading.get_text(" ", strip=True))
        price = current_price(text, min_price)
        if len(title) < 8 or price is None or re.search(
                r"coming soon", text, re.I):
            continue
        seen.add(href)
        results.append({
            "title": title,
            "spec_text": text,
            "price": price,
            "product_url": href,
            "availability": "Out of Stock" if re.search(
                r"out of stock|sold out", text, re.I) else "In Stock",
        })
    return results


def parse_nn_listing(html: str, base_url: str) -> list[dict]:
    """Parse an NN Laptops used-laptops listing page.

    Observed live 2026-12-11: 406 used laptops in stock, 60 cards/page,
    ?page=N pagination. Cards link to /product/<slug>, specs are embedded
    in the title ("HP 250 G9 | Core i3-1215U | 16GB RAM | 256GB SSD"),
    price like "Rs 80,000", sold-out cards are labelled - those are
    skipped so only buyable stock reaches the dataset.
    Card HTML shape is fixture-assumed from the rendered page; the first
    real run (and its WARNING line if this returns 0) confirms it.
    """
    soup = BeautifulSoup(html, "html.parser")
    results, seen = [], set()
    for anchor in soup.select('a[href*="/product/"]'):
        href = urljoin(base_url, anchor.get("href", ""))
        if href in seen:
            continue
        card = _card_container(anchor)
        text = clean_text(card.get_text(" ", strip=True)) if card else ""
        if re.search(r"sold\s*out|out of stock", text, re.I):
            seen.add(href)
            continue
        title = clean_text(anchor.get("title") or anchor.get_text(" ", strip=True))
        if len(title) < 8 and card:
            heading = card.find(["h2", "h3", "h4"])
            if heading:
                title = clean_text(heading.get_text(" ", strip=True))
        if len(title) < 8:
            img = anchor.find("img") or (card.find("img") if card else None)
            if img:
                title = clean_text(img.get("alt", ""))
        # Title may repeat inside card text with price appended; keep the
        # spec-bearing part before the Rs price.
        price = current_price(text)
        if len(title) < 8 or price is None:
            continue
        seen.add(href)
        results.append({
            "title": title,
            "spec_text": text,
            "price": price,
            "product_url": href,
            "availability": "In Stock",
            "condition": "Used",
        })
    return results


def parse_itstock_listing(html: str, base_url: str) -> list[dict]:
    """Parse an ITStock (WooCommerce) used-laptops listing page.

    Observed live 2026-12-11: ~63 used laptops, 16 cards/page,
    /page/N/ pagination, structured spec lines on each card
    (processor / RAM / storage / screen), price like "Rs 65,000";
    sale cards show old + current price (current = lower). Sold-out
    WooCommerce cards carry an outofstock class / "Out of stock" text
    and are skipped.
    Card HTML shape is standard WooCommerce; first real run confirms.
    """
    soup = BeautifulSoup(html, "html.parser")
    results, seen = [], set()
    anchors = soup.select(
        "li.product a.woocommerce-LoopProduct-link[href], "
        ".products .product h2 a[href], "
        "a.woocommerce-loop-product__link[href]")
    if not anchors:  # generic fallback: /product/ links with an Rs price
        anchors = [a for a in soup.find_all("a", href=True)
                   if "/product/" in urlparse(urljoin(base_url, a["href"])).path]
    for anchor in anchors:
        href = urljoin(base_url, anchor.get("href", ""))
        if href in seen or "/product/" not in urlparse(href).path:
            continue
        card = anchor
        for _ in range(5):
            if card is None:
                break
            classes = card.get("class", []) if hasattr(card, "get") else []
            if "product" in classes and card.name in ("li", "div"):
                break
            card = card.parent
        if card is None:
            card = _card_container(anchor)
        text = clean_text(card.get_text(" ", strip=True)) if card else ""
        classes = card.get("class", []) if card is not None and hasattr(card, "get") else []
        if "outofstock" in classes or re.search(r"out of stock|sold out", text, re.I):
            seen.add(href)
            continue
        title = ""
        if card:
            heading = card.select_one(
                ".woocommerce-loop-product__title, h2, h3")
            if heading:
                title = clean_text(heading.get_text(" ", strip=True))
        if len(title) < 5:
            title = clean_text(anchor.get("title")
                               or anchor.get_text(" ", strip=True))
        price = current_price(text)
        if len(title) < 5 or price is None:
            continue
        seen.add(href)
        results.append({
            "title": title,
            "spec_text": text,
            "price": price,
            "product_url": href,
            "availability": "In Stock",
            "condition": "Used",
        })
    return results


LISTING_PARSERS = {
    "mega": parse_mega_listing,
    "shophive": parse_shophive_listing,
    "nn": parse_nn_listing,
    "itstock": parse_itstock_listing,
}

def parse_spec_table(html: str) -> dict[str, str]:
    """Extract label -> value pairs from product-page spec tables.

    Handles Mega.pk's structured spec table and Shophive's Magento
    "More Information" table (th/td rows), plus dl/dt/dd layouts.
    """
    soup = BeautifulSoup(html, "html.parser")
    specs: dict[str, str] = {}
    for row in soup.select("table tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) >= 2:
            label = clean_text(cells[0].get_text(" ", strip=True)).rstrip(":")
            value = clean_text(cells[1].get_text(" ", strip=True))
            if label and value:
                specs[label.lower()] = value
    for dt in soup.select("dl dt"):
        dd = dt.find_next_sibling("dd")
        if dd:
            specs[clean_text(dt.get_text(" ", strip=True)).lower()] = \
                clean_text(dd.get_text(" ", strip=True))
    return specs


def parse_product_page(html: str, kind: str) -> dict:
    """Pull enrichment fields from a product page (spec table + full text)."""
    soup = BeautifulSoup(html, "html.parser")
    text = clean_text(soup.get_text(" ", strip=True))
    specs = parse_spec_table(html)
    spec_text = " ".join(f"{k}: {v}" for k, v in specs.items())
    condition = ""
    for key in ("condition", "laptop condition", "product condition"):
        if key in specs:
            condition = specs[key]
            break
    if not condition:
        m = re.search(r"\bCondition\s*[:\-]\s*(New|Used|Refurbished|Open Box)\b",
                      text, re.I)
        condition = m.group(1).title() if m else ""
    availability = "Out of Stock" if re.search(
        r"out of stock|sold out|currently unavailable", text, re.I) else "In Stock"
    return {
        "spec_text": f"{spec_text} {text[:4000]}",
        "price": parse_price(text),
        "condition": condition,
        "availability": availability,
        "specs": specs,
    }


# --------------------------------------------------------------------------
# Normalization into the LapWise schema
# --------------------------------------------------------------------------

def normalize(raw: dict, source: dict, source_url: str,
              today: date | None = None) -> dict:
    today = today or date.today()
    title = raw.get("title", "")
    text = f"{title} {raw.get('spec_text', '')}"
    brand, model = extract_brand_model(title)
    proc_brand, proc_model = extract_processor(text)
    ram = extract_ram_gb(text)
    storage_gb, storage_type = extract_storage(text)
    gpu_brand, gpu_model, vram, gpu_type = extract_gpu(text)
    if not gpu_brand:
        gpu_brand = proc_brand or "Intel"
        gpu_model = "Integrated Graphics"
    cores, threads = estimate_cores_threads(proc_model)
    price = raw.get("price")
    condition = raw.get("condition") or source["condition"]
    if condition.lower().startswith("used"):
        condition = "Used"
    elif condition.lower().startswith("refurb"):
        condition = "Refurbished"
    elif condition.lower().startswith("open"):
        condition = "Open Box"
    else:
        condition = "New" if condition.lower().startswith("new") else condition

    if gpu_type == "Dedicated" and vram >= 4:
        usage = "Gaming / 3D Workstation"
    elif brand == "Apple" or (price and price >= 350_000):
        usage = "Creator / Premium Ultrabook"
    else:
        usage = "Everyday Student / Office"

    fmt = lambda v: f"{v:,}" if isinstance(v, int) else ""
    return {
        "Laptop_ID": "",  # assigned after dedupe
        "Brand": brand,
        "Model": model,
        "Processor_Brand": proc_brand,
        "Processor_Model": proc_model,
        "Processor_Generation": "",
        "Processor_Cores": cores,
        "Processor_Threads": threads,
        "RAM_GB": ram if ram is not None else "",
        "RAM_Type": extract_ram_type(text) or ("Unified" if brand == "Apple"
                                              else "DDR4"),
        "Storage_GB": storage_gb if storage_gb is not None else "",
        "Storage_Type": storage_type or "SSD",
        "GPU_Brand": gpu_brand,
        "GPU_Model": gpu_model,
        "GPU_VRAM_GB": vram,
        "GPU_Type": gpu_type,
        "Screen_Size_Inches": extract_screen(text) or 15.6,
        "Resolution": extract_resolution(text) or "1920x1080",
        "Refresh_Rate_Hz": (int(re.search(r"(\d{2,3})\s*Hz", text).group(1))
                            if re.search(r"(\d{2,3})\s*Hz", text) else 60),
        "Battery_Capacity_Wh": 41.0,
        "Operating_System": extract_os(text) or "Windows 11 Home",
        "Laptop_Condition": condition,
        "Warranty": "Check with store",
        "Price_PKR": fmt(price),
        "Original_Price_PKR": fmt(price),
        "Availability": raw.get("availability") or "In Stock",
        "Retailer": source["retailer"],
        "Product_URL": raw.get("product_url", ""),
        "Source_URL": source_url,
        "Collection_Date": today.isoformat(),
        "Data_Source_Type": "Live Listing",
        "Discount_PKR": 0,
        "Usage_Category": usage,
        "_price_int": price,
    }


def is_valid(row: dict) -> bool:
    return bool(row.get("_price_int") and row.get("RAM_GB")
                and row.get("Storage_GB") and row.get("Brand"))


def deduplicate(rows: list[dict]) -> list[dict]:
    seen, unique = set(), []
    for row in rows:
        key = (row["Product_URL"].lower() if row["Product_URL"] else
               f"{row['Retailer']}|{row['Brand']}|{row['Model']}|{row['Price_PKR']}")
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    unique.sort(key=lambda r: (r["Retailer"], r["Brand"], r["Model"]))
    for i, row in enumerate(unique, start=1):
        row["Laptop_ID"] = f"LIVE-{i:03d}"
    return unique


# --------------------------------------------------------------------------
# Due check + atomic output
# --------------------------------------------------------------------------

def is_due(meta_path: Path, months: float, today: date | None = None) -> bool:
    """True if there is no meta file or last_updated is >= months old."""
    today = today or date.today()
    if not meta_path.exists():
        return True
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(str(meta["last_updated"])).date()
    except (ValueError, KeyError, json.JSONDecodeError):
        return True
    return (today - last).days >= months * 30.44


def _atomic_write(path: Path, write_fn) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        write_fn(fh)
    os.replace(tmp, path)


def write_outputs(rows: list[dict], output_dir: Path, source_counts: dict,
                  today: date | None = None,
                  product_rows: list[dict] | None = None,
                  product_counts: dict | None = None) -> tuple[Path, Path]:
    """Atomically write lapwise_live.csv + data_meta.json, backing up old CSV."""
    today = today or date.today()
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "lapwise_live.csv"
    meta_path = output_dir / "data_meta.json"

    if csv_path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = output_dir / f"lapwise_live_backup_{stamp}.csv"
        backup.write_bytes(csv_path.read_bytes())
        print(f"Backed up previous live data to {backup.name}")

    def write_csv(fh):
        writer = csv.DictWriter(fh, fieldnames=SCHEMA, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in SCHEMA})

    _atomic_write(csv_path, write_csv)

    if product_rows is not None:
        products_path = output_dir / "tablets_accessories_live.csv"
        if products_path.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = output_dir / f"tablets_accessories_live_backup_{stamp}.csv"
            backup.write_bytes(products_path.read_bytes())
            print(f"Backed up previous products data to {backup.name}")

        def write_products(fh):
            writer = csv.DictWriter(fh, fieldnames=PRODUCT_SCHEMA,
                                    extrasaction="ignore")
            writer.writeheader()
            for row in product_rows:
                writer.writerow({k: row.get(k, "") for k in PRODUCT_SCHEMA})

        _atomic_write(products_path, write_products)

    tablets = sum(1 for r in (product_rows or []) if r["Category"] == "Tablet")
    accessories = sum(1 for r in (product_rows or [])
                      if r["Category"] == "Accessory")
    meta = {
        "last_updated": today.isoformat(),
        "sources": sorted(source_counts.keys()),
        "counts": {**source_counts, "total": len(rows),
                   "laptops_total": len(rows), "tablets": tablets,
                   "accessories": accessories,
                   "products_total": tablets + accessories,
                   "product_sources": product_counts or {}},
        "collector_version": COLLECTOR_VERSION,
        "note": "Live listings collected politely from Mega.pk, Shophive, "
                "NN Laptops (used) and ITStock (used); "
                "the app should only switch to this data after validation.",
    }
    _atomic_write(meta_path, lambda fh: fh.write(json.dumps(meta, indent=2)))
    return csv_path, meta_path




# --------------------------------------------------------------------------
# Tablets & accessories
# --------------------------------------------------------------------------

PRODUCT_SCHEMA = [
    "Product_ID", "Category", "Type", "Brand", "Model", "Key_Specs",
    "Price_PKR", "Usage", "Condition", "Retailer", "Availability",
]

PRODUCT_BRANDS = [
    "Apple", "Samsung", "Xiaomi", "Redmi", "Huawei", "Honor", "Lenovo",
    "Infinix", "Tecno", "Realme", "OPPO", "Vivo", "Nokia", "Amazon",
    "Logitech", "Razer", "Redragon", "A4Tech", "Bloody", "HP", "Dell",
    "ASUS", "Acer", "MSI", "Ugreen", "Anker", "Baseus", "JBL", "Sony",
    "Audionic", "Ronin", "Dany", "Dahua", "Microsoft", "Google", "OnePlus",
]

# Mega accessory subcategory slugs verified live 2026-12-11:
# mouse /mouse/ (90), keyboard /laptopkeyboard/ (70), bags /laptopbag/
# (35), chargers /laptopcharger/ (60), headphones /headphones/ (76).
# Pagination assumed /<slug>/2/ style like other Mega listings
# (TODO(verify) on next run).
PRODUCT_SOURCES = [
    {"name": "Mega.pk tablets", "retailer": "Mega.pk", "kind": "mega",
     "category": "Tablet", "type": "Tablet", "cap_group": "tablets",
     "listing_url": "https://www.mega.pk/multimediatablets/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Shophive tablets", "retailer": "Shophive", "kind": "shophive",
     "category": "Tablet", "type": "Tablet", "cap_group": "tablets",
     "listing_url": "https://www.shophive.com/tablets",
     "page_url": lambda base, n: base if n == 1 else f"{base}?p={n}"},
    {"name": "Mega.pk mouse", "retailer": "Mega.pk", "kind": "mega",
     "category": "Accessory", "type": "Mouse", "cap_group": "accessories",
     "source_cap": 40,
     "listing_url": "https://www.mega.pk/mouse/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Mega.pk keyboard", "retailer": "Mega.pk", "kind": "mega",
     "category": "Accessory", "type": "Keyboard", "cap_group": "accessories",
     "source_cap": 40,
     "listing_url": "https://www.mega.pk/laptopkeyboard/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Mega.pk laptop bags", "retailer": "Mega.pk", "kind": "mega",
     "category": "Accessory", "type": "Bag", "cap_group": "accessories",
     "source_cap": 40,
     "listing_url": "https://www.mega.pk/laptopbag/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Mega.pk chargers", "retailer": "Mega.pk", "kind": "mega",
     "category": "Accessory", "type": "Charger", "cap_group": "accessories",
     "source_cap": 40,
     "listing_url": "https://www.mega.pk/laptopcharger/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Mega.pk headphone/mic", "retailer": "Mega.pk", "kind": "mega",
     "category": "Accessory", "type": "Audio", "cap_group": "accessories",
     "source_cap": 40,
     "listing_url": "https://www.mega.pk/headphones/",
     "page_url": lambda base, n: base if n == 1 else f"{base}{n}/"},
    {"name": "Shophive accessories", "retailer": "Shophive", "kind": "shophive",
     "category": "Accessory", "type": "", "cap_group": "accessories",
     "source_cap": 100,
     "listing_url": "https://www.shophive.com/laptops-computers/laptop-accessories",
     "page_url": lambda base, n: base if n == 1 else f"{base}?p={n}"},
]

# Shophive's tablet category is mixed with tablet accessories; these
# name keywords mark a listing as NOT a tablet.
TABLET_ACCESSORY_KEYWORDS = [
    "screen protector", "tempered glass", "glass protector", "pencil nib",
    "pencil tip", "replacement nibs", "nibs replacement", "stylus pen", "tablet case", "tablet cover", "flip cover",
    "keyboard case", "charger cable", "charging cable", "tablet stand",
    "tablet holder", "tablet pouch", "tablet bag", "tablet sleeve",
    "skin sticker", "protection film", "replacement nib",
]

ACCESSORY_TYPE_KEYWORDS = [
    ("cooling pad", "Cooling Pad"), ("mouse", "Mouse"),
    ("keyboard", "Keyboard"), ("headphone", "Audio"), ("headset", "Audio"),
    ("earbuds", "Audio"), ("earphone", "Audio"), ("webcam", "Webcam"),
    ("charger", "Charger"), ("adapter", "Charger"),
    ("backpack", "Bag"), ("laptop bag", "Bag"), ("sleeve", "Bag"),
    ("usb-c hub", "USB-C Hub"), ("usb hub", "USB-C Hub"), ("dock", "USB-C Hub"),
    ("monitor", "Monitor"), ("stand", "Stand"),
    ("external hard", "Storage"), ("flash drive", "Storage"),
    ("usb drive", "Storage"), ("battery", "Battery"),
]


def is_tablet_accessory(title: str) -> bool:
    lower = title.lower()
    return any(k in lower for k in TABLET_ACCESSORY_KEYWORDS)


def infer_accessory_type(title: str, default: str = "") -> str:
    lower = title.lower()
    for keyword, ptype in ACCESSORY_TYPE_KEYWORDS:
        if keyword in lower:
            return ptype
    return default or "Other"


def parse_mega_product_listing(html: str, base_url: str) -> list[dict]:
    """Mega.pk tablet/accessory cards.

    Product URL pattern for these categories was not verified live
    (TODO(verify)); accept any *_products/ style link or .html product
    link whose card carries a PKR price, excluding category links.
    COMING SOON / no-price cards are skipped.
    """
    soup = BeautifulSoup(html, "html.parser")
    results, seen = [], set()
    for anchor in soup.find_all("a", href=True):
        href = urljoin(base_url, anchor["href"])
        path = urlparse(href).path.lower()
        if not (re.search(r"_products?/", path) or path.endswith(".html")):
            continue
        if href in seen:
            continue
        card = _card_container(anchor, min_price=100)
        text = clean_text(card.get_text(" ", strip=True)) if card else ""
        title = clean_text(anchor.get("title") or anchor.get_text(" ", strip=True))
        if not title and card:
            heading = card.find(["h2", "h3", "h4"])
            title = clean_text(heading.get_text(" ", strip=True)) if heading else ""
        price = current_price(text, min_value=100)
        if len(title) < 5 or price is None or re.search(r"coming soon", text, re.I):
            continue
        bullets = [clean_text(li.get_text(" ", strip=True))
                   for li in (card.find_all("li") if card else [])]
        bullets = [b for b in bullets if b and parse_price(b, 100) is None]
        seen.add(href)
        results.append({
            "title": title, "spec_text": text, "bullets": bullets,
            "price": price, "product_url": href,
            "availability": "Out of Stock" if re.search(
                r"out of stock|sold out", text, re.I) else "In Stock",
        })
    return results


def _product_brand(title: str) -> str:
    for brand in PRODUCT_BRANDS:
        if re.search(rf"\b{re.escape(brand)}\b", title, re.I):
            return "ASUS" if brand == "ASUS" else brand
    first = clean_text(title).split(" ")[0] if title else ""
    return first.title() if first.isalpha() else ""


def _key_specs(raw: dict, category: str) -> str:
    bullets = [b for b in raw.get("bullets", []) if len(b) > 2][:5]
    if bullets:
        return " · ".join(bullets)
    text = f"{raw.get('title', '')} {raw.get('spec_text', '')}"
    parts = []
    screen = re.search(r"(\d{1,2}(?:\.\d)?)\s*(?:inch|\")", text, re.I)
    if screen:
        parts.append(f"{screen.group(1)}-inch display")
    ram = extract_ram_gb(text)
    if ram:
        parts.append(f"{ram} GB RAM")
    storage, _ = extract_storage(text)
    if storage and category == "Tablet":
        parts.append(f"{storage} GB storage")
    if re.search(r"\b4G\b|LTE", text, re.I):
        parts.append("4G")
    elif category == "Tablet" and re.search(r"wi-?fi", text, re.I):
        parts.append("Wi-Fi")
    if re.search(r"pencil|stylus|s pen", text, re.I) and category == "Tablet":
        parts.append("Stylus support")
    if re.search(r"wireless|bluetooth", text, re.I):
        parts.append("Wireless")
    if re.search(r"gaming", text, re.I):
        parts.append("Gaming")
    return " · ".join(parts) or clean_text(raw.get("title", ""))[:120]


def _product_usage(title: str, category: str, ptype: str) -> str:
    lower = title.lower()
    if category == "Tablet":
        if any(w in lower for w in ("pencil", "stylus", "s pen", "pro")):
            return "Drawing, Study, Office"
        if "gaming" in lower:
            return "Gaming, Entertainment, Study"
        return "Study, Entertainment, Office"
    if "gaming" in lower:
        return "Gaming"
    return {
        "Mouse": "Office, Study", "Keyboard": "Office, Programming",
        "Bag": "Office, Study", "Charger": "Study, Office",
        "Audio": "Entertainment, Study", "Webcam": "Office, Study",
        "Monitor": "Office, Programming", "Storage": "Office, Study",
        "Cooling Pad": "Gaming, Study", "Stand": "Office, Study",
        "USB-C Hub": "Office, Programming", "Battery": "Study, Office",
    }.get(ptype, "Office, Study")


def normalize_product(raw: dict, source: dict) -> dict | None:
    title = clean_text(raw.get("title", ""))
    category = source["category"]
    if category == "Tablet" and is_tablet_accessory(title):
        return None
    price = raw.get("price")
    if not title or not price:
        return None
    brand = _product_brand(title)
    model = title
    if brand and model.lower().startswith(brand.lower()):
        model = clean_text(model[len(brand):].lstrip(" -"))
    ptype = source.get("type") or infer_accessory_type(title)
    if category == "Accessory" and source.get("type"):
        ptype = source["type"]
    return {
        "Product_ID": "", "Category": category, "Type": ptype,
        "Brand": brand, "Model": model or title,
        "Key_Specs": _key_specs(raw, category),
        "Price_PKR": int(price),
        "Usage": _product_usage(title, category, ptype),
        "Condition": "New", "Retailer": source["retailer"],
        "Availability": raw.get("availability") or "In Stock",
        "_product_url": raw.get("product_url", ""),
    }


def deduplicate_products(rows: list[dict]) -> list[dict]:
    seen, unique = set(), []
    for row in rows:
        key = (row["_product_url"].lower() if row.get("_product_url") else
               f"{row['Retailer']}|{row['Category']}|{row['Model']}|{row['Price_PKR']}")
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    unique.sort(key=lambda r: (r["Category"], r["Type"], r["Price_PKR"]))
    tab = acc = 0
    for row in unique:
        if row["Category"] == "Tablet":
            tab += 1
            row["Product_ID"] = f"TAB-LIVE-{tab:03d}"
        else:
            acc += 1
            row["Product_ID"] = f"ACC-LIVE-{acc:03d}"
    return unique


def collect_products(fetcher: PoliteFetcher, max_pages: int,
                     max_tablets: int, max_accessories: int
                     ) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    counts: dict[str, int] = {}
    caps = {"tablets": max_tablets, "accessories": max_accessories}
    group_counts = {"tablets": 0, "accessories": 0}
    for source in PRODUCT_SOURCES:
        group = source["cap_group"]
        if group_counts[group] >= caps[group]:
            continue
        print(f"Source: {source['name']}")
        source_cap = source.get("source_cap")
        collected = 0
        for page in range(1, max_pages + 1):
            if group_counts[group] >= caps[group]:
                break
            if source_cap and collected >= source_cap:
                break
            url = source["page_url"](source["listing_url"], page)
            html = fetcher.get(url)
            if html is None:
                break
            if source["kind"] == "mega":
                found = parse_mega_product_listing(html, url)
            else:
                found = parse_shophive_listing(html, url, min_price=100)
            print(f"  page {page}: {len(found)} listings")
            if not found:
                break
            for raw in found:
                if group_counts[group] >= caps[group]:
                    break
                if source_cap and collected >= source_cap:
                    break
                row = normalize_product(raw, source)
                if row is None:
                    continue
                rows.append(row)
                collected += 1
                group_counts[group] += 1
        counts[source["name"]] = collected
        if collected == 0:
            print(f"  WARNING: source '{source['name']}' returned 0 listings "
                  f"from {source['listing_url']} - check the URL/parser; "
                  f"continuing with other sources.", file=sys.stderr)
    return deduplicate_products(rows), counts


# --------------------------------------------------------------------------
# Collection driver
# --------------------------------------------------------------------------

def collect(fetcher: PoliteFetcher, max_pages: int, limit: int | None,
            enrich: bool = True, today: date | None = None
            ) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    source_counts: dict[str, int] = {}
    for source in SOURCES:
        print(f"Source: {source['name']}")
        raw_listings: list[dict] = []
        source_pages = min(max_pages, source.get("max_pages", max_pages))
        for page in range(1, source_pages + 1):
            url = source["page_url"](source["listing_url"], page)
            html = fetcher.get(url)
            if html is None:
                break
            parser = LISTING_PARSERS[source["kind"]]
            found = parser(html, url)
            print(f"  page {page}: {len(found)} listings")
            if not found:
                break
            raw_listings.extend(found)
            if source.get("source_cap"):
                raw_listings = raw_listings[:source["source_cap"]]
                if len(raw_listings) >= source["source_cap"]:
                    break
            if limit and len(rows) + len(raw_listings) >= limit:
                break

        source_rows = []
        for raw in raw_listings:
            if limit and len(rows) + len(source_rows) >= limit:
                break
            row = normalize(raw, source, source["listing_url"], today)
            # Enrich from the product page only when key specs are missing.
            if enrich and not is_valid(row) and raw.get("product_url"):
                html = fetcher.get(raw["product_url"])
                if html:
                    detail = parse_product_page(html, source["kind"])
                    raw = {**raw,
                           "spec_text": f"{raw['spec_text']} {detail['spec_text']}",
                           "price": raw["price"] or detail["price"],
                           "condition": detail["condition"] or raw.get("condition", ""),
                           "availability": detail["availability"]}
                    row = normalize(raw, source, source["listing_url"], today)
            source_rows.append(row)
        rows.extend(source_rows)
        source_counts[source["name"]] = len(source_rows)
        if not source_rows:
            print(f"  WARNING: source '{source['name']}' returned 0 listings "
                  f"from {source['listing_url']} - check the URL/parser; "
                  f"continuing with other sources.", file=sys.stderr)
        if limit and len(rows) >= limit:
            break
    return rows, source_counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LapWise polite data collector")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch and parse, but write nothing")
    ap.add_argument("--limit", type=int, default=None,
                    help="maximum rows to collect (testing)")
    ap.add_argument("--max-pages", type=int, default=10,
                    help="maximum listing pages per source (default 10)")
    ap.add_argument("--delay", type=float, default=MIN_DELAY_SECONDS,
                    help="seconds between requests (minimum 2, enforced)")
    ap.add_argument("--min-rows", type=int, default=50,
                    help="minimum valid rows required to replace live data")
    ap.add_argument("--no-enrich", action="store_true",
                    help="do not fetch product pages for missing specs")
    ap.add_argument("--if-due", action="store_true",
                    help="skip collection if data is younger than --months")
    ap.add_argument("--months", type=float, default=3,
                    help="refresh interval in months for --if-due (default 3)")
    ap.add_argument("--max-tablets", type=int, default=200,
                    help="maximum tablets to collect (default 200)")
    ap.add_argument("--max-accessories", type=int, default=250,
                    help="maximum accessories to collect (default 250)")
    ap.add_argument("--min-products", type=int, default=30,
                    help="minimum valid tablet/accessory rows to replace data")
    ap.add_argument("--skip-products", action="store_true",
                    help="collect laptops only (old behaviour)")
    ap.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR,
                    help="where lapwise_live.csv and data_meta.json go")
    args = ap.parse_args(argv)

    meta_path = args.output_dir / "data_meta.json"
    if args.if_due and not is_due(meta_path, args.months):
        print(f"Data is younger than {args.months} months - skipping collection.")
        return 0

    fetcher = PoliteFetcher(delay=args.delay)
    rows, source_counts = collect(
        fetcher, max_pages=args.max_pages, limit=args.limit,
        enrich=not args.no_enrich)
    rows = deduplicate(rows)
    valid = [r for r in rows if is_valid(r)]
    print(f"\nCollected {len(rows)} unique rows "
          f"({fetcher.request_count} requests); {len(valid)} valid "
          f"(price + RAM + storage). Per source: {source_counts}")

    product_rows, product_counts = [], {}
    if not args.skip_products:
        product_rows, product_counts = collect_products(
            fetcher, max_pages=args.max_pages,
            max_tablets=args.max_tablets,
            max_accessories=args.max_accessories)
        tablets = sum(1 for r in product_rows if r["Category"] == "Tablet")
        print(f"Collected {len(product_rows)} tablets/accessories "
              f"({tablets} tablets, {len(product_rows) - tablets} accessories). "
              f"Per source: {product_counts}")

    if args.dry_run:
        for row in valid[:5]:
            print("  sample:", row["Brand"], row["Model"], "-",
                  row["Price_PKR"], "PKR,", row["RAM_GB"], "GB RAM,",
                  row["Storage_GB"], "GB,", row["Retailer"],
                  f"({row['Laptop_Condition']})")
        for row in product_rows[:5]:
            print("  product sample:", row["Category"], row["Type"],
                  row["Brand"], row["Model"][:60], "-", row["Price_PKR"],
                  "PKR,", row["Retailer"])
        print("Dry run: nothing written.")
        return 0

    if len(valid) < args.min_rows:
        print(f"VALIDATION FAILED: only {len(valid)} valid rows "
              f"(need >= {args.min_rows}). Old data kept, nothing written.",
              file=sys.stderr)
        return 1

    if not args.skip_products:
        tablets = sum(1 for r in product_rows if r["Category"] == "Tablet")
        if len(product_rows) < args.min_products or tablets < 10:
            print(f"VALIDATION FAILED: only {len(product_rows)} "
                  f"tablets/accessories ({tablets} tablets; need "
                  f">= {args.min_products} total and >= 10 tablets). "
                  f"Old data kept, nothing written.", file=sys.stderr)
            return 1

    csv_path, meta_path = write_outputs(
        valid, args.output_dir, source_counts,
        product_rows=None if args.skip_products else product_rows,
        product_counts=product_counts)
    print(f"Wrote {len(valid)} rows to {csv_path}")
    print(f"Wrote metadata to {meta_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

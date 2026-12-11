"""Offline parser tests for the LapWise collector.

Run from the collector/ folder:
    python -m unittest discover -s tests -v

No live site is contacted; fixtures in tests/fixtures/ were authored from
the card structures observed on Mega.pk and Shophive on 2026-12-10.
"""

import csv
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import update_data as ud

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 10)


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class MegaListingTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_mega_listing(
            load("mega_listing.html"), "https://www.mega.pk/laptop-price-pakistan/")

    def test_finds_all_cards(self):
        self.assertEqual(len(self.items), 3)

    def test_price_and_url(self):
        first = self.items[0]
        self.assertEqual(first["price"], 289999)
        self.assertEqual(
            first["product_url"],
            "https://www.mega.pk/laptop_products/12345/hp-victus-15-fa1093dx.html")

    def test_out_of_stock_detected(self):
        macbook = [i for i in self.items if "MacBook" in i["title"]][0]
        self.assertEqual(macbook["availability"], "Out of Stock")


class SourceUrlTests(unittest.TestCase):
    """URLs verified live 2026-12-11 after the first real run."""

    def test_laptop_source_urls(self):
        urls = {s["name"]: s["listing_url"] for s in ud.SOURCES}
        self.assertEqual(urls["Mega.pk (new)"],
                         "https://www.mega.pk/laptop-price-pakistan/")
        self.assertEqual(urls["Shophive"],
                         "https://www.shophive.com/laptops-computers/laptops")
        # Used laptops come from specialist shops (robots allow, terms
        # silent); Daraz/OLX prohibit automated collection, Techmen is
        # Cloudflare-blocked - none of those may appear as sources.
        self.assertEqual(urls["NN Laptops (used)"],
                         "https://nnlaptops.com/shop/used-laptops")
        self.assertEqual(urls["ITStock (used)"],
                         "https://itstock.pk/product-category/used-laptops/")
        for banned in ("daraz", "olx", "techmen", "paklap", "galaxy"):
            self.assertFalse(any(banned in u for u in urls.values()), banned)
        used = [x for x in ud.SOURCES if x["condition"] == "Used"]
        self.assertEqual({x["retailer"] for x in used},
                         {"NN Laptops", "ITStock"})

    def test_product_source_urls(self):
        urls = {s["name"]: s["listing_url"] for s in ud.PRODUCT_SOURCES}
        self.assertEqual(urls["Mega.pk tablets"],
                         "https://www.mega.pk/multimediatablets/")
        self.assertEqual(urls["Shophive tablets"],
                         "https://www.shophive.com/tablets")
        self.assertEqual(urls["Shophive accessories"],
                         "https://www.shophive.com/laptops-computers/laptop-accessories")
        self.assertEqual(urls["Mega.pk mouse"], "https://www.mega.pk/mouse/")
        self.assertEqual(urls["Mega.pk keyboard"],
                         "https://www.mega.pk/laptopkeyboard/")
        self.assertEqual(urls["Mega.pk laptop bags"],
                         "https://www.mega.pk/laptopbag/")
        self.assertEqual(urls["Mega.pk chargers"],
                         "https://www.mega.pk/laptopcharger/")
        self.assertEqual(urls["Mega.pk headphone/mic"],
                         "https://www.mega.pk/headphones/")


class ShophiveListingTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_shophive_listing(
            load("shophive_listing.html"),
            "https://www.shophive.com/laptops-computers/laptops")

    def test_finds_all_cards(self):
        self.assertEqual(len(self.items), 3)

    def test_rs_price_format(self):
        self.assertEqual(self.items[0]["price"], 234999)
        self.assertEqual(self.items[1]["price"], 148900)

    def test_sale_card_takes_lower_current_price(self):
        # First card: -12% badge, Rs 234,999 current vs Rs 266,999 old.
        self.assertEqual(self.items[0]["price"], 234999)
        self.assertEqual(
            ud.current_price("Rs 234,999.00 Rs 266,999.00"), 234999)


class ProductPageTests(unittest.TestCase):
    def test_mega_product_spec_table(self):
        detail = ud.parse_product_page(load("mega_product.html"), "mega")
        self.assertEqual(detail["condition"], "Used")
        self.assertEqual(detail["availability"], "In Stock")
        self.assertEqual(detail["specs"]["ram"], "16GB DDR4")

    def test_shophive_more_information_table(self):
        detail = ud.parse_product_page(load("shophive_product.html"), "shophive")
        self.assertEqual(detail["availability"], "In Stock")
        self.assertIn("RTX 3050", detail["specs"]["graphics card"])


class NormalizeTests(unittest.TestCase):
    def _row(self, fixture, parser, base, source):
        raw = parser(load(fixture), base)[0]
        return ud.normalize(raw, source, base, today=TODAY)

    def test_mega_row_matches_schema(self):
        row = self._row("mega_listing.html", ud.parse_mega_listing,
                        "https://www.mega.pk/laptop-price-pakistan/",
                        ud.SOURCES[0])
        for column in ud.SCHEMA:
            self.assertIn(column, row)
        self.assertEqual(row["Brand"], "HP")
        self.assertEqual(row["RAM_GB"], 16)
        self.assertEqual(row["Storage_GB"], 512)
        self.assertEqual(row["Storage_Type"], "NVMe SSD")
        self.assertEqual(row["GPU_Model"], "RTX 4050")
        self.assertEqual(row["GPU_VRAM_GB"], 6)
        self.assertEqual(row["GPU_Type"], "Dedicated")
        self.assertEqual(row["Price_PKR"], "289,999")
        self.assertEqual(row["Laptop_Condition"], "New")
        self.assertEqual(row["Retailer"], "Mega.pk")
        self.assertEqual(row["Data_Source_Type"], "Live Listing")
        self.assertEqual(row["Collection_Date"], "2026-12-10")
        self.assertEqual(row["Usage_Category"], "Gaming / 3D Workstation")
        self.assertTrue(ud.is_valid(row))

    def test_used_condition_from_source(self):
        used_source = {"name": "Used (test)", "retailer": "Mega.pk",
                       "condition": "Used", "kind": "mega"}
        row = self._row("mega_used_listing.html", ud.parse_mega_listing,
                        "https://www.mega.pk/laptop-price-pakistan/",
                        used_source)
        self.assertEqual(row["Brand"], "Dell")
        self.assertEqual(row["Laptop_Condition"], "Used")

    def test_shophive_title_specs_extracted(self):
        row = self._row("shophive_listing.html", ud.parse_shophive_listing,
                        "https://www.shophive.com/laptops-computers/laptops",
                        ud.SOURCES[1])
        self.assertEqual(row["Brand"], "ASUS")
        self.assertEqual(row["Processor_Model"], "Core i5-12500H")
        self.assertEqual(row["RAM_GB"], 16)
        self.assertEqual(row["Storage_GB"], 512)
        self.assertEqual(row["Screen_Size_Inches"], 15.6)
        self.assertEqual(row["Refresh_Rate_Hz"], 144)
        self.assertEqual(row["Operating_System"], "Windows 11 Home")

    def test_tb_storage_converted(self):
        items = ud.parse_shophive_listing(
            load("shophive_listing.html"),
            "https://www.shophive.com/laptops-computers/laptops")
        row = ud.normalize(items[2], ud.SOURCES[1],
                           "https://www.shophive.com/laptops-computers/laptops",
                           today=TODAY)
        self.assertEqual(row["Storage_GB"], 1024)


class PipelineTests(unittest.TestCase):
    def _valid_rows(self, n=3):
        raw = ud.parse_mega_listing(
            load("mega_listing.html"), "https://www.mega.pk/laptop-price-pakistan/")
        rows = [ud.normalize(r, ud.SOURCES[0],
                             "https://www.mega.pk/laptop-price-pakistan/",
                             today=TODAY) for r in raw]
        return ud.deduplicate(rows)[:n]

    def test_deduplicate_and_ids(self):
        rows = self._valid_rows()
        doubled = ud.deduplicate(rows + rows)
        self.assertEqual(len(doubled), len(rows))
        self.assertEqual(doubled[0]["Laptop_ID"], "LIVE-001")

    def test_atomic_write_and_meta(self):
        rows = self._valid_rows()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            csv_path, meta_path = ud.write_outputs(
                rows, out, {"Mega.pk (new)": len(rows)}, today=TODAY)
            with open(csv_path, newline="", encoding="utf-8") as fh:
                written = list(csv.DictReader(fh))
            self.assertEqual(len(written), len(rows))
            self.assertEqual(list(written[0].keys()), ud.SCHEMA)
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["last_updated"], "2026-12-10")
            self.assertEqual(meta["counts"]["total"], len(rows))
            # Second write keeps a timestamped backup of the first.
            ud.write_outputs(rows, out, {"Mega.pk (new)": len(rows)}, today=TODAY)
            backups = list(out.glob("lapwise_live_backup_*.csv"))
            self.assertEqual(len(backups), 1)

    def test_due_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "data_meta.json"
            self.assertTrue(ud.is_due(meta, 6, today=TODAY))  # no meta yet
            meta.write_text(json.dumps({"last_updated": "2026-12-01"}))
            self.assertFalse(ud.is_due(meta, 6, today=TODAY))  # 9 days old
            meta.write_text(json.dumps({"last_updated": "2026-05-01"}))
            self.assertTrue(ud.is_due(meta, 6, today=TODAY))  # >6 months old

    def test_if_due_skips_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "data_meta.json").write_text(
                json.dumps({"last_updated": date.today().isoformat()}))
            rc = ud.main(["--if-due", "--months", "6",
                          "--output-dir", str(out)])
            self.assertEqual(rc, 0)
            self.assertFalse((out / "lapwise_live.csv").exists())


class ExtractorTests(unittest.TestCase):
    def test_price_formats(self):
        self.assertEqual(ud.parse_price("507,999 - PKR"), 507999)
        self.assertEqual(ud.parse_price("Rs 160,999.00"), 160999)
        self.assertEqual(ud.parse_price("PKR 148,900"), 148900)
        self.assertIsNone(ud.parse_price("Call for price"))

    def test_ram_not_confused_with_storage(self):
        text = "16GB RAM 512GB SSD"
        self.assertEqual(ud.extract_ram_gb(text), 16)
        self.assertEqual(ud.extract_storage(text)[0], 512)


class MegaTabletTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_mega_product_listing(
            load("mega_tablet_listing.html"), "https://www.mega.pk/multimediatablets/")
        self.source = ud.PRODUCT_SOURCES[0]

    def test_coming_soon_skipped(self):
        self.assertEqual(len(self.items), 2)

    def test_normalize_tablet(self):
        row = ud.normalize_product(self.items[0], self.source)
        self.assertEqual(row["Category"], "Tablet")
        self.assertEqual(row["Type"], "Tablet")
        self.assertEqual(row["Brand"], "Apple")
        self.assertEqual(row["Price_PKR"], 269999)
        self.assertEqual(row["Retailer"], "Mega.pk")
        self.assertIn("11 inch Screen", row["Key_Specs"])


class MegaAccessoryTests(unittest.TestCase):
    def test_mouse_cards_and_low_prices(self):
        items = ud.parse_mega_product_listing(
            load("mega_accessory_listing.html"), "https://www.mega.pk/mouse/")
        self.assertEqual(len(items), 2)
        source = [s for s in ud.PRODUCT_SOURCES if s["name"] == "Mega.pk mouse"][0]
        row = ud.normalize_product(items[0], source)
        self.assertEqual(row["Type"], "Mouse")
        self.assertEqual(row["Brand"], "Logitech")
        self.assertEqual(row["Price_PKR"], 4499)
        self.assertIn("Wireless", row["Key_Specs"])


class ShophiveTabletTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_shophive_listing(
            load("shophive_tablet_listing.html"),
            "https://www.shophive.com/tablets", min_price=100)
        self.source = ud.PRODUCT_SOURCES[1]

    def test_no_price_card_skipped(self):
        titles = [i["title"] for i in self.items]
        self.assertFalse(any("MatePad" in t for t in titles))

    def test_mixed_category_accessories_filtered(self):
        rows = [ud.normalize_product(i, self.source) for i in self.items]
        rows = [r for r in rows if r]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["Category"] == "Tablet" for r in rows))
        self.assertEqual(rows[0]["Brand"], "Apple")


class ShophiveAccessoryTests(unittest.TestCase):
    def test_accessory_cards_and_type_inference(self):
        items = ud.parse_shophive_listing(
            load("shophive_accessory_listing.html"),
            "https://www.shophive.com/laptops-computers/laptop-accessories",
            min_price=100)
        self.assertEqual(len(items), 2)
        source = ud.PRODUCT_SOURCES[-1]
        rows = [ud.normalize_product(i, source) for i in items]
        self.assertEqual(rows[1]["Type"], "Charger")
        self.assertEqual(rows[1]["Brand"], "Ugreen")


class ProductWriteTests(unittest.TestCase):
    def test_products_csv_and_meta_counts(self):
        products = []
        for i in range(12):
            products.append({"Product_ID": f"TAB-LIVE-{i+1:03d}",
                             "Category": "Tablet", "Type": "Tablet",
                             "Brand": "Apple", "Model": f"iPad {i}",
                             "Key_Specs": "10 inch", "Price_PKR": 100000,
                             "Usage": "Study", "Condition": "New",
                             "Retailer": "Mega.pk", "Availability": "In Stock",
                             "_product_url": f"https://example.test/{i}"})
        for i in range(20):
            products.append({"Product_ID": f"ACC-LIVE-{i+1:03d}",
                             "Category": "Accessory", "Type": "Mouse",
                             "Brand": "Logitech", "Model": f"M{i}",
                             "Key_Specs": "Wireless", "Price_PKR": 3000,
                             "Usage": "Office", "Condition": "New",
                             "Retailer": "Shophive", "Availability": "In Stock",
                             "_product_url": f"https://example.test/a{i}"})
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            ud.write_outputs([], out, {}, today=TODAY,
                             product_rows=products,
                             product_counts={"Mega.pk tablets": 12})
            with open(out / "tablets_accessories_live.csv", newline="",
                      encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 32)
            self.assertEqual(list(rows[0].keys()), ud.PRODUCT_SCHEMA)
            meta = json.loads((out / "data_meta.json").read_text())
            self.assertEqual(meta["counts"]["tablets"], 12)
            self.assertEqual(meta["counts"]["accessories"], 20)
            self.assertEqual(meta["last_updated"], TODAY.isoformat())

    def test_deduplicate_products_ids(self):
        source = ud.PRODUCT_SOURCES[0]
        raw = {"title": "Apple iPad Air", "spec_text": "", "bullets": [],
               "price": 200000, "product_url": "https://www.mega.pk/x.html",
               "availability": "In Stock"}
        rows = ud.deduplicate_products(
            [ud.normalize_product(raw, source)] * 2)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Product_ID"], "TAB-LIVE-001")


class ZeroListingWarningTests(unittest.TestCase):
    def test_zero_source_warns_but_continues(self):
        class EmptyFetcher:
            request_count = 0
            def get(self, url):
                self.request_count += 1
                return "<html><body>No products</body></html>"
        err = io.StringIO()
        with redirect_stderr(err):
            rows, counts = ud.collect(EmptyFetcher(), max_pages=1,
                                      limit=None, enrich=False, today=TODAY)
        self.assertEqual(rows, [])
        self.assertTrue(all(v == 0 for v in counts.values()))
        self.assertIn("WARNING", err.getvalue())
        self.assertIn("0 listings", err.getvalue())


if __name__ == "__main__":
    unittest.main()


class NNUsedListingTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_nn_listing(
            load("nn_used_listing.html"),
            "https://nnlaptops.com/shop/used-laptops")

    def test_sold_out_skipped_and_specs_in_title(self):
        self.assertEqual(len(self.items), 2)  # MacBook sold out
        hp = self.items[0]
        self.assertEqual(hp["price"], 80000)
        self.assertEqual(hp["condition"], "Used")
        self.assertTrue(hp["product_url"].endswith(
            "/product/hp-250-g9-core-i3-1215u"))

    def test_normalize_used_row(self):
        source = [x for x in ud.SOURCES if x["kind"] == "nn"][0]
        row = ud.normalize(self.items[1], source, source["listing_url"],
                           today=TODAY)
        self.assertEqual(row["Laptop_Condition"], "Used")
        self.assertEqual(row["Retailer"], "NN Laptops")
        self.assertEqual(row["Data_Source_Type"], "Live Listing")
        self.assertEqual(int(row["RAM_GB"]), 8)
        self.assertEqual(int(row["Storage_GB"]), 256)
        self.assertTrue(ud.is_valid(row))
        self.assertEqual(set(ud.SCHEMA) - set(row), set())


class ITStockUsedListingTests(unittest.TestCase):
    def setUp(self):
        self.items = ud.parse_itstock_listing(
            load("itstock_used_listing.html"),
            "https://itstock.pk/product-category/used-laptops/")

    def test_out_of_stock_skipped_sale_price_lower(self):
        self.assertEqual(len(self.items), 2)
        prices = {i["title"]: i["price"] for i in self.items}
        self.assertEqual(prices["Dell Latitude 3300"], 65000)
        self.assertEqual(prices["Dell Latitude 7270"], 60000)  # sale price

    def test_normalize_used_row(self):
        source = [x for x in ud.SOURCES if x["kind"] == "itstock"][0]
        row = ud.normalize(self.items[0], source, source["listing_url"],
                           today=TODAY)
        self.assertEqual(row["Brand"], "Dell")
        self.assertEqual(row["Laptop_Condition"], "Used")
        self.assertEqual(row["Retailer"], "ITStock")
        self.assertEqual(int(row["RAM_GB"]), 8)
        self.assertEqual(int(row["Storage_GB"]), 256)
        self.assertTrue(ud.is_valid(row))

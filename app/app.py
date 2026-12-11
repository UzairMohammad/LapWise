import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import quote_plus
import pandas as pd
from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATASET_DIR = os.path.join(BASE_DIR, "dataset", "processed")
CLEANED_DATASET_PATH = os.path.join(DATASET_DIR, "lapwise_cleaned.csv")
ORIGINAL_DATASET_PATH = os.path.join(DATASET_DIR, "lapwise_original.csv")
PRODUCTS_DATASET_PATH = os.path.join(DATASET_DIR, "tablets_accessories.csv")
PRODUCTS_LIVE_DATASET_PATH = os.path.join(DATASET_DIR, "tablets_accessories_live.csv")
LIVE_DATASET_PATH = os.path.join(DATASET_DIR, "lapwise_live.csv")
DATA_META_PATH = os.path.join(DATASET_DIR, "data_meta.json")


def _load_env_file(path):
    """Load KEY=VALUE lines from a local .env file (never committed/shared)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(os.path.join(BASE_DIR, ".env"))
# Free Gemini API key from Google AI Studio - see README.txt. Optional:
# without it the assistant still works in offline dataset mode.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()

app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=STATIC_DIR)

@app.context_processor
def inject_data_info():
    return {"data_last_updated": DATA_LAST_UPDATED}

def load_csv(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"Dataset file not found: {path}")
    data = pd.read_csv(path)
    for col in ["Price_PKR", "Original_Price_PKR", "Discount_PKR"]:
        if col in data.columns:
            data[col] = pd.to_numeric(
                data[col].astype(str).str.replace(",", "", regex=False),
                errors="coerce"
            )
    if "Laptop_ID" in data.columns:
        data["Laptop_ID"] = data["Laptop_ID"].astype(str).str.strip()
    return data

df = load_csv(CLEANED_DATASET_PATH)
original_df = load_csv(ORIGINAL_DATASET_PATH)
DATA_LAST_UPDATED = None
try:
    if os.path.exists(LIVE_DATASET_PATH):
        _live_df = load_csv(LIVE_DATASET_PATH)
        if len(_live_df.dropna(subset=["Price_PKR"])) >= 50:
            original_df = _live_df
    if os.path.exists(DATA_META_PATH):
        with open(DATA_META_PATH, encoding="utf-8") as _meta_file:
            DATA_LAST_UPDATED = json.load(_meta_file).get("last_updated")
except Exception:
    DATA_LAST_UPDATED = DATA_LAST_UPDATED or None
products_df = (load_csv(PRODUCTS_DATASET_PATH)
               if os.path.exists(PRODUCTS_DATASET_PATH)
               else pd.DataFrame(columns=["Product_ID", "Category", "Type", "Brand",
                                          "Model", "Key_Specs", "Price_PKR",
                                          "Usage", "Condition"]))
try:
    if os.path.exists(PRODUCTS_LIVE_DATASET_PATH):
        _live_products_df = load_csv(PRODUCTS_LIVE_DATASET_PATH)
        if len(_live_products_df.dropna(subset=["Price_PKR"])) >= 30:
            products_df = _live_products_df
except Exception:
    pass  # starter catalogue stays in use
if "Price_PKR" in original_df.columns:
    original_df = original_df.dropna(subset=["Price_PKR"]).copy()

# A normalized ID column prevents comparison failures caused by spaces or mixed ID types.
for frame in (df, original_df):
    if "Laptop_ID" in frame.columns:
        frame["Laptop_ID"] = frame["Laptop_ID"].astype(str).str.strip()

def safe_records(frame):
    return frame.fillna("N/A").to_dict("records")

def add_value_scores(frame):
    """Calculate a relative dataset-based value score from 0 to 100."""
    work = frame.copy()

    # Always create the column, including when there are no matching rows.
    if work.empty:
        work["Value_Score"] = pd.Series(dtype="float64")
        return work

    def numeric_column(column):
        if column in work.columns:
            return pd.to_numeric(work[column], errors="coerce").fillna(0)
        return pd.Series(0, index=work.index, dtype="float64")

    price = numeric_column("Price_PKR")
    ram = numeric_column("RAM_GB")
    storage = numeric_column("Storage_GB")
    cores = numeric_column("Processor_Cores")
    gpu = numeric_column("GPU_VRAM_GB")

    def normalize(series):
        low, high = series.min(), series.max()
        if pd.notna(low) and pd.notna(high) and high > low:
            return (series - low) / (high - low)
        return pd.Series(0, index=series.index, dtype="float64")

    performance = (
        normalize(ram) + normalize(storage) +
        normalize(cores) + normalize(gpu)
    ) / 4

    affordability = 1 - normalize(price)
    work["Value_Score"] = (
        (performance * 0.65 + affordability * 0.35) * 100
    ).round().clip(0, 100)

    return work

def records_with_scores(frame):
    return add_value_scores(frame).fillna("N/A").to_dict("records")

def get_dropdown_values(column, limit=100):
    if column not in df.columns:
        return []
    values = df[column].dropna().unique().tolist()
    try:
        values = sorted(values, key=lambda x: float(x))
    except (TypeError, ValueError):
        values = sorted(values, key=lambda x: str(x).lower())
    return [str(v) for v in values[:limit]]


@app.route("/sw.js")
def service_worker():
    response = send_from_directory(STATIC_DIR, "sw.js", mimetype="application/javascript")
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response

@app.route("/icons/<name>")
def app_icon(name):
    try:
        from icons_data import ICONS
    except ImportError:
        from app.icons_data import ICONS
    data = ICONS.get(name)
    if not data:
        abort(404)
    import base64 as _b64
    return Response(_b64.b64decode(data), mimetype="image/png")

@app.route("/manifest.webmanifest")
def web_manifest():
    return send_from_directory(STATIC_DIR, "manifest.webmanifest", mimetype="application/manifest+json")

@app.route("/privacy")
def privacy():
    return render_template("privacy.html")

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/budget-finder", methods=["GET", "POST"])
def budget_finder():
    laptops, budget, message = [], None, ""
    budget_raw = ""
    if request.method == "POST":
        budget_raw = request.form.get("budget", "").strip()
        budget = parse_budget_value(budget_raw)
        if budget is None:
            message = ("Budget samajh nahi aaya — aise likhein: 50000, 50k "
                       "ya 1.5 lakh.")
        else:
            matches = original_df[original_df["Price_PKR"] <= budget].copy()
            # Low student budgets: used laptops first (best value there).
            if budget <= 100000 and "Laptop_Condition" in matches.columns:
                matches["_used_first"] = (~matches["Laptop_Condition"]
                    .astype(str).str.lower()
                    .isin(["used", "refurbished"])).astype(int)
                matches = matches.sort_values(
                    ["_used_first", "Price_PKR"], ascending=[True, False])
            else:
                matches = matches.sort_values("Price_PKR", ascending=False)
            laptops = records_with_scores(matches.head(30))
            if not laptops:
                cheapest = original_df["Price_PKR"].min()
                message = ("Is budget mein laptop nahi mila. Sab se sasta "
                           "laptop PKR {:,.0f} ka hai — budget thora barha "
                           "kar try karein.").format(cheapest)
    return render_template("budget_finder.html", laptops=laptops,
                           budget=budget, budget_raw=budget_raw,
                           message=message)

@app.route("/laptop/<laptop_id>")
def laptop_details(laptop_id):
    target = str(laptop_id).strip()
    matches = original_df[original_df["Laptop_ID"].astype(str).str.strip() == target]
    if matches.empty:
        abort(404)
    laptop = matches.iloc[0].fillna("N/A").to_dict()
    specification_sections = {
        "Overview": [("Laptop ID","Laptop_ID"),("Brand","Brand"),("Model","Model"),("Condition","Laptop_Condition"),("Availability","Availability"),("Retailer","Retailer")],
        "Processor": [("Processor Brand","Processor_Brand"),("Processor Model","Processor_Model"),("Generation","Processor_Generation"),("Cores","Processor_Cores"),("Threads","Processor_Threads")],
        "Memory & Storage": [("RAM","RAM_GB"),("RAM Type","RAM_Type"),("Storage","Storage_GB"),("Storage Type","Storage_Type")],
        "Graphics": [("GPU Brand","GPU_Brand"),("GPU Model","GPU_Model"),("GPU VRAM","GPU_VRAM_GB"),("GPU Type","GPU_Type")],
        "Display": [("Screen Size","Screen_Size_Inches"),("Resolution","Resolution"),("Refresh Rate","Refresh_Rate_Hz")],
        "Battery & Software": [("Battery Capacity","Battery_Capacity_Wh"),("Operating System","Operating_System")],
        "Warranty": [("Warranty","Warranty")]
    }
    return render_template("laptop_details.html", laptop=laptop, specification_sections=specification_sections)

@app.route("/recommendations", methods=["GET", "POST"])
def recommendations():
    laptops = []
    usage = ""
    message = ""

    if request.method == "POST":
        usage = request.form.get("usage", "").strip()
        work = original_df.copy()

        # Safely convert numeric specification columns.
        for column in ["RAM_GB", "Processor_Cores", "GPU_VRAM_GB", "Storage_GB"]:
            if column in work.columns:
                work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
            else:
                work[column] = 0

        rules = {
            "Programming": (work["RAM_GB"] >= 8) & (work["Processor_Cores"] >= 4),
            "Gaming": (work["GPU_VRAM_GB"] >= 4) & (work["RAM_GB"] >= 16),
            "AI / Machine Learning": (work["GPU_VRAM_GB"] >= 6) & (work["RAM_GB"] >= 16),
            "Video Editing": (work["RAM_GB"] >= 16) & (work["Storage_GB"] >= 512),
            "Office Work": work["RAM_GB"] >= 8,
        }

        result = work[rules[usage]].copy() if usage in rules else work.copy()

        # Budget is optional. Blank budget means no budget limit.
        raw_budget = request.form.get("budget", "").strip()
        if raw_budget:
            budget = parse_budget_value(raw_budget)
            if budget is None:
                message = ("Budget samajh nahi aaya — aise likhein: 50000, "
                           "50k ya 1.5 lakh.")
            elif "Price_PKR" in result.columns:
                prices = pd.to_numeric(result["Price_PKR"], errors="coerce")
                result = result[prices <= budget].copy()

        # Optional legacy filters are supported if submitted by an older template.
        for field, column in [
            ("brand", "Brand"),
            ("condition", "Laptop_Condition"),
            ("os", "Operating_System"),
        ]:
            value = request.form.get(field, "").strip()
            if value and column in result.columns:
                result = result[
                    result[column].astype(str).str.contains(
                        re.escape(value), case=False, na=False
                    )
                ].copy()

        raw_ram = request.form.get("ram", "").strip()
        if raw_ram:
            try:
                minimum_ram = float(raw_ram)
                result = result[result["RAM_GB"] >= minimum_ram].copy()
            except ValueError:
                pass

        result = add_value_scores(result)

        # Sort only when there are results; empty frames still retain Value_Score.
        if not result.empty:
            sort_columns = ["Value_Score"]
            ascending = [False]
            if "Price_PKR" in result.columns:
                sort_columns.append("Price_PKR")
                ascending.append(True)
            result = result.sort_values(sort_columns, ascending=ascending)

        laptops = result.head(20).fillna("N/A").to_dict("records")

        if not laptops and not message:
            message = "No matching laptops found. Try a higher budget or another purpose."

    return render_template(
        "recommendations.html",
        laptops=laptops,
        usage=usage,
        message=message
    )

@app.route("/comparison", methods=["GET", "POST"])
def comparison():
    options, selected_laptops, message = [], [], ""
    # Keep only rows with a usable ID, and de-duplicate IDs for the dropdown.
    source = original_df.copy()
    source["Laptop_ID"] = source["Laptop_ID"].astype(str).str.strip()
    source = source[source["Laptop_ID"].ne("") & source["Laptop_ID"].ne("nan")]
    source = source.drop_duplicates(subset=["Laptop_ID"], keep="first")
    for _, row in source.iterrows():
        price = row.get("Price_PKR", "")
        try:
            price_text = f"PKR {float(price):,.0f}"
        except (TypeError, ValueError):
            price_text = "Price unavailable"
        options.append({
            "Laptop_ID": str(row["Laptop_ID"]),
            "Brand": str(row.get("Brand", "")),
            "Model": str(row.get("Model", "")),
            "Price": price_text
        })

    if request.method == "POST":
        ids = [str(x).strip() for x in request.form.getlist("laptop_ids") if str(x).strip()]
        ids = list(dict.fromkeys(ids))[:3]
        if len(ids) < 2:
            message = "Please choose at least two different laptops."
        else:
            lookup = source.set_index("Laptop_ID", drop=False)
            found = [lookup.loc[i] for i in ids if i in lookup.index]
            if len(found) >= 2:
                selected_frame = pd.DataFrame(found).reset_index(drop=True)
                selected_laptops = safe_records(selected_frame)
            else:
                message = "The selected laptops could not be matched. Refresh the page and select them again."

    compare_fields = [
        ("Brand","Brand"),("Model","Model"),("Price_PKR","Price (PKR)"),
        ("Processor_Model","Processor"),("Processor_Cores","Processor Cores"),
        ("RAM_GB","RAM (GB)"),("RAM_Type","RAM Type"),
        ("Storage_GB","Storage (GB)"),("Storage_Type","Storage Type"),
        ("GPU_Model","Graphics"),("GPU_VRAM_GB","GPU Memory (GB)"),
        ("Retailer","Available At (Provider)"),("Availability","Availability"),
        ("Screen_Size_Inches","Screen Size"),("Resolution","Resolution"),
        ("Refresh_Rate_Hz","Refresh Rate"),("Laptop_Condition","Condition"),
        ("Warranty","Warranty")
    ]
    return render_template("comparison.html", options=options,
                           selected_laptops=selected_laptops,
                           compare_fields=compare_fields, message=message)

@app.route("/analytics")
def analytics():
    work = original_df.copy()
    prices = pd.to_numeric(work.get("Price_PKR", pd.Series(dtype=float)), errors="coerce").dropna()
    stats = {
        "total": int(len(work)),
        "average": float(prices.mean()) if len(prices) else 0,
        "median": float(prices.median()) if len(prices) else 0,
        "minimum": float(prices.min()) if len(prices) else 0,
        "maximum": float(prices.max()) if len(prices) else 0
    }
    brand_stats, ram_stats = [], []
    if {"Brand","Price_PKR"}.issubset(work.columns):
        brand_stats = (work.dropna(subset=["Price_PKR"]).groupby("Brand")["Price_PKR"]
                       .agg(["count","mean"]).sort_values("count", ascending=False)
                       .head(12).reset_index().round(0).to_dict("records"))
    if {"RAM_GB","Price_PKR"}.issubset(work.columns):
        ram_stats = (work.dropna(subset=["Price_PKR"]).groupby("RAM_GB")["Price_PKR"]
                     .agg(["count","mean"]).reset_index().sort_values("RAM_GB")
                     .round(0).to_dict("records"))
    return render_template("analytics.html", stats=stats,
                           brand_stats=brand_stats, ram_stats=ram_stats)


# ---------------------------------------------------------------------------
# LapWise AI assistant (Gemini + offline fallback), price estimator,
# and laptop / tablet / accessories categories.
#
# The chatbot works in two modes:
#   1. Gemini mode  - if GEMINI_API_KEY is set (see README.txt / .env.example),
#      questions are answered by Google's Gemini API, grounded in the
#      LapWise dataset listings that match the question.
#   2. Offline mode - with no API key, a built-in rule-based assistant still
#      answers common questions and recommends laptops / tablets /
#      accessories straight from the dataset. The site never breaks.
# No extra Python packages are needed: the Gemini call uses urllib.
# ---------------------------------------------------------------------------

ACCESSORY_KEYWORDS = {
    "mouse": "Mouse", "keyboard": "Keyboard", "bag": "Bag",
    "backpack": "Bag", "cooling pad": "Cooling Pad", "cooling": "Cooling Pad",
    "stand": "Stand", "hub": "USB-C Hub", "dock": "USB-C Hub",
    "headphone": "Audio", "headset": "Audio", "earbuds": "Audio",
    "webcam": "Webcam", "camera": "Webcam", "charger": "Charger",
    "ssd": "Storage", "hard drive": "Storage", "monitor": "Monitor",
    "accessories": "", "accessory": "",
}
TABLET_KEYWORDS = ["tablet", "ipad", "galaxy tab", "tab s", "tab a", "redmi pad", "xiaomi pad"]


def clean_numeric(frame, column):
    """Numeric series for a column whose values may contain commas."""
    if column not in frame.columns:
        return pd.Series(0, index=frame.index, dtype="float64")
    return pd.to_numeric(
        frame[column].astype(str).str.replace(",", "", regex=False),
        errors="coerce",
    ).fillna(0)


_BUDGET_SUFFIXES = {
    "lakh": 100000, "lac": 100000, "million": 1000000,
    "hazar": 1000, "thousand": 1000, "k": 1000,
}


def parse_budget_value(raw):
    """Parse one typed budget value from a form field. None = invalid.

    Accepts: 50000, 50,000, 1,00,000, 50k, 50K, 50 k, 1.5 lakh, 2 lac,
    Rs 50000, PKR 50,000, 50 hazar.
    """
    if raw is None:
        return None
    text = str(raw).strip().lower()
    text = re.sub(r"^(?:rs\.?|pkr)\s*", "", text)
    text = text.replace(",", "").strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(lakh|lac|million|hazar|thousand|k)?",
                         text)
    if not match:
        return None
    value = float(match.group(1)) * _BUDGET_SUFFIXES.get(match.group(2), 1)
    return value if value > 0 else None


def parse_budget(text):
    """Extract a PKR budget from English / Roman Urdu text. 0 = not found.

    Understands 50k, 50 K, 1.5 lakh, 2 lac, 50 hazar, Rs 50,000,
    1,00,000 and a plain 50000 in a buying sentence / short follow-up.
    """
    lower = str(text).lower()
    match = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lac|million|hazar|thousand|k)\b",
                      lower)
    if match:
        return float(match.group(1)) * _BUDGET_SUFFIXES[match.group(2)]
    match = re.search(r"(?:rs\.?|pkr)\s*([\d,]{4,9})\b", lower)
    if match:
        return float(match.group(1).replace(",", ""))
    match = re.search(
        r"(?:under|below|within|up\s*to|maximum|max|tak|budget(?:\s*(?:of|is|hai))?)"
        r"\s*[:\-]?\s*([\d,]{4,9})\b", lower)
    if match:
        return float(match.group(1).replace(",", ""))
    # Plain amount: "50000", "1,00,000", or in a buying sentence.
    match = re.search(r"\b(\d{1,3}(?:,\d{2,3})+|\d{5,7})\b", lower)
    if match and (len(lower.split()) <= 6 or any(
            word in lower for word in
            ["budget", "under", "price", "qeemat", "kitne", "laptop",
             "tablet", "chahiye", "dikhao", "tak"])):
        return float(match.group(1).replace(",", ""))
    return 0


def detect_condition(text):
    """'Used', 'New' or '' from English / Roman Urdu intent words."""
    lower = str(text).lower()
    if any(word in lower for word in
           ["used", "second hand", "second-hand", "purana", "purani",
            "refurbished", "pre-owned", "pre owned"]):
        return "Used"
    if any(word in lower for word in
           ["brand new", "naya laptop", "nayi", "naya", "new laptop",
            "sirf new", "only new"]):
        return "New"
    return ""


def detect_usage(text):
    lower = text.lower()
    for usage, words in {
        "Gaming": ["gaming", "game", "games", "gta", "pubg", "valorant"],
        "Programming": ["programming", "coding", "developer", "software",
                        "code karna", "web development", "app development"],
        "AI / Machine Learning": ["machine learning", "artificial intelligence", " ai ", "ml "],
        "Video Editing": ["video editing", "editing", "premiere", "photoshop",
                          "design", "graphic", "youtube"],
        "Office Work": ["office", "study", "parhai", "padhai", "student",
                        "university", "classes", "school", "college",
                        "assignment", "online classes", "daftar"],
    }.items():
        if any(word in lower for word in words):
            return usage
    return ""


def laptop_card(row):
    brand, model = str(row.get("Brand", "")), str(row.get("Model", ""))
    ram = row.get("RAM_GB", "N/A")
    return {
        "name": (brand + " " + model).strip(),
        "price": float(pd.to_numeric(str(row.get("Price_PKR", 0)).replace(",", ""), errors="coerce") or 0),
        "score": int(row.get("Value_Score", 0) or 0),
        "specs": "{} · {} GB RAM · {} GB storage · {}".format(
            row.get("Processor_Model", "N/A"), ram,
            str(row.get("Storage_GB", "N/A")).replace(",", ""),
            row.get("GPU_Model", "N/A")),
        "url": "/laptop/" + str(row.get("Laptop_ID", "")),
        "google": "https://www.google.com/search?q=" + quote_plus(
            brand + " " + model + " laptop price Pakistan"),
        "condition": str(row.get("Laptop_Condition", "") or ""),
        "retailer": str(row.get("Retailer", "") or "LapWise dataset"),
        "availability": str(row.get("Availability", "") or "Check with store"),
        "product_url": str(row.get("Product_URL", "") or ""),
    }


def find_laptops(text, budget=0, usage="", limit=5, condition="",
                 prefer_used=False):
    work = original_df.copy()
    for column in ["RAM_GB", "Processor_Cores", "GPU_VRAM_GB", "Storage_GB", "Price_PKR"]:
        work[column] = clean_numeric(work, column)
    rules = {
        "Programming": (work["RAM_GB"] >= 8) & (work["Processor_Cores"] >= 4),
        "Gaming": (work["GPU_VRAM_GB"] >= 4) & (work["RAM_GB"] >= 16),
        "AI / Machine Learning": (work["GPU_VRAM_GB"] >= 6) & (work["RAM_GB"] >= 16),
        "Video Editing": (work["RAM_GB"] >= 16) & (work["Storage_GB"] >= 512),
        "Office Work": work["RAM_GB"] >= 8,
    }
    if usage in rules:
        work = work[rules[usage]]
    lower = text.lower()
    for brand in sorted({str(b) for b in original_df.get("Brand", [])}):
        if brand and brand.lower() in lower:
            work = work[work["Brand"].astype(str).str.lower() == brand.lower()]
            break
    for retailer in sorted({str(r) for r in original_df.get("Retailer", [])}):
        short_name = retailer.lower().replace(".pk", "").replace(" verified store", "").replace(" online", "")
        if retailer and (retailer.lower() in lower or short_name in lower):
            work = work[work["Retailer"].astype(str).str.lower() == retailer.lower()]
            break
    ram_match = re.search(r"(\d+)\s*gb\s*ram|ram\s*(?:of\s*)?(\d+)\s*gb", lower)
    if ram_match:
        wanted = float(ram_match.group(1) or ram_match.group(2))
        work = work[work["RAM_GB"] >= wanted]
    if condition and "Laptop_Condition" in work.columns:
        cond = work["Laptop_Condition"].astype(str).str.lower()
        if condition == "Used":  # used intent also accepts refurbished
            work = work[cond.isin(["used", "refurbished"])]
        else:
            work = work[cond == condition.lower()]
    if budget > 0:
        work = work[work["Price_PKR"] <= budget]
    work = add_value_scores(work)
    if not work.empty:
        if prefer_used and "Laptop_Condition" in work.columns:
            # Low student budgets: used machines first (best value), then
            # by value score. New laptops still appear after them.
            work["_used_first"] = (~work["Laptop_Condition"].astype(str)
                                   .str.lower().isin(["used", "refurbished"])
                                   ).astype(int)
            work = work.sort_values(
                ["_used_first", "Value_Score", "Price_PKR"],
                ascending=[True, False, True])
        else:
            work = work.sort_values(["Value_Score", "Price_PKR"],
                                    ascending=[False, True])
    return [laptop_card(row) for _, row in work.head(limit).iterrows()]


def find_nearest_laptops(text, budget, usage="", condition="", limit=3):
    """Closest laptops at/above an unmatched budget (no dead end)."""
    cards = find_laptops(text, 0, usage, limit=200, condition=condition)
    above = [c for c in cards if c["price"] > budget]
    above.sort(key=lambda c: c["price"])
    return above[:limit]


def product_card(row):
    brand, model = str(row.get("Brand", "")), str(row.get("Model", ""))
    category = str(row.get("Category", "")).lower()
    return {
        "name": (brand + " " + model).strip(),
        "price": float(pd.to_numeric(str(row.get("Price_PKR", 0)).replace(",", ""), errors="coerce") or 0),
        "score": None,
        "specs": str(row.get("Key_Specs", "")),
        "condition": str(row.get("Condition", "") or ""),
        "url": "/explore/" + ("tablets" if category == "tablet" else "accessories"),
        "google": "https://www.google.com/search?q=" + quote_plus(
            brand + " " + model + " price Pakistan"),
        "retailer": str(row.get("Retailer", "") or "Major online stores in Pakistan"),
        "availability": str(row.get("Availability", "") or "Check with store"),
        "product_url": "",
    }


def find_products(text, budget=0, limit=5):
    """Tablets / accessories from the starter catalogue CSV."""
    if products_df.empty:
        return []
    lower = text.lower()
    work = products_df.copy()
    work["Price_PKR"] = clean_numeric(work, "Price_PKR")
    if any(word in lower for word in TABLET_KEYWORDS):
        work = work[work["Category"].astype(str).str.lower() == "tablet"]
    else:
        work = work[work["Category"].astype(str).str.lower() == "accessory"]
        for keyword, product_type in ACCESSORY_KEYWORDS.items():
            if keyword in lower and product_type:
                typed = work[work["Type"].astype(str).str.lower() == product_type.lower()]
                if not typed.empty:
                    work = typed
                break
    for usage_word in ["study", "drawing", "gaming", "office", "entertainment"]:
        if usage_word in lower:
            matched = work[work["Usage"].astype(str).str.lower().str.contains(usage_word)]
            if not matched.empty:
                work = matched
            break
    if budget > 0:
        work = work[work["Price_PKR"] <= budget]
        work = work.sort_values("Price_PKR", ascending=False)  # best within budget first
    else:
        work = work.sort_values("Price_PKR")
    return [product_card(row) for _, row in work.head(limit).iterrows()]


def detect_language(text):
    """'roman_urdu' or 'english' - for reply language.

    Devanagari input also gets a Roman Urdu reply: the site owner and
    most users here read Roman Urdu, not Hindi script.
    """
    if re.search(r"[\u0900-\u097F]", text):
        return "roman_urdu"
    lower = text.lower()
    roman_urdu_words = ["salam", "assalamualaikum", "kaise", "kese", "kya haal", "haal hai", "tum", "aap",
                        "batao", "bataiye", "chahiye", "dhoondh", "kitna",
                        "kitne", "shukriya", "theek", "konsa", "kaun sa",
                        "milega", "kahan"]
    if any(word in lower for word in roman_urdu_words):
        return "roman_urdu"
    return "english"


def small_talk_reply(text):
    """Normal chatbot small talk. Returns a reply or None."""
    lower = text.lower().strip()
    language = detect_language(text)
    replies = {
        "how_are_you": {
            "english": "Yes, I am fine, thank you for asking! 😊 How are you? "
                       "Tell me, which laptop are you looking for? Share your "
                       "budget and what you will use it for, and I will find "
                       "the best options for you.",
            "roman_urdu": "Yes, main bilkul theek hoon, poochhne ka shukriya! 😊 "
                          "Aap kaise hain? Bataiye, aap kaun sa laptop dhoondh "
                          "rahe hain? Apna budget aur use bata dein, main best "
                          "options nikaal deta hoon.",
        },
        "greeting": {
            "english": "Hello! 👋 I am LapWise AI, and yes, I am fine and ready "
                       "to help you. Which laptop are you looking for? Tell me "
                       "your budget and use — for example \"study laptop under "
                       "80k\" or \"gaming laptop under 2 lakh\".",
            "roman_urdu": "Assalamualaikum! 👋 Main LapWise AI hoon, bilkul theek "
                          "aur aapki madad ke liye tayyar. Aap kaun sa laptop "
                          "dhoondh rahe hain? Budget aur use bata dein — jaise "
                          "\"study ke liye 80k tak\" ya \"gaming laptop under 2 lakh\".",
        },
        "who_are_you": {
            "english": "I am LapWise AI, your laptop, tablet and accessories "
                       "buying assistant. I can recommend laptops by budget and "
                       "use, estimate the price of your desired specifications, "
                       "compare models, and tell you which provider (store) each "
                       "laptop is available at. Which laptop are you looking for?",
            "roman_urdu": "Main LapWise AI hoon — aapka laptop, tablet aur "
                          "accessories khareedne mein madad karne wala assistant. "
                          "Main budget aur use ke hisaab se laptop suggest kar "
                          "sakta hoon, specifications ki estimated price bata "
                          "sakta hoon, models compare kar sakta hoon, aur ye bhi "
                          "bata sakta hoon ke kaun sa laptop kis provider (store) "
                          "ke paas available hai. Aap kaun sa laptop dhoondh rahe hain?",
        },
        "thanks": {
            "english": "You are most welcome! 😊 If you need anything else — "
                       "another laptop, a tablet, or accessories — just ask.",
            "roman_urdu": "Bohat shukriya, khushi hui madad kar ke! 😊 Aur kuch "
                          "chahiye ho — doosra laptop, tablet ya accessories — "
                          "to bas poochh lein.",
        },
        "bye": {
            "english": "Goodbye! 👋 Come back anytime you need help choosing a "
                       "laptop, tablet or accessories.",
            "roman_urdu": "Allah Hafiz! 👋 Jab bhi laptop, tablet ya accessories "
                          "choose karne mein madad chahiye ho, aa jaiye ga.",
        },
    }
    patterns = [
        ("how_are_you", ["how are you", "how r u", "how's it going", "kya haal",
                         "kaise ho", "kese ho", "haal hai", ]),
        ("who_are_you", ["who are you", "your name", "tum kaun", "aap kaun",
                         "what can you do", "kya kar sakte", ]),
        ("thanks", ["thank", "shukriya", ]),
        ("bye", ["bye", "allah hafiz", "goodbye"]),
        ("greeting", ["hi", "hello", "hey", "salam", "assalamualaikum", "aoa",
                      ]),
    ]
    for key, keywords in patterns:
        if key == "greeting":
            if re.fullmatch(r"(hi|hello|hey|salam|assalamualaikum|aoa)[!. ]*", lower):
                return replies[key][language]
        elif any(keyword in lower for keyword in keywords):
            return replies[key][language]
    return None


def offline_reply(text, laptops, products, budget, usage, over_budget=False,
                  condition="", prefer_used=False):
    """Rule-based answers used when no Gemini API key is configured."""
    lower = text.lower().strip()
    talk = small_talk_reply(text)
    if talk and not budget:
        return talk
    availability_words = ["kahan milega", "kahan available", "kis provider",
                          "which provider", "where available", "which store",
                          "provider ke paas", "available hai", "retailer",
                          ]
    items_for_availability = products or laptops
    if items_for_availability and any(word in lower for word in availability_words):
        lines = ["Ye options in providers (stores) ke paas available hain:"]
        for item in items_for_availability[:5]:
            lines.append("• {} — Available at: {} ({}) — PKR {:,.0f}".format(
                item["name"], item.get("retailer", "LapWise dataset"),
                item.get("availability", "Check with store"), item["price"]))
        lines.append("Order karne se pehle store par stock aur price confirm kar lein.")
        return "\n".join(lines)
    faqs = [
        (["kitni ram", "how much ram", "ram kitni"],
         "For study/office work 8 GB RAM is the minimum and 16 GB is comfortable. "
         "For programming, video editing, gaming or AI work, go for 16 GB or more."),
        (["ssd", "hdd"],
         "Always prefer an SSD over an HDD — Windows and apps load several times faster. "
         "512 GB NVMe SSD is a good size for most students and professionals."),
        (["i5 vs i7", "i7 vs i5", "core i5", "core i7"],
         "Core i5 is enough for study, office work and most programming. Core i7 gives "
         "extra cores/speed that helps in gaming, video editing and heavy multitasking, "
         "but usually costs noticeably more."),
        (["tablet vs laptop", "laptop vs tablet", "tablet ya laptop", "laptop ya tablet"],
         "Choose a laptop for programming, long typing, Office work and software like "
         "VS Code or Premiere. Choose a tablet for reading, notes, drawing and media — "
         "it is lighter and usually cheaper, but weaker for serious work."),
        (["gaming", "game"],
         "For gaming, look for a dedicated NVIDIA GPU (RTX 3050 minimum, RTX 4050/4060 "
         "or higher is better), 16 GB RAM and a 144 Hz display if your budget allows."),
        (["used laptop", "second hand", "check kar"],
         "Before buying a used laptop check: battery health, screen (dead pixels/lines), "
         "keyboard and ports, SSD health, heating/fan noise, and that the charger is original."),
        (["battery"],
         "Battery life depends on battery size (Wh) and usage. For university/office use, "
         "look for 50 Wh or more; gaming laptops usually need to stay plugged in while gaming."),
    ]
    informational = any(word in lower for word in
                        ["kya specs", "kitni", "kitna", "how much", "how many",
                         "difference", "fark", "vs"])
    buying_intent = not informational and any(word in lower for word in
                        ["dikhao", "show", "suggest", "recommend", "chahiye",
                         "need", "looking for", "dhoondh"])
    for keywords, answer in faqs:
        if any(keyword in lower for keyword in keywords) and not budget \
                and not (buying_intent and (laptops or products)):
            return answer
    items = products or laptops
    if items and over_budget:
        return ("Is budget (PKR {:,.0f}) mein exact match nahi mila, lekin "
                "ye sab se qareeb options hain jo budget se thora oopar "
                "hain. Budget thora barha lein, ya used laptop dekh lein — "
                "used mein isi qeemat par behtar specs mil jate hain."
                .format(budget))
    if items:
        intro = "Here are the best matches I found in the LapWise dataset"
        if condition == "Used":
            intro += " (used laptops)"
        elif condition == "New":
            intro += " (new laptops)"
        if usage:
            intro += " for " + usage
        if budget:
            intro += " within PKR {:,.0f}".format(budget)
        intro += ". Tap a card to see details, or ask me to compare any two of them."
        if prefer_used and laptops:
            intro += ("\nIs budget mein used laptops best value dete hain, "
                      "is liye used options pehle dikha raha hoon — condition "
                      "aur provider har card par likha hai.")
        return intro
    return ("I could not find an exact match in the current LapWise dataset. "
            "Try a higher budget, or tell me the use (study, gaming, programming, editing) "
            "and your budget — for example \"programming laptop under 1.5 lakh\".")


def gemini_reply(text, history, laptops, products):
    """Ask Gemini, grounded in the matching LapWise listings."""
    listings = []
    for item in (products + laptops)[:8]:
        listings.append("- {} | PKR {:,.0f} | {} | Available at: {} ({})".format(
            item["name"], item["price"], item["specs"],
            item.get("retailer", "unknown"), item.get("availability", "unknown")))
    context = "\n".join(listings) if listings else "(no matching listings in the dataset)"
    system_instruction = (
        "You are LapWise AI, a friendly laptop, tablet and accessories buying assistant "
        "for users in Pakistan (prices in PKR). Reply in English or Roman Urdu "
        "(Latin script only, never Hindi/Devanagari script). For budgets up to "
        "PKR 100,000 prefer used laptops from the listings and say so in Roman Urdu. Be helpful and concise, use short paragraphs or "
        "bullet points. When recommending products, use ONLY the LapWise listings provided "
        "below and quote their prices exactly; never invent a listing or a price. If no "
        "listing fits, say so and give general buying advice, clearly labelled as general "
        "advice. If the budget or use case is missing and it matters, ask one short "
        "follow-up question. If the user asks how you are, reply warmly that you are fine "
        "and ask which laptop they are looking for. You may also answer general tech questions (RAM, SSD, "
        "processors, tablet vs laptop, etc.)."
    )
    contents = []
    for turn in (history or [])[-8:]:
        role = "model" if turn.get("role") == "model" else "user"
        turn_text = str(turn.get("text", ""))[:2000]
        if turn_text:
            contents.append({"role": role, "parts": [{"text": turn_text}]})
    contents.append({"role": "user", "parts": [{"text":
        "LapWise listings that match this question:\n" + context +
        "\n\nUser question: " + text}]})
    payload = json.dumps({
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 900},
    }).encode("utf-8")
    request_obj = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + GEMINI_MODEL + ":generateContent",
        data=payload,
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
        method="POST",
    )
    with urllib.request.urlopen(request_obj, timeout=25) as response:
        data = json.loads(response.read().decode("utf-8"))
    parts = data["candidates"][0]["content"]["parts"]
    reply = "".join(part.get("text", "") for part in parts).strip()
    if not reply:
        raise ValueError("Empty Gemini reply")
    return reply


@app.route("/assistant", methods=["POST"])
def assistant():
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        text = str(payload.get("message", "")).strip()
        history = payload.get("history") or []
    else:
        text = request.form.get("message", "").strip()
        try:
            history = json.loads(request.form.get("history", "[]"))
        except (ValueError, TypeError):
            history = []
    if not text:
        return jsonify({"reply": "Please type your question — for example: "
                        "\"I need a laptop for study under 80k.\"",
                        "laptops": [], "products": [], "mode": "offline"})
    lower = text.lower()
    # Conversation context: follow-ups ("aur sasta", "used dikhao", "50k",
    # "HP ka") inherit budget/use/condition/category from earlier turns,
    # while anything stated in the current message overrides it.
    previous_user = [str(turn.get("text", "")) for turn in (history or [])
                     if turn.get("role") == "user" and turn.get("text")]
    prev_text = " ".join(previous_user[-3:])
    followup_words = ["aur sasta", "sasta", "is se mehnga", "mehnga",
                      "used dikhao", "naya dikhao", "aur dikhao",
                      "doosra", "dusra", "aur options"]
    is_followup = len(text.split()) <= 6 or any(w in lower for w in followup_words)
    search_text = (prev_text + " " + text) if (previous_user and is_followup) else text
    budget = parse_budget(text) or (parse_budget(prev_text) if is_followup else 0)
    if any(w in lower for w in ["aur sasta", "sasta wala", "kam budget"]):
        budget = budget * 0.8 if budget else 50000
    elif any(w in lower for w in ["is se mehnga", "mehnga wala", "budget barha"]):
        budget = budget * 1.5 if budget else 0
    usage = detect_usage(text) or (detect_usage(prev_text) if is_followup else "")
    condition = detect_condition(text) or \
        (detect_condition(prev_text) if is_followup else "")
    search_lower = search_text.lower()
    wants_tablet = any(word in search_lower for word in TABLET_KEYWORDS)
    wants_accessory = any(word in search_lower for word in ACCESSORY_KEYWORDS)
    if "laptop" in lower:  # explicitly back to laptops
        wants_tablet = wants_accessory = False
    compare_categories = ("tablet" in search_lower and "laptop" in search_lower
                          and not is_followup)
    # Low student budget: used laptops give the best value there.
    prefer_used = bool(budget and budget <= 100000 and condition != "New"
                       and not wants_tablet and not wants_accessory)
    laptops, products = [], []
    is_greeting = bool(small_talk_reply(text)) and not budget and not any(
        word in lower for word in ["laptop", "tablet", "mouse", "keyboard",
                                   "gaming", "budget", "price", "used"])
    if is_greeting:
        pass
    elif compare_categories:
        laptops = find_laptops(search_text, budget, usage, limit=3,
                               condition=condition, prefer_used=prefer_used)
        products = find_products(search_text, budget, limit=3)
    elif wants_tablet or wants_accessory:
        products = find_products(search_text, budget)
    else:
        laptops = find_laptops(search_text, budget, usage,
                               condition=condition, prefer_used=prefer_used)
    over_budget = False
    if budget and not laptops and not products and not is_greeting:
        if wants_tablet or wants_accessory:
            products = find_products(search_text, 0, limit=3)
        else:
            # Nearest options above budget instead of a dead end; relax
            # usage/condition if even that finds nothing.
            laptops = find_nearest_laptops(search_text, budget, usage, condition)
            if not laptops:
                laptops = find_nearest_laptops(search_text, budget)
        over_budget = bool(laptops or products)
    mode = "offline"
    reply = None
    if GEMINI_API_KEY:
        try:
            reply = gemini_reply(text, history, laptops, products)
            mode = "gemini"
        except Exception:
            reply = None  # fall through to the offline assistant
    if not reply:
        reply = offline_reply(text, laptops, products, budget, usage,
                              over_budget, condition, prefer_used)
    return jsonify({"reply": reply, "laptops": laptops,
                    "products": products + laptops, "mode": mode})


# ---------------------------------------------------------------------------
# Price estimator: user picks specifications from dropdowns, LapWise
# estimates the budget from similar laptops already in the dataset.
# (Dataset-based estimate - no separate model training is required.)
# ---------------------------------------------------------------------------

def processor_family(model):
    name = str(model).lower()
    for family, label in [("core ultra 9", "Core Ultra 9"), ("core ultra 7", "Core Ultra 7"),
                          ("core ultra 5", "Core Ultra 5"), ("core i9", "Core i9"),
                          ("core i7", "Core i7"), ("core i5", "Core i5"),
                          ("core i3", "Core i3"), ("ryzen 9", "Ryzen 9"),
                          ("ryzen 7", "Ryzen 7"), ("ryzen 5", "Ryzen 5"),
                          ("ryzen 3", "Ryzen 3")]:
        if family in name:
            return label
    if re.match(r"m[1-4]\b", name) or "apple m" in name:
        return "Apple M-series"
    return "Other"


def gpu_class(row):
    model = str(row.get("GPU_Model", "")).lower()
    if str(row.get("GPU_Type", "")).lower() == "dedicated":
        if any(tier in model for tier in ["4060", "4070", "4080", "4090",
                                          "5060", "5070", "5080", "5090"]):
            return "Dedicated NVIDIA (RTX 4060 or higher)"
        return "Dedicated NVIDIA (RTX 2050-4050 class)"
    return "Integrated graphics"


GPU_OPTIONS = ["Integrated graphics",
               "Dedicated NVIDIA (RTX 2050-4050 class)",
               "Dedicated NVIDIA (RTX 4060 or higher)"]


@app.route("/price-estimator", methods=["GET", "POST"])
def price_estimator():
    import math
    work = original_df.copy()
    for column in ["RAM_GB", "Storage_GB", "Price_PKR"]:
        work[column] = clean_numeric(work, column)
    work = work[work["Price_PKR"] > 0]
    work["Processor_Family"] = work["Processor_Model"].apply(processor_family)
    work["GPU_Class"] = work.apply(gpu_class, axis=1)
    options = {
        "processors": sorted({p for p in work["Processor_Family"] if p != "Other"},
                             key=lambda p: (["Core i3", "Core i5", "Core i7", "Core i9",
                                             "Core Ultra 5", "Core Ultra 7", "Core Ultra 9",
                                             "Ryzen 3", "Ryzen 5", "Ryzen 7", "Ryzen 9",
                                             "Apple M-series"].index(p)
                                            if p in ["Core i3", "Core i5", "Core i7", "Core i9",
                                                     "Core Ultra 5", "Core Ultra 7", "Core Ultra 9",
                                                     "Ryzen 3", "Ryzen 5", "Ryzen 7", "Ryzen 9",
                                                     "Apple M-series"] else 99)),
        "ram": sorted({int(v) for v in work["RAM_GB"] if v > 0}),
        "storage": sorted({int(v) for v in work["Storage_GB"] if v > 0}),
        "gpu": GPU_OPTIONS,
        "conditions": ["Any condition"] + sorted(
            {str(c) for c in work.get("Laptop_Condition", []) if str(c).strip()}),
    }
    selected, result, similar = {}, None, []
    if request.method == "POST":
        selected = {
            "processor": request.form.get("processor", ""),
            "ram": int(request.form.get("ram", 16) or 16),
            "storage": int(request.form.get("storage", 512) or 512),
            "gpu": request.form.get("gpu", GPU_OPTIONS[0]),
            "condition": request.form.get("condition", "Any condition"),
        }

        def similarity(row):
            score = 0.0
            if row["Processor_Family"] == selected["processor"]:
                score += 30
            elif row["Processor_Family"].split()[0] == selected["processor"].split()[0]:
                score += 12  # same family line, different tier
            score += max(0, 25 - abs(row["RAM_GB"] - selected["ram"]) * 1.2)
            if row["Storage_GB"] > 0 and selected["storage"] > 0:
                score += max(0, 20 - abs(math.log2(selected["storage"] / row["Storage_GB"])) * 8)
            if row["GPU_Class"] == selected["gpu"]:
                score += 15
            elif "Dedicated" in row["GPU_Class"] and "Dedicated" in selected["gpu"]:
                score += 8
            if selected["condition"] == "Any condition" or \
                    str(row.get("Laptop_Condition", "")) == selected["condition"]:
                score += 10
            return score

        work["Similarity"] = work.apply(similarity, axis=1)
        exact = work[(work["Processor_Family"] == selected["processor"]) &
                     (work["RAM_GB"] == selected["ram"]) &
                     (work["Storage_GB"] == selected["storage"]) &
                     (work["GPU_Class"] == selected["gpu"]) &
                     ((selected["condition"] == "Any condition") |
                      (work["Laptop_Condition"].astype(str) == selected["condition"]))]
        ranked = work.sort_values(["Similarity", "Price_PKR"], ascending=[False, True])
        if len(exact) >= 5:
            matches = exact
        else:
            matches = ranked[ranked["Similarity"] >= 85].head(40)
            if len(matches) < 8:
                matches = ranked[ranked["Similarity"] >= 70].head(40)
            if len(matches) < 8:
                matches = ranked.head(20)
        # Weighted median: closer specification matches count more.
        ordered = matches.sort_values("Price_PKR")
        weights = ordered["Similarity"] ** 2
        cutoff = weights.sum() / 2
        estimate = float(ordered.loc[weights.cumsum() >= cutoff, "Price_PKR"].iloc[0])
        low = float(matches["Price_PKR"].quantile(0.25))
        high = float(matches["Price_PKR"].quantile(0.75))
        average_score = float(matches["Similarity"].mean())
        confidence = ("High" if len(exact) >= 10 and average_score >= 85 else
                      "Medium" if len(exact) >= 3 or average_score >= 70 else "Low")
        round_k = lambda value: int(round(value / 1000.0) * 1000)
        result = {
            "estimate": round_k(estimate), "low": round_k(low), "high": round_k(high),
            "matches": int(len(matches)), "exact": int(len(exact)),
            "confidence": confidence,
        }
        similar = []
        for _, row in ranked.head(6).iterrows():
            card = laptop_card(row)
            card["similarity"] = int(round(row["Similarity"]))
            similar.append(card)
    return render_template("price_estimator.html", options=options,
                           selected=selected, result=result, similar=similar)


# ---------------------------------------------------------------------------
# Categories: laptops, tablets and laptop accessories.
# Tablets/accessories come from dataset/processed/tablets_accessories.csv,
# a starter catalogue that can be edited/extended with real listings.
# The same dataset-driven approach is used - no model training needed.
# ---------------------------------------------------------------------------

CATEGORIES = {
    "laptops": {"title": "Laptops", "icon": "▰",
                "description": "Budget Finder, recommendations, comparison and price estimation for laptops."},
    "tablets": {"title": "Tablets", "icon": "▯",
                "description": "Tablets for study, notes, drawing, entertainment and office work."},
    "accessories": {"title": "Laptop Accessories", "icon": "⌘",
                    "description": "Mouse, keyboard, bags, cooling pads, hubs, storage and more."},
}


@app.route("/explore")
@app.route("/explore/<category>", methods=["GET", "POST"])
def explore(category=None):
    if category is None:
        return render_template("explore.html", categories=CATEGORIES,
                               category=None, items=[], types=[], selected={},
                               message="")
    if category not in CATEGORIES:
        abort(404)
    selected = {
        "budget": request.values.get("budget", "").strip(),
        "type": request.values.get("type", "").strip(),
        "usage": request.values.get("usage", "").strip(),
        "sort": request.values.get("sort", "price_low").strip(),
    }
    items, types, message = [], [], ""
    if category == "laptops":
        work = original_df.copy()
        work["Price_PKR"] = clean_numeric(work, "Price_PKR")
        if selected["budget"]:
            budget_value = parse_budget_value(selected["budget"])
            if budget_value is None:
                message = ("Budget samajh nahi aaya — aise likhein: 50000, "
                           "50k ya 1.5 lakh.")
            else:
                work = work[work["Price_PKR"] <= budget_value]
        work = add_value_scores(work)
        if selected["sort"] == "price_low":
            work = work.sort_values("Price_PKR")
        elif selected["sort"] == "price_high":
            work = work.sort_values("Price_PKR", ascending=False)
        else:
            work = work.sort_values(["Value_Score", "Price_PKR"], ascending=[False, True])
        items = [laptop_card(row) for _, row in work.head(24).iterrows()]
    else:
        wanted = "tablet" if category == "tablets" else "accessory"
        work = products_df[products_df["Category"].astype(str).str.lower() == wanted].copy() \
            if not products_df.empty else products_df.copy()
        if not work.empty:
            work["Price_PKR"] = clean_numeric(work, "Price_PKR")
            types = sorted({str(t) for t in work["Type"] if str(t).strip()})
            if selected["type"]:
                work = work[work["Type"].astype(str) == selected["type"]]
            if selected["usage"]:
                work = work[work["Usage"].astype(str).str.lower()
                            .str.contains(selected["usage"].lower())]
            if selected["budget"]:
                budget_value = parse_budget_value(selected["budget"])
                if budget_value is None:
                    message = ("Budget samajh nahi aaya — aise likhein: "
                               "50000, 50k ya 1.5 lakh.")
                else:
                    work = work[work["Price_PKR"] <= budget_value]
            work = work.sort_values("Price_PKR",
                                    ascending=(selected["sort"] != "price_high"))
            items = [product_card(row) for _, row in work.iterrows()]
            for item, (_, row) in zip(items, work.iterrows()):
                item["type"] = str(row.get("Type", ""))
                item["usage"] = str(row.get("Usage", ""))
    return render_template("explore.html", categories=CATEGORIES, category=category,
                           info=CATEGORIES[category], items=items, types=types,
                           selected=selected, message=message)


if __name__ == "__main__":
    # Local: python app.py  ->  http://127.0.0.1:5000/
    # Phone on same Wi-Fi / hosting: PORT env var is honoured and
    # debug stays off unless FLASK_DEBUG=1 is set explicitly.
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "").strip() == "1"
    app.run(host="0.0.0.0", port=port, debug=debug)

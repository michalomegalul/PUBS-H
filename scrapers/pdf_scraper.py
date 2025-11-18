import os
import json
import requests
import re
import pdfplumber
from urllib.parse import urlparse
from tqdm import tqdm
from typing import Dict, Any, List

# --- CONFIGURATION ---
ROOT = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(ROOT, '..', 'sources.json')
OUT_FILE = os.path.join(ROOT, '..', 'data', 'scraped_drinks.json')

# --- REGEX FIXES (From Debug Script) ---
# Price: Matches "55", "55,-", "55 Kč", "55,- Kč"
PRICE_RE = re.compile(r"(\d+)\s*(?:,\s*-)?\s*(?:Kč|Kc)?\s*$", re.IGNORECASE)

# Volume: Matches "0,5l", "0.5 l", "4cl", "0,04 l", "0,3l"
VOL_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(l|ml|cl|dl|dcl)\b", re.IGNORECASE)

# Food words to explicitly exclude
FOOD_BLACKLIST = [
    "nachos", "burger", "hranolky", "bůček", "tatarák", "křídla", "žebra", 
    "koleno", "polévka", "salát", "dezert", "tortilla", "jalapenos", 
    "smetana", "chléb", "hořčice", "omáčka", "smažené", "zapečené", "utopenec",
    "hermelín", "klobása", "tyčinky", "mandle", "sýrem", "krutony", "trhané",
    "vajíčko", "cibule", "okurka", "paprika", "alergeny"
]

# Drink keywords (fallback/categorization)
DRINK_KEYWORDS = [
    "pivo", "beer", "ležák", "ale", "ipa", "stout", "birell", "kozel", "plzeň", "pilsner",
    "víno", "wine", "prosecco", "sekt", "chardonnay", "merlot", "veltlín",
    "rum", "vodka", "gin", "whisky", "tequila", "slivovice", "pálenka",
    "cola", "tonic", "fanta", "sprite", "limo", "džus", "voda", "mattoni",
    "káva", "coffee", "espresso", "cappuccino", "latté", "čaj", "grog", "svařák"
]

TYPE_MAP = {
    "beer": ["pivo", "ležák", "ipa", "ale", "pils", "plzeň", "kozel", "birell", "gambrinus"],
    "wine": ["víno", "vino", "white", "red", "chardonnay", "merlot", "sauvignon", "veltlín", "sekt"],
    "spirit": ["rum", "vodka", "gin", "whisky", "tequila", "cognac", "brandy", "jack", "jameson", "tullamore", "slivovice"],
    "soft": ["cola", "tonic", "voda", "džus", "limo", "espresso", "káva", "čaj", "mattoni", "pepsi", "fanta", "sprite"]
}

# --- HELPERS ---

def guess_type(name: str) -> str:
    n = name.lower()
    for t, keys in TYPE_MAP.items():
        if any(k in n for k in keys):
            return t
    return "other"

def clean_volume(raw_vol: str) -> str:
    if not raw_vol:
        return None
    s = raw_vol.lower().replace(" ", "").replace(",", ".")
    try:
        if "dcl" in s: s = s.replace("dcl", "dl")
        nums = re.findall(r"([\d\.]+)", s)
        if not nums: return s
        num = float(nums[0])
        
        if "ml" in s: return f"{num/1000:.3f}l".rstrip("0").rstrip(".")
        if "cl" in s: return f"{num/100:.3f}l".rstrip("0").rstrip(".")
        if "dl" in s: return f"{num/10:.2f}l".rstrip("0").rstrip(".")
        return f"{num}l"
    except:
        return s

def download_pdf(url: str, dest_path: str):
    """Downloads a PDF file from a given URL."""
    resp = requests.get(url, stream=True, timeout=30)
    resp.raise_for_status()
    with open(dest_path, 'wb') as f:
        for chunk in resp.iter_content(1024 * 32):
            if chunk:
                f.write(chunk)

def extract_from_text(text: str) -> List[Dict[str, Any]]:
    """
    Core extraction logic imported from debug script.
    """
    items = []
    lines = text.split("\n")
    
    # Debug counters for console output
    debug_price_matches = 0
    debug_food_skips = 0

    for line in lines:
        line = line.strip()
        if not line: continue

        # 1. Match Price
        price_match = PRICE_RE.search(line)
        if not price_match:
            continue
        price = int(price_match.group(1))
        
        if price < 15: continue # Skip cheap artifacts

        debug_price_matches += 1

        # 2. Match Volume
        vol_match = VOL_RE.search(line)
        volume = clean_volume(vol_match.group(0)) if vol_match else None

        # 3. Name Extraction
        if vol_match:
            vol_start = vol_match.start()
            vol_end = vol_match.end()
            # Handle prefix volume: "0.3l Soup..." vs Suffix: "Beer 0.5l..."
            if vol_start < 3:
                name_chunk = line[vol_end : price_match.start()]
            else:
                name_chunk = line[:vol_start]
        else:
            name_chunk = line[:price_match.start()]

        name = name_chunk.strip(" .-_•\t")
        name_lower = name.lower()

        # 4. Filtering
        if len(name) < 2: continue
        
        is_food = any(f in name_lower for f in FOOD_BLACKLIST)
        
        if is_food:
            debug_food_skips += 1
            continue

        # 5. Final Acceptance Logic
        if volume or any(k in name_lower for k in DRINK_KEYWORDS):
            items.append({
                "name": name,
                "price": price,
                "volume": volume,
                "type": guess_type(name)
            })
    
    # Helper print to see what's happening per file
    print(f"    -> Found {len(items)} items (Prices matched: {debug_price_matches}, Food skipped: {debug_food_skips})")
    return items

def process_pdf_url(key: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    url = meta.get('menu_url')
    if not url:
        return {key: {'drinks': [], 'error': 'No menu URL provided'}}

    parsed = urlparse(url)
    filename = os.path.basename(parsed.path) or f"{key}.pdf"
    tmp_path = os.path.join('/tmp', filename)

    try:
        print(f"  Downloading: {url}")
        download_pdf(url, tmp_path)
    except Exception as e:
        print(f"  Error downloading {url}: {e}")
        return {key: {'drinks': [], 'error': str(e)}}

    drinks = []
    try:
        with pdfplumber.open(tmp_path) as pdf:
            full_text = ""
            for page in pdf.pages:
                # Simple extraction usually works best for regex line matching
                full_text += (page.extract_text() or "") + "\n"
            
            drinks = extract_from_text(full_text)
        
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
            
    except Exception as e:
        print(f"  Error parsing PDF {tmp_path}: {e}")
        return {key: {'drinks': [], 'error': str(e)}}

    return {key: {'drinks': drinks}}

# --- MAIN LOOP ---

if __name__ == '__main__':
    # Ensure output directory exists
    os.makedirs(os.path.join(ROOT, '..', 'data'), exist_ok=True)

    print(f"Loading sources from: {SOURCES}")
    try:
        with open(SOURCES, 'r', encoding='utf-8') as f:
            sources = json.load(f)
    except Exception as e:
        print(f"ERROR loading sources: {e}")
        exit(1)

    out = {}
    
    # Iterate over all sources in sources.json
    pdf_sources = {k: v for k, v in sources.items() if v.get('type') == 'pdf'}
    print(f"Found {len(pdf_sources)} PDF sources to process.")

    for key, meta in tqdm(pdf_sources.items(), desc="Processing PDFs"):
        try:
            res = process_pdf_url(key, meta)
            out.update(res)
        except Exception as ex:
            print(f"\nGeneric error for {key}: {ex}")
            out.update({key: {'drinks': [], 'error': str(ex)}})

    # Merge with existing data (to avoid wiping HTML results)
    existing = {}
    if os.path.exists(OUT_FILE):
        try:
            with open(OUT_FILE, 'r', encoding='utf-8') as f:
                existing = json.load(f)
        except: 
            pass

    existing.update(out)
    
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    
    print(f"\n✅ PDF scraping finished. Output saved to {OUT_FILE}")
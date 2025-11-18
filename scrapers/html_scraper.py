import os
import json
import requests
import re
from bs4 import BeautifulSoup
from tqdm import tqdm
from typing import Dict, Any, List

# --- CONFIGURATION ---
ROOT = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(ROOT, '..', 'sources.json')
OUT_FILE = os.path.join(ROOT, '..', 'data', 'scraped_drinks_html.json')

# Regexy
PRICE_RE = re.compile(r"^(\d+)\s*(?:,|—|-|Kč|Kc)", re.IGNORECASE)
VOL_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(l|ml|cl|dl|dcl)\b", re.IGNORECASE)

# Food blacklist
FOOD_BLACKLIST = [
    "polévka", "burger", "hranolky", "tatarák", "křídla", "žebra", 
    "koleno", "salát", "dezert", "tortilla", "utopenec", "hermelín", 
    "klobása", "tyčinky", "mandle", "chipsy", "cibule", "okurka"
]

def clean_volume(raw_vol: str) -> str:
    if not raw_vol: return None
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

def extract_from_html_soup(soup) -> List[Dict[str, Any]]:
    items = []
    text_lines = [line.strip() for line in soup.get_text(separator="\n").split("\n") if line.strip()]

    pending_vol = None
    pending_name = None
    history = [] 

    for line in text_lines:
        vol_match = VOL_RE.search(line)
        if vol_match:
            pending_vol = clean_volume(vol_match.group(0))
            if len(line) < 10: 
                continue

        price_match = PRICE_RE.search(line)
        if price_match:
            price = int(price_match.group(1))
            if price < 15: continue

            final_name = pending_name
            if not final_name and history:
                candidate = history[-1]
                if len(candidate) > 2 and not VOL_RE.search(candidate):
                    final_name = candidate

            if final_name and not any(f in final_name.lower() for f in FOOD_BLACKLIST):
                items.append({
                    "name": final_name,
                    "price": price,
                    "volume": pending_vol,
                    "type": "other" 
                })

            pending_vol = None
            pending_name = None
            history = [] 
            continue

        if len(line) > 2:
            pending_name = line
            history.append(line)
            if len(history) > 3: history.pop(0)

    return items

def process_html_url(key: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    url = meta.get('menu_url')
    pub_name = meta.get('name', key)
    
    base_data = {
        'id': key,
        'name': pub_name,
        'drinks': []
    }

    if not url:
        base_data['error'] = 'No URL'
        return {key: base_data}

    try:
        print(f"Downloading HTML: {url}")
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        r = requests.get(url, headers=headers, timeout=15)
        r.encoding = 'utf-8'
        
        soup = BeautifulSoup(r.text, 'html.parser')
        drinks = extract_from_html_soup(soup)
        
        base_data['drinks'] = drinks
        return {key: base_data}

    except Exception as e:
        print(f"Error scraping HTML {key}: {e}")
        base_data['error'] = str(e)
        return {key: base_data}

if __name__ == '__main__':
    os.makedirs(os.path.join(ROOT, '..', 'data'), exist_ok=True)
    
    print(f"Loading sources from: {SOURCES}")
    try:
        with open(SOURCES, 'r', encoding='utf-8') as f:
            sources = json.load(f)
    except:
        print("Sources not found.")
        exit(1)

    out = {}
    
    for key, meta in tqdm(sources.items(), desc="Processing HTML sources"):
        if meta.get('type') != 'html':
            continue
            
        res = process_html_url(key, meta)
        out.update(res)

    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        
    print(f"HTML scraping finished. Output in {OUT_FILE}")
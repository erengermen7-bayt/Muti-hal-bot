import json
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

TR_TZ = timezone(timedelta(hours=3))

CITIES = ["manisa", "izmir", "bursa", "istanbul"]

PRODUCTS = [
    ("ıspanak", "Ispanak", ["ıspanak", "ispanak"]),
    ("bezelye", "Bezelye", ["bezelye"]),
    ("brokoli", "Brokoli", ["brokoli"]),
    ("karnabahar", "Karnabahar", ["karnabahar", "karnıbahar"]),
    ("brüksel lahanası", "Brüksel Lahanası", ["brüksel lahanası", "bruksel lahanasi", "brüksel"]),
    ("patates", "Patates", ["patates"]),
    ("soğan", "Soğan", ["soğan", "sogan", "kuru soğan"]),
]

SOURCE_URLS = {
    "bursa": [
        "https://www.bursa.bel.tr/hal_fiyatlari",
        "https://www.bursa.bel.tr/hal-fiyatlari",
    ],
    "izmir": [
        "https://www.izmir.bel.tr/tr/HalFiyatlari",
        "https://www.izmir.bel.tr/tr/HalFiyatlari/2",
    ],
    "manisa": [
        "https://www.manisa.bel.tr/hal-fiyatlari",
        "https://manisa.bel.tr/hal-fiyatlari",
    ],
    "istanbul": [
        "https://hal.ibb.istanbul/gunluk-hal-fiyatlari/",
        "https://ibb.istanbul/hizmetler/hal-fiyatlari",
    ],
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
}


def parse_price(raw: str) -> Optional[float]:
    if not raw:
        return None
    cleaned = re.sub(r"[^\d,\.]", "", raw.strip())
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        val = float(cleaned)
        if 0.5 <= val <= 2000:
            return round(val, 2)
    except ValueError:
        return None
    return None


def extract_prices_from_html(html: str) -> Dict[str, Tuple[float, float]]:
    soup = BeautifulSoup(html, "html.parser")
    found: Dict[str, Tuple[float, float]] = {}

    # 1) Tablo satırlarından ara
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"]) if c.get_text(strip=True)]
        if len(cells) < 2:
            continue
        row_text = " ".join(cells).lower()
        for key, _, aliases in PRODUCTS:
            if key in found:
                continue
            if any(alias in row_text for alias in aliases):
                nums = []
                for cell in cells[1:]:
                    for m in re.findall(r"\d+(?:[.,]\d{1,2})?", cell):
                        p = parse_price(m)
                        if p is not None:
                            nums.append(p)
                if len(nums) >= 2:
                    low, high = min(nums[0], nums[1]), max(nums[0], nums[1])
                    found[key] = (low, high)
                elif len(nums) == 1:
                    found[key] = (nums[0], nums[0])

    # 2) Satır yakalanmadıysa metin bloklarından ara
    if len(found) < len(PRODUCTS):
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        for idx, line in enumerate(lines):
            low_line = line.lower()
            for key, _, aliases in PRODUCTS:
                if key in found:
                    continue
                if any(alias in low_line for alias in aliases):
                    window = " ".join(lines[idx : idx + 4])
                    nums = [parse_price(m) for m in re.findall(r"\d+(?:[.,]\d{1,2})?", window)]
                    valid = [n for n in nums if n is not None]
                    if len(valid) >= 2:
                        found[key] = (min(valid[0], valid[1]), max(valid[0], valid[1]))
                    elif len(valid) == 1:
                        found[key] = (valid[0], valid[0])

    return found


def fetch_city_prices(city: str) -> Dict[str, Tuple[float, float]]:
    for url in SOURCE_URLS.get(city, []):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15, verify=True)
            if resp.status_code == 200 and resp.text:
                parsed = extract_prices_from_html(resp.text)
                if parsed:
                    print(f"[{city}] {len(parsed)} ürün çekildi ({url})")
                    return parsed
        except Exception as exc:
            print(f"[{city}] Hata ({url}): {exc}")
    return {}


def load_existing_prices(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def build_output(existing: dict) -> dict:
    now_tr = datetime.now(TR_TZ)
    prev_products = existing.get("products", {})
    out_products = {}

    for key, label, _ in PRODUCTS:
        prev_prod = prev_products.get(key, {})
        prev_cities = prev_prod.get("cities", {})
        city_map = {}

        for city in CITIES:
            fetched_city = fetch_city_prices(city)
            if key in fetched_city:
                min_p, max_p = fetched_city[key]
                city_map[city] = {"min": min_p, "max": max_p}
            elif city in prev_cities and isinstance(prev_cities[city], dict):
                city_map[city] = {
                    "min": prev_cities[city].get("min", 0),
                    "max": prev_cities[city].get("max", 0),
                }
            else:
                city_map[city] = {"min": 0, "max": 0}

        out_products[key] = {
            "name": label,
            "cities": city_map,
        }

    return {
        "updatedAt": now_tr.isoformat(),
        "dateLabel": now_tr.strftime("%d.%m.%Y %H:%M"),
        "currency": "TRY",
        "unit": "kg",
        "cities": CITIES,
        "products": out_products,
    }


def main() -> None:
    out_path = "fiyatlar.json"
    existing = load_existing_prices(out_path)
    payload = build_output(existing)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Kaydedildi: {out_path} ({payload['dateLabel']})")


if __name__ == "__main__":
    main()

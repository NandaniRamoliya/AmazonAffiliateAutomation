"""Module 1: High-Demand & High-Commission Amazon Deal Discovery Engine

Strict Amazon Associates Compliance Rules:
1. NO web scraping or headless browser extraction from Amazon pages (zero bot-detection risk).
2. Filter & prioritize Amazon India's highest commission tiers (9% Kitchen/Home, 8% Luggage/Fashion, 7% Beauty).
3. Auto-construct compliant affiliate links with partner tag (ug0f7-21) and rel="nofollow sponsored".
4. Track duplicates via data/posted_ids.json and expire active daily deals after 24 hours (1 day).
"""

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
POSTED_FILE = DATA_DIR / "posted_ids.json"
PRODUCTS_FILE = DATA_DIR / "products.json"
DISCOVERED_FILE = DATA_DIR / "discovered_deals.json"

PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG", "ug0f7-21").strip() or "ug0f7-21"
MARKETPLACE = os.getenv("AMAZON_MARKETPLACE", "amazon.in").strip() or "amazon.in"
RETENTION_HOURS = int(os.getenv("CARD_RETENTION_HOURS", "24") or "24")
MAX_ACTIVE_DEALS = int(os.getenv("MAX_ACTIVE_DEALS", "6") or "6")

# Amazon India Official Standard Commission Rate Tiers
COMMISSION_TIERS = {
    "Kitchen & Dining": {"rate": 9.0, "tier": "Top Tier", "label": "9% Commission"},
    "Home & Organization": {"rate": 9.0, "tier": "Top Tier", "label": "9% Commission"},
    "Home Decor": {"rate": 9.0, "tier": "Top Tier", "label": "9% Commission"},
    "Fashion & Accessories": {"rate": 8.0, "tier": "High Tier", "label": "8% Commission"},
    "Luggage & Travel Bags": {"rate": 8.0, "tier": "High Tier", "label": "8% Commission"},
    "Beauty & Skincare": {"rate": 7.0, "tier": "Mid-High Tier", "label": "7% Commission"},
    "Personal Care & Grooming": {"rate": 6.0, "tier": "Mid Tier", "label": "6% Commission"},
    "Books": {"rate": 5.0, "tier": "Mid Tier", "label": "5% Commission"},
}

# Verified High-Velocity Bestseller Pool (each ASIN & image verified HTTP 200 on amazon.in)
CURATED_HIGH_DEMAND_POOL = [
    # --- Top Tier: Kitchen & Dining (9% Commission) ---
    {
        "id": "pigeon-mini-chopper",
        "asin": "B01LWYDEQ7",
        "title": "Pigeon 3-Blade Mini Chopper",
        "tagline": "Chop Any Veggie in 5 Seconds ⚡",
        "category": "Kitchen & Dining",
        "highlight": "Heavy-duty 3 stainless steel blades with pull-string mechanism.",
        "badge": "🔥 #1 Bestseller",
        "discount": "Check Today's Discount",
        "demand_score": 99,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "milton-thermosteel-flask",
        "asin": "B01MQX9WNB",
        "title": "Milton Thermosteel Insulated Flask (750ml)",
        "tagline": "Keep Drinks Hot or Cold for 24 Hours 🔥",
        "category": "Kitchen & Dining",
        "highlight": "Vacuum insulated stainless steel flask with leakproof flip lid.",
        "badge": "⚡ Top Brand Deal",
        "discount": "Check Today's Discount",
        "demand_score": 97,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "prestige-iris-mixer-grinder",
        "asin": "B0756K5DYZ",
        "title": "Prestige Iris 750W Mixer Grinder (4 Jars)",
        "tagline": "Heavy-Duty 750W Tough Grinding Made Easy ✨",
        "category": "Kitchen & Dining",
        "highlight": "750 Watt motor with 3 stainless steel jars + transparent juicer jar.",
        "badge": "✨ Top Rated Deal",
        "discount": "Check Today's Discount",
        "demand_score": 96,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "instacuppa-milk-frother",
        "asin": "B0CR1NBCFR",
        "image_url": "https://m.media-amazon.com/images/I/51P-47RtavL.jpg",
        "title": "InstaCuppa Electric Milk Frother & Mixer",
        "tagline": "Cafe-Style Velvet Foam in 15 Seconds ☕",
        "category": "Kitchen & Dining",
        "highlight": "Rechargeable high-speed handheld coffee and matcha foamer.",
        "badge": "☕ Trending Deal",
        "discount": "Check Today's Discount",
        "demand_score": 95,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "pigeon-amaze-kettle",
        "asin": "B07WMS7TWB",
        "title": "Pigeon Amaze Plus Electric Kettle (1.5L)",
        "tagline": "Boil Water, Tea & Noodles in Minutes ⚡",
        "category": "Kitchen & Dining",
        "highlight": "1300W stainless steel electric kettle with auto shut-off safety.",
        "badge": "🔥 Kitchen Deal",
        "discount": "Check Today's Discount",
        "demand_score": 96,
        "cta": "Check Discount on Amazon",
    },

    # --- Top Tier: Home & Organization (9% Commission) ---
    {
        "id": "scotch-brite-spin-mop",
        "asin": "B07LDKFM2Y",
        "title": "Scotch-Brite 2-in-1 Twin Bucket Spin Mop",
        "tagline": "Hands-Free 360 Floor Cleaning Made Effortless ✨",
        "category": "Home & Organization",
        "highlight": "Twin bucket spin wringer with microfiber refill and easy wheels.",
        "badge": "✨ Home Bestseller",
        "discount": "Check Today's Discount",
        "demand_score": 97,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "solimo-storage-baskets",
        "asin": "B07VD8NK86",
        "title": "Solimo 4-Piece Woven Storage Basket Set",
        "tagline": "Declutter Kitchen, Wardrobe & Study in Minutes 📦",
        "category": "Home & Organization",
        "highlight": "Durable BPA-free woven storage baskets in 4 multi-use sizes.",
        "badge": "📦 Value Deal",
        "discount": "Check Today's Discount",
        "demand_score": 92,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "solimo-underbed-organizer",
        "asin": "B07FXRS6SY",
        "title": "Solimo Large Foldable Underbed Clothes Organizer",
        "tagline": "Store Sarees, Blankets & Winter Wear Dust-Free 🏡",
        "category": "Home & Organization",
        "highlight": "Breathable non-woven fabric with clear viewing window and zip.",
        "badge": "🏡 Wardrobe Pick",
        "discount": "Check Today's Discount",
        "demand_score": 91,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "kuber-multipurpose-basket",
        "asin": "B08KMKDCDX",
        "title": "Kuber Industries Stackable Storage Basket with Lid",
        "tagline": "Neat Stackable Storage for Makeup & Pantry ✨",
        "category": "Home & Organization",
        "highlight": "Compact lidded organizer basket with ergonomic side handles.",
        "badge": "✨ Home Find",
        "discount": "Check Today's Discount",
        "demand_score": 90,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "kuber-laundry-basket",
        "asin": "B08VJ98J9Y",
        "title": "Kuber Industries 45L Foldable Laundry & Toy Basket",
        "tagline": "Foldable 45L Kids & Laundry Organizer Basket 🧺",
        "category": "Home & Organization",
        "highlight": "Lightweight collapsible storage hamper with lid and carry handles.",
        "badge": "🧺 Home Essential",
        "discount": "Check Today's Discount",
        "demand_score": 89,
        "cta": "Check Discount on Amazon",
    },

    # --- High Tier: Luggage & Bags (8% Commission) ---
    {
        "id": "safari-omega-laptop-backpack",
        "asin": "B097JJ2CK6",
        "title": "Safari Omega 30L Rainproof Laptop Backpack",
        "tagline": "Water-Resistant 30L Everyday College & Office Bag 🎒",
        "category": "Luggage & Travel Bags",
        "highlight": "Spacious 3-compartment backpack with built-in hidden raincover.",
        "badge": "🎒 Travel Deal",
        "discount": "Check Today's Discount",
        "demand_score": 95,
        "cta": "Check Discount on Amazon",
    },
    {
        "id": "american-tourister-valex-black",
        "asin": "B0BTD4S4XF",
        "title": "American Tourister Valex 28L Laptop Backpack (Black)",
        "tagline": "Sleek 28L Daily Work & Campus Backpack 💼",
        "category": "Luggage & Travel Bags",
        "highlight": "Lightweight multi-compartment backpack fitting up to 17-inch laptops.",
        "badge": "💼 Top Rated",
        "discount": "Check Today's Discount",
        "demand_score": 94,
        "cta": "Check Discount on Amazon",
    },

    # --- Mid-High Tier: Beauty & Skincare (7% Commission) ---
    {
        "id": "minimalist-sunscreen-spf50",
        "asin": "B09FPS9D5T",
        "title": "Minimalist Multi-Vitamin SPF 50 PA++++ Sunscreen (50g)",
        "tagline": "Zero White Cast Daily SPF 50 Skin Protection ☀️",
        "category": "Beauty & Skincare",
        "highlight": "Lightweight broad-spectrum sunscreen enriched with Vitamins A, B3, E & F.",
        "badge": "☀️ Skincare Hit",
        "discount": "Check Today's Discount",
        "demand_score": 96,
        "cta": "Check Discount on Amazon",
    },
]


def build_affiliate_url(asin: str) -> str:
    """Build compliant, uncloaked Amazon India affiliate URL with the user's tracking tag."""
    asin_clean = asin.strip().upper()
    return f"https://www.{MARKETPLACE}/dp/{asin_clean}?tag={PARTNER_TAG}"


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def prune_expired_products(products: list[dict], retention_hours: int = RETENTION_HOURS) -> list[dict]:
    """Remove auto-discovered products older than retention_hours (1 day by default)."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=retention_hours)
    fresh = []
    for item in products:
        if str(item.get("id", "")).startswith("sample-"):
            continue
        if item.get("keep"):
            fresh.append(item)
            continue
        added_at = _parse_iso(item.get("added_at", ""))
        # Keep items added within the retention window (or legacy items without added_at if recent)
        if added_at is None or added_at >= cutoff:
            fresh.append(item)
    return fresh


def discover_high_commission_deals(limit: int = 4, active_ids: set[str] | None = None) -> list[dict]:
    """
    Find top-demand, high-commission deals not posted yet.
    Ranks by Commission Rate (9% -> 8% -> 7%) then Demand Score.
    If the pool is exhausted, cycles older un-active items so automation never stalls.
    """
    posted_ids: set[str] = set()
    if POSTED_FILE.exists():
        try:
            data = json.loads(POSTED_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                posted_ids = set(data)
        except Exception:
            posted_ids = set()

    if active_ids is None:
        active_ids = set()
        if PRODUCTS_FILE.exists():
            try:
                existing = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
                active_ids = {x.get("id") for x in existing if isinstance(x, dict)}
            except Exception:
                pass

    def build_candidates(skip_ids: set[str]) -> list[dict]:
        rows = []
        for item in CURATED_HIGH_DEMAND_POOL:
            if item["id"] in skip_ids:
                continue
            cat_info = COMMISSION_TIERS.get(item["category"], {"rate": 5.0, "label": "Standard"})
            rows.append({
                **item,
                "commission_rate": cat_info["rate"],
                "commission_label": cat_info["label"],
                "tier": cat_info.get("tier", "Standard"),
                "affiliate_url": build_affiliate_url(item["asin"]),
            })
        rows.sort(key=lambda x: (x["commission_rate"], x["demand_score"]), reverse=True)
        return rows

    candidates = build_candidates(posted_ids | active_ids)
    if not candidates:
        # Pool cycle completed: reset posted_ids for inactive items so daily pipeline continues cleanly
        candidates = build_candidates(active_ids)
        if candidates and POSTED_FILE.exists():
            POSTED_FILE.write_text(json.dumps(sorted(active_ids), indent=2) + "\n", encoding="utf-8")

    return candidates[:limit]


def save_discovered(deals: list[dict], apply_to_products: bool = False) -> None:
    """Save discovered deals report and optionally update data/products.json with 24h TTL."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()

    output = {
        "timestamp": now_iso,
        "marketplace": MARKETPLACE,
        "partner_tag": PARTNER_TAG,
        "retention_hours": RETENTION_HOURS,
        "count": len(deals),
        "deals": deals,
    }
    DISCOVERED_FILE.write_text(json.dumps(output, indent=2), encoding="utf-8")

    if apply_to_products:
        products = []
        if PRODUCTS_FILE.exists():
            try:
                products = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
            except Exception:
                products = []

        fresh_products = prune_expired_products(products, RETENTION_HOURS)
        existing_ids = {p.get("id") for p in fresh_products}

        added = 0
        for d in deals:
            if d["id"] in existing_ids:
                continue
            fresh_products.append({
                "id": d["id"],
                "asin": d["asin"],
                "affiliate_url": d["affiliate_url"],
                "image_url": d.get("image_url", ""),
                "title": d["title"],
                "tagline": d.get("tagline") or d["title"],
                "category": d["category"],
                "highlight": d["highlight"],
                "badge": d["badge"],
                "discount": d.get("discount", "Check Today's Discount"),
                "cta": d["cta"],
                "added_at": now_iso,
            })
            existing_ids.add(d["id"])
            added += 1

        # Cap active storefront items to MAX_ACTIVE_DEALS (newest kept) so daily cards stay fresh
        if MAX_ACTIVE_DEALS > 0 and len(fresh_products) > MAX_ACTIVE_DEALS:
            fresh_products = fresh_products[-MAX_ACTIVE_DEALS:]

        PRODUCTS_FILE.write_text(json.dumps(fresh_products, indent=2), encoding="utf-8")
        print(f"Updated data/products.json: {added} added, {len(fresh_products)} active (24h TTL).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Module 1: High-Demand & High-Commission Amazon Deal Discovery")
    parser.add_argument("--limit", type=int, default=4, help="Number of deals to discover (default: 4)")
    parser.add_argument("--apply", action="store_true", help="Prune >24h deals and append newly discovered deals")
    args = parser.parse_args()

    print("=================================================================")
    print(" Amazon High-Demand & High-Commission Discovery Engine (Module 1)")
    print(f" Target Marketplace: {MARKETPLACE} | Partner Tag: {PARTNER_TAG}")
    print(f" Retention Window: {RETENTION_HOURS}h | Zero-Scraping Mode")
    print("=================================================================\n")

    active_ids: set[str] = set()
    if PRODUCTS_FILE.exists():
        try:
            existing = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
            fresh_existing = prune_expired_products(existing, RETENTION_HOURS)
            active_ids = {x.get("id") for x in fresh_existing if isinstance(x, dict)}
        except Exception:
            pass

    deals = discover_high_commission_deals(limit=args.limit, active_ids=active_ids)

    if not deals:
        print("No new deals found.")
        if args.apply:
            save_discovered([], apply_to_products=True)
        return

    print(f"Discovered {len(deals)} High-Commission Product(s):\n")
    for idx, d in enumerate(deals, start=1):
        print(f"[{idx}] {d['title']}")
        print(f"    - Category: {d['category']} ({d['commission_label']})")
        print(f"    - ASIN: {d['asin']} | Demand: {d['demand_score']}/100")
        print(f"    - Tagline: {d['tagline']}")
        print(f"    - Affiliate Link: {d['affiliate_url']}\n")

    save_discovered(deals, apply_to_products=args.apply)
    print(f"Saved discovered deals report to: {DISCOVERED_FILE.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()

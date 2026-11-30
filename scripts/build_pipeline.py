import html
import io
import json
import os
import re
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "products.json"
POSTED_FILE = ROOT_DIR / "data" / "posted_ids.json"
DOCS_DIR = ROOT_DIR / "docs"
CARDS_DIR = DOCS_DIR / "cards"

PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG", "ug0f7-21").strip() or "ug0f7-21"
MARKETPLACE = os.getenv("AMAZON_MARKETPLACE", "amazon.in").strip() or "amazon.in"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

DISCLOSURE_TEXT = "As an Amazon Associate I earn from qualifying purchases."


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_affiliate_url(item: dict) -> str:
    """
    Build a compliant Amazon affiliate URL without link cloaking or scraping.
    - If affiliate_url is provided (e.g., amzn.to or amazon.in/...), preserve it
      and ensure ?tag= is set on full Amazon domain URLs.
    - Otherwise construct https://www.<marketplace>/dp/<ASIN>?tag=<partner_tag>.
    """
    raw_url = (item.get("affiliate_url") or "").strip()
    asin = (item.get("asin") or "").strip().upper()

    if raw_url:
        parsed = urlparse(raw_url)
        if "amazon." in parsed.netloc.lower():
            query = parse_qs(parsed.query)
            if "tag" not in query and PARTNER_TAG:
                query["tag"] = [PARTNER_TAG]
            new_query = urlencode(query, doseq=True)
            return urlunparse(parsed._replace(query=new_query))
        return raw_url

    if not asin:
        raise ValueError(f"Product '{item.get('id')}' must have either 'asin' or 'affiliate_url'.")

    return f"https://www.{MARKETPLACE}/dp/{asin}?tag={PARTNER_TAG}"


def slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", text).strip("-").lower() or "item"


def fetch_product_image(item: dict) -> Image.Image | None:
    """Fetch official product photo from custom image_url or Amazon CDN without scraping."""
    candidate_urls = []
    custom_url = (item.get("image_url") or "").strip()
    if custom_url:
        candidate_urls.append(custom_url)

    asin = (item.get("asin") or "").strip().upper()
    if asin:
        candidate_urls.extend([
            f"https://images-eu.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
            f"https://images-na.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
            f"https://m.media-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
        ])

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for url in candidate_urls:
        try:
            resp = requests.get(url, headers=headers, timeout=8)
            # Amazon returns a 43-byte transparent gif if not found; we check len > 1000
            if resp.ok and len(resp.content) > 1000 and "image" in resp.headers.get("content-type", ""):
                return Image.open(io.BytesIO(resp.content)).convert("RGBA")
        except Exception:
            continue
    return None


def generate_deal_card(item: dict, url: str, out_path: Path) -> None:
    """Render a clean, high-converting 1080x1080 card with real photo and 1 solid tagline."""
    width, height = 1080, 1080
    img = Image.new("RGB", (width, height), "#0B0F19")
    draw = ImageDraw.Draw(img)

    # Outer container
    draw.rounded_rectangle(
        [(40, 40), (width - 40, height - 40)],
        radius=32,
        fill="#0F172A",
        outline="#1E293B",
        width=3,
    )

    font_badge = load_font(24, bold=True)
    font_cat = load_font(24, bold=False)
    font_tagline = load_font(44, bold=True)
    font_sub = load_font(26, bold=False)
    font_cta = load_font(32, bold=True)
    font_disc = load_font(22, bold=False)

    # 1. Badge & Category
    raw_badge = item.get("badge") or "TOP PICK"
    clean_badge = re.sub(r"[^\w\s%★-]", "", raw_badge).strip() or "BESTSELLER"
    category = (item.get("category") or "AMAZON FIND").upper()

    badge_w = 260
    draw.rounded_rectangle([(80, 72), (80 + badge_w, 122)], radius=20, fill="#F59E0B")
    draw.text((104, 84), clean_badge[:20], font=font_badge, fill="#0F172A")
    draw.text((80 + badge_w + 24, 84), category[:30], font=font_cat, fill="#94A3B8")

    # 2. 1 Solid Tagline
    tagline = item.get("tagline") or item.get("title", "Amazon Find")
    tagline_lines = textwrap.wrap(tagline, width=32)[:2]
    y_tag = 144
    for line in tagline_lines:
        draw.text((80, y_tag), line, font=font_tagline, fill="#F8FAFC")
        y_tag += 54

    # 3. Clean White Product Showcase Box
    box_top = max(y_tag + 16, 230)
    box_bottom = 815
    draw.rounded_rectangle(
        [(80, box_top), (width - 80, box_bottom)],
        radius=24,
        fill="#FFFFFF",
        outline="#E2E8F0",
        width=2,
    )

    # Place real product photo inside showcase box
    prod_img = fetch_product_image(item)
    if prod_img:
        max_w = (width - 160) - 60
        max_h = (box_bottom - box_top) - 60
        prod_img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        img_x = 80 + ((width - 160) - prod_img.width) // 2
        img_y = box_top + ((box_bottom - box_top) - prod_img.height) // 2
        img.paste(prod_img, (img_x, img_y), prod_img)
    else:
        draw.text((width // 2 - 140, (box_top + box_bottom) // 2 - 20), "Photo on Amazon", font=font_sub, fill="#64748B")

    # 4. CTA Button
    cta_text = item.get("cta") or "Check Offer on Amazon"
    cta_top = 845
    cta_bottom = 925
    draw.rounded_rectangle([(80, cta_top), (width - 80, cta_bottom)], radius=20, fill="#F59E0B")
    draw.text((120, cta_top + 24), f"{cta_text[:36]}  ->", font=font_cta, fill="#0F172A")

    # 5. Mandatory Disclosure Footer
    draw.text((80, 966), f"#ad  |  {DISCLOSURE_TEXT}", font=font_disc, fill="#94A3B8")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)


def build_caption(item: dict, url: str) -> str:
    tagline = item.get("tagline") or item.get("title", "Amazon Find")
    title = item.get("title", "")
    lines = [
        f"{tagline}",
        f"{title}",
        "",
        f"Order on Amazon: {url}",
        "",
        f"#ad | {DISCLOSURE_TEXT}",
    ]
    return "\n".join(line for line in lines if line)


def generate_html_page(enriched_items: list[dict]) -> None:
    categories = sorted({item["category"] for item in enriched_items})
    cat_buttons = "\n".join(
        f'<button class="filter-btn" data-category="{html.escape(c)}">{html.escape(c)}</button>'
        for c in categories
    )

    cache_buster = int(datetime.now(timezone.utc).timestamp())
    cards_html = []
    for item in enriched_items:
        tagline = item.get("tagline") or item["title"]
        cards_html.append(
            f"""
            <article class="card" data-category="{html.escape(item['category'])}" data-search="{html.escape((tagline + ' ' + item['title'] + ' ' + item['highlight']).lower())}">
              <div class="card-img-wrap">
                <img src="cards/{html.escape(item['card_filename'])}?v={cache_buster}" alt="{html.escape(tagline)}" loading="lazy" />
              </div>
              <div class="card-body">
                <div class="meta">
                  <span class="badge">{html.escape(item['badge'])}</span>
                  <span class="cat">{html.escape(item['category'])}</span>
                </div>
                <h2>{html.escape(tagline)}</h2>
                <p class="card-sub">{html.escape(item['title'])}</p>
                <a class="cta" href="{html.escape(item['url'])}" target="_blank" rel="nofollow sponsored noopener noreferrer">
                  {html.escape(item['cta'])} &rarr;
                </a>
                <p class="card-disc">#ad &middot; Amazon link</p>
              </div>
            </article>
            """
        )

    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Curated Amazon Finds</title>
  <style>
    :root {{
      --bg: #0f172a;
      --surface: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #f59e0b;
      --accent-dark: #d97706;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .disclosure-bar {{
      background: #172033;
      border-bottom: 1px solid var(--border);
      text-align: center;
      padding: 10px 16px;
      font-size: 0.85rem;
      color: var(--muted);
    }}
    header {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 40px 20px 24px;
    }}
    h1 {{ margin: 0 0 8px; font-size: 2rem; }}
    .subtitle {{ color: var(--muted); margin: 0 0 20px; }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
    }}
    .filters {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .filter-btn {{
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 8px 14px;
      border-radius: 999px;
      cursor: pointer;
      font-size: 0.9rem;
    }}
    .filter-btn.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
      font-weight: 600;
    }}
    #search {{
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 10px 14px;
      border-radius: 10px;
      min-width: 240px;
    }}
    main {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 12px 20px 60px;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
      gap: 24px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }}
    .card-img-wrap img {{
      width: 100%;
      aspect-ratio: 1 / 1;
      object-fit: cover;
      display: block;
    }}
    .card-body {{
      padding: 18px;
      display: flex;
      flex-direction: column;
      flex: 1;
    }}
    .meta {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 10px;
      font-size: 0.8rem;
    }}
    .badge {{
      background: var(--accent);
      color: #0f172a;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: 999px;
    }}
    .cat {{ color: var(--muted); }}
    h2 {{ margin: 0 0 8px; font-size: 1.15rem; }}
    .card-body p {{ color: #cbd5e1; font-size: 0.95rem; margin: 0 0 16px; flex: 1; }}
    .cta {{
      display: block;
      text-align: center;
      background: var(--accent);
      color: #0f172a;
      font-weight: 700;
      text-decoration: none;
      padding: 12px 16px;
      border-radius: 10px;
    }}
    .cta:hover {{ background: var(--accent-dark); }}
    .card-disc {{
      font-size: 0.75rem !important;
      color: var(--muted) !important;
      margin: 8px 0 0 !important;
      flex: 0 !important;
      text-align: center;
    }}
    footer {{
      border-top: 1px solid var(--border);
      text-align: center;
      padding: 24px 16px;
      color: var(--muted);
      font-size: 0.85rem;
    }}
  </style>
</head>
<body>
  <div class="disclosure-bar">
    <strong>Affiliate Disclosure:</strong> {html.escape(DISCLOSURE_TEXT)}
  </div>
  <header>
    <h1>Curated Amazon Finds</h1>
    <p class="subtitle">Hand-picked gear, deals, and essentials. Updated {updated_str}.</p>
    <div class="controls">
      <div class="filters">
        <button class="filter-btn active" data-category="all">All</button>
        {cat_buttons}
      </div>
      <input id="search" type="search" placeholder="Search products..." aria-label="Search products" />
    </div>
  </header>
  <main id="grid">
    {''.join(cards_html)}
  </main>
  <footer>
    {html.escape(DISCLOSURE_TEXT)} All links go directly to Amazon.
  </footer>
  <script>
    const buttons = document.querySelectorAll('.filter-btn');
    const searchInput = document.getElementById('search');
    const cards = document.querySelectorAll('.card');
    let activeCat = 'all';

    function filterCards() {{
      const q = searchInput.value.trim().toLowerCase();
      cards.forEach(card => {{
        const matchCat = activeCat === 'all' || card.dataset.category === activeCat;
        const matchText = !q || card.dataset.search.includes(q);
        card.style.display = (matchCat && matchText) ? 'flex' : 'none';
      }});
    }}

    buttons.forEach(btn => {{
      btn.addEventListener('click', () => {{
        buttons.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        activeCat = btn.dataset.category;
        filterCards();
      }});
    }});
    searchInput.addEventListener('input', filterCards);
  </script>
</body>
</html>
"""
    (DOCS_DIR / "index.html").write_text(page_html, encoding="utf-8")


def post_new_to_telegram(enriched_items: list[dict]) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("Telegram secrets not configured; skipping Telegram auto-post.")
        return

    posted_ids = set()
    if POSTED_FILE.exists():
        posted_ids = set(json.loads(POSTED_FILE.read_text(encoding="utf-8")))

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    for item in enriched_items:
        if item["id"] in posted_ids:
            continue
        card_path = CARDS_DIR / item["card_filename"]
        with card_path.open("rb") as photo:
            resp = requests.post(
                api_url,
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": item["caption"][:1024]},
                files={"photo": photo},
                timeout=30,
            )
        if resp.ok:
            print(f"Posted '{item['id']}' to Telegram.")
            posted_ids.add(item["id"])
        else:
            print(f"Telegram post failed for '{item['id']}': {resp.text}")

    POSTED_FILE.write_text(json.dumps(sorted(posted_ids), indent=2) + "\n", encoding="utf-8")


def main() -> None:
    products = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    CARDS_DIR.mkdir(parents=True, exist_ok=True)

    enriched = []
    for raw in products:
        pid = slugify(raw.get("id") or raw.get("asin") or raw.get("title", "item"))
        url = build_affiliate_url(raw)
        card_filename = f"{pid}.png"
        generate_deal_card(raw, url, CARDS_DIR / card_filename)
        caption = build_caption(raw, url)

        enriched.append(
            {
                "id": pid,
                "title": raw.get("title", "Amazon Find"),
                "tagline": raw.get("tagline") or raw.get("title", "Amazon Find"),
                "category": raw.get("category", "Featured"),
                "highlight": raw.get("highlight", ""),
                "badge": raw.get("badge", "Pick"),
                "cta": raw.get("cta", "View on Amazon"),
                "url": url,
                "card_filename": card_filename,
                "caption": caption,
            }
        )

    generate_html_page(enriched)
    (DOCS_DIR / "posts.json").write_text(
        json.dumps(
            [{"id": x["id"], "url": x["url"], "card": f"cards/{x['card_filename']}", "caption": x["caption"]} for x in enriched],
            indent=2,
        ),
        encoding="utf-8",
    )
    post_new_to_telegram(enriched)
    print(f"Built {len(enriched)} deal cards, docs/index.html, and docs/posts.json.")


if __name__ == "__main__":
    main()

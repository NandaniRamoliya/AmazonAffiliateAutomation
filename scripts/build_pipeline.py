import argparse
import html
import io
import json
import os
import re
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "products.json"
POSTED_FILE = ROOT_DIR / "data" / "posted_ids.json"
CARD_META_FILE = ROOT_DIR / "data" / "card_meta.json"
DOCS_DIR = ROOT_DIR / "docs"
CARDS_DIR = DOCS_DIR / "cards"

PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG", "ug0f7-21").strip() or "ug0f7-21"
MARKETPLACE = os.getenv("AMAZON_MARKETPLACE", "amazon.in").strip() or "amazon.in"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
CARD_RETENTION_HOURS = int(os.getenv("CARD_RETENTION_HOURS", "24") or "24")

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


def strip_emojis_for_pil(text: str) -> str:
    """Remove non-ASCII/emoji characters that standard TTF fonts render as empty boxes."""
    cleaned = re.sub(r"[^\x20-\x7E]", "", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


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


def fetch_product_image(item: dict) -> tuple[Image.Image | None, bytes | None]:
    """Fetch exact official Amazon product photo from image_url or Amazon CDN without scraping."""
    candidate_urls = []
    custom_url = (item.get("image_url") or "").strip()
    if custom_url:
        candidate_urls.append(custom_url)

    asin = (item.get("asin") or "").strip().upper()
    if asin:
        candidate_urls.extend([
            f"https://images-eu.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX800_.jpg",
            f"https://images-eu.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
            f"https://images-na.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
            f"https://m.media-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_SX600_.jpg",
        ])

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for url in candidate_urls:
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.ok and len(resp.content) > 1000 and "image" in resp.headers.get("content-type", ""):
                img = Image.open(io.BytesIO(resp.content)).convert("RGBA")
                return img, resp.content
        except Exception:
            continue
    return None, None


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: str,
) -> None:
    x1, y1, x2, y2 = box
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = x1 + ((x2 - x1) - tw) // 2 - bbox[0]
    ty = y1 + ((y2 - y1) - th) // 2 - bbox[1]
    draw.text((tx, ty), text, font=font, fill=fill)


def _paste_product_photo(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    prod_img: Image.Image | None,
    box: tuple[int, int, int, int],
    pad: int = 36,
) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(
        [(x1, y1), (x2, y2)],
        radius=28,
        fill="#FFFFFF",
        outline="#E2E8F0",
        width=2,
    )
    if prod_img:
        max_w = (x2 - x1) - pad * 2
        max_h = (y2 - y1) - pad * 2
        copy_img = prod_img.copy()
        copy_img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        img_x = x1 + ((x2 - x1) - copy_img.width) // 2
        img_y = y1 + ((y2 - y1) - copy_img.height) // 2
        canvas.paste(copy_img, (img_x, img_y), copy_img)
    else:
        _draw_centered_text(draw, box, "Photo Available on Amazon", load_font(30), "#64748B")


def render_deal_card(
    item: dict,
    prod_img: Image.Image | None,
    out_path: Path,
    vertical: bool = False,
) -> None:
    """
    Render minimal, high-converting pure-white cards:
    - Large exact Amazon product photo
    - Crisp Discount / Deal pill badge at top
    - Direct Amazon CTA button + mandatory #ad disclosure at bottom
    """
    width = 1080
    height = 1920 if vertical else 1080
    img = Image.new("RGB", (width, height), "#FFFFFF")
    draw = ImageDraw.Draw(img)

    # Subtle light border so white card stands out cleanly on dark or light feeds
    draw.rounded_rectangle(
        [(18, 18), (width - 18, height - 18)],
        radius=32,
        fill="#FFFFFF",
        outline="#E2E8F0",
        width=3,
    )

    discount_text = (strip_emojis_for_pil(item.get("discount") or item.get("badge") or "TODAY'S DEAL") or "TODAY'S DEAL").upper()
    cta_text = strip_emojis_for_pil(item.get("cta") or "Check Discount on Amazon")

    pad_x = 64
    font_disc_pill = load_font(28 if not vertical else 34, bold=True)
    font_ad = load_font(24 if not vertical else 28, bold=True)
    font_cta = load_font(34 if not vertical else 42, bold=True)
    font_footer = load_font(20 if not vertical else 23, bold=False)

    # Top Discount / Offer Pill + #ad badge
    pill_y = 52 if not vertical else 90
    pill_h = 54 if not vertical else 66
    pill_bbox = draw.textbbox((0, 0), discount_text[:28], font=font_disc_pill)
    pill_w = min((pill_bbox[2] - pill_bbox[0]) + 48, width - pad_x * 2 - 110)

    draw.rounded_rectangle([(pad_x, pill_y), (pad_x + pill_w, pill_y + pill_h)], radius=28, fill="#DC2626")
    _draw_centered_text(draw, (pad_x, pill_y, pad_x + pill_w, pill_y + pill_h), discount_text[:28], font_disc_pill, "#FFFFFF")

    draw.text((width - pad_x - 62, pill_y + (pill_h - 28) // 2), "#ad", font=font_ad, fill="#64748B")

    # Massive Clean Exact Amazon Product Photo
    if not vertical:
        photo_box = (pad_x, 128, width - pad_x, 868)
        cta_top, cta_bottom = 892, 980
        footer_y = 1004
    else:
        photo_box = (pad_x, 220, width - pad_x, 1440)
        cta_top, cta_bottom = 1520, 1640
        footer_y = 1805

    if prod_img:
        x1, y1, x2, y2 = photo_box
        copy_img = prod_img.copy()
        copy_img.thumbnail((x2 - x1, y2 - y1), Image.Resampling.LANCZOS)
        img_x = x1 + ((x2 - x1) - copy_img.width) // 2
        img_y = y1 + ((y2 - y1) - copy_img.height) // 2
        img.paste(copy_img, (img_x, img_y), copy_img)
    else:
        _draw_centered_text(draw, photo_box, "Photo Available on Amazon", load_font(32), "#64748B")

    # Bright Amazon CTA Button
    draw.rounded_rectangle([(pad_x, cta_top), (width - pad_x, cta_bottom)], radius=24, fill="#FF9900")
    _draw_centered_text(draw, (pad_x, cta_top, width - pad_x, cta_bottom), f"{cta_text[:34]}  ->", font=font_cta, fill="#0F172A")

    # Mandatory Amazon Associates Disclosure Footer
    _draw_centered_text(
        draw,
        (pad_x, footer_y, width - pad_x, footer_y + 34),
        f"#ad  |  {DISCLOSURE_TEXT}",
        font_footer,
        "#64748B",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)


def build_multiplatform_captions(item: dict, url: str) -> dict:
    """Generate both universal and tailored social captions for every target platform."""
    tagline = (item.get("tagline") or item.get("title") or "Amazon Find").strip()
    title = (item.get("title") or "").strip()
    highlight = (item.get("highlight") or "").strip()
    category = (item.get("category") or "AmazonFinds").strip()
    cat_tag = re.sub(r"[^a-zA-Z0-9]", "", category) or "AmazonFinds"

    universal = "\n".join([
        tagline,
        title,
        "",
        f"Order on Amazon: {url}",
        "",
        f"#ad #{cat_tag} | {DISCLOSURE_TEXT}",
    ])

    whatsapp_status = "\n".join([
        f"🔥 {tagline}",
        f"{title}",
        "",
        f"👉 Check Deal on Amazon: {url}",
        f"#ad | {DISCLOSURE_TEXT}",
    ])

    telegram = "\n".join([
        f"🔥 <b>{html.escape(tagline)}</b>",
        f"{html.escape(title)}",
        "",
        f"🛒 <b>Order on Amazon:</b> {html.escape(url)}",
        "",
        f"#ad #{cat_tag} | {html.escape(DISCLOSURE_TEXT)}",
    ])

    instagram = "\n".join([
        f"{tagline}",
        f"{title}",
        "",
        f"{highlight}" if highlight else "",
        "",
        "🔗 Tap the link in our Story or Bio to grab it on Amazon!",
        f"Direct Link: {url}",
        "",
        f"#ad #AmazonFinds #AmazonIndia #{cat_tag} #HomeFinds #TrendingDeals",
        DISCLOSURE_TEXT,
    ])
    instagram = re.sub(r"\n{3,}", "\n\n", instagram).strip()

    facebook = "\n".join([
        f"{tagline}",
        f"{title} — {highlight}" if highlight else title,
        "",
        f"🛒 Grab yours directly on Amazon: {url}",
        "",
        f"#ad #{cat_tag} | {DISCLOSURE_TEXT}",
    ])

    pinterest = {
        "title": strip_emojis_for_pil(f"{tagline} - {title}")[:100],
        "description": (
            f"{tagline} | {title}. {highlight} "
            f"#ad #AmazonIndia #AmazonFinds #{cat_tag} | {DISCLOSURE_TEXT}"
        ).strip()[:500],
        "link": url,
    }

    return {
        "universal": universal,
        "whatsapp_status": whatsapp_status,
        "telegram": telegram,
        "instagram": instagram,
        "facebook": facebook,
        "pinterest": pinterest,
    }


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


def prune_expired_products(products: list[dict]) -> list[dict]:
    """
    Ensure active deals expire automatically after CARD_RETENTION_HOURS (default 24h / 1 day).
    Legacy items without `added_at` receive `now` on first run so their 24h timer starts cleanly.
    """
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    cutoff = now - timedelta(hours=CARD_RETENTION_HOURS)

    kept = []
    changed = False
    for raw in products:
        if str(raw.get("id", "")).startswith("sample-"):
            changed = True
            continue
        if not raw.get("added_at"):
            raw["added_at"] = now_iso
            changed = True
        added_dt = _parse_iso(raw.get("added_at", ""))
        if raw.get("keep") or added_dt is None or added_dt >= cutoff:
            kept.append(raw)
        else:
            changed = True

    if changed:
        DATA_FILE.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    return kept


def cleanup_expired_cards(active_filenames: set[str]) -> int:
    """
    Strict 1-day (24h) self-removal mechanism for local & repo images:
    Deletes any image in docs/cards/ that is no longer active OR whose recorded/file age exceeds 24h.
    """
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=CARD_RETENTION_HOURS)

    meta: dict[str, str] = {}
    if CARD_META_FILE.exists():
        try:
            meta = json.loads(CARD_META_FILE.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    removed_count = 0
    kept_files: set[str] = set()
    for file_path in CARDS_DIR.iterdir():
        if not file_path.is_file():
            continue
        fname = file_path.name
        recorded = _parse_iso(meta.get(fname, ""))
        mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
        is_expired = (recorded is not None and recorded < cutoff) or (mtime < cutoff)

        if fname not in active_filenames or is_expired:
            file_path.unlink(missing_ok=True)
            meta.pop(fname, None)
            removed_count += 1
        else:
            kept_files.add(fname)

    now_iso = now.isoformat()
    updated_meta = {fname: meta.get(fname, now_iso) for fname in sorted(kept_files)}
    CARD_META_FILE.write_text(json.dumps(updated_meta, indent=2) + "\n", encoding="utf-8")

    if removed_count:
        print(f"Auto-cleanup removed {removed_count} expired/stale image(s) from docs/cards/.")
    return removed_count


def generate_html_page(enriched_items: list[dict]) -> None:
    categories = sorted({item["category"] for item in enriched_items})
    cat_buttons = "\n".join(
        f'<button class="filter-btn" data-category="{html.escape(c)}">{html.escape(c)}</button>'
        for c in categories
    )

    cache_buster = int(datetime.now(timezone.utc).timestamp())
    cards_html = []
    for idx, item in enumerate(enriched_items):
        tagline = item.get("tagline") or item["title"]
        discount_label = item.get("discount") or item.get("badge") or "Check Discount"
        photo_src = f"cards/{html.escape(item['photo_filename'])}?v={cache_buster}" if item["photo_filename"] else f"cards/{html.escape(item['card_filename'])}?v={cache_buster}"
        card_src = f"cards/{html.escape(item['card_filename'])}?v={cache_buster}"
        story_src = f"cards/{html.escape(item['story_filename'])}?v={cache_buster}"

        pin_text = f"{item['captions']['pinterest']['title']}\n\n{item['captions']['pinterest']['description']}\n\nLink: {item['url']}"
        wa_href = "https://wa.me/?text=" + requests.utils.quote(item["captions"]["whatsapp_status"])

        cards_html.append(
            f"""
            <article class="card" data-category="{html.escape(item['category'])}" data-search="{html.escape((tagline + ' ' + item['title'] + ' ' + item['highlight']).lower())}">
              <a class="card-img-wrap" href="{html.escape(item['url'])}" target="_blank" rel="nofollow sponsored noopener noreferrer">
                <span class="discount-pill">{html.escape(discount_label)}</span>
                <img id="preview-{idx}" src="{photo_src}" alt="{html.escape(item['title'])}" loading="lazy" />
              </a>
              <div class="card-body">
                <a class="cta" href="{html.escape(item['url'])}" target="_blank" rel="nofollow sponsored noopener noreferrer">
                  {html.escape(item['cta'])} &rarr;
                </a>
                <p class="card-disc">#ad &middot; Amazon link</p>

                <details class="share-box">
                  <summary class="share-label">Share &amp; Download Cards (WhatsApp / IG / FB / Pinterest)</summary>
                  <div class="view-switch">
                    <button type="button" class="view-btn active" onclick="switchView({idx}, '{photo_src}', this)">Amazon Photo</button>
                    <button type="button" class="view-btn" onclick="switchView({idx}, '{card_src}', this)">1:1 Card</button>
                    <button type="button" class="view-btn" onclick="switchView({idx}, '{story_src}', this)">9:16 Story</button>
                  </div>
                  <div class="share-actions">
                    <button type="button" class="mini-btn" onclick="copyText(this)" data-copy="{html.escape(item['captions']['universal'])}">Copy Universal</button>
                    <a class="mini-btn wa" href="{html.escape(wa_href)}" target="_blank" rel="noopener noreferrer">WhatsApp</a>
                    <button type="button" class="mini-btn" onclick="copyText(this)" data-copy="{html.escape(item['captions']['instagram'])}">IG / FB</button>
                    <button type="button" class="mini-btn" onclick="copyText(this)" data-copy="{html.escape(pin_text)}">Pinterest</button>
                  </div>
                  <div class="dl-actions">
                    <a class="dl-link" href="{photo_src}" download="{html.escape(item['id'])}_amazon.jpg">⬇ Photo</a>
                    <a class="dl-link" href="{card_src}" download="{html.escape(item['id'])}_1x1.png">⬇ 1:1 Post</a>
                    <a class="dl-link" href="{story_src}" download="{html.escape(item['id'])}_9x16_story.png">⬇ 9:16 Story/Pin</a>
                  </div>
                </details>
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
      max-width: 1180px;
      margin: 0 auto;
      padding: 36px 20px 24px;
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
      max-width: 1180px;
      margin: 0 auto;
      padding: 12px 20px 60px;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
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
    .card-img-wrap {{
      position: relative;
      display: block;
      background: #ffffff;
      padding: 18px;
      text-decoration: none;
    }}
    .discount-pill {{
      position: absolute;
      top: 12px;
      left: 12px;
      background: #dc2626;
      color: #ffffff;
      font-size: 0.75rem;
      font-weight: 800;
      padding: 5px 12px;
      border-radius: 999px;
      letter-spacing: 0.02em;
      text-transform: uppercase;
      box-shadow: 0 2px 6px rgba(0,0,0,0.2);
    }}
    .card-img-wrap img {{
      width: 100%;
      aspect-ratio: 1 / 1;
      object-fit: contain;
      display: block;
      background: #ffffff;
    }}
    .view-switch {{
      display: flex;
      gap: 6px;
      justify-content: center;
      margin-bottom: 10px;
    }}
    .view-btn {{
      background: transparent;
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 4px 10px;
      font-size: 0.75rem;
      cursor: pointer;
    }}
    .view-btn.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
      font-weight: 700;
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
    h2 {{ margin: 0 0 6px; font-size: 1.15rem; }}
    .card-sub {{ color: #cbd5e1; font-size: 0.9rem; margin: 0 0 14px; flex: 1; }}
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
    .share-box {{
      margin-top: 14px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
    }}
    .share-label {{
      font-size: 0.76rem;
      color: var(--muted);
      cursor: pointer;
      user-select: none;
      text-align: center;
      list-style: none;
    }}
    .share-box[open] .share-label {{
      margin-bottom: 10px;
      color: var(--accent);
    }}
    .share-actions {{
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 6px;
      margin-bottom: 8px;
    }}
    .mini-btn {{
      background: #0f172a;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 7px 8px;
      font-size: 0.78rem;
      text-align: center;
      text-decoration: none;
      cursor: pointer;
    }}
    .mini-btn:hover {{ border-color: var(--accent); }}
    .mini-btn.wa {{ color: #4ade80; border-color: #166534; }}
    .dl-actions {{
      display: flex;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .dl-link {{
      color: var(--accent);
      font-size: 0.74rem;
      text-decoration: none;
    }}
    .dl-link:hover {{ text-decoration: underline; }}
    .card-disc {{
      font-size: 0.75rem !important;
      color: var(--muted) !important;
      margin: 10px 0 0 !important;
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
    #toast {{
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%);
      background: var(--accent);
      color: #0f172a;
      font-weight: 700;
      padding: 10px 18px;
      border-radius: 999px;
      display: none;
      z-index: 99;
    }}
  </style>
</head>
<body>
  <div class="disclosure-bar">
    <strong>Affiliate Disclosure:</strong> {html.escape(DISCLOSURE_TEXT)}
  </div>
  <header>
    <h1>Curated Amazon Finds</h1>
    <p class="subtitle">Hand-picked daily deals &amp; essentials. Auto-refreshes every 24 hours. Updated {updated_str}.</p>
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
  <div id="toast">Copied caption!</div>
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

    function switchView(idx, src, btn) {{
      document.getElementById('preview-' + idx).src = src;
      btn.parentElement.querySelectorAll('.view-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
    }}

    function copyText(btn) {{
      const txt = btn.dataset.copy;
      navigator.clipboard.writeText(txt).then(() => {{
        const toast = document.getElementById('toast');
        toast.style.display = 'block';
        setTimeout(() => {{ toast.style.display = 'none'; }}, 1800);
      }});
    }}
  </script>
</body>
</html>
"""
    (DOCS_DIR / "index.html").write_text(page_html, encoding="utf-8")


def post_new_to_telegram(enriched_items: list[dict]) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("Telegram secrets not configured; skipping Telegram auto-post.")
        return

    posted_ids: set[str] = set()
    if POSTED_FILE.exists():
        try:
            data = json.loads(POSTED_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                posted_ids = set(data)
        except Exception:
            posted_ids = set()

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    for item in enriched_items:
        if item["id"] in posted_ids:
            continue
        card_path = CARDS_DIR / item["card_filename"]
        tg_caption = item["captions"]["telegram"][:1024]
        reply_markup = json.dumps({
            "inline_keyboard": [[{"text": f"🛒 {item['cta']}", "url": item["url"]}]]
        })

        with card_path.open("rb") as photo:
            resp = requests.post(
                api_url,
                data={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "caption": tg_caption,
                    "parse_mode": "HTML",
                    "reply_markup": reply_markup,
                },
                files={"photo": photo},
                timeout=30,
            )
        if resp.ok:
            print(f"Posted '{item['id']}' to Telegram channel.")
            posted_ids.add(item["id"])
        else:
            print(f"Telegram post failed for '{item['id']}': {resp.text}")

    POSTED_FILE.write_text(json.dumps(sorted(posted_ids), indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build & publish compliant Amazon affiliate cards and storefront")
    parser.add_argument("--cleanup-only", action="store_true", help="Only prune >24h deals and expired card images")
    args = parser.parse_args()

    raw_products = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    products = prune_expired_products(raw_products)

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    CARDS_DIR.mkdir(parents=True, exist_ok=True)

    if args.cleanup_only:
        active_filenames: set[str] = set()
        for raw in products:
            pid = slugify(raw.get("id") or raw.get("asin") or raw.get("title", "item"))
            active_filenames.update({f"{pid}.png", f"{pid}_story.png", f"{pid}_photo.jpg"})
        removed = cleanup_expired_cards(active_filenames)
        print(f"Cleanup complete: {len(products)} active deal(s), {removed} expired image(s) removed.")
        return

    enriched = []
    active_filenames: set[str] = set()
    now = datetime.now(timezone.utc)
    expires_iso = (now + timedelta(hours=CARD_RETENTION_HOURS)).isoformat()

    for raw in products:
        pid = slugify(raw.get("id") or raw.get("asin") or raw.get("title", "item"))
        url = build_affiliate_url(raw)
        card_filename = f"{pid}.png"
        story_filename = f"{pid}_story.png"

        prod_img, raw_bytes = fetch_product_image(raw)
        photo_filename = ""
        if raw_bytes:
            photo_filename = f"{pid}_photo.jpg"
            (CARDS_DIR / photo_filename).write_bytes(raw_bytes)
            active_filenames.add(photo_filename)

        render_deal_card(raw, prod_img, CARDS_DIR / card_filename, vertical=False)
        render_deal_card(raw, prod_img, CARDS_DIR / story_filename, vertical=True)
        active_filenames.add(card_filename)
        active_filenames.add(story_filename)

        captions = build_multiplatform_captions(raw, url)
        enriched.append(
            {
                "id": pid,
                "title": raw.get("title", "Amazon Find"),
                "tagline": raw.get("tagline") or raw.get("title", "Amazon Find"),
                "category": raw.get("category", "Featured"),
                "highlight": raw.get("highlight", ""),
                "badge": raw.get("badge", "Pick"),
                "discount": raw.get("discount", ""),
                "cta": raw.get("cta", "Check Discount on Amazon"),
                "url": url,
                "card_filename": card_filename,
                "story_filename": story_filename,
                "photo_filename": photo_filename,
                "caption": captions["universal"],
                "captions": captions,
                "expires_at": expires_iso,
            }
        )

    cleanup_expired_cards(active_filenames)
    generate_html_page(enriched)

    posts_payload = [
        {
            "id": x["id"],
            "title": x["title"],
            "tagline": x["tagline"],
            "url": x["url"],
            "card": f"cards/{x['card_filename']}",
            "story_card": f"cards/{x['story_filename']}",
            "amazon_photo": f"cards/{x['photo_filename']}" if x["photo_filename"] else "",
            "expires_at": x["expires_at"],
            "caption": x["caption"],
            "captions": x["captions"],
        }
        for x in enriched
    ]
    (DOCS_DIR / "posts.json").write_text(json.dumps(posts_payload, indent=2), encoding="utf-8")

    post_new_to_telegram(enriched)
    print(f"Built {len(enriched)} deal sets (1:1 + 9:16 + Amazon photo), docs/index.html, and docs/posts.json.")


if __name__ == "__main__":
    main()

import json
import os
import math
import base64
import hashlib
import random
import io
import requests
from datetime import datetime, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = json.loads((ROOT / "brand/settings.json").read_text(encoding="utf-8"))
TOPICS = json.loads((ROOT / "generator/topics.json").read_text(encoding="utf-8"))
QUEUE_PATH = ROOT / "content/queue.json"
MEDIA_DIR = ROOT / "docs/media"
LOGO_PATH = ROOT / "brand/logo.png"
TZ = ZoneInfo(SETTINGS["timezone"])

# Instagram/Facebook portrait feed standard. Deliberately fixed, not settings-dependent.
W, H = 1080, 1350
GOLD = SETTINGS.get("primary_color", "#D4AF37")
BLACK = "#070707"
WHITE = "#F7F4EC"
MUTED = "#B9B4A6"

def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()

def mix(a, b, t):
    aa = tuple(int(a[i:i+2], 16) for i in (1, 3, 5))
    bb = tuple(int(b[i:i+2], 16) for i in (1, 3, 5))
    return tuple(round(aa[k] + (bb[k] - aa[k]) * t) for k in range(3))

def background():
    im = Image.new("RGB", (W, H))
    px = im.load()
    for y in range(H):
        t = y / max(1, H - 1)
        c = mix("#15130E", BLACK, t)
        for x in range(W):
            px[x, y] = c
    # Soft gold atmospheric glow, composited subtly into the base.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((570, 100, 1260, 790), fill=(212, 175, 55, 38))
    gd.ellipse((-360, 800, 470, 1640), fill=(153, 112, 24, 20))
    glow = glow.filter(ImageFilter.GaussianBlur(115))
    return Image.alpha_composite(im.convert("RGBA"), glow)

def fit_lines(draw, text, fnt, max_width):
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if draw.textbbox((0, 0), trial, font=fnt)[2] <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines

def draw_wrapped(draw, text, xy, fnt, fill, max_width, spacing=14, max_lines=4):
    x, y = xy
    lines = fit_lines(draw, text, fnt, max_width)[:max_lines]
    for line in lines:
        draw.text((x, y), line, font=fnt, fill=fill)
        box = draw.textbbox((x, y), line, font=fnt)
        y += box[3] - box[1] + spacing
    return y

def pill(draw, xy, text, fnt, fill=(212, 175, 55, 25), outline=(212, 175, 55, 150), color=GOLD):
    x1, y1, x2, y2 = xy
    draw.rounded_rectangle(xy, radius=(y2-y1)//2, fill=fill, outline=outline, width=2)
    box = draw.textbbox((0, 0), text, font=fnt)
    tw, th = box[2]-box[0], box[3]-box[1]
    draw.text(((x1+x2-tw)//2, (y1+y2-th)//2-2), text, font=fnt, fill=color)

def generate_ai_visual(topic, post_id, layout):
    """Generate a topic-specific, reproducible-but-distinct commercial photograph."""
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account_id or not api_token:
        raise RuntimeError("Missing CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN GitHub Actions secret.")

    category = topic["category"].lower()
    visual_briefs = {
        "web design": "an elegant modern laptop displaying a beautiful abstract website layout with clean blocks and imagery, no readable interface text",
        "digital marketing": "a refined creative studio desk with a large monitor showing abstract campaign performance charts and visual analytics, no readable text",
        "meta ads": "a premium workstation with a monitor showing abstract social campaign analytics, charts and audience visualisations, no readable text or platform logos",
        "ai & automation": "a sophisticated abstract physical representation of connected intelligent systems, luminous data pathways and precise glass components",
        "branding": "premium brand identity stationery, embossed unbranded packaging, tactile paper samples and carefully arranged design materials, no readable text",
        "business consulting": "a refined executive strategy meeting in a modern boardroom, hands arranging blank strategy cards and architectural plans, no visible faces required",
        "business education": "a minimal modern workspace with an open laptop, notebook and thoughtfully arranged learning materials, no readable text"
    }
    subject = visual_briefs.get(category, "a premium modern business workspace with elegant technology and refined materials")
    # Make the visual brief depend on the actual post, not only its broad service category.
    variation_seed = int(hashlib.sha256(f"{post_id}|{topic['headline']}|{layout}".encode("utf-8")).hexdigest()[:8], 16)
    visual_directions = [
        "Use a close-up composition with strong foreground detail and generous negative space.",
        "Use a wide environmental composition with layered depth and an off-centre subject.",
        "Use a refined three-quarter angle with a distinct architectural or geometric background.",
        "Use a tactile detail-led composition with natural reflections and a restrained highlight.",
        "Use a balanced editorial composition with a clearly different camera angle and visual hierarchy.",
        "Use a cinematic side-lit composition with a darker background and a single clear focal point."
    ]
    direction = visual_directions[variation_seed % len(visual_directions)]
    prompt = (
        "Create a high-end, photorealistic commercial editorial photograph, not a poster or advertisement. "
        f"Business category: {topic['category']}. Post message: {topic['headline']}. Supporting idea: {topic['subheadline']}. "
        f"Visual subject: {subject}. {direction} "
        "Interpret the specific post message visually; do not reuse a generic stock-photo composition. "
        "Minimal premium art direction, quiet luxury, restrained warm gold highlights, deep charcoal and natural black tones, "
        "soft directional studio lighting, realistic materials, excellent photographic detail, sophisticated composition, "
        "subtle depth of field, uncluttered scene, visually calm and credible. "
        "No typography, no letters, no numbers, no logos, no watermark, no graphic overlays, no frames, no grids, "
        "no badges, no captions, no poster layout, no mockup text. "
        "Compose the main subject clearly within the central safe area."
    )
    endpoint = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/"
        "@cf/black-forest-labs/flux-1-schnell"
    )
    response = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
        json={"prompt": prompt, "steps": 4, "seed": variation_seed},
        timeout=180,
    )
    if not response.ok:
        raise RuntimeError(f"Cloudflare image generation failed ({response.status_code}): {response.text[:600]}")
    payload = response.json()
    result = payload.get("result") or {}
    image_data = result.get("image") if isinstance(result, dict) else None
    if not image_data:
        raise RuntimeError(f"Cloudflare response did not contain result.image: {str(payload)[:600]}")
    try:
        raw = base64.b64decode(image_data)
        visual = Image.open(io.BytesIO(raw)).convert("RGB")
        visual.load()
        return visual
    except Exception as exc:
        raise RuntimeError(f"Could not decode Cloudflare-generated image: {exc}") from exc


def crop_cover(image, size):
    tw, th = size
    scale = max(tw / image.width, th / image.height)
    resized = image.resize((int(image.width * scale), int(image.height * scale)), Image.Resampling.LANCZOS)
    left = (resized.width - tw) // 2
    top = (resized.height - th) // 2
    return resized.crop((left, top, left + tw, top + th)).convert("RGBA")


def paste_rounded(base, image, box, radius=24):
    x1, y1, x2, y2 = box
    fitted = crop_cover(image, (x2 - x1, y2 - y1))
    mask = Image.new("L", fitted.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, fitted.width - 1, fitted.height - 1), radius=radius, fill=255)
    base.paste(fitted, (x1, y1), mask)


def draw_logo(base):
    if not LOGO_PATH.exists():
        raise RuntimeError("Missing original brand/logo.png")
    logo = Image.open(LOGO_PATH).convert("RGBA")
    logo.thumbnail((154, 112), Image.Resampling.LANCZOS)
    # Preserve the supplied logo artwork exactly; only scale it proportionally.
    base.alpha_composite(logo, ((W - logo.width) // 2, 42))


def draw_footer(draw, y=1190):
    website = SETTINGS["website"].replace("https://", "").replace("http://", "").rstrip("/")
    draw.line((82, y - 28, 998, y - 28), fill=(212, 175, 55, 90), width=2)
    wf = font(25, True)
    wb = draw.textbbox((0, 0), website, font=wf)
    draw.text(((W - (wb[2] - wb[0])) // 2, y), website, font=wf, fill=GOLD)
    signature = "ERYXION  |  A DIGITAL EMPIRE"
    sf = font(14, True)
    sb = draw.textbbox((0, 0), signature, font=sf)
    draw.text(((W - (sb[2] - sb[0])) // 2, y + 48), signature, font=sf, fill=(170, 164, 148, 255))


def draw_category(draw, category, xy):
    x, y = xy
    label = category.upper()
    f = font(17, True)
    draw.text((x, y), label, font=f, fill=GOLD)
    width = draw.textbbox((x, y), label, font=f)[2] - x
    draw.line((x, y + 34, x + min(width, 190), y + 34), fill=(212, 175, 55, 190), width=3)



def draw_website_mockup(size=(916, 575), variation=0):
    """Create a legible website/laptop visual with post-specific layout and palette variation."""
    w, h = size
    rng = random.Random(variation)
    palettes = [
        ((231, 226, 215, 255), (178, 139, 59, 255), (108, 119, 112, 255)),
        ((222, 230, 229, 255), (63, 105, 100, 255), (183, 157, 117, 255)),
        ((232, 222, 214, 255), (126, 83, 65, 255), (171, 151, 128, 255)),
        ((224, 226, 234, 255), (74, 87, 125, 255), (174, 159, 119, 255)),
        ((232, 229, 216, 255), (117, 105, 74, 255), (120, 133, 119, 255))
    ]
    hero_color, accent_color, secondary_color = palettes[variation % len(palettes)]
    art = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(art, "RGBA")
    screen = (68, 25, w - 68, h - 135)
    d.rounded_rectangle(screen, radius=22, fill=(18, 18, 18, 255), outline=(143, 128, 98, 255), width=4)
    x1, y1, x2, y2 = screen
    inner = (x1 + 12, y1 + 12, x2 - 12, y2 - 12)
    d.rounded_rectangle(inner, radius=12, fill=(247, 245, 239, 255))
    d.rectangle((inner[0], inner[1], inner[2], inner[1] + 34), fill=(34, 34, 34, 255))
    for i, c in enumerate(((211, 105, 91, 255), (221, 178, 76, 255), (107, 163, 124, 255))):
        d.ellipse((inner[0] + 15 + i * 20, inner[1] + 12, inner[0] + 25 + i * 20, inner[1] + 22), fill=c)
    d.rounded_rectangle((inner[0] + 105, inner[1] + 9, inner[2] - 18, inner[1] + 25), radius=7, fill=(76, 76, 76, 255))
    top = inner[1] + 34
    d.rectangle((inner[0], top, inner[2], top + 52), fill=(255, 255, 255, 255))
    d.rounded_rectangle((inner[0] + 24, top + 18, inner[0] + 120, top + 29), radius=5, fill=(33, 37, 42, 255))
    for j, width in enumerate((34, 43, 30, 36)):
        xx = inner[2] - 220 + j * 49
        d.rounded_rectangle((xx, top + 20, xx + width, top + 27), radius=3, fill=(119, 119, 119, 255))
    hero_y = top + 52
    d.rectangle((inner[0], hero_y, inner[2], hero_y + 145), fill=hero_color)
    d.rounded_rectangle((inner[0] + 28, hero_y + 28, inner[0] + 250, hero_y + 42), radius=6, fill=(42, 43, 40, 255))
    d.rounded_rectangle((inner[0] + 28, hero_y + 54, inner[0] + 205, hero_y + 63), radius=4, fill=(113, 111, 104, 255))
    d.rounded_rectangle((inner[0] + 28, hero_y + 72, inner[0] + 185, hero_y + 81), radius=4, fill=(153, 149, 139, 255))
    d.rounded_rectangle((inner[0] + 28, hero_y + 100, inner[0] + 125, hero_y + 126), radius=8, fill=accent_color)
    block_x = inner[0] + 285
    block_w = max(80, (inner[2] - block_x - 25) // 2)
    d.rounded_rectangle((block_x, hero_y + 20, block_x + block_w, hero_y + 125), radius=10, fill=secondary_color)
    d.rounded_rectangle((block_x + block_w + 12, hero_y + 20, inner[2] - 22, hero_y + 125), radius=10, fill=accent_color)
    cards_y = hero_y + 162
    card_gap = 14
    card_w = (inner[2] - inner[0] - 52 - 2 * card_gap) // 3
    card_colors = [hero_color, secondary_color, accent_color]
    rng.shuffle(card_colors)
    for i, c in enumerate(card_colors):
        xx = inner[0] + 26 + i * (card_w + card_gap)
        d.rounded_rectangle((xx, cards_y, xx + card_w, min(cards_y + 82, inner[3] - 18)), radius=8, fill=c)
        d.rounded_rectangle((xx + 10, cards_y + 90, xx + card_w - 12, cards_y + 98), radius=4, fill=(104, 103, 97, 255))
    base_y = h - 112
    d.polygon([(22, base_y), (w - 22, base_y), (w - 2, h - 66), (2, h - 66)], fill=(95, 96, 98, 255))
    d.line((28, base_y + 5, w - 28, base_y + 5), fill=(190, 190, 190, 180), width=3)
    d.rounded_rectangle((w // 2 - 80, h - 91, w // 2 + 80, h - 75), radius=5, fill=(53, 54, 56, 255), outline=(160, 160, 160, 170), width=1)
    return art

def make_image(post_id, topic):
    category = topic["category"].strip().lower()
    layout = int(post_id[-1]) % 3
    variation_seed = int(hashlib.sha256(f"{post_id}|{topic['headline']}".encode("utf-8")).hexdigest()[:8], 16)
    visual = draw_website_mockup(variation=variation_seed) if category == "web design" else generate_ai_visual(topic, post_id, layout)
    im = Image.new("RGBA", (W, H), (8, 8, 8, 255))
    d = ImageDraw.Draw(im, "RGBA")

    # Three restrained editorial compositions rotate across posts.
    draw_logo(im)
    d = ImageDraw.Draw(im, "RGBA")

    if layout == 0:
        # Layout 1: full-width photographic hero with quiet editorial text block.
        paste_rounded(im, visual, (56, 190, 1024, 765), radius=20)
        d = ImageDraw.Draw(im, "RGBA")
        draw_category(d, topic["category"], (82, 815))
        headline_y = 875
        headline_font = font(49, True)
        end_y = draw_wrapped(d, topic["headline"].strip().upper(), (82, headline_y), headline_font, WHITE, 900, spacing=7, max_lines=3)
        draw_wrapped(d, topic["subheadline"].strip(), (82, min(end_y + 12, 1065)), font(23), MUTED, 880, spacing=8, max_lines=2)
        draw_footer(d, 1205)

    elif layout == 1:
        # Layout 2: editorial split; text and image occupy separate, non-overlapping columns.
        draw_category(d, topic["category"], (76, 210))
        headline_font = font(48, True)
        end_y = draw_wrapped(d, topic["headline"].strip().upper(), (76, 275), headline_font, WHITE, 430, spacing=10, max_lines=6)
        draw_wrapped(d, topic["subheadline"].strip(), (76, min(end_y + 24, 875)), font(22), MUTED, 420, spacing=9, max_lines=4)
        visual_box = (500, 345, 1004, 790) if category == "web design" else (560, 230, 1004, 965)
        paste_rounded(im, visual, visual_box, radius=22)
        d = ImageDraw.Draw(im, "RGBA")
        d.rounded_rectangle((76, 1000, 1004, 1120), radius=16, fill=(212, 175, 55, 255))
        d.text((112, 1030), "LET'S GROW YOUR BUSINESS", font=font(28, True), fill=BLACK)
        d.text((112, 1074), "Digital solutions built for ambitious businesses.", font=font(17), fill=BLACK)
        draw_footer(d, 1205)

    else:
        # Layout 3: large headline first, then a wide cinematic image.
        draw_category(d, topic["category"], (82, 205))
        end_y = draw_wrapped(d, topic["headline"].strip().upper(), (82, 270), font(51, True), WHITE, 900, spacing=8, max_lines=3)
        draw_wrapped(d, topic["subheadline"].strip(), (82, min(end_y + 10, 535)), font(23), MUTED, 900, spacing=8, max_lines=2)
        paste_rounded(im, visual, (82, 600, 998, 1055), radius=22)
        d = ImageDraw.Draw(im, "RGBA")
        draw_footer(d, 1205)

    d = ImageDraw.Draw(im, "RGBA")
    d.line((82, 1308, 998, 1308), fill=(212, 175, 55, 65), width=1)

    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    # Give every regeneration a new URL so GitHub Pages, browsers and Meta do not reuse a cached older creative.
    generation_id = datetime.now(TZ).strftime("%Y%m%d%H%M%S%f")
    filename = f"{post_id}-{generation_id}.jpg"
    im.convert("RGB").save(MEDIA_DIR / filename, "JPEG", quality=95, optimize=True, dpi=(300, 300))
    with Image.open(MEDIA_DIR / filename) as check:
        if check.size != (1080, 1350):
            raise RuntimeError(f"Creative dimensions invalid: {check.size}; expected 1080x1350")
    return filename

def next_slots(now):
    slots = []
    for offset in range(0, 10):
        d = (now + timedelta(days=offset)).date()
        if d.weekday() in SETTINGS["posting_days"]:
            dt = datetime.combine(d, time(SETTINGS["posting_hour"], SETTINGS["posting_minute"]), TZ)
            if dt > now:
                slots.append(dt)
        if len(slots) == 3:
            break
    return slots

def main():
    if not LOGO_PATH.exists():
        raise SystemExit("Missing brand/logo.png. Upload the original Eryxion logo before generating creatives.")
    now = datetime.now(TZ)
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    existing_ids = {p["post_id"] for p in queue.get("posts", [])}
    existing_dates = {datetime.fromisoformat(p["scheduled_at"]).date() for p in queue.get("posts", []) if p.get("scheduled_at")}
    # Refresh only unapproved, not-yet-published queue items with the new visual system.
    # Preserve their IDs, schedule, captions, approvals and platform statuses.
    topic_by_headline = {t["headline"]: t for t in TOPICS}
    refreshed = 0
    for post in queue.get("posts", []):
        if post.get("approval_status") != "pending_review":
            continue
        if post.get("instagram_status", "pending") != "pending" or post.get("facebook_status", "pending") != "pending":
            continue
        topic = topic_by_headline.get(post.get("headline"))
        if topic:
            filename = make_image(post["post_id"], topic)
            post["image_file"] = f"docs/media/{filename}"
            post["image_url"] = f"https://{os.environ.get('GITHUB_REPOSITORY', '').split('/')[0]}.github.io/{os.environ.get('GITHUB_REPOSITORY', '').split('/')[1]}/media/{filename}"
            post["image_width"] = W
            post["image_height"] = H
            refreshed += 1
    slots = [slot for slot in next_slots(now) if slot.date() not in existing_dates]
    owner_repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not owner_repo:
        raise SystemExit("GITHUB_REPOSITORY is missing. Run this inside GitHub Actions or set it manually.")
    owner, repo = owner_repo.split("/", 1)
    base_url = f"https://{owner}.github.io/{repo}/media"

    start = len(queue.get("posts", [])) % len(TOPICS)
    created = 0
    for i, scheduled in enumerate(slots):
        topic = TOPICS[(start + i) % len(TOPICS)]
        post_id = f"ERY{scheduled.strftime('%y%m%d')}{i+1}"
        if post_id in existing_ids:
            continue
        filename = make_image(post_id, topic)
        caption = topic["caption"] + "\n\n" + " ".join(topic["hashtags"]) + "\n\n" + SETTINGS["website"]
        queue.setdefault("posts", []).append({
            "post_id": post_id,
            "category": topic["category"],
            "headline": topic["headline"],
            "caption": caption,
            "hashtags": topic["hashtags"],
            "scheduled_at": scheduled.isoformat(),
            "image_file": f"docs/media/{filename}",
            "image_url": f"{base_url}/{filename}",
            "image_width": W,
            "image_height": H,
            "approval_status": "pending_review",
            "instagram_status": "pending",
            "instagram_media_id": "",
            "facebook_status": "pending",
            "facebook_post_id": "",
            "last_error": ""
        })
        created += 1
    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Refreshed {refreshed} pending creatives and generated {created} new branded creatives at {W}x{H}. Review content/queue.json and approve posts manually.")

if __name__ == "__main__":
    main()

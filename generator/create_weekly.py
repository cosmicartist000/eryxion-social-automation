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
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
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
    """Generate a clean, photorealistic campaign image. All poster copy is rendered separately."""
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account_id or not api_token:
        raise RuntimeError("Missing CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN GitHub Actions secret.")

    category = topic["category"].strip().lower()
    scenes = {
        "digital marketing": [
            "a striking sculptural golden magnet attracting tiny luminous metal spheres across a dark studio, a clear visual metaphor for attracting qualified customers",
            "a confident marketing strategist seen in profile studying a glowing abstract campaign wall in a premium dark studio",
            "a single polished gold compass surrounded by subtle illuminated pathways on a black architectural surface"
        ],
        "meta ads": [
            "a premium creative strategist arranging campaign storyboards and photographic contact sheets on a dark studio table",
            "a dramatic close-up of a hand adjusting a precision gold control dial beside abstract glowing analytics lights",
            "a modern advertising production studio with cinematic monitors showing only abstract color blocks and charts, no readable interface"
        ],
        "ai & automation": [
            "an elegant mechanical gold sculpture with interconnected precision components and flowing light trails, photographed like a luxury product campaign",
            "a robotic precision arm completing a delicate repetitive task in a sophisticated dark industrial studio",
            "a series of illuminated gold pathways connecting separate physical objects on a black surface, a refined metaphor for automated workflows"
        ],
        "web design": [
            "a premium thin-bezel laptop on a sculptural dark desk, displaying a beautiful modern responsive website made only of abstract image blocks and simple non-readable interface shapes",
            "a designer's hands working on a sleek laptop in a sophisticated studio, screen showing a clean modern web layout with no legible text",
            "a cinematic close-up of a premium desktop monitor showing a polished minimal website layout, tasteful photography blocks and abstract interface elements only"
        ],
        "branding": [
            "a confident anonymous entrepreneur in a sharply tailored black suit with subtle gold details, photographed in a luxury editorial studio",
            "a sculptural gold phoenix-inspired abstract metal emblem on black stone, premium product photography, no letters or symbols",
            "a carefully arranged collection of premium packaging, embossed stationery and material swatches in black and metallic gold"
        ],
        "business consulting": [
            "a confident business leader standing in a monumental modern boardroom, dramatic golden rim lighting and architectural shadows",
            "a premium strategy meeting with hands arranging elegant paper plans and physical tokens on a dark table, no readable writing",
            "a solitary executive looking across a modern city skyline at golden hour through a dramatic glass office"
        ],
        "business education": [
            "a golden compass and a clean illuminated path through a dark modern architectural space, cinematic premium photography",
            "a small group of professionals collaborating around a physical model in a sophisticated dark studio",
            "a striking staircase of black stone with a single gold-lit step, visual metaphor for clear progress and learning"
        ]
    }
    options = scenes.get(category, [
        "a premium business campaign scene with a single striking gold focal object",
        "a confident professional in a sophisticated modern workspace, cinematic editorial photography",
        "an elegant gold object photographed against deep black architectural textures"
    ])
    run_nonce = datetime.now(TZ).strftime("%Y%m%d%H%M%S%f")
    seed_material = f"{post_id}|{topic['headline']}|{layout}|{run_nonce}"
    variation_seed = int(hashlib.sha256(seed_material.encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(variation_seed)
    subject = options[variation_seed % len(options)]
    camera = rng.choice([
        "Use a 35mm environmental editorial camera angle with layered depth.",
        "Use a 50mm premium commercial photography perspective and a strong single focal point.",
        "Use an 85mm close-up product-campaign perspective with tactile material detail."
    ])
    composition = (
        "Place the main subject on the RIGHT side of the frame, leaving the LEFT third dark, simple and completely empty."
        if layout == 1 else
        "Place the main subject in the CENTER of the frame with clean dark negative space around it."
    )
    lighting = rng.choice([
        "Dramatic chiaroscuro lighting, controlled metallic gold reflections and deep natural shadows.",
        "Soft directional studio lighting, subtle warm gold rim light and realistic black surfaces.",
        "Cinematic low-key lighting with a restrained gold highlight and rich shadow detail."
    ])
    prompt = (
        "Create ONLY a photorealistic luxury commercial advertising photograph. "
        f"Visual subject: {subject}. {camera} {composition} {lighting} "
        "Premium international creative-agency art direction, realistic people and anatomy where applicable, "
        "natural fabric and material textures, sharp professional photography, coherent perspective, "
        "rich black and charcoal environment with restrained metallic gold accents. "
        "ABSOLUTELY NO TEXT OR TYPOGRAPHY: no words, no letters, no numbers, no logos, no signs, "
        "no labels, no watermarks, no captions, no UI text, no poster design, no graphic borders. "
        "Do not depict or write the campaign headline. The image is a background photograph only."
    )
    endpoint = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/"
        "@cf/black-forest-labs/flux-1-schnell"
    )
    response = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
        json={"prompt": prompt, "steps": 8},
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
    layout = int(hashlib.sha256(post_id.encode("utf-8")).hexdigest()[:2], 16) % 3
    visual = generate_ai_visual(topic, post_id, layout)

    im = background()
    d = ImageDraw.Draw(im, "RGBA")
    draw_logo(im)
    d = ImageDraw.Draw(im, "RGBA")
    draw_category(d, topic["category"], (72, 178))

    headline = topic["headline"].strip().upper()
    subheadline = topic.get("subheadline", "").strip()

    if layout == 0:
        # Hybrid editorial: large cinematic photograph, then a clean typographic information panel.
        paste_rounded(im, visual, (70, 225, 1010, 755), radius=22)
        d = ImageDraw.Draw(im, "RGBA")
        # A subtle lower fade separates photography from copy without obscuring the subject.
        fade = Image.new("RGBA", (W, 180), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fade)
        for yy in range(180):
            alpha = int(205 * (yy / 179) ** 1.7)
            fd.line((0, yy, W, yy), fill=(7, 7, 7, alpha))
        im.alpha_composite(fade, (0, 575))
        d = ImageDraw.Draw(im, "RGBA")
        draw_wrapped(d, headline, (78, 790), font(59, True), WHITE, 920, spacing=1, max_lines=2)
        draw_wrapped(d, subheadline, (82, 940), font(25), (229, 223, 210, 255), 900, spacing=7, max_lines=2)
        # Service labels and CTA remain vector/text-rendered for clean edges.
        services = ["BRANDING", "WEB DESIGN", "DIGITAL ADS", "AUTOMATION"]
        for i, label in enumerate(services):
            x = 82 + i * 240
            d.text((x, 1050), label, font=font(16, True), fill=GOLD)
            if i < 3:
                d.line((x + 204, 1045, x + 204, 1095), fill=(212, 175, 55, 115), width=2)
        d.rounded_rectangle((82, 1120, 998, 1190), radius=12, fill=(242, 184, 0, 255))
        cta = "GROW WITH ERYXION."
        cb = d.textbbox((0, 0), cta, font=font(30, True))
        d.text(((W - (cb[2] - cb[0])) // 2, 1137), cta, font=font(30, True), fill=(7, 7, 7, 255))
        draw_footer(d, 1245)

    elif layout == 1:
        # Split campaign: subject on the right, oversized editorial headline on the left.
        paste_rounded(im, visual, (440, 235, 1010, 900), radius=22)
        d = ImageDraw.Draw(im, "RGBA")
        headline_font = font(57, True)
        end_y = draw_wrapped(d, headline, (72, 275), headline_font, WHITE, 345, spacing=2, max_lines=6)
        d.line((74, min(end_y + 18, 900), 205, min(end_y + 18, 900)), fill=(242, 184, 0, 255), width=5)
        draw_wrapped(d, subheadline, (74, min(end_y + 48, 930)), font(23), (229, 223, 210, 255), 330, spacing=8, max_lines=4)
        # Lower band gives the layout a clear advertising finish.
        d.line((72, 990, 1008, 990), fill=(212, 175, 55, 120), width=2)
        services = ["BRANDING", "WEB DESIGN", "DIGITAL ADS", "AUTOMATION"]
        for i, label in enumerate(services):
            x = 82 + i * 240
            d.text((x, 1020), label, font=font(16, True), fill=GOLD)
        d.rounded_rectangle((82, 1090, 998, 1160), radius=12, fill=(242, 184, 0, 255))
        cta = "LET'S BUILD YOUR BRAND."
        cb = d.textbbox((0, 0), cta, font=font(29, True))
        d.text(((W - (cb[2] - cb[0])) // 2, 1107), cta, font=font(29, True), fill=(7, 7, 7, 255))
        draw_footer(d, 1210)

    else:
        # Cinematic hero: full-width photography with a separate, high-contrast copy block.
        paste_rounded(im, visual, (70, 225, 1010, 680), radius=22)
        d = ImageDraw.Draw(im, "RGBA")
        draw_wrapped(d, headline, (82, 720), font(62, True), WHITE, 910, spacing=0, max_lines=2)
        draw_wrapped(d, subheadline, (84, 865), font(25), (229, 223, 210, 255), 900, spacing=7, max_lines=2)
        services = ["01  BRANDING", "02  WEB DESIGN", "03  DIGITAL ADS", "04  AUTOMATION"]
        for i, label in enumerate(services):
            x = 82 + i * 240
            d.text((x, 1000), label, font=font(15, True), fill=GOLD)
        d.rounded_rectangle((82, 1070, 998, 1145), radius=12, fill=(242, 184, 0, 255))
        cta = "GROW YOUR BUSINESS WITH ERYXION."
        cb = d.textbbox((0, 0), cta, font=font(27, True))
        d.text(((W - (cb[2] - cb[0])) // 2, 1090), cta, font=font(27, True), fill=(7, 7, 7, 255))
        draw_footer(d, 1200)

    d = ImageDraw.Draw(im, "RGBA")
    d.rounded_rectangle((22, 22, W - 22, H - 22), radius=20, outline=(212, 175, 55, 115), width=2)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    generation_id = datetime.now(TZ).strftime("%Y%m%d%H%M%S%f")
    filename = f"{post_id}-{generation_id}.jpg"
    im.convert("RGB").save(MEDIA_DIR / filename, "JPEG", quality=96, optimize=True, dpi=(300, 300))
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
    # Remove orphaned test/generated images only after the queue has been updated in memory.
    referenced = {
        Path(p.get("image_file", "")).name
        for p in queue.get("posts", [])
        if p.get("image_file")
    }
    removed = 0
    if MEDIA_DIR.exists():
        for asset in MEDIA_DIR.iterdir():
            if asset.is_file() and asset.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} and asset.name not in referenced:
                asset.unlink()
                removed += 1
    print(f"Removed {removed} unreferenced test/media images.")
    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Refreshed {refreshed} pending creatives and generated {created} new branded creatives at {W}x{H}. Review content/queue.json and approve posts manually.")

if __name__ == "__main__":
    main()

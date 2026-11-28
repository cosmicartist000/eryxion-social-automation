import json
import os
import math
import base64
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

def draw_visual(draw, category):
    # Purpose-built vector artwork gives every service a recognisable visual.
    x0, y0, x1, y1 = 600, 390, 1000, 865
    draw.rounded_rectangle((x0, y0, x1, y1), radius=34, fill=(255,255,255,10), outline=(212,175,55,95), width=2)
    cx, cy = 800, 625
    key = category.lower()
    if "web" in key or "social" in key or "education" in key:
        draw.rounded_rectangle((665, 465, 940, 760), radius=20, fill=(14,14,14,255), outline=(212,175,55,220), width=3)
        draw.rounded_rectangle((682, 482, 923, 525), radius=9, fill=(212,175,55,35))
        for i, col in enumerate((GOLD, "#8E7A43", "#5B5137")):
            draw.ellipse((697+i*19, 498, 707+i*19, 508), fill=col)
        draw.rounded_rectangle((700, 555, 820, 570), radius=6, fill=GOLD)
        draw.rounded_rectangle((700, 588, 890, 598), radius=5, fill=(255,255,255,145))
        draw.rounded_rectangle((700, 610, 865, 620), radius=5, fill=(255,255,255,90))
        draw.rounded_rectangle((700, 655, 790, 710), radius=10, fill=(212,175,55,45), outline=(212,175,55,180), width=2)
        draw.rounded_rectangle((810, 655, 900, 710), radius=10, fill=(255,255,255,18), outline=(255,255,255,80), width=2)
        draw.line((745, 740, 860, 740), fill=GOLD, width=4)
    elif "marketing" in key or "meta ads" in key:
        # Campaign analytics / rising performance chart.
        draw.rounded_rectangle((655, 485, 945, 755), radius=22, fill=(14,14,14,255), outline=(212,175,55,200), width=3)
        draw.text((690, 515), "CAMPAIGN", font=font(19, True), fill=MUTED)
        for i, height in enumerate((72, 112, 155, 205)):
            bx = 700 + i*55
            draw.rounded_rectangle((bx, 720-height, bx+28, 720), radius=8, fill=(212,175,55,150+i*25))
        draw.line([(690, 685), (770, 640), (825, 660), (915, 560)], fill=WHITE, width=5)
        draw.ellipse((902, 547, 928, 573), fill=GOLD)
        pill(draw, (700, 760, 900, 810), "REACH  •  ENGAGE  •  GROW", font(13, True))
    elif "automation" in key or "ai" in key:
        # Connected workflow nodes.
        nodes = [(700, 520), (890, 520), (795, 700)]
        draw.line((nodes[0], nodes[1]), fill=GOLD, width=5)
        draw.line((nodes[0], nodes[2]), fill=GOLD, width=5)
        draw.line((nodes[1], nodes[2]), fill=GOLD, width=5)
        for i, (x, y) in enumerate(nodes):
            draw.ellipse((x-58, y-58, x+58, y+58), fill=(212,175,55,32), outline=GOLD, width=4)
            label = ("AI", "FLOW", "AUTO")[i]
            f = font(19, True)
            b = draw.textbbox((0,0), label, font=f)
            draw.text((x-(b[2]-b[0])/2, y-12), label, font=f, fill=WHITE)
        draw.ellipse((775, 500, 815, 540), fill=GOLD)
    elif "brand" in key:
        # Abstract brand identity monogram and orbit.
        draw.ellipse((665, 475, 935, 745), outline=(212,175,55,180), width=4)
        draw.arc((690, 500, 910, 720), 25, 315, fill=WHITE, width=3)
        draw.arc((715, 525, 885, 695), 190, 520, fill=GOLD, width=8)
        f = font(126, True)
        b = draw.textbbox((0,0), "E", font=f)
        draw.text((800-(b[2]-b[0])/2, 540), "E", font=f, fill=GOLD)
        draw.ellipse((875, 470, 915, 510), fill=GOLD)
    else:
        # Consulting / strategy dashboard.
        draw.rounded_rectangle((660, 480, 940, 755), radius=20, fill=(14,14,14,255), outline=(212,175,55,190), width=3)
        draw.text((690, 510), "GROWTH PLAN", font=font(20, True), fill=GOLD)
        for i, label in enumerate(("INSIGHT", "STRATEGY", "ACTION")):
            yy = 565 + i*57
            draw.ellipse((692, yy, 720, yy+28), outline=GOLD, width=3)
            draw.line((700, yy+14, 708, yy+22, 716, yy+8), fill=WHITE, width=3)
            draw.rounded_rectangle((740, yy+3, 900, yy+12), radius=4, fill=(255,255,255,135))
            draw.text((740, yy+18), label, font=font(12, True), fill=MUTED)
    # Small floating highlight chip.
    draw.rounded_rectangle((625, 415, 795, 460), radius=18, fill=(212,175,55,245))
    draw.text((649, 427), "ERYXION STUDIO", font=font(14, True), fill=BLACK)


def generate_ai_visual(topic):
    """Generate a text-free campaign visual with Cloudflare Workers AI FLUX.1 Schnell."""
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account_id or not api_token:
        raise RuntimeError("Missing CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN GitHub Actions secret.")

    category = topic["category"]
    headline = topic["headline"]
    prompt = (
        f"Create a premium, photorealistic advertising campaign visual for a business service: {category}. "
        f"Concept: {headline}. Show one clear, visually compelling subject or scene that communicates this service. "
        "Luxury black and warm metallic gold visual identity, cinematic studio lighting, sophisticated editorial art direction, "
        "rich realistic materials, refined contrast, premium commercial photography, strong focal point, elegant depth. "
        "Portrait-friendly composition with the main subject centered and safely inside the frame. "
        "No text, no letters, no numbers, no logos, no watermark, no borders, no UI mockups."
    )
    endpoint = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/"
        "@cf/black-forest-labs/flux-1-schnell"
    )
    response = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
        json={"prompt": prompt, "steps": 4},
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

def draw_ai_visual(draw, visual):
    # Keep AI artwork inside the existing visual panel; all typography/logo remain deterministic.
    panel = (615, 405, 985, 850)
    pw, ph = panel[2] - panel[0], panel[3] - panel[1]
    scale = max(pw / visual.width, ph / visual.height)
    resized = visual.resize((int(visual.width * scale), int(visual.height * scale)), Image.Resampling.LANCZOS)
    left = (resized.width - pw) // 2
    top = (resized.height - ph) // 2
    cropped = resized.crop((left, top, left + pw, top + ph)).convert("RGBA")
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=25, fill=255)
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(cropped, (panel[0], panel[1]), mask)
    # Subtle dark overlay keeps the visual consistent with Eryxion's gold/black identity.
    shade = Image.new("RGBA", (pw, ph), (0, 0, 0, 28))
    canvas.alpha_composite(shade, (panel[0], panel[1]))
    draw._image.alpha_composite(canvas)
    draw.rounded_rectangle(panel, radius=25, outline=(212, 175, 55, 210), width=3)
    draw.rounded_rectangle((625, 415, 795, 460), radius=18, fill=(212, 175, 55, 245))
    draw.text((649, 427), "ERYXION STUDIO", font=font(14, True), fill=BLACK)

def make_image(post_id, topic):
    ai_visual = generate_ai_visual(topic)
    im = background()
    d = ImageDraw.Draw(im, "RGBA")
    # Fine frame, corner details and a quiet technical grid.
    d.rounded_rectangle((30, 30, W-30, H-30), radius=34, outline=(212,175,55,125), width=2)
    for x in range(80, W-50, 80):
        d.line((x, 330, x, 900), fill=(255,255,255,8), width=1)
    for y in range(350, 900, 80):
        d.line((70, y, W-70, y), fill=(255,255,255,8), width=1)

    if LOGO_PATH.exists():
        logo = Image.open(LOGO_PATH).convert("RGBA")
        # Use the original supplied logo, never redraw or approximate it.
        logo.thumbnail((270, 125), Image.Resampling.LANCZOS)
        im.alpha_composite(logo, ((W-logo.width)//2, 68))

    d = ImageDraw.Draw(im, "RGBA")
    d.line((82, 235, W-82, 235), fill=(212,175,55,100), width=2)
    pill(d, (82, 270, 370, 322), topic["category"].upper(), font(18, True))
    # AI-generated visual replaces the previous vector illustration.
    d._image = im
    draw_ai_visual(d, ai_visual)

    # Large, left-aligned editorial headline.
    headline = topic["headline"].strip().upper()
    hf = font(57, True)
    y = draw_wrapped(d, headline, (84, 410), hf, WHITE, 470, spacing=12, max_lines=5)
    d.rounded_rectangle((84, y+20, 205, y+28), radius=4, fill=GOLD)
    draw_wrapped(d, topic["subheadline"].strip(), (84, y+62), font(25), MUTED, 460, spacing=12, max_lines=4)

    # Footer CTA, website and brand signature.
    d.rounded_rectangle((82, 1010, 998, 1160), radius=24, fill=(212,175,55,245))
    d.text((118, 1036), "LET'S GROW YOUR BUSINESS", font=font(31, True), fill=BLACK)
    d.text((118, 1090), "Digital solutions built for ambitious businesses.", font=font(19), fill=(35,30,17,255))
    website = SETTINGS["website"].replace("https://", "").replace("http://", "").rstrip("/")
    wf = font(28, True)
    wb = d.textbbox((0,0), website, font=wf)
    d.text(((W-(wb[2]-wb[0]))//2, 1200), website, font=wf, fill=GOLD)
    signature = "ERYXION  |  A DIGITAL EMPIRE"
    sf = font(15, True)
    sb = d.textbbox((0,0), signature, font=sf)
    d.text(((W-(sb[2]-sb[0]))//2, 1260), signature, font=sf, fill=(180,170,140,255))

    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{post_id}.jpg"
    im.convert("RGB").save(MEDIA_DIR / filename, "JPEG", quality=94, optimize=True, dpi=(300,300))
    # Hard validation: never queue a creative with the wrong dimensions.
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

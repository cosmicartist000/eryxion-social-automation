import json
import os
import textwrap
from datetime import datetime, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = json.loads((ROOT / "brand/settings.json").read_text(encoding="utf-8"))
TOPICS = json.loads((ROOT / "generator/topics.json").read_text(encoding="utf-8"))
QUEUE_PATH = ROOT / "content/queue.json"
MEDIA_DIR = ROOT / "docs/media"
LOGO_PATH = ROOT / "brand/logo.png"
TZ = ZoneInfo(SETTINGS["timezone"])

def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()

def wrap_lines(draw, text, fnt, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textbbox((0, 0), trial, font=fnt)[2] <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines

def draw_centered_wrapped(draw, text, y, fnt, fill, max_width, line_gap=18):
    lines = wrap_lines(draw, text, fnt, max_width)
    for line in lines:
        box = draw.textbbox((0, 0), line, font=fnt)
        x = (1080 - (box[2] - box[0])) // 2
        draw.text((x, y), line, font=fnt, fill=fill)
        y += (box[3] - box[1]) + line_gap
    return y

def make_image(post_id, topic):
    w, h = SETTINGS["post_width"], SETTINGS["post_height"]
    im = Image.new("RGB", (w, h), SETTINGS["background_color"])
    draw = ImageDraw.Draw(im)
    gold = SETTINGS["primary_color"]
    # Minimal premium black/gold frame and subtle geometric accents.
    draw.rounded_rectangle((38, 38, w-38, h-38), radius=30, outline=gold, width=3)
    draw.line((90, 260, 990, 260), fill="#5D4A16", width=2)
    draw.ellipse((810, 80, 1040, 310), outline="#33280D", width=4)
    draw.ellipse((855, 125, 995, 265), outline="#4A3910", width=2)

    if LOGO_PATH.exists():
        logo = Image.open(LOGO_PATH).convert("RGBA")
        logo.thumbnail((300, 150), Image.Resampling.LANCZOS)
        im.paste(logo, ((w-logo.width)//2, 75), logo if logo.mode == "RGBA" else None)

    draw.text((92, 300), topic["category"].upper(), font=font(25, True), fill=gold)
    y = 410
    y = draw_centered_wrapped(draw, topic["headline"], y, font(64, True), "#FFFFFF", 850, 22)
    y += 55
    draw_centered_wrapped(draw, topic["subheadline"], y, font(31), "#D7D0BE", 820, 15)

    # Gold CTA strip
    draw.rounded_rectangle((150, 1040, 930, 1135), radius=18, fill=gold)
    cta = "LET'S GROW YOUR BUSINESS"
    cfont = font(28, True)
    bbox = draw.textbbox((0, 0), cta, font=cfont)
    draw.text(((w-(bbox[2]-bbox[0]))//2, 1070), cta, font=cfont, fill="#080808")

    website = SETTINGS["website"].replace("https://", "").replace("http://", "")
    wf = font(27, True)
    wb = draw.textbbox((0, 0), website, font=wf)
    draw.text(((w-(wb[2]-wb[0]))//2, 1195), website, font=wf, fill=gold)
    draw.text((92, 1270), "ERYXION  |  A DIGITAL EMPIRE", font=font(17, True), fill="#A79B78")
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{post_id}.jpg"
    im.save(MEDIA_DIR / filename, "JPEG", quality=92, optimize=True)
    return filename

def next_slots(now):
    slots = []
    days = SETTINGS["posting_days"]
    for offset in range(0, 10):
        d = (now + timedelta(days=offset)).date()
        if d.weekday() in days:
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
    slots = next_slots(now)
    owner_repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not owner_repo:
        raise SystemExit("GITHUB_REPOSITORY is missing. Run this inside GitHub Actions or set it manually.")
    owner, repo = owner_repo.split("/", 1)
    base_url = f"https://{owner}.github.io/{repo}/media"

    # Rotate topics based on how many records already exist.
    start = len(queue.get("posts", [])) % len(TOPICS)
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
            "approval_status": "pending_review",
            "instagram_status": "pending",
            "instagram_media_id": "",
            "facebook_status": "pending",
            "facebook_post_id": "",
            "last_error": ""
        })
    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared {len(slots)} scheduled slots. Review content/queue.json and approve posts manually.")

if __name__ == "__main__":
    main()

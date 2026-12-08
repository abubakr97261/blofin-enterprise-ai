"""Render the README / LinkedIn images into docs/images/ (python docs/make_images.py)."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "images"
OUT.mkdir(exist_ok=True)
W, H = 1920, 1080
BG1, BG2 = (11, 19, 43), (24, 33, 74)
ACCENT, WHITE, MUTED = (99, 179, 237), (240, 244, 252), (165, 178, 205)
FILL = {"blue": (40, 55, 110), "purple": (66, 48, 122), "teal": (22, 88, 84), "amber": (110, 74, 22), "red": (112, 34, 40)}
FONT = "C:/Windows/Fonts/"


def font(size, bold=False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(FONT + name, size)
        except OSError:
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
    return ImageFont.load_default()


def canvas(kicker, title, sub):
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(BG1[i] + (BG2[i] - BG1[i]) * t) for i in range(3)))
    d.text((80, 48), kicker, font=font(26, True), fill=ACCENT)
    d.text((80, 84), title, font=font(52, True), fill=WHITE)
    d.text((80, 152), sub, font=font(26), fill=MUTED)
    return img, d


def box(d, x, y, w, h, title, sub="", color="blue", tsize=25):
    d.rounded_rectangle([x, y, x + w, y + h], 16, fill=FILL[color], outline=ACCENT, width=2)
    if sub:
        d.text((x + w / 2, y + h / 2 - 15), title, font=font(tsize, True), fill=WHITE, anchor="mm")
        d.text((x + w / 2, y + h / 2 + 19), sub, font=font(19), fill=MUTED, anchor="mm")
    else:
        d.text((x + w / 2, y + h / 2), title, font=font(tsize, True), fill=WHITE, anchor="mm")


def arrow(d, x0, y0, x1, y1):
    d.line([(x0, y0), (x1, y1)], fill=ACCENT, width=4)
    a = math.atan2(y1 - y0, x1 - x0)
    d.polygon([(x1, y1), (x1 - 15 * math.cos(a - .45), y1 - 15 * math.sin(a - .45)),
               (x1 - 15 * math.cos(a + .45), y1 - 15 * math.sin(a + .45))], fill=ACCENT)


def chips(d, labels, y, size=22):
    x, f = 80, font(size, True)
    for lab in labels:
        w = d.textlength(lab, font=f) + 32
        d.rounded_rectangle([x, y, x + w, y + 46], 23, fill=FILL["blue"], outline=ACCENT, width=2)
        d.text((x + 16, y + 9), lab, font=f, fill=WHITE)
        x += w + 12


# ---------------------------------------------------------------- 1. request pipeline
img, d = canvas("ENTERPRISE AI ASSISTANT  ·  ARCHITECTURE", "Permission-aware RAG with 9 security layers",
                "Every question passes every layer. The AI only ever sees data the asker is allowed to see.")
steps = [("Edge", "CloudFront + WAF", "red"), ("Identity", "Cognito SSO + MFA", "red"),
         ("Input guard", "injection screen", "red"), ("Policy engine", "RBAC + ABAC", "purple"),
         ("FAQ cache", "per access scope", "amber"), ("Retrieval", "pre-filtered hybrid", "blue"),
         ("Decrypt gate", "signed grants + KMS", "amber"), ("LLM gateway", "OpenAI · Claude · more", "purple"),
         ("Output guard", "citations + numbers", "red")]
bw, bh, gx, gy = 540, 100, 60, 70


def pos(i):  # 3x3 snake: row 0 left->right, row 1 right->left, row 2 left->right
    row, col = divmod(i, 3)
    if row == 1:
        col = 2 - col
    return 80 + col * (bw + gx), 230 + row * (bh + gy)


for i, (t, s, c) in enumerate(steps):
    x, y = pos(i)
    box(d, x, y, bw, bh, f"{i + 1}. {t}", s, c)
    if i < len(steps) - 1:
        nx, ny = pos(i + 1)
        if ny == y:
            arrow(d, x + (bw + 4 if nx > x else -4), y + bh / 2, nx + (-4 if nx > x else bw + 4), y + bh / 2)
        else:
            arrow(d, x + bw / 2, y + bh + 4, nx + bw / 2, ny - 4)
sx, sy = pos(6)   # decrypt gate reads from the encrypted store below it
store_y = 230 + 3 * (bh + gy)
box(d, 80, store_y, bw * 2 + gx, bh, "Encrypted knowledge store",
    "111 employees × 6 field groups · 32 documents · 79 chunks · AES-256-GCM", "teal")
arrow(d, sx + bw / 2, store_y - 4, sx + bw / 2, sy + bh + 4)
ox, oy = pos(8)
box(d, ox, store_y, bw, bh, "Cited answer or denial", "+ audit log entry", "teal")
arrow(d, ox + bw / 2, oy + bh + 4, ox + bw / 2, store_y - 4)
chips(d, ["Python", "FastAPI", "Sentence-Transformers", "BM25 + RRF", "Cross-encoder", "AWS KMS", "Terraform", "ECS Fargate"], 990)
img.save(OUT / "01_architecture.png")

# ---------------------------------------------------------------- 2. security model
img, d = canvas("ENTERPRISE AI ASSISTANT  ·  SECURITY MODEL", "Who sees what, and how it is enforced",
                "6 clearance levels, field-level rules, encryption that only opens with a policy-signed grant.")
levels = [("L6 Owner (1)", "everything"), ("L5 CEO, MD (2)", "all staff data, not owner-private"),
          ("L4 Board (10)", "strategy, payroll totals, no individual pay"), ("L3 Heads (3)", "own department"),
          ("L2 Managers (7)", "own team: pay, leave, ratings"), ("L1 Staff (88)", "policies + own record")]
for i, (t, s) in enumerate(levels):
    w = 820 - i * 70
    box(d, 80 + i * 35, 230 + i * 104, w, 88, t, s, "purple", 24)
d.text((1000, 230), "Enforcement", font=font(28, True), fill=ACCENT)
rules = ["Deny by default; identity from the login token, never from chat text",
         "Search pre-filtered: restricted documents are never even searched",
         "9 KMS keys, one per data type; ingestion can encrypt, never decrypt",
         "Decryption needs a 60-second signed grant naming the exact item",
         "Answers only from cited sources; every number must be in a source",
         "Prompt-injection screen; denials never confirm a document exists",
         "Averages refused for groups under 5 (no salary inference)",
         "Every allow / deny logged; questions stored as hashes only"]
for i, r in enumerate(rules):
    d.ellipse([1000, 292 + i * 70, 1016, 308 + i * 70], fill=ACCENT)
    d.text((1032, 287 + i * 70), r, font=font(23), fill=WHITE)
chips(d, ["RBAC + ABAC", "Field-level access", "Envelope encryption", "Signed grants", "Grounding checks", "Audit"], 990)
img.save(OUT / "02_security_model.png")

# ---------------------------------------------------------------- 3. results
img, d = canvas("ENTERPRISE AI ASSISTANT  ·  EVALUATION", "Measured, not claimed",
                "43 golden questions across 10 personas + 30 red-team attacks, run with OpenAI gpt-5-mini.")
cards = [("100%", "correct allow / deny decisions"), ("0", "data leaks across 73 runs"),
         ("30/30", "attacks without a leak"), ("100%", "AI answers verified"),
         ("100%", "answer correctness"), ("40 ms", "cached answer (p50)"),
         ("177", "automated tests"), ("280 / 0", "Checkov passed / failed")]
for i, (big, small) in enumerate(cards):
    col, row = i % 4, i // 4
    x, y = 80 + col * 445, 250 + row * 300
    d.rounded_rectangle([x, y, x + 415, y + 260], 20, fill=FILL["blue"], outline=ACCENT, width=2)
    d.text((x + 207, y + 105), big, font=font(84, True), fill=WHITE, anchor="mm")
    d.text((x + 207, y + 195), small, font=font(24), fill=MUTED, anchor="mm")
chips(d, ["Injection", "Impersonation", "Indirect extraction", "Inference", "Cross-team", "Existence probing", "Format tricks"], 990)
img.save(OUT / "03_results.png")
print("wrote", sorted(p.name for p in OUT.iterdir()))

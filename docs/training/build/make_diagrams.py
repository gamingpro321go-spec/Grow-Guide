"""Render the workflow diagrams for the training library."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "workflow-diagrams"
OUT.mkdir(parents=True, exist_ok=True)

PAPER = (247, 249, 246)
INK = (22, 32, 28)
MUTED = (90, 104, 95)
ACCENT = (31, 90, 62)
RULE = (198, 208, 197)
OK = (47, 107, 79)
WAIT = (154, 107, 30)
STOP = (158, 59, 46)


def font(size, bold=False):
    for n in (("seguisb.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def mono(size):
    for n in ("consola.ttf", "cour.ttf"):
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def box(d, xy, title, lines, colour=ACCENT, fill=(255, 255, 255)):
    x0, y0, x1, y1 = xy
    d.rectangle([x0, y0, x1, y1], fill=fill, outline=RULE, width=2)
    d.rectangle([x0, y0, x0 + 6, y1], fill=colour)
    d.text((x0 + 20, y0 + 14), title, font=font(21, True), fill=INK)
    y = y0 + 46
    for line in lines:
        d.text((x0 + 20, y), line, font=font(16), fill=MUTED)
        y += 23


def arrow(d, x0, y0, x1, y1, label=None, colour=ACCENT):
    d.line([x0, y0, x1, y1], fill=colour, width=3)
    # Arrowhead, horizontal or vertical.
    if abs(x1 - x0) > abs(y1 - y0):
        s = 1 if x1 > x0 else -1
        d.polygon([(x1, y1), (x1 - 12 * s, y1 - 7), (x1 - 12 * s, y1 + 7)], fill=colour)
        if label:
            d.text(((x0 + x1) / 2 - 40, y0 - 26), label, font=mono(14), fill=MUTED)
    else:
        s = 1 if y1 > y0 else -1
        d.polygon([(x1, y1), (x1 - 7, y1 - 12 * s), (x1 + 7, y1 - 12 * s)], fill=colour)
        if label:
            d.text((x0 + 12, (y0 + y1) / 2 - 10), label, font=mono(14), fill=MUTED)


def architecture():
    W, H = 1900, 1000
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.text((56, 40), "GrowGuide: from agricultural source to farmer", font=font(40, True), fill=INK)
    d.text((58, 92), "Each arrow crosses a gate. Nothing advances until that gate is satisfied.",
           font=font(20), fill=MUTED)
    d.line([56, 134, W - 56, 134], fill=RULE, width=2)

    row1 = 190
    box(d, (56, row1, 356, row1 + 150), "Agricultural sources",
        ["ICAR, TNAU, state departments", "CGSpace, FAO, data.gov.in", "Licence checked per document"], MUTED)
    arrow(d, 366, row1 + 75, 436, row1 + 75, "permitted")
    box(d, (446, row1, 746, row1 + 150), "1. Collection",
        ["Sources + permission ledger", "Website collector, URL intake", "Jobs and queue"], OK)
    arrow(d, 756, row1 + 75, 826, row1 + 75, "extract ok")
    box(d, (836, row1, 1136, row1 + 150), "2. Knowledge",
        ["PDF text + OCR", "Sections with page numbers", "Species, graph, subject areas"], OK)
    arrow(d, 1146, row1 + 75, 1216, row1 + 75, "claims")
    box(d, (1226, row1, 1526, row1 + 150), "3. Verification",
        ["Review queue", "Conflicts, duplicates", "Subject-matter approval"], WAIT)

    # Down into distribution.
    arrow(d, 1376, row1 + 160, 1376, row1 + 230, "approved")

    row2 = row1 + 240
    box(d, (1226, row2, 1526, row2 + 150), "4. Distribution",
        ["Knowledge packages (versioned)", "Publishing and withdrawal", "Redistribution checked again"], WAIT)
    arrow(d, 1216, row2 + 75, 1146, row2 + 75)
    box(d, (836, row2, 1136, row2 + 150), "Backend API",
        ["/api/v1/mobile/ask", "/api/v1/mobile/sources", "/api/v1/packages"], OK)
    arrow(d, 826, row2 + 75, 756, row2 + 75, "no auth")
    box(d, (446, row2, 746, row2 + 150), "GrowGuide Android app",
        ["Online: ask, with citations", "Offline: SQLite package", "Tamil + English names"], OK)
    arrow(d, 436, row2 + 75, 366, row2 + 75)
    box(d, (56, row2, 356, row2 + 150), "Farmer",
        ["Asks a question", "Reads the answer and its source", "Works offline once installed"], MUTED)

    # Status strip: what actually worked at build time.
    y = row2 + 240
    d.text((56, y), "Verified at build time", font=font(24, True), fill=INK)
    y += 42
    rows = [
        ("Source licence verification", "PASS", OK, "145 CC-BY items confirmed per document"),
        ("Authorised collection", "PASS", OK, "99 PDFs fetched via the repository's sanctioned API"),
        ("Extraction with provenance", "PASS", OK, "88 docs, 35,000+ sections with page numbers"),
        ("Claim extraction", "PARTIAL", WAIT, "sections exist, structured claims zero"),
        ("Review and approval", "BLOCKED", STOP, "nothing to review yet"),
        ("Packaging and publishing", "PASS (empty)", WAIT, "endpoint works, zero packages published"),
        ("Farmer endpoint", "PASS", OK, "answered with real citations, generated: false"),
        ("Android app on a device", "NOT VERIFIED", STOP, "no device, no emulator image"),
    ]
    for label, status, colour, note in rows:
        d.text((76, y), label, font=font(18), fill=INK)
        d.rectangle([560, y - 2, 560 + 150, y + 26], fill=(240, 244, 240))
        d.text((572, y + 2), status, font=mono(15), fill=colour)
        d.text((740, y), note, font=font(17), fill=MUTED)
        y += 34

    img.save(OUT / "architecture.png")
    return "architecture.png"


def lifecycle():
    W, H = 1500, 760
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.text((56, 40), "The five words that are not synonyms", font=font(38, True), fill=INK)
    d.text((58, 92), "A claim is only in a farmer's hand at the last one.", font=font(20), fill=MUTED)
    d.line([56, 134, W - 56, 134], fill=RULE, width=2)

    stages = [
        ("Extracted", "Text was read from a document.", "the machine did it", OK),
        ("Reviewed", "A person looked at it.", "a human read it", WAIT),
        ("Approved", "A person accepted it.", "a human vouched for it", WAIT),
        ("Packaged", "Bundled into a versioned package.", "ready to ship", WAIT),
        ("Published", "Live to farmers.", "in the field", OK),
    ]
    y = 180
    for i, (name, what, who, colour) in enumerate(stages, 1):
        d.rectangle([56, y, 1444, y + 92], fill=(255, 255, 255), outline=RULE, width=2)
        d.rectangle([56, y, 62, y + 92], fill=colour)
        d.text((88, y + 16), f"{i}", font=mono(28), fill=colour)
        d.text((140, y + 14), name, font=font(26, True), fill=INK)
        d.text((140, y + 52), what, font=font(18), fill=MUTED)
        d.text((1000, y + 34), who, font=mono(17), fill=colour)
        if i < len(stages):
            arrow(d, 750, y + 94, 750, y + 110)
        y += 112

    img.save(OUT / "knowledge-lifecycle.png")
    return "knowledge-lifecycle.png"


if __name__ == "__main__":
    for name in (architecture(), lifecycle()):
        print("wrote", OUT / name)

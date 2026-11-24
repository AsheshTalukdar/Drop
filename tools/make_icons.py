"""Generate assets/drop.ico and static PNG icons. Run once: python tools/make_icons.py"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 1024


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # vertical gradient rounded square
    grad = Image.new("RGBA", (S, S))
    top, bot = (108, 99, 255), (63, 81, 214)
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=230, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    # water drop: circle bottom + triangle top
    cx, cy, r = S // 2, 600, 235
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="white")
    d.polygon([(cx, 170), (cx - r + 18, cy - 70), (cx + r - 18, cy - 70)], fill="white")
    # down arrow cut-out
    a = (79, 87, 225, 255)
    d.rectangle([cx - 34, 470, cx + 34, 640], fill=a)
    d.polygon([(cx - 110, 610), (cx + 110, 610), (cx, 730)], fill=a)
    return img


def main():
    img = draw()
    static = ROOT / "drop" / "static"
    (ROOT / "assets").mkdir(exist_ok=True)
    for n in (192, 512):
        img.resize((n, n), Image.LANCZOS).save(static / f"icon-{n}.png", optimize=True)
    img.resize((256, 256), Image.LANCZOS).save(
        ROOT / "assets" / "drop.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icons written")


if __name__ == "__main__":
    main()

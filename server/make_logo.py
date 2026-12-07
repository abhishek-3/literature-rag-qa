"""Draws the Reference Tracker logo (paper with a [1] citation; graphite + Claude-style orange)
and writes addin/app.ico and addin/icon-16/32/80.png. Mirrors web/logo.svg (64x64 grid)."""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 16  # draw at 64*16 = 1024 px, then downsample for crisp small icons
GRAPHITE, PAPER, FOLD, LINE, ORANGE, WHITE = "#24272c", "#fafaf7", "#d6d3cb", "#b9b6ad", "#d97757", "#ffffff"


def s(*v):
    return [x * S for x in v]


def draw():
    im = Image.new("RGBA", (64 * S, 64 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(s(0, 0, 64, 64), radius=15 * S, fill=GRAPHITE)
    d.polygon([tuple(s(15, 13)), tuple(s(17, 11)), tuple(s(37, 11)), tuple(s(47, 21)), tuple(s(47, 53)),
               tuple(s(45, 55)), tuple(s(17, 55)), tuple(s(15, 53))], fill=PAPER)
    d.polygon([tuple(s(37, 11)), tuple(s(37, 19)), tuple(s(39, 21)), tuple(s(47, 21))], fill=FOLD)
    for y, w in ((25, 20), (31, 16), (37, 12)):
        d.rounded_rectangle(s(21, y, 21 + w, y + 3), radius=1.5 * S, fill=LINE)
    d.rounded_rectangle(s(31, 38, 53, 55), radius=5 * S, fill=ORANGE)
    w = 2 * S
    d.line(s(37.5, 42.5, 35, 42.5, 35, 51, 37.5, 51), fill=WHITE, width=w, joint="curve")
    d.line(s(46.5, 42.5, 49, 42.5, 49, 51, 46.5, 51), fill=WHITE, width=w, joint="curve")
    d.line(s(41, 44.5, 42.6, 43.3, 42.6, 51), fill=WHITE, width=w, joint="curve")
    return im


def main():
    big = draw()
    out = ROOT / "addin"
    for n in (16, 32, 80):
        small = big.resize((n, n), Image.LANCZOS)
        small.save(out / f"icon-{n}.png")  # tray icon
        small.save(out / f"logo-{n}.png")  # Word ribbon (new name so Word drops its cached old icon)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.resize((256, 256), Image.LANCZOS).save(out / "app.ico", sizes=sizes)
    # shortcuts use this new file name, so Windows can't show its cached copy of the old app.ico
    big.resize((256, 256), Image.LANCZOS).save(out / "rt-logo.ico", sizes=sizes)
    big.resize((512, 512), Image.LANCZOS).save(ROOT / "web" / "logo-512.png")
    print("icons written")


if __name__ == "__main__":
    main()

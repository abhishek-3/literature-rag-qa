"""Draws the add-in icons (book + magnifier) as PNGs."""
from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent.parent / "addin"

for size in (16, 32, 80):
    doc = pymupdf.open()
    page = doc.new_page(width=size, height=size)
    s = size / 32
    page.draw_rect(pymupdf.Rect(3 * s, 4 * s, 21 * s, 28 * s), color=None, fill=(0.18, 0.36, 0.83), radius=0.15)
    page.draw_rect(pymupdf.Rect(6 * s, 8 * s, 18 * s, 10 * s), color=None, fill=(1, 1, 1))
    page.draw_rect(pymupdf.Rect(6 * s, 13 * s, 16 * s, 15 * s), color=None, fill=(1, 1, 1))
    page.draw_circle(pymupdf.Point(21 * s, 20 * s), 6 * s, color=(0.07, 0.48, 0.26), fill=(1, 1, 1), width=2.5 * s)
    page.draw_line(pymupdf.Point(25.5 * s, 24.5 * s), pymupdf.Point(30 * s, 29 * s), color=(0.07, 0.48, 0.26), width=3 * s)
    pix = page.get_pixmap(alpha=True, dpi=72)
    pix.save(str(OUT / f"icon-{size}.png"))
    doc.close()
print("icons written")

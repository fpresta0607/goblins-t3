"""Build the printable tips page. Needs Chrome, playwright, pillow, pypdf and pymupdf.

Usage: python docs/tips/build.py output.pdf [preview-folder]
"""

import sys
import tempfile
from pathlib import Path

import fitz
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfWriter

HERE = Path(__file__).resolve().parent
ART = HERE.parents[1] / "assets" / "lantern.webp"
# Left, top, right and bottom of each crop, in pixels of the original artwork.
CROPS = {"courier.jpg": (0, 112, 1816, 766), "village.jpg": (40, 462, 1216, 701)}
TITLE = "Goblin field guide: tips, skills and workflows"
PREVIEW_DPI = 200


def main():
    output = Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for name, box in CROPS.items():
            Image.open(ART).convert("RGB").crop(box).save(
                work / name, quality=90, subsampling=0
            )
        page_source = (HERE / "tips.html").read_text(encoding="utf-8")
        page_source = page_source.replace("{{fonts}}", (HERE / "fonts").as_uri())
        (work / "tips.html").write_text(page_source, encoding="utf-8")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.goto((work / "tips.html").as_uri())
            page.wait_for_selector("[data-drawn]")
            page.pdf(
                path=work / "raw.pdf",
                prefer_css_page_size=True,
                print_background=True,
                tagged=True,
            )
            browser.close()
        writer = PdfWriter(clone_from=work / "raw.pdf")
        # Chrome records its version and the local time, so keep only the title.
        writer.metadata = {"/Title": TITLE}
        writer.write(output)
    if len(sys.argv) > 2:
        for number, page in enumerate(fitz.open(output), 1):
            page.get_pixmap(dpi=PREVIEW_DPI).save(
                Path(sys.argv[2]) / f"{output.stem} {number}.png"
            )


if __name__ == "__main__":
    main()

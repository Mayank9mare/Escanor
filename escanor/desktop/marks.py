"""
desktop/marks.py

Numbers the elements on the screenshot: a thin box around each and its
number in a small tag, then shrinks the picture to at most 1280 px (what
vision models read well, at a fraction of the tokens).
"""
from __future__ import annotations
from pathlib import Path
from .ax import Element

COLOUR = (255, 0, 170)      # magenta: rare in real interfaces, so the marks stand out


def draw(screenshot: Path, elements: list[Element], out: Path, max_side: int = 1280) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(screenshot) as source:
        image = source.convert("RGB")
    canvas = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 11)
    except OSError:
        font = ImageFont.load_default()
    for element in elements:
        x, y, w, h = element.frame
        canvas.rectangle([x, y, x + w, y + h], outline=COLOUR, width=1)
        tag = str(element.id)
        tag_width = canvas.textlength(tag, font=font) + 4
        top = y - 13 if y >= 13 else y          # above the box when there's room, so the label stays readable
        canvas.rectangle([x, top, x + tag_width, top + 13], fill=COLOUR)
        canvas.text((x + 2, top), tag, fill="white", font=font)
    image.thumbnail((max_side, max_side))
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, "JPEG", quality=82)
    return out

"""
desktop/ocr.py

For apps whose Accessibility tree is empty (games, canvases, some
Chromium/Java apps): read the words on screen with Apple's on-device text
recognition (Vision) and turn each line into an element with a frame, so
the model can still pick by number. Spike 0.5 showed the numbered image
alone isn't enough (3/10). Nothing leaves the Mac for this step.
"""
from __future__ import annotations
from pathlib import Path
from .ax import Element


def read_text(image: Path, width: float, height: float, start_id: int = 0, limit: int = 120) -> list[Element]:
    import Quartz
    import Vision
    url = Quartz.CFURLCreateWithFileSystemPath(None, str(image), Quartz.kCFURLPOSIXPathStyle, False)
    source = Quartz.CGImageSourceCreateWithURL(url, None)
    cg_image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, {})
    ok, error = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError(f"text recognition failed: {error}")
    out: list[Element] = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        text = str(candidates[0].string()).strip()
        if not text:
            continue
        box = observation.boundingBox()      # normalised, bottom-left origin
        x, w = box.origin.x * width, box.size.width * width
        h = box.size.height * height
        y = (1 - box.origin.y - box.size.height) * height
        out.append(Element(id=start_id + len(out), role="Text", label=text[:80], frame=(x, y, w, h), source="ocr"))
        if len(out) >= limit:
            break
    return out

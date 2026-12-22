"""
desktop/ax.py

The front app's buttons, fields and links, from the macOS Accessibility
tree: role, label, exact frame (screen points), and whether it's a
password field. This is what lets the model pick "e12" instead of guessing
pixels (spike 0.5: 10/10 with the list vs 3/10 from the image alone).

Electron apps (Claude, Slack, VS Code, ...) hide their tree until asked:
setting AXManualAccessibility on the app switched the Claude app from 0
to 153 named controls (spike 0.4b). A password field's value is never read.
"""
from __future__ import annotations
import time
from dataclasses import dataclass

ROLES = {
    "AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSecureTextField", "AXSearchField", "AXComboBox",
    "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTab", "AXDisclosureTriangle",
    "AXSlider", "AXIncrementor", "AXCell", "AXRow", "AXMenuItem", "AXSegmentedControl", "AXColorWell",
}
TEXT_INPUTS = {"AXTextField", "AXTextArea", "AXSecureTextField", "AXSearchField", "AXComboBox"}
# List items: many (a mailbox, a notes list) and individually less likely to be the target. They fill
# whatever room the controls leave, so 121 notes can't crowd out the toolbar's "New Note" (Phase 1 gate).
ITEMS = {"AXRow", "AXCell", "AXMenuItem"}


@dataclass
class Element:
    id: int
    role: str                    # "Button", "TextField", ... ("Text" for OCR)
    label: str
    frame: tuple[float, float, float, float]   # x, y, width, height in screen points (top-left origin)
    value: str = ""
    enabled: bool = True
    secure: bool = False         # a password field: never typed into, never read
    source: str = "ax"           # "ax" or "ocr"

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.frame
        return x + w / 2, y + h / 2

    def describe(self) -> str:
        text = f'[{self.id}] {self.role} "{self.label}"'
        if self.value and not self.secure and self.value != self.label:
            text += f' = "{self.value[:40]}"'
        if self.secure:
            text += " (password field)"
        if not self.enabled:
            text += " (disabled)"
        return text


@dataclass
class AppView:
    app: str
    bundle: str
    pid: int
    window: str
    elements: list[Element]
    nodes_read: int = 0
    ms: float = 0.0


def visible(frame: tuple[float, float, float, float], width: float, height: float) -> bool:
    x, y, w, h = frame
    return w >= 4 and h >= 4 and x + w > 0 and y + h > 0 and x < width and y < height


def pick(raw: list[dict], width: float, height: float, limit: int) -> list[Element]:
    """Visible, labelled, de-duplicated elements, up to `limit`: controls first, list items in the room
    left; numbered from 0 in reading order (top to bottom, left to right)."""
    controls = [item for item in raw if item["role"] not in ITEMS]
    items = [item for item in raw if item["role"] in ITEMS]
    chosen = _usable(controls, width, height, limit)
    chosen += _usable(items, width, height, limit - len(chosen))
    chosen.sort(key=lambda e: (round(e.frame[1] / 8), e.frame[0]))
    for number, element in enumerate(chosen):
        element.id = number
    return chosen


def _usable(raw: list[dict], width: float, height: float, limit: int) -> list[Element]:
    out: list[Element] = []
    seen: set[tuple] = set()
    if limit <= 0:
        return out
    for item in raw:
        frame = tuple(round(v, 1) for v in item["frame"])
        if not visible(frame, width, height):
            continue
        label = " ".join(str(item.get("label") or "").split())[:80]
        secure = item["role"] == "AXSecureTextField"
        if not label and item["role"] not in TEXT_INPUTS:
            continue        # an unlabelled button can't be asked for by name
        key = (item["role"], label, frame)
        if key in seen:
            continue
        seen.add(key)
        out.append(Element(id=len(out), role=item["role"].removeprefix("AX"), label=label or "(empty field)",
                           frame=frame, value="" if secure else " ".join(str(item.get("value") or "").split())[:80],
                           enabled=item.get("enabled", True), secure=secure))
        if len(out) >= limit:
            break
    return out


ATTRIBUTES = ["AXRole", "AXTitle", "AXDescription", "AXHelp", "AXPlaceholderValue", "AXValue", "AXEnabled",
              "AXPosition", "AXSize", "AXChildren"]


def read_front(width: float, height: float, limit: int = 150, budget_s: float = 3.0, max_nodes: int = 6000) -> AppView:
    """The frontmost app's visible controls (needs Accessibility permission).

    Fast enough for slow apps: each node's attributes come in one request
    (AXUIElementCopyMultipleAttributeValues, not one per attribute), and the
    window is read breadth-first, so toolbars and sidebars are reached before
    the time budget goes on a long list (Notes: 212 nodes in 2 s before)."""
    from collections import deque
    from AppKit import NSWorkspace
    from ApplicationServices import (AXUIElementCopyAttributeValue, AXUIElementCopyMultipleAttributeValues,
                                     AXUIElementCreateApplication, AXUIElementSetAttributeValue, AXValueGetType,
                                     AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType)
    started = time.monotonic()
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    pid = int(front.processIdentifier())
    root = AXUIElementCreateApplication(pid)
    AXUIElementSetAttributeValue(root, "AXManualAccessibility", True)   # Electron apps: show your tree

    def attr(element, name):
        error, value = AXUIElementCopyAttributeValue(element, name, None)
        return value if error == 0 else None

    def attrs(element) -> dict:
        error, values = AXUIElementCopyMultipleAttributeValues(element, ATTRIBUTES, 0, None)
        if error != 0 or values is None:
            return {}
        out = {}
        for name, value in zip(ATTRIBUTES, values):
            # a missing attribute comes back as an AXValue of type "illegal" (an error), not None
            if value is not None and not (_is_axvalue(value) and AXValueGetType(value) == 5):
                out[name] = value
        return out

    def frame_of(values: dict):
        position, size = values.get("AXPosition"), values.get("AXSize")
        if position is None or size is None:
            return None
        ok1, point = AXValueGetValue(position, kAXValueCGPointType, None)
        ok2, extent = AXValueGetValue(size, kAXValueCGSizeType, None)
        return (point.x, point.y, extent.width, extent.height) if ok1 and ok2 else None

    def text_inside(element, depth: int = 0) -> str:
        """A row or icon button often has no label of its own; its name is the text inside it."""
        for child in attr(element, "AXChildren") or []:
            role = attr(child, "AXRole")
            if role in ("AXStaticText", "AXTextField"):
                text = attr(child, "AXValue") or attr(child, "AXTitle") or attr(child, "AXDescription")
                if text:
                    return str(text)
            if role == "AXImage" and attr(child, "AXDescription"):
                return str(attr(child, "AXDescription"))
            if depth < 2:
                found = text_inside(child, depth + 1)
                if found:
                    return found
        return ""

    raw: list[dict] = []
    nodes = 0
    focused = attr(root, "AXFocusedWindow")
    windows = list(attr(root, "AXWindows") or [])
    queue = deque()
    if focused is not None:
        queue.append((focused, 0))
    queue.extend((w, 0) for w in windows if w != focused)
    window_title = str(attr(focused, "AXTitle") or "") if focused is not None else ""
    while queue and nodes < max_nodes and time.monotonic() - started < budget_s:
        element, depth = queue.popleft()
        nodes += 1
        values = attrs(element)
        role = values.get("AXRole")
        if role in ROLES:
            frame = frame_of(values)
            if frame:
                secure = role == "AXSecureTextField"
                label = (values.get("AXTitle") or values.get("AXDescription") or values.get("AXHelp")
                         or values.get("AXPlaceholderValue")
                         or ("" if secure or role in TEXT_INPUTS else values.get("AXValue")) or "")
                if not label and not secure and role not in TEXT_INPUTS:
                    label = text_inside(element)
                raw.append({"role": role, "frame": frame, "label": label,
                            "value": "" if secure else (values.get("AXValue") if role in TEXT_INPUTS else ""),
                            "enabled": values.get("AXEnabled") is not False})
        if depth < 45:
            queue.extend((child, depth + 1) for child in values.get("AXChildren") or [])
    return AppView(app=str(front.localizedName() or ""), bundle=str(front.bundleIdentifier() or ""), pid=pid,
                   window=window_title, elements=pick(raw, width, height, limit), nodes_read=nodes,
                   ms=(time.monotonic() - started) * 1000)


def _is_axvalue(value) -> bool:
    return type(value).__name__.startswith("AXValue")

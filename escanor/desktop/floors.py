"""
desktop/floors.py

What Escanor won't do on your screen, even in full auto (desktop-agent D8).
Checked in code before every action, against the *live* element under the
target and the live front app -- not against what the model says it's
clicking.

    [desktop.floors]            each one on by default; set false to lift it
    passwords = true            never type into a password field (or while secure input is on)
    payments = true             never press pay / buy / place order / transfer, never type a card number
    security_settings = true    never act in Privacy & Security, passwords, users, lock screen settings, Keychain
    shells = true               never type or press keys in Terminal, iTerm and other shells (that runs code)

Always on, whatever the config: no acting while the screen is locked or a
login/authentication prompt is showing (privacy.py). And instructions
written *on the screen* are never followed -- that one isn't a switch: it
lives in the planner's rules and in Escanor's system prompt, and keeps a
web page from steering him in full auto.
"""
from __future__ import annotations
import re
from dataclasses import dataclass

SHELL_APPS = {"com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty",
              "org.alacritty", "net.kovidgoyal.kitty", "com.github.wez.wezterm", "co.zeit.hyper"}
SECURITY_APPS = {"com.apple.keychainaccess", "com.apple.Passwords"}
SECURITY_PANES = ("privacy & security", "privacy and security", "touch id & password", "users & groups",
                  "lock screen", "passwords", "login password", "login items", "full disk access", "accessibility",
                  "screen & system audio recording", "input monitoring", "security", "filevault", "profiles",
                  "device management", "sharing", "remote")
PAY_WORDS = re.compile(
    r"\b(pay|pay now|buy|buy now|purchase|place (your )?order|complete (the )?(purchase|order|payment)|checkout|"
    r"check out|confirm (and )?pay(ment)?|subscribe|upgrade now|send money|transfer|donate|top up|add funds|"
    r"withdraw|book now|confirm booking)\b", re.I)
CARD_DIGITS = re.compile(r"(?:\d[ -]?){13,19}")

DEFAULT_FLOORS = {"passwords": True, "payments": True, "security_settings": True, "shells": True}


@dataclass
class Target:
    """What's really there when Escanor is about to act."""
    app_bundle: str = ""
    app_name: str = ""
    window: str = ""
    role: str = ""            # of the element under the point / with focus
    subrole: str = ""
    label: str = ""
    secure_input: bool = False


def luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def has_card_number(text: str) -> bool:
    for match in CARD_DIGITS.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn(digits):
            return True
    return False


class Floors:
    def __init__(self, settings: dict | None = None):
        self.on = {**DEFAULT_FLOORS, **(settings or {})}

    def check(self, action: dict, target: Target) -> str | None:
        """None if the action may run; else the reason it won't."""
        kind = action.get("do", "")
        typing = kind in ("type", "key")
        if self.on["shells"] and typing and target.app_bundle in SHELL_APPS:
            return f"I don't type into {target.app_name or 'a terminal'}: typing there runs commands"
        if self.on["passwords"]:
            if typing and (target.secure_input or target.role == "AXSecureTextField"
                           or target.subrole == "AXSecureTextField"):
                return "that's a password field: I don't type passwords"
        if self.on["security_settings"]:
            window = target.window.lower()
            if target.app_bundle in SECURITY_APPS:
                return f"I don't act in {target.app_name or 'password and keychain apps'}"
            if target.app_bundle == "com.apple.systempreferences" and any(p in window for p in SECURITY_PANES):
                return f"I don't change security or privacy settings ({target.window})"
        if self.on["payments"]:
            if kind == "click" and PAY_WORDS.search(target.label or ""):
                return f"pressing {target.label!r} would pay or commit money: that's yours to press"
            if kind == "type" and has_card_number(action.get("text", "")):
                return "that looks like a card number: I don't enter payment details"
        return None


def live_target(x: float | None, y: float | None, focused: bool = False) -> Target:
    """The element under (x, y), or the focused element, as macOS sees it now (needs pyobjc)."""
    import ctypes
    from ApplicationServices import (AXUIElementCopyAttributeValue, AXUIElementCopyElementAtPosition,
                                     AXUIElementCreateApplication, AXUIElementCreateSystemWide)
    from .frontmost import frontmost

    def attr(element, name):
        error, value = AXUIElementCopyAttributeValue(element, name, None)
        return value if error == 0 else None
    front = frontmost()
    target = Target(app_bundle=front.bundle, app_name=front.name)
    app = AXUIElementCreateApplication(front.pid)
    window = attr(app, "AXFocusedWindow")
    target.window = str(attr(window, "AXTitle") or "") if window is not None else ""
    element = None
    if focused:
        element = attr(AXUIElementCreateSystemWide(), "AXFocusedUIElement")
    elif x is not None and y is not None:
        error, element = AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), x, y, None)
        if error != 0:
            element = None
    if element is not None:
        target.role = str(attr(element, "AXRole") or "")
        target.subrole = str(attr(element, "AXSubrole") or "")
        target.label = str(attr(element, "AXTitle") or attr(element, "AXDescription") or attr(element, "AXValue") or "")[:120]
        if not target.label:   # a button's words are often in a child
            for child in attr(element, "AXChildren") or []:
                text = attr(child, "AXValue") or attr(child, "AXTitle")
                if text:
                    target.label = str(text)[:120]
                    break
    try:
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        carbon.IsSecureEventInputEnabled.restype = ctypes.c_bool
        target.secure_input = bool(carbon.IsSecureEventInputEnabled())
    except OSError:
        pass
    return target

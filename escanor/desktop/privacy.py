"""
desktop/privacy.py

When Escanor must not look (or, later, act) -- checked before every
capture, not left to the model:

  - the screen is locked
  - macOS secure input is on (a password field has focus, in any app)
  - a password manager, Keychain Access, or a login / authentication
    prompt is in front or on screen
  - the front app is one you listed in [desktop] private_apps

A pause returns a plain reason ("1Password is in front"); nothing is captured.
"""
from __future__ import annotations
import ctypes
from dataclasses import dataclass, field

PASSWORD_APPS = {
    "com.1password.1password", "com.agilebits.onepassword7", "com.agilebits.onepassword-osx",
    "com.bitwarden.desktop", "com.lastpass.LastPass", "com.dashlane.dashlanephonefinal", "com.dashlane.Dashlane",
    "com.apple.keychainaccess", "com.apple.Passwords", "org.keepassxc.keepassxc", "com.enpass.Enpass-Desktop",
}
# Processes that draw system authentication and login prompts.
AUTH_OWNERS = {"SecurityAgent", "coreautha", "loginwindow", "LocalAuthenticationRemoteService"}


@dataclass
class ScreenState:
    front_bundle: str = ""
    front_name: str = ""
    locked: bool = False
    secure_input: bool = False
    auth_prompt: str = ""                       # owner of an on-screen authentication window, if any
    on_screen_owners: set[str] = field(default_factory=set)


def pause_reason(state: ScreenState, private_apps: list[str] | None = None) -> str | None:
    """None if Escanor may look; else why not."""
    private = {p.lower() for p in private_apps or []}
    if state.locked:
        return "the screen is locked"
    if state.secure_input:
        return "a password field is active (secure input is on)"
    if state.auth_prompt:
        return f"a login or authentication prompt is showing ({state.auth_prompt})"
    if state.front_bundle in PASSWORD_APPS:
        return f"{state.front_name or 'a password manager'} is in front"
    if state.front_bundle.lower() in private or state.front_name.lower() in private:
        return f"{state.front_name} is on your private list ([desktop] private_apps)"
    return None


def read_state() -> ScreenState:
    """The live state of this Mac (needs pyobjc)."""
    import Quartz
    from AppKit import NSWorkspace
    state = ScreenState()
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    if front is not None:
        state.front_bundle = str(front.bundleIdentifier() or "")
        state.front_name = str(front.localizedName() or "")
    session = Quartz.CGSessionCopyCurrentDictionary() or {}
    state.locked = bool(session.get("CGSSessionScreenIsLocked", False))
    try:
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        carbon.IsSecureEventInputEnabled.restype = ctypes.c_bool
        state.secure_input = bool(carbon.IsSecureEventInputEnabled())
    except OSError:
        pass
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
    for window in windows:
        owner = str(window.get("kCGWindowOwnerName", ""))
        state.on_screen_owners.add(owner)
        if owner in AUTH_OWNERS and owner != "loginwindow" and window.get("kCGWindowLayer", 0) >= 0:
            state.auth_prompt = owner
        elif owner == "loginwindow" and window.get("kCGWindowLayer", 0) > 0 and window.get("kCGWindowAlpha", 0) > 0:
            state.auth_prompt = owner       # the login window shows over everything only when locking/switching users
    return state

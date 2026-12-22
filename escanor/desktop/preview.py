"""
desktop/preview.py

A small floating camera window (menubar process), so you see what Escanor
sees: a mirror-like live view, drawn straight from the camera session by
macOS (AVCaptureVideoPreviewLayer: no frames copied, no CPU work, nothing
saved or sent).

Shown on demand (HUD "Camera" button, menubar), for the whole of a live
video chat, and before a photo you asked for: a 3-2-1 countdown lets you
hold the thing up first. Drag it anywhere; it stays above other windows,
on every Space, and -- being one of Escanor's own windows -- is left out of
his screenshots (capture.py).
"""
from __future__ import annotations

WIDTH, HEIGHT = 256, 192


class CameraPreview:
    def __init__(self) -> None:
        from AppKit import (NSBackingStoreBuffered, NSColor, NSScreen, NSFloatingWindowLevel, NSView, NSWindow,
                            NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
                            NSWindowStyleMaskBorderless)
        screen = NSScreen.mainScreen().visibleFrame()
        frame = ((screen.origin.x + screen.size.width - WIDTH - 24, screen.origin.y + 24), (WIDTH, HEIGHT))
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
        window.setOpaque_(False)
        window.setBackgroundColor_(NSColor.clearColor())
        window.setHasShadow_(True)
        window.setLevel_(NSFloatingWindowLevel)
        window.setMovableByWindowBackground_(True)
        window.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                      | NSWindowCollectionBehaviorFullScreenAuxiliary)
        view = NSView.alloc().initWithFrame_(((0, 0), (WIDTH, HEIGHT)))
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(14)
        view.layer().setMasksToBounds_(True)
        view.layer().setBorderWidth_(2)
        view.layer().setBorderColor_(NSColor.colorWithRed_green_blue_alpha_(1.0, 0.69, 0.0, 0.9).CGColor())
        view.layer().setBackgroundColor_(NSColor.blackColor().CGColor())
        window.setContentView_(view)
        self.window, self.view = window, view
        self._video = None
        self._label = self._text_layer(size=13, frame=((0, HEIGHT - 26), (WIDTH, 22)))
        self._count = self._text_layer(size=72, frame=((0, HEIGHT / 2 - 50), (WIDTH, 90)))
        self.set_caption("")
        self._timer = None

    def _text_layer(self, size: float, frame):
        from AppKit import NSColor
        from Quartz import CATextLayer, kCAAlignmentCenter
        layer = CATextLayer.layer()
        layer.setFrame_(frame)
        layer.setFontSize_(size)
        layer.setAlignmentMode_(kCAAlignmentCenter)
        layer.setForegroundColor_(NSColor.colorWithRed_green_blue_alpha_(1.0, 0.95, 0.84, 1.0).CGColor())
        layer.setShadowOpacity_(0.9)
        layer.setShadowRadius_(3)
        layer.setContentsScale_(2.0)
        layer.setZPosition_(10)
        self.view.layer().addSublayer_(layer)
        return layer

    def attach(self, session) -> None:
        """Show this capture session (the Camera's) in the window."""
        from AVFoundation import AVCaptureVideoPreviewLayer, AVLayerVideoGravityResizeAspectFill
        if self._video is not None:
            self._video.removeFromSuperlayer()
        layer = AVCaptureVideoPreviewLayer.layerWithSession_(session)
        layer.setVideoGravity_(AVLayerVideoGravityResizeAspectFill)
        layer.setFrame_(((0, 0), (WIDTH, HEIGHT)))
        connection = layer.connection()
        if connection is not None and connection.isVideoMirroringSupported():
            connection.setAutomaticallyAdjustsVideoMirroring_(False)
            connection.setVideoMirrored_(True)           # like a mirror: move left, it moves left
        self.view.layer().insertSublayer_atIndex_(layer, 0)
        self._video = layer

    def set_caption(self, text: str) -> None:
        self._label.setString_(text or "☀︎ Escanor sees")

    def show(self) -> None:
        self.window.orderFrontRegardless()

    def hide(self) -> None:
        self.window.orderOut_(None)
        self._count.setString_("")

    @property
    def visible(self) -> bool:
        return bool(self.window.isVisible())

    def window_number(self) -> int:
        return int(self.window.windowNumber())

    def countdown(self, seconds: int, then) -> None:
        """3, 2, 1 over the live view, then call `then` (main thread)."""
        from Foundation import NSTimer
        state = {"left": seconds}
        self._count.setString_(str(seconds))

        def tick(timer) -> None:
            state["left"] -= 1
            if state["left"] > 0:
                self._count.setString_(str(state["left"]))
                return
            timer.invalidate()
            self._count.setString_("")
            then()
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(1.0, True, tick)

    def flash(self) -> None:
        """A brief white flash when the photo is taken."""
        from Foundation import NSTimer
        self._count.setString_("📸")
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.6, False, lambda t: self._count.setString_(""))

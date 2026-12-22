"""
desktop/camera.py

The Mac's camera, in the menubar process (inside Escanor.app, which holds
the Camera permission: desktop-agent D7).

  photo(id)        one still, only when asked ("look at this"); the camera
                   starts, lets exposure settle, takes one frame, and stops
                   unless watching. Saved to ~/.escanor/camera/ for the
                   camera model to read; nothing else keeps it.
  watch(on/off)    presence + gestures: face and hand-pose detection on the
                   Mac (Apple Vision) at ~4 frames a second. The camera stays
                   on -- macOS shows its green light -- and no frame leaves
                   the Mac or is saved.

Frames are BGRA (spike 0.7: detection is unreliable on the default 2vuy);
detection runs on the capture queue, so the menubar's UI never waits.
Events go out through `on_event` (the menubar forwards them to the server).
"""
from __future__ import annotations
import time
from pathlib import Path
from typing import Callable
from .senses import Gestures, Presence, classify

JOINTS = {
    "wrist": "Wrist", "thumbTip": "ThumbTip", "thumbIP": "ThumbIP", "thumbMP": "ThumbMP",
    "indexMCP": "IndexMCP", "indexPIP": "IndexPIP", "indexTip": "IndexTip",
    "middleMCP": "MiddleMCP", "middlePIP": "MiddlePIP", "middleTip": "MiddleTip",
    "ringMCP": "RingMCP", "ringPIP": "RingPIP", "ringTip": "RingTip",
    "littleMCP": "LittleMCP", "littlePIP": "LittlePIP", "littleTip": "LittleTip",
}


class Camera:
    def __init__(self, folder: Path, on_event: Callable[[dict], None], presence: Presence | None = None,
                 gestures: Gestures | None = None, detect_every: int = 7):
        import objc
        from Foundation import NSObject
        self.folder = folder
        self.keep_days = 7.0                             # photos older than this are deleted
        self.on_event = on_event
        self.presence = presence or Presence()
        self.gestures = gestures or Gestures()
        self.detect_every = detect_every
        self.watching = False
        self._photos: list[tuple[str, float]] = []     # (request id, not before)
        self._session = None
        self._frames = 0
        self.detections = 0          # frames run through Vision
        self.faces_seen = 0          # of those, with a face
        self.last_gesture = ""
        self._lab: tuple[Path, float] | None = None      # (file, until): per-frame numbers for tuning, no images
        self.stream_fps = 0.0                            # live video chat: frames sent to the server (in memory only)
        self.previewing = False                          # the floating camera window is open (preview.py)
        self._last_streamed = 0.0
        camera = self

        class Delegate(NSObject):
            def captureOutput_didOutputSampleBuffer_fromConnection_(self, output, buffer, connection):
                camera._frame(buffer)

        self._delegate = Delegate.alloc().init()

    # ---- control (any thread) ----

    def _idle(self) -> bool:
        return not (self.watching or self._photos or self.stream_fps or self.previewing)

    def watch(self, on: bool) -> None:
        self.watching = on
        if on:
            self._start()
        elif self._idle():
            self._stop()

    def preview(self, on: bool):
        """Keep the camera running for the floating preview; returns the session to show (or None)."""
        self.previewing = on
        if on:
            self._start()
        elif self._idle():
            self._stop()
        return self._session

    def photo(self, request_id: str, settle: float = 0.9) -> None:
        self._photos.append((request_id, time.monotonic() + settle))    # let exposure settle first
        self._start()

    # ---- the session ----

    def _start(self) -> None:
        if self._session is not None:
            return
        import AVFoundation as av
        import dispatch
        import Quartz
        device = av.AVCaptureDevice.defaultDeviceWithMediaType_(av.AVMediaTypeVideo)
        if device is None:
            self._fail("no camera found")
            return
        camera_input, error = av.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)
        if camera_input is None:
            self._fail(f"camera unavailable: {error}")
            return
        session = av.AVCaptureSession.alloc().init()
        session.setSessionPreset_(av.AVCaptureSessionPreset640x480)
        session.addInput_(camera_input)
        output = av.AVCaptureVideoDataOutput.alloc().init()
        output.setAlwaysDiscardsLateVideoFrames_(True)
        output.setVideoSettings_({"PixelFormatType": Quartz.kCVPixelFormatType_32BGRA})
        output.setSampleBufferDelegate_queue_(self._delegate, dispatch.dispatch_queue_create(b"escanor.camera", None))
        session.addOutput_(output)
        session.startRunning()
        self._session = session

    def _stop(self) -> None:
        if self._session is not None:
            self._session.stopRunning()
            self._session = None

    def _fail(self, reason: str) -> None:
        for request_id, _ in self._photos:
            self.on_event({"type": "photo_result", "id": request_id, "error": reason})
        self._photos = []

    # ---- frames (capture queue) ----

    def _frame(self, buffer) -> None:
        import CoreMedia
        self._frames += 1
        pixels = CoreMedia.CMSampleBufferGetImageBuffer(buffer)
        now = time.monotonic()
        if self._photos and now >= self._photos[0][1]:
            request_id, _ = self._photos.pop(0)
            try:
                path = self._save(pixels, talk=request_id.startswith("talk-"))
                self.on_event({"type": "photo_result", "id": request_id, "path": str(path)})
            except Exception as e:  # noqa: BLE001
                self.on_event({"type": "photo_result", "id": request_id, "error": str(e)})
            if self._idle():
                self._stop()
                return
        if self.stream_fps > 0 and now - self._last_streamed >= 1 / self.stream_fps:
            self._last_streamed = now
            try:
                import base64
                self.on_event({"type": "frame", "jpeg": base64.b64encode(self._jpeg(pixels)).decode()})
            except Exception:  # noqa: BLE001
                pass
        if self.watching and self._frames % self.detect_every == 0:
            try:
                self._detect(pixels, now)
            except Exception:  # noqa: BLE001 -- one bad frame mustn't stop watching
                pass

    def _save(self, pixels, talk: bool = False) -> Path:
        """A photo you asked for is kept `keep_days` (shown on its trace); the snapshot taken as you let go of the
        talk key is only kept until the next one -- unless Escanor looked at it (sensors.recent_talk_photo)."""
        import Quartz
        from .capture import prune
        self.folder.mkdir(parents=True, exist_ok=True)
        if talk:
            for old in self.folder.glob("talk-*.jpg"):
                old.unlink(missing_ok=True)
        prune(self.folder, self.keep_days)
        path = self.folder / f"{'talk' if talk else 'photo'}-{time.strftime('%Y%m%d-%H%M%S')}.jpg"
        image = Quartz.CIImage.imageWithCVPixelBuffer_(pixels)
        cg_image = Quartz.CIContext.contextWithOptions_(None).createCGImage_fromRect_(image, image.extent())
        url = Quartz.CFURLCreateWithFileSystemPath(None, str(path), Quartz.kCFURLPOSIXPathStyle, False)
        destination = Quartz.CGImageDestinationCreateWithURL(url, "public.jpeg", 1, None)
        Quartz.CGImageDestinationAddImage(destination, cg_image, {Quartz.kCGImageDestinationLossyCompressionQuality: 0.85})
        if not Quartz.CGImageDestinationFinalize(destination):
            raise RuntimeError("couldn't save the photo")
        return path

    def _detect(self, pixels, now: float) -> None:
        import Vision
        faces = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        hands = Vision.VNDetectHumanHandPoseRequest.alloc().init()
        hands.setMaximumHandCount_(1)
        handler = Vision.VNImageRequestHandler.alloc().initWithCVPixelBuffer_options_(pixels, {})
        ok, _ = handler.performRequests_error_([faces, hands], None)
        if not ok:
            return
        self.detections += 1
        face_count = len(faces.results() or [])
        self.faces_seen += face_count > 0
        change = self.presence.update(now, face_count)
        if change:
            self.on_event({"type": "presence", "state": change})
        pose, wrist_x, joints = None, None, {}
        for observation in (hands.results() or [])[:1]:
            points, _ = observation.recognizedPointsForJointsGroupName_error_(
                Vision.VNHumanHandPoseObservationJointsGroupNameAll, None)
            joints = {}
            for ours, suffix in JOINTS.items():
                key = getattr(Vision, f"VNHumanHandPoseObservationJointName{suffix}", None)
                point = (points or {}).get(key) if key is not None else None
                if point is not None:
                    location = point.location()
                    joints[ours] = (location.x, location.y, float(point.confidence()))
            pose = classify(joints)
            wrist_x = joints.get("wrist", (None,))[0]
        if face_count:
            self._last_face = now
        gesture = self.gestures.update(now, pose, wrist_x, facing=now - getattr(self, "_last_face", -1e9) <= 1.5)
        if self._lab is not None:
            path, until = self._lab
            if now > until:
                self._lab = None
            else:
                import json as _json
                with path.open("a") as f:
                    f.write(_json.dumps({"t": round(now, 2), "faces": face_count, "pose": pose, "gesture": gesture,
                                         "joints": {k: [round(v, 3) for v in xy] for k, xy in joints.items()}
                                         if (hands.results() or []) else {}}) + "\n")
        if gesture:
            self.last_gesture = gesture
            self.on_event({"type": "gesture", "gesture": gesture})

    def stream(self, fps: float) -> None:
        """Live video chat: send a small JPEG `fps` times a second (0 = stop). Not saved anywhere."""
        self.stream_fps = fps
        if fps > 0:
            self._start()
        elif self._idle():
            self._stop()

    def _jpeg(self, pixels) -> bytes:
        import Quartz
        from Foundation import NSMutableData
        image = Quartz.CIImage.imageWithCVPixelBuffer_(pixels)
        cg_image = Quartz.CIContext.contextWithOptions_(None).createCGImage_fromRect_(image, image.extent())
        data = NSMutableData.data()
        destination = Quartz.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)
        Quartz.CGImageDestinationAddImage(destination, cg_image, {Quartz.kCGImageDestinationLossyCompressionQuality: 0.6})
        Quartz.CGImageDestinationFinalize(destination)
        return bytes(data)

    def record_lab(self, path: Path, seconds: float) -> None:
        """Log every checked frame's face count and hand joints (numbers only) for `seconds`."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        self._lab = (path, time.monotonic() + seconds)
        self.watch(True)

    def health(self) -> dict:
        """For the server's status and doctor: is the camera really working?"""
        return {"type": "camera_status", "watching": self.watching, "running": self._session is not None,
                "frames": self._frames, "detections": self.detections, "faces_seen": self.faces_seen,
                "present": self.presence.present, "last_gesture": self.last_gesture, "previewing": self.previewing}

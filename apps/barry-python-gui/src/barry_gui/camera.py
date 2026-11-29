# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""QtMultimedia capture with generation-gated authority and one preview slot.

Qt camera control stays on the UI thread. The direct video callback retains one
latest shared QVideoFrame, never posts pixel-bearing events, and does no conversion.
One conversion owner drains this slot off-UI; the UI timer only delivers its one
latest completion. Freeze retains/submits the caller's displayed Frame once.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys
import threading

from PySide6.QtCore import (
    QCameraPermission, QCoreApplication, QObject, QThread, QTimer, Qt, Signal, Slot,
)
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import (
    QCamera, QMediaCaptureSession, QMediaDevices, QVideoFrame, QVideoSink,
)

from barry import GrayFrame

from .model import Frame


_UNAVAILABLE = (
    "Camera unavailable. Connect a camera, refresh cameras, select a device and press Start."
)
_DENIED = (
    "Camera permission denied. Allow camera access for Barry in system privacy settings, "
    "then press Start again. Still images remain available."
)
_DISCONNECTED = (
    "The selected camera was disconnected. Connect a camera, refresh cameras, "
    "select a device and press Start."
)


@dataclass(frozen=True, slots=True)
class CameraDevice:
    """Stable opaque ``id`` (not an ordinal) and user-facing descriptive ``label``."""
    id: str
    label: str


def _check_dimensions(width: int, height: int):
    """Reject nonpositive, over-65535 or over-100-million-pixel capture dimensions."""
    if (width <= 0 or height <= 0 or width > 65_535 or height > 65_535
            or width * height > 100_000_000):
        raise ValueError("Camera reported invalid image dimensions.")


def normalize_rgb(
    width: int, height: int, stride: int, rgb: bytes | memoryview,
    rotation_clockwise: int = 0, mirrored: bool = False, *, frame_id: int = 0,
) -> Frame:
    """Normalize RGB8, allowing padding and minimum final-row storage.

    Rotation precedes horizontal mirroring in the rotated coordinate system.
    This deliberately does not use Qt's grayscale/color-profile conversion.
    Luma matches Rust common.rs: (19595R + 38470G + 7471B + 32768) >> 16.

    Inputs are byte-addressable RGB triples with stride in bytes; only the final
    row's actual pixels need storage. The returned Frame owns tightly packed gray
    bytes and carries the supplied ID (default zero). Invalid size/storage/rotation
    raises ValueError. Rotation is restricted to quarter turns, then optional
    horizontal reflection; returned dimensions follow those transformed axes.
    """
    _check_dimensions(width, height)
    if stride < width * 3:
        raise ValueError("Camera RGB stride is smaller than width * 3.")
    view = memoryview(rgb).cast("B")
    if len(view) < (height - 1) * stride + width * 3:
        raise ValueError("Camera RGB buffer is shorter than its dimensions and stride require.")
    if rotation_clockwise not in (0, 90, 180, 270):
        raise ValueError("Camera rotation must be 0, 90, 180 or 270 degrees clockwise.")
    out_width, out_height = ((height, width) if rotation_clockwise in (90, 270)
                             else (width, height))
    gray = bytearray(width * height)
    for y in range(height):
        for x in range(width):
            offset = y * stride + x * 3
            r, g, b = view[offset], view[offset + 1], view[offset + 2]
            if rotation_clockwise == 90:
                dx, dy = height - 1 - y, x
            elif rotation_clockwise == 180:
                dx, dy = width - 1 - x, height - 1 - y
            elif rotation_clockwise == 270:
                dx, dy = y, width - 1 - x
            else:
                dx, dy = x, y
            if mirrored:
                dx = out_width - 1 - dx
            gray[dy * out_width + dx] = (19595 * r + 38470 * g + 7471 * b + 32768) >> 16
    return Frame(frame_id, GrayFrame.packed(bytes(gray), width=out_width, height=out_height))


@dataclass(frozen=True, slots=True)
class _StartRequest:
    """Authority for one start/permission attempt and its stable device selection."""
    generation: int
    permission_generation: int
    device_id: str


@dataclass(frozen=True, slots=True)
class _CaptureToken:
    """Capture plus ingress authority; freeze/resume retires ingress independently."""
    generation: int
    ingress_generation: int


@dataclass(frozen=True, slots=True)
class _RefreshToken:
    """Enumeration authority bound to both refresh intent and capture generation."""
    generation: int
    capture_generation: int


class _CaptureState:
    """Pure capture policy; the controller supplies the lock and native work.

    ``latest`` holds either a shared native frame or controlled normalized Frame.
    Publication and consumption both check authority. Frame IDs never reset when
    switching devices, stopping or resuming; gaps from retired conversions are OK.
    """
    def __init__(self):
        """Initialize stopped capture with no permission, frame or selected request."""
        self.generation = 0
        self.permission_generation = 0
        self.ingress_generation = 0
        self.refresh_generation = 0
        self.phase = "stopped"
        self.devices: list[CameraDevice] = []
        self.request: _StartRequest | None = None
        self.permission = "unrequested"
        self.latest: tuple[_CaptureToken, object] | None = None
        self.closed = False
        self.failure: str | None = None
        self._next_frame_id = 1

    def _invalidate(self):
        """Retire all outstanding permission, conversion and enumeration authority."""
        self.generation += 1
        self.permission_generation += 1
        self.ingress_generation += 1
        self.refresh_generation += 1
        self.request = None
        self.latest = None
        self.permission = "unrequested"
        self.failure = None

    def start(self, device_id: str) -> _StartRequest:
        """Validate an enumerated ID and begin fresh start intent; reject closed state."""
        if self.closed:
            raise ValueError("Camera service is closed. Still images remain available.")
        if not any(device.id == device_id for device in self.devices):
            raise ValueError(_UNAVAILABLE)
        self._invalidate()
        self.request = _StartRequest(self.generation, self.permission_generation, device_id)
        self.phase = "starting"
        return self.request

    def stop(self):
        """Retire active intent and preview storage without resetting frame numbering."""
        if not self.closed:
            self._invalidate()
            self.phase = "stopped"

    def close(self):
        """Permanently retire capture policy; repeated close is harmless."""
        if not self.closed:
            self.stop()
            self.closed = True

    def matches_request(self, request: _StartRequest) -> bool:
        """Check that an asynchronous callback still belongs to current start intent."""
        return not self.closed and request == self.request

    def permission_pending(self, request: _StartRequest) -> bool:
        """Mark only an unrequested current permission attempt as pending."""
        if not self.matches_request(request) or self.permission != "unrequested":
            return False
        self.permission = "pending"
        return True

    def permission_finished(self, request: _StartRequest, granted: bool) -> bool:
        """Apply current permission outcome; denial retires capture with a diagnostic."""
        if not self.matches_request(request) or self.permission != "pending":
            return False
        if granted:
            self.permission = "granted"
        else:
            self.fail(request.generation, _DENIED)
        return True

    def mark_running(self, request: _StartRequest) -> bool:
        """Enter running only after current permission has been granted."""
        if not self.matches_request(request) or self.permission != "granted":
            return False
        self.phase = "running"
        return True

    def freeze(self):
        """Retire pending ingress while the caller retains the displayed frame externally."""
        if self.phase == "frozen" and not self.closed:
            return
        if self.phase != "running" or self.closed:
            raise ValueError("Start the camera and wait for capture before freezing a frame.")
        self.ingress_generation += 1
        self.latest = None
        self.phase = "frozen"

    def resume(self):
        """Resume a frozen capture under fresh ingress authority; reject other phases."""
        if self.phase == "running" and not self.closed:
            return
        if self.phase != "frozen" or self.closed:
            raise ValueError("Start the camera before resuming capture.")
        self.ingress_generation += 1
        self.latest = None
        self.phase = "running"

    def token(self, generation: int) -> _CaptureToken | None:
        """Return ingress authority only for the current running capture generation."""
        if (generation != self.generation or self.phase != "running"
                or self.request is None or self.closed):
            return None
        return _CaptureToken(generation, self.ingress_generation)

    def accepts(self, token: _CaptureToken) -> bool:
        """Reject conversions from stopped, frozen or superseded capture epochs."""
        return self.token(token.generation) == token

    def publish(self, token: _CaptureToken, frame: object) -> bool:
        """Replace the single latest ingress slot only while its token remains valid."""
        if not self.accepts(token):
            return False
        self.latest = token, frame
        return True

    def take_latest(self) -> tuple[_CaptureToken, object] | None:
        """Consume the latest slot and discard it if authority was retired."""
        latest, self.latest = self.latest, None
        return latest if latest is not None and self.accepts(latest[0]) else None

    def allocate_frame_id(self) -> int:
        """Allocate monotonically increasing IDs, including conversions later discarded."""
        frame_id = self._next_frame_id
        self._next_frame_id += 1
        return frame_id

    def ingest_rgb(self, token: _CaptureToken, *args, **kwargs) -> bool:
        """Controlled ingress using the production normalizer and authority gate."""
        if not self.accepts(token):
            return False
        frame = normalize_rgb(*args, **kwargs, frame_id=self.allocate_frame_id())
        return self.publish(token, frame)

    def fail(self, generation: int, message: str) -> bool:
        """Stop only a current capture, retaining its diagnostic for UI delivery."""
        if generation != self.generation or self.closed:
            return False
        self.stop()
        self.failure = message
        return True

    def request_refresh(self) -> _RefreshToken:
        """Allocate refresh intent bound to the current capture generation."""
        self.refresh_generation += 1
        return _RefreshToken(self.refresh_generation, self.generation)

    def apply_refresh(self, token: _RefreshToken, devices: list[CameraDevice]) -> bool:
        """Apply current enumeration; retire capture if its selected stable ID disappeared."""
        if (self.closed or token.generation != self.refresh_generation
                or token.capture_generation != self.generation):
            return False
        removed = self.request is not None and not any(
            device.id == self.request.device_id for device in devices)
        self.devices = list(devices)
        if removed:
            self.fail(self.generation, _DISCONNECTED)
        return True


def _device_id(device) -> str:
    """QCameraDevice's opaque native identifier, not its enumeration ordinal."""
    raw = bytes(device.id())
    if not raw:
        raise ValueError("A camera has no native device ID. Reconnect it and refresh cameras.")
    return "qt:" + raw.hex()


def _enumerate_devices() -> tuple[list[CameraDevice], dict[str, object]]:
    """Deduplicate native IDs and return deterministically sorted display/native views."""
    native = {}
    for device in QMediaDevices.videoInputs():
        native.setdefault(_device_id(device), device)
    public = [CameraDevice(key, device.description() or "Camera")
              for key, device in native.items()]
    public.sort(key=lambda device: (device.label, device.id))
    return public, native


def _macos_camera_preflight():
    """Inspect the effective main bundle; an adjacent plist is not authority.

    Requesting permission without this metadata can terminate the process before
    Qt can report an error. CoreFoundation inspection requires no objc package.
    """
    if sys.platform != "darwin":
        return
    try:
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFBundleGetMainBundle.argtypes = []
        cf.CFBundleGetMainBundle.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFBundleGetValueForInfoDictionaryKey.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFBundleGetValueForInfoDictionaryKey.restype = ctypes.c_void_p
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetLength.argtypes = [ctypes.c_void_p]
        cf.CFStringGetLength.restype = ctypes.c_long
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        bundle = cf.CFBundleGetMainBundle()
        key = cf.CFStringCreateWithCString(None, b"NSCameraUsageDescription", 0x08000100)
        try:
            value = cf.CFBundleGetValueForInfoDictionaryKey(bundle, key) if bundle and key else None
            valid = (value and cf.CFGetTypeID(value) == cf.CFStringGetTypeID()
                     and cf.CFStringGetLength(value) > 0)
        finally:
            if key:
                cf.CFRelease(key)
    except (OSError, AttributeError) as error:
        raise ValueError(
            f"Could not inspect macOS camera permission metadata: {error}. "
            "Launch the packaged Barry.app or use still images."
        ) from error
    if not valid:
        raise ValueError(
            "Camera access is unavailable from this launcher: NSCameraUsageDescription "
            "is missing from the effective macOS main bundle. Launch the packaged "
            "Barry.app with camera permission metadata, or use still images. "
            "The unbundled Python executable must not request camera permission."
        )


def _normalize_video_frame(video: QVideoFrame, frame_id: int) -> Frame:
    """Convert a retained Qt frame off-UI, applying presentation transforms exactly once."""
    # toImage applies surface-format transformations (including scan direction),
    # but NOT the frame's presentation rotation/mirror. Apply those exactly once.
    if not video.isValid():
        raise ValueError("Camera returned an invalid frame. Select another camera or capture mode.")
    _check_dimensions(video.width(), video.height())
    image = video.toImage()
    if image.isNull():
        raise ValueError("Camera RGB8 conversion failed. Select another camera or capture mode.")
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    if rgb.isNull():
        raise ValueError("Camera RGB8 conversion failed. Select another camera or capture mode.")
    return normalize_rgb(rgb.width(), rgb.height(), rgb.bytesPerLine(), rgb.constBits(),
                         video.rotation().value, video.mirrored(), frame_id=frame_id)


class _ConversionOwner:
    """One active conversion plus latest pending ingress, never a task queue.

    Uses the same authority/lock as camera intent. Completion is coalesced too:
    pixels never travel through Qt's queued-signal storage. Close invalidates
    immediately and drains asynchronously; the caller must keep Qt alive until
    ``is_closed`` before destroying the application.
    """
    def __init__(self, state: _CaptureState, lock, convert=_normalize_video_frame):
        """Share capture policy's lock and start a single non-daemon conversion owner."""
        self._state = state
        self._condition = threading.Condition(lock)
        self._convert = convert
        self._ready: tuple[_CaptureToken, Frame | str] | None = None
        self._closing = False
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name="barry-camera-conversion")
        self._thread.start()

    @property
    def is_closed(self) -> bool:
        """True after conversion cleanup and owner-thread termination."""
        return self._closed.is_set() and not self._thread.is_alive()

    def submit(self, generation: int, video: object) -> bool:
        """Retain latest ingress only if current capture is running; never enqueue pixels."""
        with self._condition:
            token = self._state.token(generation)
            if self._closing or token is None:
                return False
            self._state.publish(token, video)
            self._condition.notify()
            return True

    def clear(self):
        """Discard converted completion storage under the shared capture lock."""
        with self._condition:
            self._ready = None

    def take_latest(self) -> tuple[_CaptureToken, Frame | str] | None:
        """Transfer only the latest still-authorized converted Frame or error text."""
        with self._condition:
            ready, self._ready = self._ready, None
            return ready if ready is not None and self._state.accepts(ready[0]) else None

    def close(self):
        """Discard both slots and request asynchronous termination after active conversion."""
        with self._condition:
            self._closing = True
            self._state.latest = None
            self._ready = None
            self._condition.notify()

    def _run(self):
        """Convert outside the lock, release native buffers, then recheck authority."""
        try:
            while True:
                with self._condition:
                    self._condition.wait_for(
                        lambda: self._closing or self._state.latest is not None)
                    if self._closing:
                        return
                    latest = self._state.take_latest()
                    if latest is None:
                        continue
                    frame_id = self._state.allocate_frame_id()
                token, video = latest
                try:
                    result = self._convert(video, frame_id)
                except Exception as error:
                    result = str(error)
                # Release the shared native buffer before waiting for more work.
                latest = video = None
                with self._condition:
                    if not self._closing and self._state.accepts(token):
                        self._ready = token, result
                        self._condition.notify_all()
                result = None
        finally:
            self._closed.set()


class CameraController(QObject):
    """UI-thread-confined native camera; errors leave the still-image workflow available.

    ``devices_changed`` delivers CameraDevice lists; ``frame_ready`` delivers independent
    normalized Frames; ``state_changed`` reports stopped/starting/running/frozen;
    ``error`` carries display text. Public controls are UI-thread confined. Capture
    callbacks may run elsewhere but only publish under the shared lock. Close is
    asynchronous: keep Qt alive until is_closed acknowledges conversion termination.
    """
    devices_changed = Signal(list)
    frame_ready = Signal(object)
    state_changed = Signal(str)
    error = Signal(str)

    def __init__(self, parent: QObject | None = None):
        """Create stopped capture policy and conversion owner without requesting permission."""
        super().__init__(parent)
        self._state = _CaptureState()
        self._lock = threading.Lock()
        self._conversion = _ConversionOwner(self._state, self._lock)
        self._camera = None
        self._session = None
        self._sink = None
        self._video_callback = None
        self._media_devices = QMediaDevices(self)
        self._media_devices.videoInputsChanged.connect(self.refresh_devices)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._deliver_latest)
        QTimer.singleShot(0, self.refresh_devices)

    @property
    def state(self) -> str:
        """Current capture phase, read under the shared authority lock."""
        with self._lock:
            return self._state.phase

    @property
    def generation(self) -> int:
        """Current capture epoch; retiring intent increments it without resetting frame IDs."""
        with self._lock:
            return self._state.generation

    @property
    def devices(self) -> list[CameraDevice]:
        """Copy the current enumerated descriptors; callers cannot mutate policy's list."""
        with self._lock:
            return list(self._state.devices)

    @property
    def is_closed(self) -> bool:
        """True after close drains conversion and its owner thread exits."""
        return self._conversion.is_closed

    def _require_ui_thread(self):
        """Enforce Qt object affinity before native camera control or permission work."""
        if QThread.currentThread() != self.thread():
            raise RuntimeError("CameraController methods must run on its UI thread.")

    @Slot()
    def refresh_devices(self):
        """Enumerate and watch hotplug without opening or authorizing a device."""
        self._require_ui_thread()
        with self._lock:
            if self._state.closed:
                return
            token = self._state.request_refresh()
        try:
            devices, _ = _enumerate_devices()
        except Exception as error:
            with self._lock:
                current = (not self._state.closed
                           and token.generation == self._state.refresh_generation
                           and token.capture_generation == self._state.generation)
            if current:
                self.error.emit(
                    f"Could not enumerate cameras: {error}. Connect a camera, check system "
                    "privacy settings and refresh cameras. Still images remain available.")
            return
        with self._lock:
            if not self._state.apply_refresh(token, devices):
                return
            failure = self._state.failure
        if failure:
            self._teardown()
            self.state_changed.emit("stopped")
            self.error.emit(failure)
        self.devices_changed.emit(devices)

    @Slot(str)
    def start(self, stable_id: str):
        """Start an explicit stable ID, requesting permission only for current intent.

        Failures are emitted as error text, not alternate device selection.
        """
        self._require_ui_thread()
        try:
            with self._lock:
                request = self._state.start(stable_id)
        except ValueError as error:
            self.error.emit(str(error))
            return
        self._teardown()
        self.state_changed.emit("starting")
        with self._lock:
            if not self._state.permission_pending(request):
                return
        try:
            _macos_camera_preflight()
            app = QCoreApplication.instance()
            if app is None:
                raise ValueError("Start a Qt application before requesting camera access.")
            permission = QCameraPermission()
            status = app.checkPermission(permission)
            if status == Qt.PermissionStatus.Undetermined:
                app.requestPermission(
                    permission, self,
                    lambda result: self._permission_finished(
                        request, result.status() == Qt.PermissionStatus.Granted),
                )
            else:
                self._permission_finished(request, status == Qt.PermissionStatus.Granted)
        except Exception as error:
            self._fail(request.generation, str(error))

    def _permission_finished(self, request: _StartRequest, granted: bool):
        """Ignore retired permission callbacks and re-resolve IDs after possible hotplug."""
        with self._lock:
            if not self._state.permission_finished(request, granted):
                return
            failure = self._state.failure
        if failure:
            self._teardown()
            self.state_changed.emit("stopped")
            self.error.emit(failure)
            return
        try:
            # Resolve the stable ID again: permission dialogs can outlive hotplug
            # or enumeration reordering. Never choose the new item at an ordinal.
            _, devices = _enumerate_devices()
            device = devices.get(request.device_id)
            if device is None:
                raise ValueError(_DISCONNECTED)
            with self._lock:
                if not self._state.matches_request(request):
                    return
            camera = QCamera(device, self)
            session = QMediaCaptureSession(self)
            sink = QVideoSink(self)
            self._camera, self._session, self._sink = camera, session, sink
            generation = request.generation
            callback = lambda frame: self._receive_video_frame(generation, frame)
            self._video_callback = callback
            # An auto/queued connection would accumulate pixel-bearing events
            # before Python could coalesce them when the UI is busy.
            sink.videoFrameChanged.connect(callback, Qt.ConnectionType.DirectConnection)
            camera.errorOccurred.connect(
                lambda code, message: self._camera_error(generation, code, message))
            camera.activeChanged.connect(
                lambda active: self._active_changed(request, active))
            session.setCamera(camera)
            session.setVideoSink(sink)
            camera.start()
        except Exception as error:
            self._fail(request.generation,
                       f"Could not start camera capture: {error}. Check camera privacy "
                       "permissions, close other camera applications and press Start again. "
                       "Still images remain available.")

    def _active_changed(self, request: _StartRequest, active: bool):
        """Start delivery only for current capture; treat unexpected inactivity as failure."""
        with self._lock:
            if not self._state.matches_request(request):
                return
            if active:
                changed = self._state.phase == "starting" and self._state.mark_running(request)
            else:
                changed = False
            lost = not active and self._state.phase in ("running", "frozen")
        if changed:
            self._timer.start()
            self.state_changed.emit("running")
        elif lost:
            self._fail(request.generation,
                       "Camera capture stopped unexpectedly. Check the device connection and "
                       "camera permissions, then press Start again. Still images remain available.")

    def _camera_error(self, generation: int, code, message: str):
        """Route native errors through generation-gated failure retirement."""
        if code != QCamera.Error.NoError:
            self._fail(generation,
                       f"Camera capture failed: {message}. Check that the device is connected, "
                       "allow camera access in system privacy settings, close other camera "
                       "applications and press Start again. Still images remain available.")

    def _receive_video_frame(self, generation: int, video: QVideoFrame):
        """Retain one shared native frame from direct callback without conversion or UI work."""
        # This may run off-UI. The shallow copy owns the callback's frame after
        # return. Invalid frames are Qt's end-of-stream sentinel.
        if video.isValid():
            self._conversion.submit(generation, QVideoFrame(video))

    @Slot()
    def _deliver_latest(self):
        """Deliver the latest conversion on the UI timer, or retire capture on its error."""
        latest = self._conversion.take_latest()
        if latest is None:
            return
        token, result = latest
        if isinstance(result, str):
            self._fail(token.generation, result)
        else:
            self.frame_ready.emit(result)

    def _fail(self, generation: int, message: str):
        """Apply a current failure before releasing Qt capture resources and notifying UI."""
        with self._lock:
            if not self._state.fail(generation, message):
                return
        self._teardown()
        self.state_changed.emit("stopped")
        self.error.emit(message)

    def _teardown(self):
        """Disconnect ingress before releasing camera/session/sink through Qt deleteLater."""
        self._timer.stop()
        self._conversion.clear()
        camera, session, sink = self._camera, self._session, self._sink
        callback = self._video_callback
        self._camera = self._session = self._sink = self._video_callback = None
        if sink is not None and callback is not None:
            sink.videoFrameChanged.disconnect(callback)
        if camera is not None:
            camera.stop()
        if session is not None:
            session.setCamera(None)
            session.setVideoSink(None)
        for resource in (camera, sink, session):
            if resource is not None:
                resource.deleteLater()

    @Slot()
    def stop(self):
        """Stop and retire capture on the UI thread; conversion may still be draining."""
        self._require_ui_thread()
        with self._lock:
            self._state.stop()
        self._teardown()
        self.state_changed.emit("stopped")

    @Slot()
    def freeze(self):
        """Freeze ingress without replacing the UI's last displayed independent Frame."""
        self._require_ui_thread()
        try:
            with self._lock:
                previous = self._state.phase
                self._state.freeze()
        except ValueError as error:
            self.error.emit(str(error))
            return
        self._timer.stop()
        self._conversion.clear()
        if previous != "frozen":
            self.state_changed.emit("frozen")

    @Slot()
    def resume(self):
        """Resume frozen capture with new ingress authority and timer delivery."""
        self._require_ui_thread()
        try:
            with self._lock:
                previous = self._state.phase
                self._state.resume()
        except ValueError as error:
            self.error.emit(str(error))
            return
        self._timer.start()
        if previous != "running":
            self.state_changed.emit("running")

    @Slot()
    def close(self):
        """Permanently retire callbacks and request nonblocking conversion-owner shutdown."""
        self._require_ui_thread()
        with self._lock:
            if self._state.closed:
                return
            self._state.close()
        self._conversion.close()
        self._media_devices.videoInputsChanged.disconnect(self.refresh_devices)
        self._teardown()
        self.state_changed.emit("stopped")

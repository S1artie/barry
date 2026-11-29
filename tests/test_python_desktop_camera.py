# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Controlled camera policy/ingress only; these are not physical-camera proof.

No test opens QCamera, requests OS permission or substitutes a capture backend.
"""
from __future__ import annotations

import importlib.util
import os
import threading
import time
import unittest
from unittest.mock import patch

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from PySide6.QtMultimedia import QtVideo, QVideoFrame
    from barry_gui.camera import (
        CameraDevice, _CaptureState, _ConversionOwner, _device_id, _enumerate_devices,
        _normalize_video_frame, normalize_rgb,
    )


def state_with_devices():
    state = _CaptureState()
    state.devices = [CameraDevice("one", "Camera one"), CameraDevice("two", "Camera two")]
    return state


def authorize(state, device_id="one"):
    request = state.start(device_id)
    assert state.permission_pending(request)
    assert state.permission_finished(request, True)
    return request


def running():
    state = state_with_devices()
    request = authorize(state)
    assert state.mark_running(request)
    return state


@unittest.skipUnless(HAS_QT, "install the gui extra for camera boundary tests")
class CameraNormalizationTests(unittest.TestCase):
    def test_integer_luma_is_explicit_not_qt_grayscale(self):
        frame = normalize_rgb(4, 1, 12, bytes([
            255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255,
        ]), frame_id=41)
        self.assertEqual(frame.id, 41)
        self.assertEqual(frame.gray.gray_args, (bytes([76, 150, 29, 255]), 4, 1, 4))
        for value in range(256):
            with self.subTest(value=value):
                self.assertEqual(normalize_rgb(1, 1, 3, bytes([value] * 3)).gray.pixels,
                                 bytes([value]))

    def test_padding_and_minimum_final_row_are_not_pixels(self):
        rgb = bytes([255, 0, 0, 0, 255, 0, 77, 88, 0, 0, 255, 255, 255, 255])
        frame = normalize_rgb(2, 2, 8, rgb, 90, True)
        self.assertEqual(frame.gray.gray_args, (bytes([76, 29, 150, 255]), 2, 2, 2))
        with self.assertRaisesRegex(ValueError, "shorter"):
            normalize_rgb(2, 2, 8, rgb[:-1])
        with self.assertRaisesRegex(ValueError, "stride"):
            normalize_rgb(2, 2, 5, rgb)

    def test_all_rotations_then_mirroring_on_non_square_image(self):
        rgb = bytes(channel for value in range(1, 7) for channel in [value] * 3)
        expected = {
            (0, False): [1, 2, 3, 4, 5, 6],
            (0, True): [3, 2, 1, 6, 5, 4],
            (90, False): [4, 1, 5, 2, 6, 3],
            (90, True): [1, 4, 2, 5, 3, 6],
            (180, False): [6, 5, 4, 3, 2, 1],
            (180, True): [4, 5, 6, 1, 2, 3],
            (270, False): [3, 6, 2, 5, 1, 4],
            (270, True): [6, 3, 5, 2, 4, 1],
        }
        for (rotation, mirrored), pixels in expected.items():
            with self.subTest(rotation=rotation, mirrored=mirrored):
                frame = normalize_rgb(3, 2, 9, rgb, rotation, mirrored)
                self.assertEqual(frame.gray.pixels, bytes(pixels))
                self.assertEqual((frame.gray.width, frame.gray.height),
                                 (2, 3) if rotation in (90, 270) else (3, 2))
                self.assertEqual(frame.gray.stride, frame.gray.width)

    def test_invalid_dimensions_precede_allocation_and_buffer_access(self):
        for width, height in [(0, 1), (1, 0), (-1, 2), (65_536, 1), (10_001, 10_000)]:
            with self.subTest(width=width, height=height):
                with self.assertRaisesRegex(ValueError, "dimensions"):
                    normalize_rgb(width, height, 0, b"")
        with self.assertRaisesRegex(ValueError, "rotation"):
            normalize_rgb(1, 1, 3, b"\0\0\0", 45)

    def test_normalized_frame_owns_immutable_pixels(self):
        source = bytearray([10, 10, 10])
        frame = normalize_rgb(1, 1, 3, source)
        source[:] = b"\xff\xff\xff"
        self.assertIsInstance(frame.gray.pixels, bytes)
        self.assertEqual(frame.gray.pixels, b"\x0a")
        with self.assertRaises((AttributeError, TypeError)):
            frame.id = 2


@unittest.skipUnless(HAS_QT, "install the gui extra for camera boundary tests")
class CameraAuthorityTests(unittest.TestCase):
    def test_distinct_states_and_valid_transitions(self):
        state = state_with_devices()
        self.assertEqual(state.phase, "stopped")
        self.assertIsNone(state.token(state.generation))
        for action in (state.freeze, state.resume):
            with self.assertRaises(ValueError):
                action()
        request = state.start("one")
        self.assertEqual(state.phase, "starting")
        self.assertIsNone(state.token(request.generation))
        self.assertFalse(state.mark_running(request))
        self.assertTrue(state.permission_pending(request))
        self.assertFalse(state.permission_pending(request))
        self.assertTrue(state.permission_finished(request, True))
        self.assertEqual(state.phase, "starting")
        self.assertTrue(state.mark_running(request))
        state.freeze()
        self.assertEqual(state.phase, "frozen")
        self.assertIsNone(state.token(request.generation))
        self.assertEqual(state.request, request)
        state.resume()
        self.assertEqual(state.phase, "running")
        self.assertEqual(state.generation, request.generation)
        state.stop()
        self.assertEqual(state.phase, "stopped")
        self.assertGreater(state.generation, request.generation)
        self.assertIsNone(state.request)

    def test_missing_device_does_not_replace_current_capture(self):
        state = running()
        generation = state.generation
        with self.assertRaisesRegex(ValueError, "refresh cameras"):
            state.start("missing")
        self.assertEqual(state.generation, generation)
        self.assertEqual(state.phase, "running")
        self.assertEqual(state.request.device_id, "one")

    def test_stop_retires_permission_before_native_teardown(self):
        state = state_with_devices()
        request = state.start("one")
        self.assertTrue(state.permission_pending(request))
        state.stop()
        self.assertFalse(state.permission_finished(request, True))
        self.assertFalse(state.permission_finished(request, False))
        self.assertFalse(state.mark_running(request))
        self.assertEqual(state.phase, "stopped")
        self.assertIsNone(state.request)

    def test_device_change_retires_old_permission_grant_and_denial(self):
        state = state_with_devices()
        old = state.start("one")
        state.permission_pending(old)
        current = state.start("two")
        state.permission_pending(current)
        self.assertGreater(current.permission_generation, old.permission_generation)
        self.assertFalse(state.permission_finished(old, True))
        self.assertFalse(state.permission_finished(old, False))
        self.assertEqual(state.permission, "pending")
        self.assertTrue(state.permission_finished(current, True))
        self.assertTrue(state.mark_running(current))
        self.assertEqual(state.request.device_id, "two")
        self.assertIsNone(state.failure)

    def test_restarting_same_device_still_retires_old_permission(self):
        state = state_with_devices()
        old = state.start("one")
        state.permission_pending(old)
        current = state.start("one")
        state.permission_pending(current)
        self.assertFalse(state.permission_finished(old, True))
        self.assertFalse(state.mark_running(old))
        self.assertTrue(state.permission_finished(current, True))
        self.assertTrue(state.mark_running(current))

    def test_permission_denial_stops_and_explains_recovery(self):
        state = state_with_devices()
        request = state.start("one")
        state.permission_pending(request)
        self.assertTrue(state.permission_finished(request, False))
        self.assertEqual(state.phase, "stopped")
        self.assertGreater(state.generation, request.generation)
        self.assertIn("privacy settings", state.failure)
        self.assertIn("Start again", state.failure)
        self.assertIn("Still images remain available", state.failure)
        self.assertFalse(state.permission_finished(request, True))

    def test_latest_slot_replaces_without_mutating_retained_frame(self):
        state = running()
        token = state.token(state.generation)
        self.assertTrue(state.ingest_rgb(token, 1, 1, 3, bytes([10] * 3)))
        first = state.take_latest()[1]
        for value in range(11, 100):
            self.assertTrue(state.ingest_rgb(token, 1, 1, 3, bytes([value] * 3)))
        latest = state.take_latest()[1]
        self.assertEqual(latest.gray.pixels, bytes([99]))
        self.assertGreater(latest.id, first.id)
        self.assertEqual(first.gray.pixels, bytes([10]))
        self.assertIsNone(state.take_latest())
        state.stop()
        self.assertFalse(state.ingest_rgb(token, 0, 0, 0, b""))
        self.assertIsNone(state.take_latest())
        self.assertEqual(latest.gray.pixels, bytes([99]))

    def test_freeze_resume_rejects_inflight_conversion_and_clears_pending(self):
        state = running()
        generation = state.generation
        before = state.token(generation)
        state.ingest_rgb(before, 1, 1, 3, bytes([10] * 3))
        state.freeze()
        self.assertIsNone(state.take_latest())
        self.assertFalse(state.ingest_rgb(before, 0, 0, 0, b""))
        frozen_epoch = state.ingress_generation
        state.freeze()
        self.assertEqual(state.ingress_generation, frozen_epoch)
        state.resume()
        self.assertEqual(state.generation, generation)
        self.assertFalse(state.publish(before, object()))
        resumed = state.token(generation)
        self.assertNotEqual(resumed, before)
        self.assertTrue(state.ingest_rgb(resumed, 1, 1, 3, bytes([20] * 3)))
        state.resume()
        self.assertEqual(state.take_latest()[1].gray.pixels, bytes([20]))

    def test_retired_session_cannot_publish_or_stop_another_device(self):
        state = running()
        old_generation = state.generation
        old_token = state.token(old_generation)
        request = authorize(state, "two")
        self.assertFalse(state.publish(old_token, object()))
        self.assertFalse(state.fail(old_generation, "retired capture failed"))
        self.assertTrue(state.mark_running(request))
        self.assertTrue(state.ingest_rgb(state.token(state.generation), 1, 1, 3, b"\0\0\0"))
        self.assertEqual(state.take_latest()[1].gray.pixels, b"\0")
        self.assertIsNone(state.failure)

    def test_frame_ids_do_not_reset_across_device_stop_or_freeze(self):
        state = running()
        ids = []
        def consume():
            token = state.token(state.generation)
            self.assertTrue(state.ingest_rgb(token, 1, 1, 3, b"\0\0\0"))
            ids.append(state.take_latest()[1].id)
        consume()
        state.freeze()
        state.resume()
        consume()
        state.stop()
        request = authorize(state, "two")
        state.mark_running(request)
        consume()
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(len(ids), 3)

    def test_refresh_reordering_keeps_selected_native_identity(self):
        state = running()
        request = state.request
        refresh = state.request_refresh()
        self.assertTrue(state.apply_refresh(refresh, list(reversed(state.devices))))
        self.assertEqual(state.request, request)
        self.assertEqual(state.phase, "running")
        self.assertIsNone(state.failure)

    def test_refresh_disconnect_stops_and_never_reconnects_implicitly(self):
        state = running()
        old = state.request
        token = state.token(state.generation)
        refresh = state.request_refresh()
        self.assertTrue(state.apply_refresh(refresh, [CameraDevice("two", "Second")]))
        self.assertEqual(state.phase, "stopped")
        self.assertIsNone(state.request)
        self.assertIn("disconnected", state.failure)
        self.assertFalse(state.publish(token, object()))
        self.assertFalse(state.mark_running(old))
        refresh = state.request_refresh()
        self.assertTrue(state.apply_refresh(refresh, [CameraDevice("one", "First")]))
        self.assertEqual(state.phase, "stopped")
        self.assertIsNone(state.request)

    def test_superseded_refresh_and_refresh_before_stop_or_start_are_rejected(self):
        state = running()
        old = state.request_refresh()
        current = state.request_refresh()
        self.assertFalse(state.apply_refresh(old, []))
        self.assertTrue(state.apply_refresh(current, list(state.devices)))
        before_stop = state.request_refresh()
        state.stop()
        self.assertFalse(state.apply_refresh(before_stop, []))
        before_start = state.request_refresh()
        state.start("one")
        self.assertFalse(state.apply_refresh(before_start, []))
        self.assertEqual(state.phase, "starting")
        self.assertEqual(len(state.devices), 2)

    def test_close_is_idempotent_and_rejects_every_old_authority(self):
        state = running()
        request = state.request
        token = state.token(state.generation)
        refresh = state.request_refresh()
        state.ingest_rgb(token, 1, 1, 3, b"\0\0\0")
        state.close()
        generation = state.generation
        self.assertEqual(state.phase, "stopped")
        self.assertIsNone(state.take_latest())
        self.assertFalse(state.permission_finished(request, True))
        self.assertFalse(state.mark_running(request))
        self.assertFalse(state.publish(token, object()))
        self.assertFalse(state.apply_refresh(refresh, []))
        self.assertFalse(state.fail(generation, "late failure"))
        for action in (lambda: state.start("one"), state.freeze, state.resume):
            with self.assertRaises(ValueError):
                action()
        state.close()
        state.stop()
        self.assertEqual(state.generation, generation)


@unittest.skipUnless(HAS_QT, "install the gui extra for camera boundary tests")
class CameraConversionOwnerTests(unittest.TestCase):
    def owner(self, state, convert):
        lock = threading.Lock()
        owner = _ConversionOwner(state, lock, convert)
        def cleanup():
            owner.close()
            owner._thread.join(3)
            self.assertTrue(owner.is_closed, "conversion owner did not drain and exit")
        self.addCleanup(cleanup)
        return owner, lock

    def wait_ready(self, owner, pixels):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            completion = owner.take_latest()
            if completion is not None:
                _, frame = completion
                self.assertNotIsInstance(frame, str, frame)
                if frame.gray.pixels == pixels:
                    return frame
            time.sleep(.002)
        self.fail("expected normalized completion was not delivered")

    def test_conversion_is_off_caller_thread_and_pending_is_latest_only(self):
        state = running()
        entered, release = threading.Event(), threading.Event()
        calls = []
        def convert(rgb, frame_id):
            calls.append((rgb[0], threading.get_ident()))
            if rgb[0] == 1:
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("test conversion was not released")
            return normalize_rgb(1, 1, 3, rgb, frame_id=frame_id)
        owner, lock = self.owner(state, convert)
        self.addCleanup(release.set)
        self.assertTrue(owner.submit(state.generation, bytes([1] * 3)))
        self.assertTrue(entered.wait(3))
        for value in range(2, 100):
            self.assertTrue(owner.submit(state.generation, bytes([value] * 3)))
        with lock:
            self.assertEqual(state.latest[1], bytes([99] * 3))
        release.set()
        frame = self.wait_ready(owner, bytes([99]))
        self.assertEqual([value for value, _ in calls], [1, 99])
        self.assertEqual(len({thread for _, thread in calls}), 1)
        self.assertNotEqual(calls[0][1], threading.get_ident())
        self.assertEqual(frame.id, 2)
        self.assertIsNone(owner.take_latest())

    def test_freeze_resume_retires_active_conversion_before_delivery(self):
        state = running()
        entered = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        def convert(rgb, frame_id):
            index = rgb[0] - 1
            entered[index].set()
            if not release[index].wait(3):
                raise RuntimeError("test conversion was not released")
            return normalize_rgb(1, 1, 3, rgb, frame_id=frame_id)
        owner, lock = self.owner(state, convert)
        for event in release:
            self.addCleanup(event.set)
        owner.submit(state.generation, bytes([1] * 3))
        self.assertTrue(entered[0].wait(3))
        with lock:
            state.freeze()
            state.resume()
        owner.clear()
        owner.submit(state.generation, bytes([2] * 3))
        release[0].set()
        self.assertTrue(entered[1].wait(3))
        self.assertIsNone(owner.take_latest(), "pre-freeze result leaked after Resume")
        release[1].set()
        self.assertEqual(self.wait_ready(owner, bytes([2])).gray.pixels, bytes([2]))

    def test_device_change_discards_retired_conversion_errors(self):
        state = running()
        entered, release = threading.Event(), threading.Event()
        def convert(rgb, frame_id):
            if rgb[0] == 1:
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("test conversion was not released")
                raise ValueError("retired conversion failed")
            return normalize_rgb(1, 1, 3, rgb, frame_id=frame_id)
        owner, lock = self.owner(state, convert)
        self.addCleanup(release.set)
        old_generation = state.generation
        owner.submit(old_generation, bytes([1] * 3))
        self.assertTrue(entered.wait(3))
        with lock:
            request = authorize(state, "two")
            state.mark_running(request)
        self.assertFalse(owner.submit(old_generation, bytes([1] * 3)))
        owner.submit(state.generation, bytes([2] * 3))
        release.set()
        self.wait_ready(owner, bytes([2]))
        self.assertEqual(state.phase, "running")
        self.assertIsNone(state.failure)

    def test_close_does_not_join_active_conversion_and_rejects_late_result(self):
        state = running()
        entered, release = threading.Event(), threading.Event()
        def convert(rgb, frame_id):
            entered.set()
            if not release.wait(3):
                raise RuntimeError("test conversion was not released")
            return normalize_rgb(1, 1, 3, rgb, frame_id=frame_id)
        owner, lock = self.owner(state, convert)
        self.addCleanup(release.set)
        generation = state.generation
        owner.submit(generation, bytes([1] * 3))
        self.assertTrue(entered.wait(3))
        with lock:
            state.close()
        owner.close()
        self.assertFalse(owner.is_closed, "close must return before active work drains")
        self.assertFalse(owner.submit(generation, bytes([2] * 3)))
        self.assertIsNone(owner.take_latest())
        exit_release = threading.Event()
        acknowledge = owner._closed.set

        def hold_after_acknowledgement():
            acknowledge()
            exit_release.wait(5)

        with patch.object(owner._closed, "set", side_effect=hold_after_acknowledgement):
            try:
                release.set()
                self.assertTrue(owner._closed.wait(3))
                self.assertTrue(owner._thread.is_alive())
                self.assertFalse(owner.is_closed)
            finally:
                exit_release.set()
                owner._thread.join(3)
        self.assertTrue(owner.is_closed)
        self.assertIsNone(owner.take_latest())


@unittest.skipUnless(HAS_QT, "install the gui extra for camera boundary tests")
class CameraQtAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.application = QApplication.instance() or QApplication([])

    def test_real_qt_frame_applies_presentation_transform_once(self):
        # QVideoFrame(QImage) is supported by the required Qt >= 6.8 boundary.
        # This enters the production RGB adapter, not a pretend native camera.
        image = QImage(3, 2, QImage.Format.Format_RGB32)
        for y in range(2):
            for x in range(3):
                value = 1 + y * 3 + x
                image.setPixel(x, y, 0xff000000 | value << 16 | value << 8 | value)
        video = QVideoFrame(image)
        video.setRotation(QtVideo.Rotation.Clockwise90)
        video.setMirrored(True)
        frame = _normalize_video_frame(video, 72)
        self.assertEqual(frame.id, 72)
        self.assertEqual(frame.gray.gray_args, (bytes([1, 4, 2, 5, 3, 6]), 2, 3, 2))

    def test_real_qt_rgb8_adapter_uses_integer_luma(self):
        image = QImage(3, 1, QImage.Format.Format_RGB32)
        image.setPixel(0, 0, 0xffff0000)
        image.setPixel(1, 0, 0xff00ff00)
        image.setPixel(2, 0, 0xff0000ff)
        frame = _normalize_video_frame(QVideoFrame(image), 73)
        self.assertEqual(frame.gray.pixels, bytes([76, 150, 29]))

    def test_real_qt_frame_converts_in_background_owner(self):
        image = QImage(2, 1, QImage.Format.Format_RGB32)
        image.setPixel(0, 0, 0xffff0000)
        image.setPixel(1, 0, 0xff00ff00)
        video = QVideoFrame(image)
        video.setRotation(QtVideo.Rotation.Clockwise90)
        state, lock = running(), threading.Lock()
        owner = _ConversionOwner(state, lock)
        try:
            self.assertTrue(owner.submit(state.generation, video))
            with owner._condition:
                self.assertTrue(owner._condition.wait_for(lambda: owner._ready is not None, 3))
            _, frame = owner.take_latest()
            self.assertNotIsInstance(frame, str, frame)
            self.assertEqual(frame.gray.gray_args, (bytes([76, 150]), 1, 2, 1))
        finally:
            with lock:
                state.close()
            owner.close()
            self.assertTrue(owner._closed.wait(3))

    def test_invalid_qt_frame_conversion_is_actionable(self):
        with self.assertRaisesRegex(ValueError, "Select another camera"):
            _normalize_video_frame(QVideoFrame(), 1)

    def test_opaque_native_device_id_is_lossless_not_ordinal_or_label(self):
        class Device:
            def __init__(self, native_id, label):
                self.native_id = native_id
                self.label = label
            def id(self):
                return QByteArray(self.native_id)
            def description(self):
                return self.label
        first = Device(b"\x00camera\xffone", "Same label")
        second = Device(b"camera-two", "Same label")
        self.assertNotEqual(_device_id(first), _device_id(second))
        self.assertEqual(bytes.fromhex(_device_id(first).removeprefix("qt:")), first.native_id)
        with patch("barry_gui.camera.QMediaDevices.videoInputs", return_value=[first, second]):
            before, native = _enumerate_devices()
        with patch("barry_gui.camera.QMediaDevices.videoInputs", return_value=[second, first, first]):
            after, _ = _enumerate_devices()
        self.assertEqual(before, after)
        self.assertEqual(len(after), 2)
        self.assertIs(native[_device_id(first)], first)
        with self.assertRaisesRegex(ValueError, "native device ID"):
            _device_id(Device(b"", "Camera"))


if __name__ == "__main__":
    unittest.main()

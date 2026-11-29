# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Shown-widget model boundaries with a gated owner, not recognition evidence."""
import hashlib
import re
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

from barry import SymbologySelection

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QObject, Qt, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QGraphicsPixmapItem, QGraphicsPolygonItem,
                                   QGraphicsRectItem, QGraphicsSimpleTextItem)
except ImportError:
    QObject = None


@unittest.skipIf(QObject is None, "Install the gui extra")
class DesktopUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def pump(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            self.application.processEvents()
            if predicate():
                return
            threading.Event().wait(.002)
        self.fail("Desktop event condition timed out")

    def setUp(self):
        import barry
        from barry.native import BackendInfo
        from barry_gui.worker import ScanWorker
        from barry_gui.app import BarryWindow
        class Camera(QObject):
            devices_changed = Signal(object)
            frame_ready = Signal(object)
            state_changed = Signal(str)
            error = Signal(str)
            state = "stopped"
            is_closed = True
            def refresh_devices(self):
                self.devices_changed.emit([])
            def stop(self):
                self.state = "stopped"
                self.state_changed.emit(self.state)
            def close(self):
                self.stop()
            def freeze(self):
                self.state = "frozen"
                self.state_changed.emit(self.state)
            def resume(self):
                self.state = "running"
                self.state_changed.emit(self.state)
            def start(self, _):
                self.resume()
        calls = self.calls = []
        class Engine:
            backend_info = BackendInfo(Path("/controlled/libbarry"), "linux-x86_64", 16, 6, 0xfee70)
            execution_info = barry.ExecutionInfo(1, 1, 0, 0, 0)
            localization_ms = .01
            def scan_gray(self, data, width, height, stride, *, submitted_at, **options):
                calls.append(("detect", data, options))
                return barry.DecodingResult((), True, "complete", .1, self.localization_ms)
            def find_regions_gray(self, data, width, height, stride, *, submitted_at, **options):
                calls.append(("regions", data, options))
                return barry.LocalizationResult((), True, "complete", .1)
            def close(self):
                pass
        self.engine = Engine
        self.patches = [patch("barry_gui.app.ScanWorker", lambda: ScanWorker(Engine)),
                        patch("barry_gui.app.CameraController", Camera)]
        for item in self.patches:
            item.start()
        self.window = BarryWindow()
        self.window.show()
        self.pump(lambda: self.window.backend_ready)
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name).resolve()

    def tearDown(self):
        self.window.close()
        self.pump(lambda: all(owner.is_closed for owner in
                  (self.window.worker, self.window.image_reader, self.window.catalog_reader))
                  and not self.window.isVisible())
        self.application.processEvents()
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def image(self, name="image.png"):
        from PIL import Image
        path = self.root / name
        Image.new("L", (8, 8), 120).save(path)
        return path

    def open(self, path):
        self.window.open_path(path)
        self.pump(lambda: self.window.state.identity is not None)

    def assert_overlays(self, view, shapes=(), labels=()):
        items = [item for item in view.scene().items() if not isinstance(item, QGraphicsPixmapItem)]
        text = [item.text() for item in items if isinstance(item, QGraphicsSimpleTextItem)]
        geometry = [item for item in items if not isinstance(item, QGraphicsSimpleTextItem)]
        self.assertCountEqual([type(item) for item in geometry], shapes)
        self.assertCountEqual(text, labels)
        return geometry

    def test_overlay_modes_follow_pending_and_current_analysis(self):
        import barry
        from barry_gui.view import OverlayMode

        corners = (2., 1., 7., 2., 6., 7., 1., 6.)
        record = barry.DecodedBarcode("payload", "CODE_128", 1, 1, 7, 7, corners, 2, 9, .01)
        detected = barry.DecodingResult((record,), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        path = self.image()
        self.open(path)
        sidecar, _ = self.write_manual_reference(path)
        window = self.window
        window.load_references(sidecar)
        self.pump(lambda: bool(window.state.references))
        bounds, decodes = window.bounds_button, window.decodes_button

        def click(control):
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)

        if not bounds.isChecked():
            click(bounds)
        reference_label = "Reference (incomplete) 1"
        self.assert_overlays(window.preview, (QGraphicsRectItem,), (reference_label,))
        entered, release = threading.Event(), threading.Event()

        def scan(*_, **__):
            entered.set()
            release.wait(5)
            return detected

        with patch.object(self.engine, "scan_gray", side_effect=scan):
            try:
                window.detect_button.click()
                self.pump(entered.is_set)
                self.assertIsNone(window.analyzed.frame)
                click(bounds)
                self.assertIs(window.overlay_mode, OverlayMode.NONE)
                self.assertFalse(bounds.isChecked() or decodes.isChecked())
                self.assert_overlays(window.preview)
            finally:
                release.set()
            self.pump(lambda: window.state.result is detected)

        self.assertIsInstance(window.analyzed.scene().items()[0], QGraphicsPixmapItem)
        self.assert_overlays(window.analyzed)
        self.assertEqual(window.results_table.item(0, 1).text(), "payload")
        click(decodes)
        self.assertIs(window.overlay_mode, OverlayMode.DECODES)
        self.assertTrue(decodes.isChecked())
        self.assert_overlays(window.preview)
        polygon, = self.assert_overlays(window.analyzed, (QGraphicsPolygonItem,), ("Native 1",))
        self.assertEqual(tuple(coordinate for point in polygon.polygon()
                               for coordinate in (point.x(), point.y())), corners)
        self.assertEqual(polygon.pen().color().name(), "#00cc70")
        self.assertIs(polygon.pen().style(), Qt.PenStyle.SolidLine)
        self.assertTrue(polygon.pen().isCosmetic())
        click(decodes)
        self.assertIs(window.overlay_mode, OverlayMode.NONE)
        self.assertFalse(decodes.isChecked())
        self.assert_overlays(window.analyzed)

        click(bounds)
        self.assertIs(window.overlay_mode, OverlayMode.BOUNDS)
        self.assertTrue(bounds.isChecked())
        rects = self.assert_overlays(window.analyzed, (QGraphicsRectItem, QGraphicsRectItem),
                                     ("Native 1", reference_label))
        pens = {rect.pen().color().name(): rect.pen() for rect in rects}
        self.assertEqual(set(pens), {"#00cc70", "#ffb300"})
        self.assertIs(pens["#ffb300"].style(), Qt.PenStyle.DashLine)
        self.assertTrue(pens["#ffb300"].isCosmetic())
        window.show_references.click()
        rect, = self.assert_overlays(window.analyzed, (QGraphicsRectItem,), ("Native 1",))
        self.assertEqual(rect.rect().getRect(), (1., 1., 6., 6.))
        self.assert_overlays(window.preview)
        self.assertEqual(window.reference_table.rowCount(), 1)

        click(decodes)
        self.assertFalse(bounds.isChecked())
        with patch.object(self.engine, "find_regions_gray", return_value=localized):
            window.regions_button.click()
            self.pump(lambda: window.state.result is localized)
        self.assertEqual(window.results_table.item(0, 1).text(), "Geometry only")
        self.assert_overlays(window.analyzed)
        click(bounds)
        self.assertFalse(decodes.isChecked())
        self.assert_overlays(window.analyzed, (QGraphicsRectItem,), ("Native 1",))

    def test_scanner_and_results_show_only_their_own_widgets(self):
        import barry
        from PySide6.QtWidgets import QLabel, QTabWidget

        window = self.window
        path = self.image()
        self.open(path)
        sidecar, _ = self.write_manual_reference(path)
        window.load_references(sidecar)
        self.pump(lambda: bool(window.state.references))
        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        text = "<b>0123</b>"
        records = (
            barry.DecodedBarcode(text, "CODE_128", 1, 1, 7, 7, corners, 1, 0, .01),
            barry.DecodedBarcode("", "CODE_39", 1, 1, 7, 7, corners, 1, 0, .01),
            barry.DecodedBarcode("", "DOTCODE", 1, 1, 7, 7, corners, 1, 0, .01,
                                 dotcode_info=barry.DotCodeInfo(b"\0\xff", False, 13, 12, 3,
                                                               0, False, False, None, (), None, None)),
        )
        result = barry.DecodingResult(records, True, "complete", .1, .01)
        with patch.object(self.engine, "scan_gray", return_value=result) as scan:
            window.detect_button.click()
            self.pump(lambda: window.state.result is result)
            self.assertTrue(window.scanner_button.isChecked())
            self.assertFalse(window.results_button.isChecked())
            self.assertTrue(window.preview.isVisible() and window.analyzed.isVisible())
            self.assertTrue(window.summary.isVisible())
            self.assertGreater(window.summary.mapToGlobal(window.summary.rect().topLeft()).x(),
                               window.analyzed.mapToGlobal(window.analyzed.rect().topLeft()).x())
            self.assertIs(window.summary.textFormat(), Qt.TextFormat.PlainText)
            self.assertEqual(window.summary.textInteractionFlags(), Qt.TextInteractionFlag.NoTextInteraction)
            self.assertEqual(window.summary.text(),
                             f"CODE_128\n{text}\n\nCODE_39\n(empty text)\n\nDotCode\nText unavailable")
            self.assertFalse(window.results_table.isVisible() or window.decoded_text.isVisible())
            analyzed = window.analyzed.frame

            QTest.mouseClick(window.results_button, Qt.MouseButton.LeftButton)
            self.assertTrue(window.results_button.isChecked())
            self.assertFalse(window.scanner_button.isChecked())
            self.assertTrue(window.findChild(QLabel, "appTitle").isVisible())
            self.assertTrue(window.library_version.isVisible())
            self.assertFalse(window.preview.isVisible() or window.analyzed.isVisible()
                             or window.summary.isVisible() or window.detect_button.isVisible())
            self.assertTrue(window.results_table.isVisible() and window.decoded_text.isVisible())
            self.assertIn("Binary (2 bytes): 00ff", window.decoded_text.toPlainText())
            self.assertIn("incomplete", window.reference_notice.text())
            self.assertTrue(window.reference_notice.isVisible())
            window.findChild(QTabWidget).setCurrentWidget(window.reference_table)
            self.assertTrue(window.reference_table.isVisible())
            self.assertEqual(window.reference_table.rowCount(), 1)

            QTest.mouseClick(window.scanner_button, Qt.MouseButton.LeftButton)
            self.assertTrue(window.analyzed.isVisible() and window.summary.isVisible())
            self.assertIs(window.analyzed.frame, analyzed)
            self.assertIs(window.state.result, result)
            scan.assert_called_once()

    def test_header_uses_installed_release_or_frozen_manifest(self):
        from importlib.metadata import PackageNotFoundError
        from barry_gui.app import BarryWindow

        native = self.root / "native"
        native.mkdir()
        manifest = native / "native-manifest.json"
        manifest.write_text(json.dumps({"library_version": "3.2.1"}), encoding="utf-8")
        for bundle, missing, expected in (
                (None, False, "Barry v2.4.6"),
                (None, True, "Barry version unavailable"),
                (self.root, False, "Barry v3.2.1"),
                (self.root / "missing", False, "Barry version unavailable")):
            with (self.subTest(bundle=bundle, missing=missing),
                  patch.object(sys, "_MEIPASS", bundle, create=True),
                  patch("barry_gui.app.metadata.version", return_value="2.4.6",
                        side_effect=PackageNotFoundError if missing else None) as version):
                window = BarryWindow()
                try:
                    window.show()
                    self.assertEqual(window.library_version.text(), expected)
                    window.results_button.click()
                    self.assertTrue(window.library_version.isVisible())
                    self.assertEqual(window.library_version.text(), expected)
                    if bundle is None:
                        version.assert_called_once_with("barry-scanner")
                    else:
                        version.assert_not_called()
                finally:
                    window.close()
                    self.pump(lambda: not window.isVisible())

    def test_switch_restarts_only_unaccepted_still_or_frozen_operation(self):
        import barry
        from barry_gui.model import Frame

        window = self.window
        for frozen in (False, True):
            with self.subTest(frozen=frozen):
                if frozen:
                    window.start_camera()
                    window.cancel()
                    window.camera.frame_ready.emit(Frame(100, barry.GrayFrame.packed(bytes(64), width=8, height=8)))
                else:
                    self.open(self.image())
                original = window.state.source
                entered, released, restarted, finish = (threading.Event() for _ in range(4))
                completed = barry.DecodingResult((), True, "complete", .3, .01)
                stale = barry.DecodingResult((), False, "deadline", .2, .01)
                calls = []

                def scan(data, *_, **__):
                    calls.append(data)
                    if len(calls) == 1:
                        entered.set()
                        released.wait(4)
                        return stale
                    restarted.set()
                    finish.wait(4)
                    return completed

                with (patch.object(self.engine, "scan_gray", side_effect=scan),
                      patch.object(window.worker, "submit", wraps=window.worker.submit) as submit):
                    try:
                        if frozen:
                            window.camera.freeze()
                        else:
                            window.detect_button.click()
                        self.pump(entered.is_set)
                        window.results_button.click()
                        self.assertIsNone(window.state.result)
                        submit.assert_called_once_with(original)
                        window.scanner_button.click()
                        released.set()
                        self.pump(restarted.is_set)
                        window.poll()
                        self.assertIsNone(window.state.result)
                        finish.set()
                        self.pump(lambda: window.state.result is completed)
                        self.assertIs(window.analyzed.frame, original)
                        self.assertEqual(calls, [original.gray.gray_args[0]] * 2)

                        window.results_button.click()
                        window.scanner_button.click()
                        self.assertEqual(submit.call_count, 2)
                        self.assertIs(window.state.result, completed)
                    finally:
                        released.set()
                        finish.set()

    def test_results_retires_camera_work_and_admits_only_fresh_live_frames(self):
        import barry
        from barry_gui.model import Frame

        window = self.window
        frames = [Frame(n, barry.GrayFrame.packed(bytes([n]) * 64, width=8, height=8))
                  for n in range(1, 8)]
        accepted = barry.DecodingResult((), True, "complete", .1, .01)
        delayed = barry.DecodingResult((), False, "deadline", .2, .01)
        calls = []
        entered, release = threading.Event(), threading.Event()

        def scan(data, *_, **__):
            calls.append(data[0])
            if data[0] == 2:
                entered.set()
                release.wait(4)
                return delayed
            return accepted

        signal = window.camera.frame_ready
        with (patch.object(self.engine, "scan_gray", side_effect=scan),
              patch.object(window.worker, "submit", wraps=window.worker.submit) as submit):
            try:
                window.start_camera()
                signal.emit(frames[0])
                self.pump(lambda: window.state.result is accepted)
                signal.emit(frames[1])
                self.pump(entered.is_set)
                signal.emit(frames[2])
                window.results_button.click()
                signal.emit(frames[3])
                window.camera.state_changed.emit("frozen")  # retired transition; capture still running
                self.assertIs(window.preview.frame, frames[2])
                self.assertIs(window.analyzed.frame, frames[0])
                self.assertIs(window.state.result, accepted)
                self.assertEqual(submit.call_count, 3)

                window.scanner_button.click()
                self.assertEqual(submit.call_count, 3)
                signal.emit(frames[4])
                release.set()
                self.pump(lambda: window.analyzed.frame is frames[4])
                self.assertEqual(calls, [1, 2, 5])
                self.assertIs(window.state.result, accepted)

                window.results_button.click()
                window.camera.error.emit("Capture failed")
                self.assertIs(window.state.result, accepted)
                self.assertIs(window.analyzed.frame, frames[4])
                window.scanner_button.click()
                signal.emit(frames[5])
                self.assertIs(window.preview.frame, frames[5])
                self.assertEqual(submit.call_count, 4)

                window.detect_button.click()
                self.pump(lambda: window.analyzed.frame is frames[5])
                window.cancel()
                window.results_button.click()
                window.scanner_button.click()
                signal.emit(frames[6])
                self.assertIs(window.preview.frame, frames[6])
                self.assertEqual(submit.call_count, 5)
                self.assertIsNone(window.state.result)
            finally:
                release.set()

    def test_close_waits_for_acknowledged_reader_thread_to_exit(self):
        owner = self.window.image_reader
        release = threading.Event()
        acknowledge = owner.closed.set

        def hold_after_acknowledgement():
            acknowledge()
            release.wait(5)

        with patch.object(owner.closed, "set", side_effect=hold_after_acknowledgement):
            try:
                self.window.close()
                self.pump(lambda: all(reader.closed.is_set() for reader in
                          (self.window.worker, self.window.image_reader, self.window.catalog_reader)))
                self.window.poll()
                self.assertTrue(owner._thread.is_alive())
                self.assertFalse(owner.is_closed)
                self.assertTrue(self.window.isVisible())
            finally:
                release.set()
                self.pump(lambda: owner.is_closed and not self.window.isVisible())

    def test_open_navigation_settings_explicit_operations_and_clearing(self):
        first, second = self.image("a.png"), self.image("b.png")
        self.window.open_path(self.root)
        self.pump(lambda: self.window.state.identity is not None)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.window.state.path, first)
        self.window.regions_budget.setValue(17)
        self.window.detect_budget.setValue(1)
        self.window.cap.setValue(7)
        self.window.analyze("regions")
        self.pump(lambda: self.window.state.result is not None)
        self.assertEqual(self.calls[-1][0], "regions")
        from barry import SUPPORTED_SYMBOLOGIES
        default = SymbologySelection(SUPPORTED_SYMBOLOGIES)
        self.assertEqual(self.calls[-1][2], {"budget_ms": 17, "max_regions": 7,
                                          "symbologies": default})
        self.window.analyze("detect")
        self.pump(lambda: self.window.state.result is not None)
        self.assertEqual(self.calls[-1][2], {"budget_ms": 1, "max_regions": 7,
                                          "symbologies": default})
        self.assertIs(self.window.analyzed.frame, self.window.state.analyzed)
        self.window.navigate(1)
        self.assertIsNone(self.window.state.result)
        self.assertIsNone(self.window.analyzed.frame)
        self.pump(lambda: self.window.state.identity is not None)
        self.assertEqual(self.window.state.path, second)
        self.assertEqual(len(self.calls), 2)
        self.window.analyze("detect")
        self.window.cancel()
        for _ in range(5):
            self.application.processEvents()
        self.assertIsNone(self.window.state.result)
        self.assertIsNone(self.window.analyzed.frame)

    def test_actual_format_menu_large_budget_and_empty_selection_clear_stale_output(self):
        self.open(self.image())
        self.window.detect_budget.setValue(5000)
        for name, action in self.window.format_actions.items():
            action.setChecked(name == "QR_CODE")
        self.assertEqual(self.calls, [])
        self.window.analyze("detect")
        self.pump(lambda: self.window.state.result is not None)
        self.assertEqual(self.calls[-1][2]["budget_ms"], 5000)
        self.assertEqual(self.calls[-1][2]["symbologies"], SymbologySelection(("QR_CODE",)))
        self.window.format_actions["QR_CODE"].setChecked(False)
        self.assertIsNone(self.window.state.result)
        self.assertIsNone(self.window.analyzed.frame)
        self.assertEqual(len(self.calls), 1)
        self.window.analyze("detect")
        self.pump(lambda: self.window.state.result is not None)
        self.assertEqual(self.calls[-1][2]["symbologies"], SymbologySelection(()))

    def test_pdf_menu_selection_reaches_scan_and_localize_and_invalidates(self):
        self.open(self.image())
        window = self.window
        self.assertIn("PDF417", window.format_actions)
        self.assertNotIn("MICROPDF417", window.format_actions)
        standard = window.family_subtype_actions["PDF417"]["STANDARD"]
        micro = window.family_subtype_actions["PDF417"]["MICROPDF417"]
        self.assertEqual(standard.text(), "Standard PDF417 (Full and Compact)")
        self.assertTrue(standard.isChecked() and micro.isChecked())
        for name, action in window.format_actions.items():
            action.setChecked(name == "PDF417")
        micro.trigger()
        selected = SymbologySelection(("PDF417",), pdf417_subtypes=("STANDARD",))
        for operation in ("detect", "regions"):
            window.analyze(operation)
            self.pump(lambda: window.state.result is not None)
            self.assertEqual(self.calls[-1][0], operation)
            self.assertEqual(self.calls[-1][2]["symbologies"], selected)
        window.format_actions["PDF417"].trigger()
        self.assertEqual(window.state.settings.symbologies,
                         SymbologySelection((), pdf417_subtypes=("STANDARD",)))
        self.assertFalse(window.family_subtype_menus["PDF417"].isEnabled())
        self.assertFalse(standard.isEnabled() or micro.isEnabled())
        self.assertTrue(standard.isChecked())
        self.assertFalse(micro.isChecked())
        self.assertIsNone(window.state.result)
        self.assertIsNone(window.analyzed.frame)
        self.assertEqual(window.results_table.rowCount(), 0)
        self.assertEqual(window.decoded_text.toPlainText(), "")
        window.format_actions["PDF417"].trigger()
        self.assertEqual(window.state.settings.symbologies, selected)
        self.assertTrue(standard.isEnabled() and micro.isEnabled())
        standard.trigger()
        self.assertEqual(window.state.settings.symbologies,
                         SymbologySelection(("PDF417",), pdf417_subtypes=()))
        self.assertEqual(len(self.calls), 2)

    def test_micro_qr_toggle_preserves_exact_copy_and_retires_in_flight_reply(self):
        import barry

        window = self.window
        self.open(self.image())
        qr = window.family_subtype_actions["QR_CODE"]
        self.assertEqual(tuple(qr), barry.QR_SUBTYPES)
        self.assertTrue(all(action.isChecked() for action in qr.values()))
        for name, action in window.format_actions.items():
            action.setChecked(name == "QR_CODE")
        qr["MODEL_1"].trigger()
        micro = qr["MICRO_QR"]
        text = "00123"
        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        record = barry.DecodedBarcode(text, "QR_CODE", 1, 1, 7, 7, corners, 1, 0, .01,
            qr_info=barry.QRInfo(1, "DETECTION_ONLY", 0, 0, 0, -1, -1, 0, -1, subtype="MICRO_QR"))
        detected = barry.DecodingResult((record,), True, "complete", .1, .01)
        empty = barry.DecodingResult((), True, "complete", .1, .01)
        received = []
        started, release = threading.Event(), threading.Event()
        regions_started, regions_release = threading.Event(), threading.Event()

        def scan(*_, **options):
            selection = options["symbologies"]
            received.append(selection)
            if len(received) == 3:
                started.set()
                release.wait(3)
            return detected if "MICRO_QR" in selection.qr_subtypes else empty

        def find_regions(*_, **options):
            regions_started.set()
            regions_release.wait(3)
            return barry.LocalizationResult((), True, "complete", .1)

        selected = SymbologySelection(("QR_CODE",), qr_subtypes=("MODEL_2", "MICRO_QR"))
        excluded = SymbologySelection(("QR_CODE",), qr_subtypes=("MODEL_2",))
        table = window.results_table
        copy, = table.actions()
        with (patch.object(self.engine, "scan_gray", side_effect=scan) as detect,
              patch.object(self.engine, "find_regions_gray", side_effect=find_regions) as regions):
            try:
                window.detect_button.click()
                self.pump(lambda: window.state.result is detected)
                self.assertEqual(table.item(0, 0).text(), "QR Code (Micro QR)")
                self.assertEqual(table.item(0, 2).text(), f"1,1–7,7; {corners}")
                self.assertEqual(window.decoded_text.toPlainText(), f"QR Code (Micro QR): {text}")
                self.assertEqual(json.loads(window.payload.toPlainText())["barcodes"][0]["qr_info"]["subtype"],
                                 "MICRO_QR")
                window.results_button.click()
                self.assertTrue(table.isVisible())
                table.item(0, 1).setSelected(True)
                copy.trigger()
                self.assertEqual(QApplication.clipboard().text(), text)
                window.scanner_button.click()

                micro.trigger()
                self.assertIsNone(window.analyzed.frame)
                self.assertEqual(window.decoded_text.toPlainText(), "")
                self.assertEqual(window.payload.toPlainText(), "")
                self.assertEqual(table.rowCount(), 0)
                self.assertFalse(copy.isEnabled())
                detect.assert_called_once()
                window.detect_button.click()
                self.pump(lambda: window.state.result is empty)

                micro.trigger()
                window.detect_button.click()
                self.pump(started.is_set)
                window.format_actions["QR_CODE"].trigger()
                self.assertFalse(micro.isEnabled())
                self.assertTrue(micro.isChecked())
                self.assertEqual(window.state.settings.symbologies,
                                 SymbologySelection((), qr_subtypes=("MODEL_2", "MICRO_QR")))
                release.set()
                window.regions_button.click()
                self.pump(regions_started.is_set)
                self.assertIsNone(window.state.result)
                self.assertIsNone(window.analyzed.frame)
                self.assertEqual(table.rowCount(), 0)
                self.assertEqual(window.decoded_text.toPlainText(), "")
                self.assertFalse(copy.isEnabled())
                self.assertEqual(received, [selected, excluded, selected])
                self.assertEqual(regions.call_args.kwargs["symbologies"],
                                 SymbologySelection((), qr_subtypes=("MODEL_2", "MICRO_QR")))
                regions_release.set()
                self.pump(lambda: isinstance(window.state.result, barry.LocalizationResult))

                window.format_actions["QR_CODE"].trigger()
                window.detect_button.click()
                self.pump(lambda: window.state.result is detected)
                self.assertEqual(received, [selected, excluded, selected, selected])
                self.assertEqual(table.item(0, 1).text(), text)
            finally:
                release.set()
                regions_release.set()

    def test_ambiguous_databar_display_is_independent_of_which_switch_matches(self):
        import barry

        window = self.window
        self.open(self.image())
        actions = window.family_subtype_actions["GS1_DATABAR"]
        self.assertEqual(tuple(actions), barry.DATABAR_SUBTYPES)
        self.assertTrue(all(action.isChecked() for action in actions.values()))
        for name, action in window.format_actions.items():
            action.setChecked(name == "GS1_DATABAR")
        text = "0113112345678906"
        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        table = window.results_table
        copy, = table.actions()
        for variants, layout, label, rows in (
            (("OMNIDIRECTIONAL", "TRUNCATED"), "OMNIDIRECTIONAL_OR_TRUNCATED",
             "Omnidirectional or Truncated", 1),
            (("STACKED", "STACKED_OMNIDIRECTIONAL"), "STACKED_UNSPECIFIED",
             "Stacked (unspecified)", 2),
        ):
            record = barry.DecodedBarcode(text, "GS1_DATABAR", 1, 1, 7, 7, corners, 2, 5, .01,
                data_bar_info=barry.DataBarInfo(layout, rows, "LINKED_UNREAD", len(text), None, ()))
            detected = barry.DecodingResult((record,), True, "complete", .1, .01)
            with patch.object(self.engine, "scan_gray", return_value=detected) as detect:
                for subtype in variants:
                    with self.subTest(subtype=subtype):
                        for name, action in actions.items():
                            action.setChecked(name == subtype)
                        window.detect_button.click()
                        self.pump(lambda: window.state.result is detected)
                        self.assertEqual(detect.call_args.kwargs["symbologies"],
                                         SymbologySelection(("GS1_DATABAR",), databar_subtypes=(subtype,)))
                        displayed = f"GS1 DataBar ({label} · Linked component unread — primary only)"
                        self.assertEqual(table.item(0, 0).text(), displayed)
                        self.assertEqual(window.decoded_text.toPlainText(), f"{displayed}: {text}")
                        table.item(0, 1).setSelected(True)
                        copy.trigger()
                        self.assertEqual(QApplication.clipboard().text(), text)
        reset, = [action for action in window.format_button.menu().actions()
                  if action.objectName() == "resetFormats"]
        reset.trigger()
        self.assertTrue(all(action.isChecked() for action in actions.values()))
        self.assertEqual(window.state.settings.symbologies, SymbologySelection(barry.SUPPORTED_SYMBOLOGIES))
        self.assertEqual(table.rowCount(), 0)
        self.assertFalse(copy.isEnabled())

    def test_databar_linked_component_toggle_snapshots_selection_and_retires_an_inflight_scan(self):
        import barry

        window = self.window
        self.open(self.image())
        for name, action in window.format_actions.items():
            action.setChecked(name == "GS1_DATABAR")
        parent = window.format_actions["GS1_DATABAR"]
        linked = window.databar_read_linked_component
        subtypes = window.family_subtype_actions["GS1_DATABAR"]
        self.assertNotIn(linked, subtypes.values())
        self.assertTrue(linked.isChecked())
        subtypes["LIMITED"].trigger()
        selected = tuple(name for name, action in subtypes.items() if action.isChecked())
        on = SymbologySelection(("GS1_DATABAR",), databar_subtypes=selected)
        off = SymbologySelection(("GS1_DATABAR",), databar_subtypes=selected,
                                 databar_read_linked_component=False)
        combined = barry.DecodedBarcode("10ABC\x1d21123", "GS1_DATABAR", 1, 1, 7, 7,
            (1., 1., 7., 1., 7., 7., 1., 7.), 2, 5, .01,
            data_bar_info=barry.DataBarInfo("EXPANDED", 1, "CC_B", 5, 6, ()))
        primary = barry.DecodedBarcode("10ABC", "GS1_DATABAR", 1, 4, 7, 7,
            (1., 4., 7., 4., 7., 7., 1., 7.), 2, 5, .01,
            data_bar_info=barry.DataBarInfo("EXPANDED", 1, "LINKED_UNREAD", 5, None, ()))
        both = barry.DecodingResult((combined,), True, "complete", .1, .01)
        only = barry.DecodingResult((primary,), True, "complete", .1, .01)
        entered, release = threading.Event(), threading.Event()
        received = []

        def scan(*_, **options):
            selection = options["symbologies"]
            received.append(selection)
            if len(received) == 2:
                entered.set()
                release.wait(3)
            return both if selection.databar_read_linked_component else only

        with patch.object(self.engine, "scan_gray", side_effect=scan):
            try:
                window.detect_button.click()
                self.pump(lambda: window.state.result is both)
                self.assertIn("CC-B", window.decoded_text.toPlainText())
                window.detect_button.click()
                self.pump(entered.is_set)
                linked.trigger()
                self.assertTrue(parent.isChecked())
                self.assertEqual(window.state.settings.symbologies, off)
                self.assertIsNone(window.state.result)
                self.assertEqual(window.decoded_text.toPlainText(), "")
                parent.trigger()
                self.assertFalse(linked.isEnabled())
                self.assertFalse(linked.isChecked())
                self.assertEqual(window.state.settings.symbologies, SymbologySelection(
                    (), databar_subtypes=selected, databar_read_linked_component=False))
                parent.trigger()
                self.assertTrue(linked.isEnabled())
                window.detect_button.click()
                release.set()
                self.pump(lambda: window.state.result is only)
                self.assertIn("Linked component unread — primary only", window.decoded_text.toPlainText())
                self.assertNotIn("21123", window.decoded_text.toPlainText())
                linked.trigger()
                window.detect_button.click()
                self.pump(lambda: window.state.result is both)
                self.assertEqual(received, [on, on, off, on])
                linked.trigger()
                window._reset_formats()
                self.assertTrue(linked.isChecked())
                self.assertEqual(window.state.settings.symbologies, SymbologySelection(barry.SUPPORTED_SYMBOLOGIES))
            finally:
                release.set()

    def test_retail_menu_snapshots_nested_controls_and_shows_exact_owned_suffix(self):
        import barry

        text = "400638133393105"
        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        retail = barry.DecodedBarcode(text, "EAN_UPC", 1, 1, 7, 7, corners, 2, 9, .01,
                                      ean_upc_info=barry.EanUpcInfo("EAN_13", "05"))
        detected = barry.DecodingResult((retail,), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        self.open(self.image())
        self.assertEqual(self.window.format_actions["EAN_UPC"].text(), "EAN/UPC")
        self.assertFalse(set(barry.EAN_UPC_SUBTYPES).intersection(self.window.format_actions))
        self.assertEqual(tuple(self.window.policy_actions), barry.SUPPLEMENT_POLICIES)
        self.assertTrue(self.window.policy_actions["IGNORE"].isChecked())
        for name, action in self.window.format_actions.items():
            action.setChecked(name == "EAN_UPC")
        for name, action in self.window.subtype_actions.items():
            action.setChecked(name == "EAN_13")
        self.window.policy_actions["REQUIRE_2"].trigger()
        self.assertEqual(self.calls, [])
        nested = barry.EanUpcOptions(("EAN_13",), "REQUIRE_2")
        expected = SymbologySelection(("EAN_UPC",), nested)
        with patch.object(self.engine, "scan_gray", return_value=detected) as scan, \
             patch.object(self.engine, "find_regions_gray", return_value=localized) as regions:
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.assertEqual(scan.call_args.kwargs["symbologies"], expected)
            table = self.window.results_table
            self.assertEqual(table.item(0, 0).text(), "EAN/UPC (EAN-13)")
            self.assertEqual(table.item(0, 1).text(), text)
            self.assertEqual(self.window.decoded_text.toPlainText(), f"EAN/UPC (EAN-13): {text}\nSupplement: 05")
            document = json.loads(self.window.payload.toPlainText())
            self.assertEqual(document["barcodes"][0]["ean_upc_info"], {"subtype": "EAN_13", "supplement": "05"})
            table.item(0, 1).setSelected(True)
            copy, = table.actions()
            copy.trigger()
            self.assertEqual(QApplication.clipboard().text(), text)

            self.window.format_actions["EAN_UPC"].setChecked(False)
            self.assertEqual(self.window.state.settings.symbologies, SymbologySelection((), nested))
            self.assertTrue(self.window.subtype_actions["EAN_13"].isChecked())
            self.assertTrue(self.window.policy_actions["REQUIRE_2"].isChecked())
            self.assertFalse(self.window.subtype_actions["EAN_13"].isEnabled())
            self.assertFalse(self.window.policy_actions["REQUIRE_2"].isEnabled())
            self.assertIsNone(self.window.state.result)
            self.assertIsNone(self.window.analyzed.frame)
            self.assertFalse(copy.isEnabled())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")
            self.assertEqual(self.window.payload.toPlainText(), "")
            scan.assert_called_once()
            regions.assert_not_called()

            self.window.format_actions["EAN_UPC"].setChecked(True)
            self.window.analyze("regions")
            self.pump(lambda: self.window.state.result is localized)
            self.assertEqual(regions.call_args.kwargs["symbologies"], expected)
            self.assertEqual(table.item(0, 1).text(), "Geometry only")
            self.assertNotIn("ean_upc_info", self.window.payload.toPlainText())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")
            reset, = [action for action in self.window.format_button.menu().actions()
                      if action.objectName() == "resetFormats"]
            reset.trigger()
            self.assertEqual(self.window.state.settings.symbologies, SymbologySelection(barry.SUPPORTED_SYMBOLOGIES))
            self.assertEqual(table.rowCount(), 0)
            regions.assert_called_once()

    def test_retail_policy_change_retires_in_flight_reply_without_submitting(self):
        import barry

        self.open(self.image())
        started, release = threading.Event(), threading.Event()
        detected = barry.DecodingResult((), True, "complete", .1, .01)

        def held_scan(*_, **options):
            self.assertEqual(options["symbologies"].ean_upc.supplement, "IGNORE")
            started.set()
            release.wait(3)
            return detected

        with patch.object(self.engine, "scan_gray", side_effect=held_scan) as scan:
            try:
                self.window.analyze("detect")
                self.pump(started.is_set)
                previous_session = self.window.state.session
                self.window.policy_actions["READ_IF_FOUND"].trigger()
                self.assertGreater(self.window.state.session, previous_session)
                self.assertIsNone(self.window.state.result)
                release.set()
                self.window.analyze("regions")
                self.pump(lambda: isinstance(self.window.state.result, barry.LocalizationResult))
                self.assertEqual(self.calls[-1][2]["symbologies"].ean_upc.supplement, "READ_IF_FOUND")
                self.assertEqual(self.window.decoded_text.toPlainText(), "")
                scan.assert_called_once()
            finally:
                release.set()

    def test_itf_controls_preserve_bounds_block_invalid_work_and_clear_stale_details(self):
        import barry

        self.open(self.image())
        window = self.window
        self.assertEqual(window.format_actions["ITF"].text(), "ITF")
        self.assertNotIn("ITF_14", window.format_actions)
        self.assertEqual(tuple(window.itf_subtype_actions), barry.ITF_SUBTYPES)
        self.assertTrue(all(action.isChecked() for action in window.itf_subtype_actions.values()))
        self.assertEqual((window.itf_min_length.text(), window.itf_max_length.text()), ("", ""))
        for name, action in window.format_actions.items():
            action.setChecked(name == "ITF")
        for name, action in window.itf_subtype_actions.items():
            action.setChecked(name == "IATA_2_OF_5")
        window.itf_min_length.setText("5")
        window.itf_max_length.setText("5")
        exact = SymbologySelection(("ITF",), itf=barry.ItfOptions(("IATA_2_OF_5",), 5, 5))
        window.format_actions["ITF"].setChecked(False)
        self.assertEqual(window.state.settings.symbologies, SymbologySelection((), itf=exact.itf))
        self.assertFalse(window.itf_menu_action.isEnabled())
        self.assertFalse(window.itf_max_length.isEnabled())
        self.assertFalse(window.itf_subtype_actions["IATA_2_OF_5"].isEnabled())
        self.assertTrue(window.itf_subtype_actions["IATA_2_OF_5"].isChecked())
        self.assertEqual((window.itf_min_length.text(), window.itf_max_length.text()), ("5", "5"))
        window.format_actions["ITF"].setChecked(True)
        self.assertTrue(window.itf_max_length.isEnabled())
        self.assertEqual(self.calls, [])

        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        decoded = barry.DecodedBarcode("00123", "ITF", 1, 1, 7, 7, corners, 2, 9, .01,
                                       itf_info=barry.ItfInfo("IATA_2_OF_5"))
        detected = barry.DecodingResult((decoded,), True, "complete", .1, .01)
        empty = barry.DecodingResult((), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        started, release = threading.Event(), threading.Event()
        received = []

        def scan(*_, **options):
            selection = options["symbologies"]
            received.append(selection)
            if len(received) == 2:
                started.set()
                release.wait(3)
            return empty if selection.itf.max_length == 0 else detected

        with (patch.object(self.engine, "scan_gray", side_effect=scan) as detect,
              patch.object(self.engine, "find_regions_gray", return_value=localized) as regions):
            try:
                window.detect_button.click()
                self.pump(lambda: window.state.result is detected)
                self.assertEqual(received, [exact])
                table = window.results_table
                self.assertEqual(table.item(0, 0).text(), "ITF (IATA 2 of 5)")
                self.assertEqual(window.decoded_text.toPlainText(), "ITF (IATA 2 of 5): 00123")
                self.assertEqual(json.loads(window.payload.toPlainText())["barcodes"][0]["itf_info"],
                                 {"subtype": "IATA_2_OF_5"})
                table.item(0, 1).setSelected(True)
                copy, = table.actions()
                copy.trigger()
                self.assertEqual(QApplication.clipboard().text(), "00123")

                window.detect_button.click()
                self.pump(started.is_set)
                previous = window.state.session
                window.itf_max_length.setText("4")
                self.assertGreater(window.state.session, previous)
                for invalid in ("4", "-1", "abc", "2147483648"):
                    window.itf_max_length.setText(invalid)
                    self.assertTrue(window.settings_notice.isVisible())
                    self.assertIn("ITF maximum digits", window.settings_notice.text())
                    self.assertFalse(window.detect_button.isEnabled())
                    self.assertFalse(window.regions_button.isEnabled())
                    window.analyze("detect")
                    window.analyze("regions")
                self.assertIsNone(window.state.result)
                self.assertIsNone(window.analyzed.frame)
                self.assertFalse(copy.isEnabled())
                self.assertEqual(window.decoded_text.toPlainText(), "")
                self.assertEqual(window.payload.toPlainText(), "")
                release.set()
                self.assertEqual(received, [exact, exact])
                regions.assert_not_called()

                window.itf_min_length.clear()
                window.itf_max_length.setText("0")
                zero = SymbologySelection(("ITF",), itf=barry.ItfOptions(("IATA_2_OF_5",), max_length=0))
                self.assertFalse(window.settings_notice.isVisible())
                self.assertTrue(window.detect_button.isEnabled())
                window.regions_button.click()
                self.pump(lambda: window.state.result is localized)
                self.assertEqual(regions.call_args.kwargs["symbologies"], zero)
                self.assertEqual(table.item(0, 1).text(), "Geometry only")
                self.assertNotIn("itf_info", window.payload.toPlainText())
                self.assertEqual(window.decoded_text.toPlainText(), "")
                self.assertEqual(received, [exact, exact])
                window.detect_button.click()
                self.pump(lambda: window.state.result is empty)
                self.assertEqual(received[-1], zero)

                window.itf_max_length.clear()
                self.assertIsNone(window.state.result)
                self.assertEqual(detect.call_count, 3)
                window.detect_button.click()
                self.pump(lambda: window.state.result is detected)
                self.assertEqual(received[-1], SymbologySelection(
                    ("ITF",), itf=barry.ItfOptions(("IATA_2_OF_5",))))
                window._reset_formats()
                self.assertEqual(window.state.settings.symbologies, SymbologySelection(barry.SUPPORTED_SYMBOLOGIES))
                self.assertEqual((window.itf_min_length.text(), window.itf_max_length.text()), ("", ""))
                self.assertEqual(detect.call_count, 4)
            finally:
                release.set()

    def test_pdf_binary_and_exact_text_render_in_rows_and_decoded_field(self):
        import barry
        from barry.results import barcode_payload_display
        records = tuple(barry.DecodedBarcode(text, "PDF417", 1, 1, 7, 7,
            (1., 1., 7., 1., 7., 7., 1., 7.), 1, 0, .01,
            pdf417_info=barry.Pdf417Info(payload, has_text, variant,
                14 if variant == "micro" else 6, 1 if variant == "micro" else 2,
                None if variant == "micro" else 2, 7 if variant == "micro" else 8,
                0, 3 if variant == "full" else None,
                (barry.Pdf417ECI(0, 927, 3),) if variant == "full" else (), False, None))
            for variant, text, payload, has_text in (
                ("full", " 00\0é\x1d ", b" 00\0\xe9\x1d ", True),
                ("compact", "", b"", True),
                ("micro", "", b"\0\xff", False)))
        self.open(self.image())
        with patch.object(self.engine, "scan_gray",
                          return_value=barry.DecodingResult(records, False, "deadline", .1, .01)):
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is not None)
        self.assertIn("3 result(s) · partial · stop: deadline", self.window.status.text())
        labels = ("PDF417 (Standard — Full)", "PDF417 (Standard — Compact)", "PDF417 (MicroPDF417)")
        for index, (label, record) in enumerate(zip(labels, records, strict=True)):
            self.assertEqual(self.window.results_table.item(index, 0).text(), label)
            self.assertEqual(self.window.results_table.item(index, 1).text(), barcode_payload_display(record))
        self.assertEqual(self.window.results_table.item(1, 1).text(), "")
        self.assertEqual(self.window.results_table.item(2, 1).text(), "Binary (2 bytes): 00ff")
        self.assertEqual(self.window.decoded_text.toPlainText(),
                         "\n".join(f"{label}: {barcode_payload_display(record)}"
                                   for label, record in zip(labels, records, strict=True)))
        document = json.loads(self.window.payload.toPlainText())
        self.assertEqual(document["barcodes"][2]["pdf417_info"]["payload_bytes"]["hex"], "00ff")
        self.window.format_actions["PDF417"].setChecked(False)
        self.assertEqual(self.window.decoded_text.toPlainText(), "")
        self.assertEqual(self.window.payload.toPlainText(), "")

    def test_aztec_detect_shows_bytes_regions_show_only_geometry_and_toggle_clears(self):
        import barry
        payload = b"\0\xffA\0"
        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        record = barry.DecodedBarcode("", "AZTEC", 1, 1, 7, 7, corners, 1, 0, .01,
            aztec_info=barry.AztecInfo(payload, False, True, 1, 8, 0, 0, (),
                                      False, False, -1, 0, b""))
        region = barry.Region(1, 1, 7, 7, corners)
        self.open(self.image())
        self.assertIn("AZTEC", self.window.format_actions)
        for name, action in self.window.format_actions.items():
            action.setChecked(name == "AZTEC")
        detected = barry.DecodingResult((record,), True, "complete", .1, .01)
        localized = barry.LocalizationResult((region,), True, "complete", .1)
        with patch.object(self.engine, "scan_gray", return_value=detected) as scan, \
             patch.object(self.engine, "find_regions_gray", return_value=localized) as regions:
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.assertEqual(scan.call_args.kwargs["symbologies"], SymbologySelection(("AZTEC",)))
            self.assertEqual(self.window.results_table.item(0, 1).text(), "Binary (4 bytes): 00ff4100")
            self.assertEqual(self.window.decoded_text.toPlainText(), "Binary (4 bytes): 00ff4100")
            document = json.loads(self.window.payload.toPlainText())
            self.assertEqual(document["barcodes"][0]["aztec_info"]["payload_bytes"]["hex"], "00ff4100")
            self.window.analyze("regions")
            self.pump(lambda: self.window.state.result is localized)
            self.assertEqual(regions.call_args.kwargs["symbologies"], SymbologySelection(("AZTEC",)))
            self.assertEqual(self.window.results_table.item(0, 1).text(), "Geometry only")
            self.assertIn(str(corners), self.window.results_table.item(0, 2).text())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")
        self.window.format_actions["AZTEC"].setChecked(False)
        self.assertIsNone(self.window.state.result)
        self.assertIsNone(self.window.analyzed.frame)
        self.assertEqual(self.window.results_table.rowCount(), 0)
        self.assertEqual(self.window.payload.toPlainText(), "")

    def test_maxicode_formats_carrier_and_programming_label_clear_on_source_change(self):
        import barry

        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        carrier = barry.DecodedBarcode("A\x1dB", "MAXICODE", 1, 1, 7, 7, corners, 1, 0, .01,
            maxicode_info=barry.MaxiCodeInfo(b"A\x1dB", True, 2, "001234567", "840", "007",
                                            0, 0, (), -1, 0))
        programming = barry.DecodedBarcode("", "MAXICODE", 1, 1, 7, 7, corners, 1, 0, .01,
            maxicode_info=barry.MaxiCodeInfo(b"\x00\xff", False, 6, None, None, None,
                                            0, 0, ((0, 900001),), -1, 0))
        detected = barry.DecodingResult((carrier, programming), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        action = self.window.format_actions["MAXICODE"]
        self.assertEqual(action.text(), "MaxiCode")
        self.assertTrue(action.isChecked())
        for name, candidate in self.window.format_actions.items():
            candidate.setChecked(name == "MAXICODE")
        self.open(self.image())
        with patch.object(self.engine, "scan_gray", return_value=detected) as scan, \
             patch.object(self.engine, "find_regions_gray", return_value=localized) as regions:
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.assertEqual(scan.call_args.kwargs["symbologies"], SymbologySelection(("MAXICODE",)))
            self.assertEqual(self.window.results_table.item(0, 0).text(), "MaxiCode")
            self.assertEqual(self.window.results_table.item(0, 1).text(), "A\x1dB")
            self.assertEqual(self.window.results_table.item(1, 0).text(), "MaxiCode (scanner-programming data)")
            self.assertEqual(self.window.results_table.item(1, 1).text(), "Binary (2 bytes): 00ff")
            self.assertEqual(self.window.decoded_text.toPlainText(), "A\x1dB\nBinary (2 bytes): 00ff")
            document = json.loads(self.window.payload.toPlainText())
            info = document["barcodes"][0]["maxicode_info"]
            self.assertEqual((info["postal_code"], info["country_code"], info["service_class"]),
                             ("001234567", "840", "007"))
            info = document["barcodes"][1]["maxicode_info"]
            self.assertEqual(info["payload_bytes"], {"hex": "00ff", "length": 2})
            self.assertEqual(info["eci_controls"], [[0, 900001]])

            self.window.analyze("regions")
            self.pump(lambda: self.window.state.result is localized)
            self.assertEqual(regions.call_args.kwargs["symbologies"], SymbologySelection(("MAXICODE",)))
            self.assertEqual(self.window.results_table.item(0, 1).text(), "Geometry only")
            self.assertNotIn("maxicode_info", self.window.payload.toPlainText())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")

            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.open(self.image("replacement.png"))
            self.assertEqual(self.window.state.settings.symbologies, SymbologySelection(("MAXICODE",)))
            self.assertEqual([name for name, candidate in self.window.format_actions.items() if candidate.isChecked()],
                             ["MAXICODE"])
            self.assertIsNone(self.window.state.result)
            self.assertIsNone(self.window.analyzed.frame)
            self.assertEqual(self.window.results_table.rowCount(), 0)
            self.assertEqual(self.window.payload.toPlainText(), "")
            self.assertEqual(self.window.decoded_text.toPlainText(), "")

    def test_dotcode_detect_shows_exact_binary_and_clears_on_find_regions(self):
        import barry
        from PySide6.QtCore import Qt

        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        text = "10ABC\x1d21123"
        textual = barry.DecodedBarcode(text, "DOTCODE", 1, 1, 7, 7, corners, 1, 0, .01,
            dotcode_info=barry.DotCodeInfo(text.encode(), True, 17, 16, 1, 0, True,
                                           False, None, (), None, None))
        opaque = barry.DecodedBarcode("", "DOTCODE", 1, 1, 7, 7, corners, 1, 0, .01,
            dotcode_info=barry.DotCodeInfo(b"\0\xffA\0", False, 13, 12, 3, 0, False,
                                           False, None, ((0, 899),), None, None))
        detected = barry.DecodingResult((textual, opaque), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        self.open(self.image())
        action = self.window.format_actions["DOTCODE"]
        self.assertEqual(action.text(), "DotCode")
        self.assertTrue(action.isChecked())
        for name, candidate in self.window.format_actions.items():
            candidate.setChecked(name == "DOTCODE")
        with patch.object(self.engine, "scan_gray", return_value=detected) as scan, \
             patch.object(self.engine, "find_regions_gray", return_value=localized) as regions:
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.assertEqual(scan.call_args.kwargs["symbologies"], SymbologySelection(("DOTCODE",)))
            item = self.window.results_table.item(0, 1)
            self.assertEqual(item.text(), "10ABC<GS>21123")
            self.assertEqual(item.data(Qt.ItemDataRole.UserRole), text)
            presentation = self.window.decoded_text.toPlainText()
            self.assertIn("GS1", presentation)
            self.assertIn("ECI 899@0", presentation)
            self.assertIn("Binary (4 bytes): 00ff4100", presentation)
            self.window.analyze("regions")
            self.pump(lambda: self.window.state.result is localized)
            self.assertEqual(regions.call_args.kwargs["symbologies"], SymbologySelection(("DOTCODE",)))
            self.assertEqual(self.window.results_table.item(0, 1).text(), "Geometry only")
            self.assertNotIn("dotcode_info", self.window.payload.toPlainText())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")

    def test_han_xin_selection_replaces_opaque_result_with_exact_analyzed_geometry(self):
        import barry

        corners = (1., 1., 7., 1., 7., 7., 1., 7.)
        opaque = barry.DecodedBarcode("", "HAN_XIN", 1, 1, 7, 7, corners, 1, 0, .01,
            han_xin_info=barry.HanXinInfo(b"\0\xff\x1d", False, 4, 4, 3, 0, False, ((0, 999999),)))
        detected = barry.DecodingResult((opaque,), True, "complete", .1, .01)
        localized = barry.LocalizationResult((barry.Region(1, 1, 7, 7, corners),), True, "complete", .1)
        self.open(self.image())
        action = self.window.format_actions["HAN_XIN"]
        self.assertEqual(action.text(), "Han Xin Code")
        self.assertTrue(action.isChecked())
        with patch.object(self.engine, "scan_gray", return_value=detected), \
             patch.object(self.engine, "find_regions_gray", return_value=localized):
            self.window.analyze("detect")
            self.pump(lambda: self.window.state.result is detected)
            self.assertIn("Binary (3 bytes): 00ff1d", self.window.decoded_text.toPlainText())
            self.window.format_actions["DOTCODE"].setChecked(False)
            self.assertEqual(self.window.decoded_text.toPlainText(), "")
            self.window.analyze("regions")
            self.pump(lambda: self.window.state.result is localized)
            self.assertIs(self.window.analyzed.frame, self.window.state.source)
            self.assertEqual(self.window.state.result.regions[0].corners, corners)
            self.assertEqual(self.window.results_table.item(0, 1).text(), "Geometry only")
            self.assertNotIn("han_xin_info", self.window.payload.toPlainText())
            self.assertEqual(self.window.decoded_text.toPlainText(), "")

    def test_file_error_empty_completion_and_empty_deadline_are_distinct(self):
        from barry import DecodingResult
        window = self.window
        self.open(self.image())
        for completed, reason in ((True, "complete"), (False, "deadline")):
            result = DecodingResult((), completed, reason, .1, .01)
            with patch.object(self.engine, "scan_gray", return_value=result) as scan:
                window.analyze("detect")
                self.pump(lambda: window.state.result is result)
                scan.assert_called_once()
            status = "complete" if completed else "partial"
            self.assertIn(f"0 result(s) · {status} · stop: {reason}", window.status.text())
            self.assertIs(window.analyzed.frame, window.state.source)
        corrupt = self.root / "corrupt.png"
        corrupt.write_bytes(b"not an image")
        window.open_path(corrupt)
        self.pump(lambda: "Cannot open" in window.status.text())
        self.assertIsNone(window.state.result)
        self.assertIsNone(window.analyzed.frame)
        self.assertEqual(self.calls, [])

    def test_invalidated_owner_stops_submissions_without_discarding_file_preview(self):
        from barry.errors import OwnerError, RequestError
        window = self.window
        self.open(self.image())
        preview = window.state.source
        errors = [RequestError("bad request", operation="scan_gray"),
                  OwnerError("backend invalidated", operation="scan_gray", code="invalidated")]
        with patch.object(self.engine, "scan_gray", side_effect=errors) as scan:
            window.detect_button.click()
            self.pump(lambda: window.status.text() == "bad request")
            self.assertTrue(window.detect_button.isEnabled())
            window.detect_button.click()
            self.pump(lambda: not window.backend_ready)
            self.assertFalse(window.detect_button.isEnabled())
            self.assertFalse(window.regions_button.isEnabled())
            self.assertIn("Restart", window.status.text())
            self.assertEqual(scan.call_count, 2)
        self.assertIs(window.preview.frame, preview)
        self.assertIsNone(window.analyzed.frame)

    def test_timing_shows_only_measured_components_and_retains_zero(self):
        self.open(self.image())
        self.window.analyze("regions")
        self.pump(lambda: self.window.state.result is not None)
        def durations():
            return tuple(float(value) for value in
                         re.findall(r"(\d+\.\d+)\s+ms\b", self.window.timing.text()))
        self.assertEqual(len(durations()), 2)
        self.assertEqual(durations()[0], self.window.state.result.elapsed_ms)
        for localization_ms in (.01, 0):
            with self.subTest(localization_ms=localization_ms):
                self.engine.localization_ms = localization_ms
                self.window.analyze("detect")
                self.pump(lambda: self.window.state.result is not None)
                self.assertEqual(len(durations()), 3)
                self.assertEqual(durations()[0], self.window.state.result.elapsed_ms)
                self.assertEqual(durations()[-1], localization_ms)

    def test_empty_filter_clears_every_surface(self):
        path = self.image()
        self.open(path)
        self.window.analyze()
        self.pump(lambda: self.window.state.result is not None)
        self.window.snapshot = SimpleNamespace(outcomes={path.resolve(): True})
        self.window.filter.setCurrentText("Failed")
        self.assertEqual(self.window.state.visible_files, [])
        self.assertIsNone(self.window.state.source)
        self.assertIsNone(self.window.state.analyzed)
        self.assertIsNone(self.window.preview.frame)
        self.assertEqual(self.window.results_table.rowCount(), 0)
        self.assertEqual(self.window.reference_table.rowCount(), 0)
        self.assertEqual(self.window.payload.toPlainText(), "")

    def write_manual_reference(self, path):
        record = {
            "symbology": None, "value": None,
            "corners": [1, 1, 7, 1, 7, 7, 1, 7],
            "rect": {"left": 1, "top": 1, "right": 7, "bottom": 7},
            "geometry_status": "manual-reference-annotation",
            "provenance": {"source": "unregistered annotation editor", "source_image": path.name,
                "width": 8, "height": 8, "coordinate_system": "original-image-pixels",
                "coordinate_units": "pixels"},
        }
        sidecar = path.with_suffix(".json")
        sidecar.write_text(json.dumps([record]))
        return sidecar, record

    def test_manual_reference_import_keeps_unknowns_and_clears_on_source_change_without_inference(self):
        path = self.image("manual.png")
        self.open(path)
        sidecar, record = self.write_manual_reference(path)
        self.window.load_references(sidecar)
        self.pump(lambda: bool(self.window.state.references))
        item, = self.window.state.references
        self.assertEqual((item.symbology, item.value, item.source),
                         (None, None, "unregistered annotation editor"))
        self.assertEqual(item.region.corners, tuple(record["corners"]))
        shown = json.loads(self.window.reference_table.item(0, 3).text())
        self.assertEqual(shown["provenance"]["source"], record["provenance"]["source"])
        self.open(self.image("next-without-references.png"))
        self.assertEqual(self.window.state.references, ())
        self.assertEqual(self.window.reference_table.rowCount(), 0)
        self.assertEqual(self.calls, [])

    def test_adjacent_reference_valid_missing_empty_malformed_mismatched(self):
        from barry_gui.images import load_image
        first = self.image("a.png")
        identity = load_image(first, 1).identity
        record = {"symbology": "EAN-13", "sdk_type": 7, "sdk_subtype": 7,
                  "value": " *00042* \u0000", "corners": [1, 1, 7, 1, 7, 7, 1, 7],
                  "rect": {"left": 1, "top": 1, "right": 7, "bottom": 7},
                  "provenance": {"source": "synthetic-reader", "coverage": "positive-only",
                    "coordinate_system": "exif-normalized-grayscale-pixels", "geometry_policy": "full-body",
                    **identity.kwargs(), "sdk_library_sha256": "c" * 64,
                    "calibration_id": "d" * 64, "sdk_version": "synthetic-test-reader"}}
        first.with_suffix(".json").write_text(json.dumps([record]))
        self.open(first)
        self.assertEqual(len(self.window.state.references), 1)
        self.assertIn("00042", self.window.reference_table.item(0, 1).text())
        for name, content, error in (("missing.png", None, False), ("empty.png", "[]", False),
                                     ("malformed.png", "{broken", True),
                                     ("mismatch.png", json.dumps([{**record, "provenance": {**record["provenance"], "source_sha512": "f" * 128}}]), True)):
            with self.subTest(name=name):
                path = self.image(name)
                if content is not None:
                    path.with_suffix(".json").write_text(content)
                self.open(path)
                self.assertEqual(self.window.state.references, ())
                self.assertEqual(self.window.reference_table.rowCount(), 0)
                self.assertEqual(self.window.reference_notice.text().startswith("Reference error:"), error)
                self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

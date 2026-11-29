# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Installed Python desktop: codecs/metadata off UI, inference on one owner."""
from __future__ import annotations

from dataclasses import asdict
from importlib import metadata
import json
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QFileDialog, QSpinBox, QComboBox, QCheckBox, QSplitter, QPlainTextEdit,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QListWidget, QTabWidget, QApplication,
    QLineEdit, QMenu, QToolButton, QWidgetAction, QButtonGroup, QScrollArea, QStackedWidget)

from .model import DesktopState, Settings, sorted_images
from .worker import ScanWorker, LatestIo
from .images import load_image
from .references import load_adjacent, load_manual
from .view import ImageView, OverlayMode
from .camera import CameraController
from .reporting import NO_CURRENT_REPORT
from barry.reference import reference_payload_display
from barry import (DATABAR_SUBTYPES, EAN_UPC_SUBTYPES, ITF_SUBTYPES, PDF417_SUBTYPES,
                   QR_SUBTYPES, SUPPLEMENT_POLICIES, SUPPORTED_SYMBOLOGIES,
                   DecodedBarcode, EanUpcOptions, ItfOptions, SymbologySelection)
from barry.results import barcode_payload_display, dotcode_detail_display, han_xin_detail_display

_FORMAT_LABELS = {"MAXICODE": "MaxiCode", "GS1_DATABAR": "GS1 DataBar", "DOTCODE": "DotCode",
                  "EAN_UPC": "EAN/UPC", "QR_CODE": "QR Code", "HAN_XIN": "Han Xin Code"}
_SUBTYPE_LABELS = {"EAN_13": "EAN-13", "EAN_8": "EAN-8", "UPC_A": "UPC-A", "UPC_E": "UPC-E"}
_ITF_SUBTYPE_LABELS = {"STANDARD": "Standard ITF", "IATA_2_OF_5": "IATA 2 of 5", "ITF_14": "ITF-14"}
_QR_SUBTYPE_LABELS = {"MODEL_1": "Model 1", "MODEL_2": "Model 2", "MICRO_QR": "Micro QR"}
_PDF_SUBTYPE_LABELS = {"STANDARD": "Standard PDF417 (Full and Compact)", "MICROPDF417": "MicroPDF417"}
_PDF_STANDARD_VARIANT_LABELS = {"full": "Standard — Full", "compact": "Standard — Compact"}
_DATABAR_SUBTYPE_LABELS = {
    "OMNIDIRECTIONAL": "Omnidirectional",
    "TRUNCATED": "Truncated",
    "STACKED": "Stacked",
    "STACKED_OMNIDIRECTIONAL": "Stacked Omnidirectional",
    "LIMITED": "Limited",
    "EXPANDED": "Expanded",
    "EXPANDED_STACKED": "Expanded Stacked",
}
_DATABAR_LAYOUT_LABELS = {
    **_DATABAR_SUBTYPE_LABELS,
    "OMNIDIRECTIONAL_OR_TRUNCATED": "Omnidirectional or Truncated",
    "STACKED_UNSPECIFIED": "Stacked (unspecified)",
}
_FAMILY_SUBTYPE_OPTIONS = {
    "QR_CODE": ("qr", QR_SUBTYPES, _QR_SUBTYPE_LABELS),
    "PDF417": ("pdf417", PDF417_SUBTYPES, _PDF_SUBTYPE_LABELS),
    "GS1_DATABAR": ("databar", DATABAR_SUBTYPES, _DATABAR_SUBTYPE_LABELS),
}
_SUPPLEMENT_LABELS = dict(zip(SUPPLEMENT_POLICIES, (
    "Ignore", "Read if found", "Require 2 digits", "Require 5 digits", "Require 2 or 5 digits"), strict=True))
_DATABAR_LINKAGE_LABELS = {
    "STANDALONE": "Standalone",
    "LINKED_UNREAD": "Linked component unread — primary only",
    "CC_A": "CC-A",
    "CC_B": "CC-B",
}


def _databar_label(info):
    return f"GS1 DataBar ({_DATABAR_LAYOUT_LABELS[info.layout]} · {_DATABAR_LINKAGE_LABELS[info.linkage]})"


def _itf_label(info):
    return f"ITF ({_ITF_SUBTYPE_LABELS[info.subtype]})"


def _qr_pdf_label(row):
    if row.qr_info is not None:
        return f"QR Code ({_QR_SUBTYPE_LABELS[row.qr_info.subtype]})"
    if row.pdf417_info is not None:
        info = row.pdf417_info
        label = (_PDF_STANDARD_VARIANT_LABELS[info.variant] if info.subtype == "STANDARD"
                 else _PDF_SUBTYPE_LABELS[info.subtype])
        return f"PDF417 ({label})"
    return None


def _itf_bound(edit, label):
    text = edit.text()
    if not text:
        return None
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"ITF {label} digits must be a nonnegative integer or blank")
    digits = text.lstrip("0")
    if len(digits) > 10:
        raise ValueError(f"ITF {label} digits must be in 0..2147483647")
    return int(digits or "0")


def _library_version():
    """Use the packaged native manifest for the frozen launcher, wheel metadata otherwise."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle is not None:
        try:
            manifest = json.loads((Path(bundle) / "native/native-manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        version = manifest.get("library_version") if isinstance(manifest, dict) else None
        return version if isinstance(version, str) and version.strip() else None
    try:
        return metadata.version("barry-scanner")
    except metadata.PackageNotFoundError:
        return None


def _decoded_display(row):
    """Render decoded text or binary bytes with typed detail, not reference labels."""
    payload = barcode_payload_display(row)
    if row.ean_upc_info is not None:
        info = row.ean_upc_info
        return (f"EAN/UPC ({_SUBTYPE_LABELS[info.subtype]}): {payload}\n"
                f"Supplement: {info.supplement if info.supplement is not None else 'None'}")
    if row.itf_info is not None:
        return f"{_itf_label(row.itf_info)}: {payload}"
    info = row.data_bar_info
    if row.dotcode_info is not None:
        return f"{dotcode_detail_display(row.dotcode_info)}: {payload}"
    if row.han_xin_info is not None:
        return f"{han_xin_detail_display(row.han_xin_info)}: {payload}"
    if info is None:
        label = _qr_pdf_label(row)
        return f"{label}: {payload}" if label is not None else payload
    text = payload.replace("\x1d", "<GS>")
    packets = "".join(f"\n{packet.identifier}: 0x{packet.bytes.hex()}"
                      for packet in info.extra_packets)
    return f"{_databar_label(info)}: {text}{packets}"


def _image_request(request, *, validation=None):
    """Perform directory/codec/reference I/O only, returning independent display data."""
    kind, generation, path, extra = request
    if kind == "folder":
        return sorted_images(path.iterdir())
    if kind == "references":
        return load_manual(path, extra[0], extra[2], validation=validation)
    loaded = load_image(path, generation)
    try:
        references, error = load_adjacent(path, loaded.identity, validation=validation), None
    except (OSError, ValueError) as failure:
        references, error = None, str(failure) or type(failure).__name__
    return loaded, references, error


def _catalog_request(request):
    """Invoke the explicit provider off-UI; generation is checked on delivery."""
    generation, root, native_path, provider = request
    return provider(root, native_path)


def _json(value):
    """Render dataclass metadata with binary payloads explicitly represented as hex."""
    return json.dumps(asdict(value), ensure_ascii=False, indent=2,
                      default=lambda v: {"hex": v.hex(), "length": len(v)} if isinstance(v, bytes) else str(v))


class BarryWindow(QMainWindow):
    """UI-thread coordinator for independent preview, analysis and metadata owners.

    ``state`` owns accepted data; ``worker`` alone owns the scanner. Image and
    catalog readers never infer. ``camera_scanning`` controls resubmission rather
    than capture lifetime; ``closing`` retires all delivery authority while timers
    remain alive to drain non-daemon owners. Snapshot/reference generations are
    independent so refreshing metadata cannot bless stale image work.
    """
    def __init__(self, initial=None, parent=None, *, max_participants=0, report_provider=None,
                 reference_validation=None):
        """Create a window with optional metadata-only report integration.

        ``report_provider(images_root, native_path)`` returns a fresh
        :class:`barry_gui.reporting.CatalogStatus`. It runs only on the LatestIo
        metadata thread; it must not scan, acquire SDKs or mutate window state.
        Its closure owns any evidence roots, never this public window. See
        :mod:`barry_gui.reporting` for snapshot ownership and stale deliveries.
        None keeps All browsing available without discovering report paths.
        An embedding application may supply additional reference validation;
        it runs only on the image/reference I/O worker.
        """
        super().__init__(parent)
        self.setObjectName("barryWindow")
        self.setWindowTitle("Barry — native barcode scanner")
        self.resize(1380, 900)
        self.setAcceptDrops(True)
        self.state = DesktopState()
        self.worker = ScanWorker(max_participants=max_participants) if max_participants else ScanWorker()
        self.image_reader = LatestIo(
            lambda request: _image_request(request, validation=reference_validation),
            "Barry image/reference reader")
        self.catalog_reader = LatestIo(_catalog_request, "Barry report reader")
        self.camera = CameraController(self)
        self.mode = "file"
        self.camera_phase = self.camera.state
        self.overlay_mode = OverlayMode.BOUNDS
        self.camera_scanning = False
        self.one_shot_pending = False
        self.backend_ready = False
        self.backend_error = None
        self.settings_error = None
        self.native_path = None
        self.catalog_generation = 0
        self.catalog_root = None
        self.snapshot = None
        self.reference_generation = 0
        self.closing = False
        self.report_provider = report_provider
        self._build_ui()
        self.camera.devices_changed.connect(self._devices)
        self.camera.frame_ready.connect(self.ingest_camera_frame)
        self.camera.state_changed.connect(self._camera_state)
        self.camera.error.connect(self._camera_error)
        self.camera.refresh_devices()
        self._reset_worker()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(16)
        if initial:
            self.open_path(initial)

    def _button(self, layout, title, name, callback):
        """Create and connect a named UI action without invoking its callback."""
        button = QPushButton(title)
        button.setObjectName(name)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def _build_ui(self):
        """Assemble controls and distinct source/analyzed scenes on the UI thread."""
        root = QWidget()
        layout = QVBoxLayout(root)
        self.setCentralWidget(root)
        header = QHBoxLayout()
        layout.addLayout(header)
        title = QLabel("Barry")
        title.setObjectName("appTitle")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        header.addWidget(title)
        header.addStretch(1)
        version = _library_version()
        self.library_version = QLabel(f"Barry v{version}" if version else "Barry version unavailable")
        self.library_version.setObjectName("libraryVersion")
        self.library_version.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.library_version)

        navigation = QHBoxLayout()
        layout.addLayout(navigation)
        self.scanner_button = self._button(navigation, "Scanner", "scannerView",
                                           lambda: self._show_results(False))
        self.results_button = self._button(navigation, "Results", "resultsView",
                                           lambda: self._show_results(True))
        group = QButtonGroup(root)
        for button in (self.scanner_button, self.results_button):
            button.setCheckable(True)
            group.addButton(button)
        self.scanner_button.setChecked(True)
        navigation.addStretch(1)
        self.views = QStackedWidget()
        layout.addWidget(self.views, 1)
        self.scanner_page = QWidget()
        self.results_page = QWidget()
        self.views.addWidget(self.scanner_page)
        self.views.addWidget(self.results_page)
        scanner = QVBoxLayout(self.scanner_page)
        results = QVBoxLayout(self.results_page)
        files = QHBoxLayout()
        scanner.addLayout(files)
        self._button(files, "Open image…", "openImage", self.choose_file)
        self._button(files, "Open folder…", "openFolder", self.choose_folder)
        self._button(files, "Previous", "previousImage", lambda: self.navigate(-1))
        self._button(files, "Next", "nextImage", lambda: self.navigate(1))
        self.filter = QComboBox()
        self.filter.setObjectName("reportFilter")
        self.filter.addItems(["All", "Successful", "Failed"])
        for index in (1, 2):
            self.filter.model().item(index).setEnabled(False)
        self.filter.currentTextChanged.connect(self.apply_filter)
        files.addWidget(self.filter)
        self._button(files, "Refresh results", "refreshReports", self.refresh_reports)
        self._button(files, "Load references…", "loadReferences", self.choose_references)
        options = QHBoxLayout()
        scanner.addLayout(options)
        self.detect_budget = self._budget(options, "Detect budget (ms)", "detectBudget")
        self.regions_budget = self._budget(options, "Regions budget (ms)", "regionsBudget")
        options.addWidget(QLabel("Region cap"))
        self.cap = QSpinBox()
        self.cap.setObjectName("regionCap")
        self.cap.setRange(1, 128)
        self.cap.setValue(32)
        self.cap.valueChanged.connect(self.settings_changed)
        options.addWidget(self.cap)
        self.format_button = QToolButton()
        self.format_button.setObjectName("symbologySelection")
        self.format_button.setText("Formats")
        self.format_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.format_button.setMenu(self._format_menu())
        options.addWidget(self.format_button)
        self.detect_button = self._button(options, "Detect", "detect", lambda: self.analyze("detect"))
        self.regions_button = self._button(options, "Find Regions", "findRegions", lambda: self.analyze("regions"))
        self.detect_button.setEnabled(False)
        self.regions_button.setEnabled(False)
        self._button(options, "Cancel", "cancel", self.cancel)
        self.settings_notice = QLabel()
        self.settings_notice.setObjectName("settingsError")
        self.settings_notice.hide()
        scanner.addWidget(self.settings_notice)
        camera = QHBoxLayout()
        scanner.addLayout(camera)
        self.devices = QComboBox()
        self.devices.setObjectName("cameraDevices")
        self.devices.currentIndexChanged.connect(self._device_changed)
        camera.addWidget(self.devices)
        self._button(camera, "Refresh cameras", "refreshCameras", self.camera.refresh_devices)
        self._button(camera, "Start camera", "startCamera", self.start_camera)
        self._button(camera, "Stop", "stopCamera", self.stop_camera)
        self._button(camera, "Freeze", "freezeCamera", self.camera.freeze)
        self._button(camera, "Resume", "resumeCamera", self.camera.resume)
        self.camera_notice = QLabel("Camera stopped")
        camera.addWidget(self.camera_notice)
        display = QHBoxLayout()
        scanner.addLayout(display)
        self.bounds_button = self._button(display, "Bounds", "overlayBounds",
                                          lambda: self._select_overlay(OverlayMode.BOUNDS))
        self.decodes_button = self._button(display, "Decodes", "overlayDecodes",
                                           lambda: self._select_overlay(OverlayMode.DECODES))
        for button, mode in ((self.bounds_button, OverlayMode.BOUNDS),
                             (self.decodes_button, OverlayMode.DECODES)):
            button.setCheckable(True)
            button.setChecked(self.overlay_mode is mode)
        self.show_references = QCheckBox("References (incomplete)")
        self.show_references.setObjectName("showReferences")
        self.show_references.toggled.connect(self._draw_overlays)
        display.addWidget(self.show_references)
        self._button(display, "Fit", "fitImage", lambda: self._views("fit"))
        self._button(display, "100%", "actualImage", lambda: self._views("actual"))
        self._button(display, "−", "zoomOut", lambda: self._views("zoom", 1 / 1.2))
        self._button(display, "+", "zoomIn", lambda: self._views("zoom", 1.2))
        body = QSplitter()
        scanner.addWidget(body, 1)
        self.file_list = QListWidget()
        self.file_list.setObjectName("imageList")
        self.file_list.currentRowChanged.connect(self._select_file)
        body.addWidget(self.file_list)
        surfaces = QSplitter()
        self.preview = ImageView("previewImage")
        self.analyzed = ImageView("analyzedImage")
        for title, view in (("Source / latest camera preview", self.preview),
                            ("Exact analyzed frame", self.analyzed)):
            pane = QWidget()
            column = QVBoxLayout(pane)
            column.addWidget(QLabel(title))
            column.addWidget(view)
            surfaces.addWidget(pane)
        body.addWidget(surfaces)
        body.setStretchFactor(1, 1)
        summary_pane = QWidget()
        summary_column = QVBoxLayout(summary_pane)
        summary_column.addWidget(QLabel("Decoded results"))
        self.summary = QLabel("No decoded barcodes.")
        self.summary.setObjectName("scannerSummary")
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.summary.setWordWrap(True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.summary)
        summary_column.addWidget(scroll, 1)
        body.addWidget(summary_pane)
        body.setSizes([170, 870, 290])
        self.decoded_text = QPlainTextEdit()
        self.decoded_text.setObjectName("decodedText")
        self.decoded_text.setReadOnly(True)
        self.decoded_text.setMaximumHeight(75)
        self.decoded_text.setPlaceholderText("Decoded text / explicit binary payload")
        self.decoded_text.setToolTip(
            "To copy exact payload text, copy its Text / binary cell in Native results.")
        results.addWidget(self.decoded_text)
        tabs = QTabWidget()
        results.addWidget(tabs, 1)
        self.results_table = self._table("nativeResults")
        self.reference_table = self._table("referenceResults")
        tabs.addTab(self.results_table, "Native results")
        tabs.addTab(self.reference_table, "References — incomplete")
        self.payload = QPlainTextEdit()
        self.payload.setObjectName("payloadMetadata")
        self.payload.setReadOnly(True)
        tabs.addTab(self.payload, "Selectable text / binary / metadata")
        self.reference_notice = QLabel("No reference regions loaded.")
        self.reference_notice.setObjectName("referenceStatus")
        results.addWidget(self.reference_notice)
        self.report_notice = QLabel(NO_CURRENT_REPORT)
        self.report_notice.setObjectName("reportStatus")
        self.report_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        scanner.addWidget(self.report_notice)
        self.timing = QLabel("API / worker time: —")
        self.timing.setObjectName("timingStatus")
        results.addWidget(self.timing)
        self.status = QLabel("Open an image/folder, drop files, or start a camera.")
        self.status.setObjectName("operationStatus")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.scanner_shortcuts = []
        for title, shortcut, callback in (("Open", QKeySequence.StandardKey.Open, self.choose_file),
                ("Previous", "Alt+Left", lambda: self.navigate(-1)),
                ("Next", "Alt+Right", lambda: self.navigate(1)),
                ("Cancel", "Escape", self.cancel)):
            action = QAction(title, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            self.addAction(action)
            if title != "Open":
                self.scanner_shortcuts.append(action)

    def _show_results(self, show):
        """Retire the scanner session without losing its accepted result or source."""
        target = self.results_page if show else self.scanner_page
        if self.closing or self.views.currentWidget() is target:
            return
        self.views.setCurrentWidget(target)
        for action in self.scanner_shortcuts:
            action.setEnabled(not show)
        (self.results_button if show else self.scanner_button).setChecked(True)
        if show:
            self.state.session += 1
            self._reset_worker()
            if self.state.result is None and (self.one_shot_pending or self.camera_scanning):
                self.status.setText("Analysis paused in Results.")
        elif self.backend_ready and self.state.source is not None:
            if self.one_shot_pending:
                self._submit_one_shot()
            elif self.camera_scanning and self.camera.state == "running":
                # Admit the next live frame, not the held preview from before Results.
                if self.state.result is None:
                    self.status.setText("Waiting for the next camera frame…")

    def _budget(self, row, label, name):
        """Create a millisecond control whose zero UI value means unlimited."""
        row.addWidget(QLabel(label))
        spin = QSpinBox()
        spin.setObjectName(name)
        spin.setRange(0, (1 << 31) - 1)  # Qt's signed-int representation, not a library ceiling.
        spin.setSpecialValueText("Unlimited")
        spin.valueChanged.connect(self.settings_changed)
        row.addWidget(spin)
        return spin

    def _format_menu(self):
        """Build family choices and subordinate settings in a scrollable menu."""
        self.format_button.setStyleSheet("QMenu { menu-scrollable: 1; }")
        formats = QMenu(self.format_button)
        self._updating_formats = False
        self.format_actions = {}
        self.family_subtype_menus = {}
        self.family_subtype_actions = {}
        for name in SUPPORTED_SYMBOLOGIES:
            label = _FORMAT_LABELS.get(name, name)
            action = formats.addAction(label)
            action.setObjectName(f"format_{name}")
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(self.settings_changed)
            self.format_actions[name] = action
            if name in _FAMILY_SUBTYPE_OPTIONS:
                self._add_family_subtypes(formats, name, label)

        options = formats.addMenu("EAN/UPC options")
        self.retail_menu_action = options.menuAction()
        self.subtype_actions = {}
        for name in EAN_UPC_SUBTYPES:
            action = options.addAction(_SUBTYPE_LABELS[name])
            action.setObjectName(f"subtype_{name}")
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(self.settings_changed)
            self.subtype_actions[name] = action

        policy = options.addMenu("Supplement policy (Detect only)")
        self.policy_group = QActionGroup(policy)
        self.policy_group.setExclusive(True)
        self.policy_actions = {}
        for name, label in _SUPPLEMENT_LABELS.items():
            action = policy.addAction(label)
            action.setObjectName(f"supplement_{name}")
            action.setData(name)
            action.setCheckable(True)
            self.policy_group.addAction(action)
            action.setChecked(name == "IGNORE")
            self.policy_actions[name] = action
        self.policy_group.triggered.connect(self.settings_changed)

        itf = formats.addMenu("ITF options")
        self.itf_menu_action = itf.menuAction()
        self.itf_subtype_actions = {}
        for name in ITF_SUBTYPES:
            action = itf.addAction(_ITF_SUBTYPE_LABELS[name])
            action.setObjectName(f"itf_subtype_{name}")
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(self.settings_changed)
            self.itf_subtype_actions[name] = action
        bounds_action = QWidgetAction(itf)
        bounds = QWidget()
        rows = QVBoxLayout(bounds)
        self.itf_min_length = self._digit_editor(rows, "Minimum digits", "itfMinLength")
        self.itf_max_length = self._digit_editor(rows, "Maximum digits", "itfMaxLength")
        bounds_action.setDefaultWidget(bounds)
        itf.addAction(bounds_action)
        formats.addSeparator()
        reset = formats.addAction("Reset formats to defaults")
        reset.setObjectName("resetFormats")
        reset.triggered.connect(self._reset_formats)
        return formats

    def _add_family_subtypes(self, formats, family, label):
        stem, subtypes, labels = _FAMILY_SUBTYPE_OPTIONS[family]
        menu = formats.addMenu(f"{label} {'options' if family == 'GS1_DATABAR' else 'subtypes'}")
        menu.menuAction().setObjectName(f"{stem}SubtypeMenu")
        self.family_subtype_menus[family] = menu.menuAction()
        actions = self.family_subtype_actions[family] = {}
        for subtype in subtypes:
            action = menu.addAction(labels[subtype])
            action.setObjectName(f"{stem}_subtype_{subtype}")
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(self.settings_changed)
            actions[subtype] = action
        if family == "GS1_DATABAR":
            menu.addSeparator()
            action = menu.addAction("Read linked component")
            action.setObjectName("databarReadLinkedComponent")
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(self.settings_changed)
            self.databar_read_linked_component = action
            note = QLabel(
                "Omnidirectional or Truncated matches either of those switches.\n"
                "Stacked (unspecified) matches Stacked or Stacked Omnidirectional.")
            note.setObjectName("databarAmbiguousLayouts")
            note.setWordWrap(True)
            note.setMargin(6)
            explanation = QWidgetAction(menu)
            explanation.setDefaultWidget(note)
            menu.addAction(explanation)

    def _digit_editor(self, layout, label, name):
        edit = QLineEdit()
        edit.setObjectName(name)
        edit.setPlaceholderText("Optional")
        caption = QLabel(label)
        caption.setBuddy(edit)
        layout.addWidget(caption)
        layout.addWidget(edit)
        edit.textChanged.connect(self.settings_changed)
        return edit

    def _reset_formats(self):
        """Restore all format defaults in one settings snapshot."""
        self._updating_formats = True
        try:
            for actions in (self.format_actions, self.subtype_actions, self.itf_subtype_actions,
                            *self.family_subtype_actions.values()):
                for action in actions.values():
                    action.setChecked(True)
            self.databar_read_linked_component.setChecked(True)
            self.policy_actions["IGNORE"].setChecked(True)
            self.itf_min_length.clear()
            self.itf_max_length.clear()
        finally:
            self._updating_formats = False
        self.settings_changed()

    def _settings_from_controls(self, operation):
        budget = self.detect_budget.value() if operation == "detect" else self.regions_budget.value()

        def checked(actions):
            return tuple(name for name, action in actions.items() if action.isChecked())

        families = checked(self.format_actions)
        subtypes = checked(self.subtype_actions)
        policy = self.policy_group.checkedAction().data()
        itf_subtypes = checked(self.itf_subtype_actions)
        itf = ItfOptions(itf_subtypes, _itf_bound(self.itf_min_length, "minimum"),
                         _itf_bound(self.itf_max_length, "maximum"))
        return Settings(operation, budget or None, self.cap.value(),
                        SymbologySelection(
                            families, EanUpcOptions(subtypes, policy), itf,
                            qr_subtypes=checked(self.family_subtype_actions["QR_CODE"]),
                            pdf417_subtypes=checked(self.family_subtype_actions["PDF417"]),
                            databar_subtypes=checked(self.family_subtype_actions["GS1_DATABAR"]),
                            databar_read_linked_component=self.databar_read_linked_component.isChecked()))

    def _table(self, name):
        """Create a read-only result table with explicit cell-copy support."""
        table = QTableWidget(0, 4)
        table.setObjectName(name)
        table.setHorizontalHeaderLabels(["Symbology", "Text / binary", "Bounds / polygon", "Metadata"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        table.horizontalHeader().setStretchLastSection(True)
        copy = QAction("Copy selected cells", table)
        copy.setObjectName(f"copy{name}")
        copy.setShortcut(QKeySequence.StandardKey.Copy)
        copy.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        copy.triggered.connect(lambda: self._copy_cells(table))
        copy.setEnabled(False)
        table.itemSelectionChanged.connect(lambda: copy.setEnabled(bool(table.selectedItems())))
        table.addAction(copy)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        return table

    def _copy_cells(self, table):
        """Copy cells in row/column order, preserving exact available scanner text."""
        selected = sorted(table.selectedIndexes(), key=lambda index: (index.row(), index.column()))
        rows = {}
        for index in selected:
            exact = index.data(Qt.ItemDataRole.UserRole)
            rows.setdefault(index.row(), []).append(str((index.data() or "") if exact is None else exact))
        QApplication.clipboard().setText("\n".join("\t".join(values) for values in rows.values()))

    def _rows(self, table, rows, reference=False, metadata=()):
        """Render geometry plus explicit text/binary payload presentation and metadata."""
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            region = row.region if reference else row
            databar = None if reference else getattr(row, "data_bar_info", None)
            dotcode = None if reference else getattr(row, "dotcode_info", None)
            han_xin = None if reference else getattr(row, "han_xin_info", None)
            retail = None if reference else getattr(row, "ean_upc_info", None)
            itf = None if reference else getattr(row, "itf_info", None)
            label = getattr(row, "symbology", None) or ("Unknown" if reference else "Region")
            if reference:
                payload = reference_payload_display(row)
            elif not isinstance(row, DecodedBarcode):
                payload = "Geometry only"
            else:
                payload = barcode_payload_display(row)
                if databar is not None:
                    label = _databar_label(databar)
                    payload = payload.replace("\x1d", "<GS>")
                elif dotcode is not None:
                    label = dotcode_detail_display(dotcode)
                elif han_xin is not None:
                    label = han_xin_detail_display(han_xin)
                elif retail is not None:
                    label = f"EAN/UPC ({_SUBTYPE_LABELS[retail.subtype]})"
                elif itf is not None:
                    label = _itf_label(itf)
                else:
                    label = _qr_pdf_label(row) or label
            if not reference and label == "MAXICODE":
                label = _FORMAT_LABELS[label]
                if row.maxicode_info is not None and row.maxicode_info.mode == 6:
                    label += " (scanner-programming data)"
            values = [label, payload,
                      f"{region.left},{region.top}–{region.right},{region.bottom}; {region.corners}",
                      metadata[index] if index < len(metadata) else _json(row)]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if column == 1 and isinstance(row, DecodedBarcode):
                    item.setData(Qt.ItemDataRole.UserRole, row.text_or_none)
                table.setItem(index, column, item)

    def _views(self, method, *args):
        """Apply the same navigation operation to both independent image surfaces."""
        for view in (self.preview, self.analyzed):
            getattr(view, method)(*args)

    def _reset_worker(self):
        """Publish current result authority to the scanner owner, retiring older work."""
        self.worker.reset(self.state.session, self.state.generation, self.state.settings)

    def invalidate(self):
        """Clear analysis/overlays immediately while in-flight native work drains."""
        self.state.invalidate()
        self.one_shot_pending = False
        self._reset_worker()
        self.analyzed.set_frame(None)
        self.results_table.clearSelection()
        self.results_table.setRowCount(0)
        self.payload.clear()
        self.decoded_text.clear()
        self.summary.setText("No decoded barcodes.")
        self.timing.setText("API / worker time: —")

    def _clear_source(self):
        """Clear source identity, references and both scenes before asynchronous replacement."""
        self.state.clear_source()
        self.one_shot_pending = False
        self.reference_generation += 1
        self.decoded_text.clear()
        self.summary.setText("No decoded barcodes.")
        self._reset_worker()
        self.preview.set_frame(None)
        self.analyzed.set_frame(None)
        self.results_table.clearSelection()
        self.reference_table.clearSelection()
        self.results_table.setRowCount(0)
        self.reference_table.setRowCount(0)
        self.payload.clear()
        self.timing.setText("API / worker time: —")
        self.show_references.setChecked(False)
        self.reference_notice.setText("No reference regions loaded.")

    def settings_changed(self, *_):
        """Canonicalize current controls and cancel analysis without automatically rescanning."""
        if not hasattr(self, "settings_notice") or self._updating_formats:
            return
        operation = self.state.settings.operation
        enabled = self.format_actions["EAN_UPC"].isChecked()
        for action in (self.retail_menu_action, *self.subtype_actions.values(), *self.policy_actions.values()):
            action.setEnabled(enabled)
        enabled = self.format_actions["ITF"].isChecked()
        for action in (self.itf_menu_action, *self.itf_subtype_actions.values(),
                       self.itf_min_length, self.itf_max_length):
            action.setEnabled(enabled)
        for family, actions in self.family_subtype_actions.items():
            enabled = self.format_actions[family].isChecked()
            self.family_subtype_menus[family].setEnabled(enabled)
            for action in actions.values():
                action.setEnabled(enabled)
        self.databar_read_linked_component.setEnabled(self.format_actions["GS1_DATABAR"].isChecked())
        try:
            self.state.settings = self._settings_from_controls(operation)
            self.settings_error = None
        except ValueError as error:
            self.settings_error = str(error)
        self.camera_scanning = False
        self.invalidate()
        self._update_analysis_controls()
        self.status.setText("Settings changed; press Detect or Find Regions." if self.settings_error is None
                            else "Correct the ITF settings before analyzing.")

    def _update_analysis_controls(self):
        """Only a ready backend with valid controls can submit either operation."""
        enabled = self.backend_ready and self.settings_error is None
        self.detect_button.setEnabled(enabled)
        self.regions_button.setEnabled(enabled)
        self.settings_notice.setText(self.settings_error or "")
        self.settings_notice.setVisible(self.settings_error is not None)

    def choose_file(self):
        """Choose a file and schedule codec loading only; opening does not infer."""
        path, _ = QFileDialog.getOpenFileName(self, "Open image", "", "Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp *.gif *.pbm *.pgm *.ppm *.ico *.avif);;All files (*)")
        if path:
            self.open_path(path)

    def choose_folder(self):
        """Choose a directory for asynchronous supported-image enumeration."""
        path = QFileDialog.getExistingDirectory(self, "Open image folder")
        if path:
            self.open_path(path)

    def open_path(self, path):
        """Switch to files, stop capture and retire stale source/report deliveries."""
        if self.closing:
            return
        path = Path(path).resolve()
        self.mode = "file"
        self.camera_scanning = False
        self.camera.stop()
        self.image_reader.cancel()
        self._clear_source()
        self._show_results(False)
        self.snapshot = None
        self.filter.blockSignals(True)
        self.filter.setCurrentText("All")
        self.filter.blockSignals(False)
        if path.is_dir():
            self.catalog_root = path
            self.state.files = self.state.visible_files = []
            self.file_list.clear()
            kind = "folder"
        else:
            self.catalog_root = path.parent
            if path not in self.state.files:
                self.state.files = sorted_images([*self.state.files, path])
            self.state.visible_files = list(self.state.files)
            self._file_labels()
            self.state.path = path
            kind = "image"
        self.status.setText(f"Opening {path}…")
        self.image_reader.submit((kind, self.state.generation, path, None))
        self.refresh_reports()

    def _file_labels(self):
        """Refresh browsing labels without emitting selection-triggered load requests."""
        self.file_list.blockSignals(True)
        self.file_list.clear()
        self.file_list.addItems([p.name for p in self.state.visible_files])
        if self.state.path in self.state.visible_files:
            self.file_list.setCurrentRow(self.state.visible_files.index(self.state.path))
        self.file_list.blockSignals(False)
        self.filter.setToolTip(f"All: {len(self.state.files)}; Successful: {sum(v is True for v in self.snapshot.outcomes.values()) if self.snapshot else 0}; Failed: {sum(v is False for v in self.snapshot.outcomes.values()) if self.snapshot else 0}")

    def _select_file(self, row):
        """Load a newly selected visible path, ignoring invalid/unchanged rows."""
        if 0 <= row < len(self.state.visible_files):
            path = self.state.visible_files[row]
            if path != self.state.path:
                self._open_selected(path)

    def _open_selected(self, path):
        """Retire source identity before enqueueing the chosen file's normalized image."""
        self.image_reader.cancel()
        self._clear_source()
        self.state.path = path
        self.image_reader.submit(("image", self.state.generation, path, None))
        self._file_labels()

    def navigate(self, offset):
        """Navigate the filtered file list with clamped ends; ignore camera/close mode."""
        if self.mode == "file" and not self.closing:
            path = self.state.neighbor(offset)
            if path:
                self._open_selected(path)

    def analyze(self, operation="detect"):
        """Explicitly submit detect or geometry-only work under fresh settings authority."""
        if (self.closing or self.views.currentWidget() is self.results_page
                or self.state.source is None or self.settings_error is not None):
            return
        self.state.settings = self._settings_from_controls(operation)
        self.invalidate()
        if not self.backend_ready:
            self.status.setText(self.backend_error or "Native scanner is initializing…")
            return
        self.camera_scanning = self.mode == "camera" and self.camera.state == "running"
        if self.camera_scanning:
            self.worker.submit(self.state.source)
            self._show_operation_status()
        else:
            self._submit_one_shot()

    def _submit_one_shot(self):
        self.one_shot_pending = self.worker.submit(self.state.source) is not None
        if self.one_shot_pending:
            self._show_operation_status()

    def _show_operation_status(self):
        self.status.setText("Detecting…" if self.state.settings.operation == "detect"
                            else "Finding regions — geometry only…")

    def cancel(self):
        """Cancel reporting/submission, not the active native call or its owner thread."""
        self.camera_scanning = False
        self.invalidate()
        self.status.setText("Operation cancelled. In-flight work drains without reporting a result.")

    def choose_references(self):
        """Offer manual references only for a currently identified file surface."""
        if self.mode != "file" or self.state.identity is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load reference annotations", "", "JSON (*.json)")
        if path:
            self.load_references(path)

    def load_references(self, path):
        """Schedule reference parsing bound to current file hashes; never run inference."""
        if self.state.identity is None:
            return
        self._set_references(None)
        self.reference_generation += 1
        self.image_reader.submit(("references", self.state.generation, Path(path),
                                  (self.state.identity, self.reference_generation, self.state.path)))

    def _set_references(self, value, error=None):
        """Replace incomplete reference display data and clear any previous annotations."""
        self.state.references = value.barcodes if value else ()
        self._rows(self.reference_table, self.state.references, True, value.metadata if value else ())
        self.show_references.setChecked(bool(self.state.references))
        self.reference_notice.setText(f"Reference error: {error}" if error else
            f"{len(self.state.references)} reference regions (incomplete) · {value.origin}" if value else
            "No adjacent reference sidecar; no exhaustive barcode-absence claim.")
        self._draw_overlays()

    def _select_overlay(self, mode: OverlayMode):
        """Select one overlay, or clear it by clicking the active button."""
        self.overlay_mode = OverlayMode.NONE if self.overlay_mode is mode else mode
        self.bounds_button.setChecked(self.overlay_mode is OverlayMode.BOUNDS)
        self.decodes_button.setChecked(self.overlay_mode is OverlayMode.DECODES)
        self._draw_overlays()

    def _draw_overlays(self, *_):
        """Draw native geometry only on the exact analyzed image."""
        references = self.state.references if self.show_references.isChecked() else ()
        self.preview.overlays(self.overlay_mode, references=references)
        self.analyzed.overlays(self.overlay_mode, self.state.result, references)

    def refresh_reports(self):
        """Disable stale subsets immediately, then optionally request metadata-only refresh.

        With no provider, no evidence roots are discovered and All remains usable.
        """
        self.catalog_generation += 1
        self.catalog_reader.cancel()
        self.snapshot = None
        for index in (1, 2):
            self.filter.model().item(index).setEnabled(False)
        self.report_notice.setText(NO_CURRENT_REPORT if self.mode == "file" else "Full-test filters paused while using the camera.")
        self.filter.setCurrentText("All")
        self.apply_filter()
        if (self.report_provider is not None and self.mode == "file"
                and self.catalog_root is not None and self.native_path):
            self.catalog_reader.submit((self.catalog_generation, self.catalog_root,
                                        self.native_path, self.report_provider))

    def apply_filter(self, selected=None):
        """Apply current outcomes and invalidate analysis when the filter is changed."""
        if self.mode != "file":
            return
        old_path = self.state.path
        self.state.filter_files(self.filter.currentText(), self.snapshot)
        if old_path != self.state.path:
            self.image_reader.cancel()
            self._clear_source()
        elif selected is not None:
            self.invalidate()
            self.status.setText("Filter changed; press Detect or Find Regions.")
        self._file_labels()
        if self.state.path is None and self.state.visible_files:
            self._open_selected(self.state.visible_files[0])
        elif not self.state.visible_files:
            self.status.setText("No images in the selected subset.")

    def _devices(self, devices):
        """Refresh stable camera IDs while preserving a still-present selection."""
        selected = self.devices.currentData()
        self.devices.blockSignals(True)
        self.devices.clear()
        for device in devices:
            self.devices.addItem(device.label, device.id)
        index = self.devices.findData(selected)
        self.devices.setCurrentIndex(max(0, index))
        self.devices.blockSignals(False)

    def _device_changed(self, *_):
        """Stop capture rather than silently switching an active camera selection."""
        if self.mode == "camera":
            self.stop_camera()

    def start_camera(self):
        """Retire file/reference/report authority and request the selected camera."""
        if self.closing or self.views.currentWidget() is self.results_page:
            return
        self.mode = "camera"
        self.image_reader.cancel()
        self.catalog_generation += 1
        self.catalog_reader.cancel()
        self._clear_source()
        self.camera_scanning = self.settings_error is None
        self.report_notice.setText("Full-test filters paused while using the camera.")
        self.camera.start(self.devices.currentData() or "")

    def stop_camera(self):
        """Retire camera analysis before stopping capture; stale completions cannot return."""
        self.camera_scanning = False
        self.one_shot_pending = False
        self.state.generation += 1
        if self.views.currentWidget() is self.scanner_page:
            self.invalidate()
        self.camera.stop()

    def _camera_state(self, state):
        """Map capture transitions to analysis policy; freeze analyzes the displayed source."""
        if self.closing or state != self.camera.state:
            return
        previous, self.camera_phase = self.camera_phase, state
        self.camera_notice.setText(f"Camera {state}")
        if self.mode != "camera":
            return
        if self.views.currentWidget() is self.results_page:
            if state != "starting":
                self.one_shot_pending = False
            if state in ("stopped", "frozen"):
                self.camera_scanning = False
            return
        if state == "stopped":
            self.camera_scanning = False
            self.invalidate()
        elif state == "frozen":
            self.camera_scanning = False
            self.analyze(self.state.settings.operation)
        elif state == "running" and previous == "frozen":
            self.invalidate()
            self.camera_scanning = self.settings_error is None

    def _camera_error(self, message):
        """Surface capture failure while cancelling camera result authority only."""
        if self.closing:
            return
        self.camera_notice.setText(message)
        if self.mode == "camera":
            self.camera_scanning = False
            self.one_shot_pending = False
            if self.views.currentWidget() is self.results_page:
                return
            self.invalidate()
            self.status.setText(message)

    def ingest_camera_frame(self, frame):
        """Update latest preview; submit replaceable work without replacing analyzed pixels."""
        if (self.closing or self.views.currentWidget() is self.results_page
                or self.mode != "camera" or self.camera.state != "running"):
            return
        self.state.source = frame
        self.preview.set_frame(frame)
        if self.camera_scanning and self.backend_ready:
            self.worker.submit(frame)

    def poll(self):
        """Drain all owners on the UI thread, rejecting retired identities before display.

        A completion carries its original Frame; acceptance installs that exact
        surface before drawing geometry. Preview updates never move its overlays.
        Closing continues polling until capture conversion and all readers exit.
        """
        for request, result, error in self.image_reader.poll():
            kind, generation, path, extra = request
            if self.closing or self.mode != "file" or generation != self.state.generation:
                continue
            if kind == "references" and extra[1] != self.reference_generation:
                continue
            if error:
                if kind == "references":
                    self._set_references(None, error)
                else:
                    self._clear_source()
                    self.status.setText(f"Cannot open {path}: {error}")
                continue
            if kind == "folder":
                self.state.files = self.state.visible_files = result
                self._file_labels()
                if result:
                    self._open_selected(result[0])
                else:
                    self.status.setText("No supported image files in this folder.")
            elif kind == "references":
                self._set_references(result)
            elif path == self.state.path:
                loaded, references, reference_error = result
                self.state.source, self.state.identity = loaded.frame, loaded.identity
                self.preview.set_frame(loaded.frame)
                self._set_references(references, reference_error)
                gray = loaded.frame.gray
                self.status.setText(f"{loaded.path} · {gray.width}×{gray.height} · ready; opening performs no inference")
                self._file_labels()
        for request, result, error in self.catalog_reader.poll():
            generation, root, native, provider = request
            if self.closing or self.mode != "file" or generation != self.catalog_generation or root != self.catalog_root:
                continue
            self.snapshot = None if error else result.snapshot
            for index in (1, 2):
                self.filter.model().item(index).setEnabled(self.snapshot is not None)
            self.report_notice.setText(NO_CURRENT_REPORT if self.snapshot is None else
                                      f"{self.snapshot.report_path} · completed {self.snapshot.finished_utc}")
            self.report_notice.setToolTip(error or result.reason or "")
            if self.snapshot is None:
                self.filter.setCurrentText("All")
            self.apply_filter()
        for event in self.worker.poll():
            if event.kind == "ready":
                self.backend_ready = event.error is None
                self.backend_error = event.error
                self._update_analysis_controls()
                if event.error:
                    self.status.setText(event.error)
                else:
                    self.native_path = event.result
                    if event.execution is not None:
                        execution = event.execution
                        self.timing.setText(f"Ready · limit {execution.participant_limit} · "
                                            f"CPUs {execution.available_cpus} · shared helpers {execution.pool_helpers}")
                    self.refresh_reports()
            elif event.kind == "completed" and not self.closing and self.views.currentWidget() is self.scanner_page:
                if (self.mode == "file" and (self.state.source is None or self.state.source.id != event.frame.id)):
                    continue
                if not self.state.accept(event.key, event.frame, event.result):
                    continue
                self.one_shot_pending = False
                if event.error:
                    self.camera_scanning = False
                    self.invalidate()
                    self.status.setText(event.error)
                    continue
                result = event.result
                self.analyzed.set_frame(event.frame)
                rows = getattr(result, "barcodes", getattr(result, "regions", ()))
                self._rows(self.results_table, rows)
                self.summary.setText("\n\n".join(
                    f"{_FORMAT_LABELS.get(row.symbology, row.symbology)}\n"
                    f"{'Text unavailable' if row.text_or_none is None else row.text_or_none or '(empty text)'}"
                    for row in rows) if getattr(result, "barcodes", ()) else "No decoded barcodes.")
                self.decoded_text.setPlainText("\n".join(_decoded_display(row) for row in rows)
                                               if hasattr(result, "barcodes") else "")
                self.payload.setPlainText(_json(result))
                execution = getattr(result, "execution", None)
                allocation = (f" · participants {execution.participants_used}/{execution.participant_limit}"
                              f" (peak {execution.peak_participants}, CPUs {execution.available_cpus})"
                              if execution is not None else "")
                localization_ms = getattr(result, "localization_ms", None)
                localization = (f" · localization {localization_ms:.2f} ms"
                                if localization_ms is not None else "")
                self.timing.setText(f"API {result.elapsed_ms:.2f} ms · worker {event.elapsed_ms:.2f} ms{localization}{allocation}")
                self.status.setText(f"{len(rows)} result(s) · {'complete' if result.complete else 'partial'} · stop: {result.stop_reason} · frame {event.frame.id}")
                self._draw_overlays()
            elif event.kind == "closed" and event.error:
                self.backend_ready = self.camera_scanning = False
                self.one_shot_pending = False
                self.backend_error = f"Native owner closed: {event.error}. Restart the app to open a new owner."
                self._update_analysis_controls()
                self.status.setText(self.backend_error)
        if self.closing and self._drained():
            self.close()

    def dragEnterEvent(self, event):
        """Advertise URL drops without opening files during drag negotiation."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        """Resolve local dropped paths into browsing input without implicit analysis."""
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            if len(paths) > 1:
                self.state.files = sorted_images(paths)
            self.open_path(paths[0])
            event.acceptProposedAction()

    def _drained(self):
        """Require actual thread termination, not merely requested close acknowledgments."""
        return self.camera.is_closed and all(worker.is_closed
            for worker in (self.worker, self.image_reader, self.catalog_reader))

    def closeEvent(self, event):
        """Defer Qt destruction until all native/codec/camera owners drain asynchronously."""
        if self.closing and self._drained():
            self.timer.stop()
            event.accept()
            return
        event.ignore()
        if not self.closing:
            self.closing = True
            self.camera_scanning = False
            self.camera.close()
            self._clear_source()
            for worker in (self.worker, self.image_reader, self.catalog_reader):
                worker.request_close()
            self.centralWidget().setEnabled(False)
            self.status.setText("Closing — draining native owner and metadata readers…")

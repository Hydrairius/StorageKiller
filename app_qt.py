import os
import subprocess
import sys
import time
from datetime import datetime

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import DEFAULT_SKIP_DIR_NAMES, DEFAULT_SKIP_EXTENSIONS, ScanOptions, analyze, human_bytes, scan_files


PIE_COLORS = [
    "#4E79A7",
    "#F28E2B",
    "#E15759",
    "#76B7B2",
    "#59A14F",
    "#EDC948",
    "#B07AA1",
    "#FF9DA7",
    "#9C755F",
    "#BAB0AC",
]


class SortableNumericItem(QTableWidgetItem):
    def __init__(self, display_text: str, numeric_value: float):
        super().__init__(display_text)
        self.numeric_value = numeric_value

    def __lt__(self, other):
        if isinstance(other, SortableNumericItem):
            return self.numeric_value < other.numeric_value
        return super().__lt__(other)


class PieChartWidget(QWidget):
    sliceActivated = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(460)
        self.slices = []
        self.total = 0

    def set_files(self, files):
        self.slices = []
        self.total = sum((rec.size or 0) for rec in files if (rec.size or 0) > 0)
        if self.total <= 0:
            self.update()
            return

        start = 0.0
        for idx, rec in enumerate(files):
            size = rec.size or 0
            if size <= 0:
                continue
            span = 360.0 * (size / self.total)
            self.slices.append(
                {
                    "start": start,
                    "span": span,
                    "path": rec.path,
                    "name": os.path.basename(rec.path) or rec.path,
                    "size": size,
                    "color": PIE_COLORS[idx % len(PIE_COLORS)],
                }
            )
            start += span
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        if not self.slices or self.total <= 0:
            painter.setPen(QColor("#D1D5DB"))
            painter.drawText(QRectF(16, 20, self.width() - 32, 60), Qt.AlignLeft, "Run a scan to display the largest-files pie chart.")
            return

        width = self.width()
        height = self.height()
        cx = int(width * 0.30)
        cy = int(height * 0.52)
        radius = min(180, int(min(width, height) * 0.31))
        pie_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

        for index, s in enumerate(self.slices):
            painter.setBrush(QColor(s["color"]))
            painter.setPen(QPen(QColor("#111827"), 1))
            painter.drawPie(pie_rect, int(s["start"] * 16), int(s["span"] * 16))

            legend_x = int(width * 0.58)
            legend_y = 24 + index * 30
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(s["color"]))
            painter.drawRect(legend_x, legend_y + 4, 14, 14)

            percent = (s["size"] / self.total) * 100.0
            text = f"{index + 1}. {s['name'][:40]} - {human_bytes(s['size'])} ({percent:.1f}%)"
            painter.setPen(QColor("#E5E7EB"))
            painter.drawText(QRectF(legend_x + 20, legend_y, width - legend_x - 24, 24), Qt.AlignLeft | Qt.AlignVCenter, text)

    def mousePressEvent(self, event):
        if not self.slices or self.total <= 0:
            return

        width = self.width()
        height = self.height()
        cx = int(width * 0.30)
        cy = int(height * 0.52)
        radius = min(180, int(min(width, height) * 0.31))

        dx = event.position().x() - cx
        dy = event.position().y() - cy
        dist_sq = dx * dx + dy * dy
        if dist_sq > radius * radius:
            return

        import math

        angle = math.degrees(math.atan2(-dy, dx))
        angle = (angle + 360.0) % 360.0
        qt_angle = (360.0 - angle) % 360.0

        for s in self.slices:
            start = s["start"] % 360.0
            end = (s["start"] + s["span"]) % 360.0
            if s["span"] >= 360.0:
                self.sliceActivated.emit(s["path"])
                return
            if start <= end:
                hit = start <= qt_angle <= end
            else:
                hit = qt_angle >= start or qt_angle <= end
            if hit:
                self.sliceActivated.emit(s["path"])
                return


class FolderPieChartWidget(QWidget):
    sliceActivated = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(460)
        self.slices = []
        self.total = 0

    def set_folders(self, folders):
        self.slices = []
        self.total = sum(size for _path, size in folders if size > 0)
        if self.total <= 0:
            self.update()
            return

        start = 0.0
        for idx, (path, size) in enumerate(folders):
            if size <= 0:
                continue
            span = 360.0 * (size / self.total)
            name = os.path.basename(path.rstrip("\\/")) or path
            self.slices.append(
                {
                    "start": start,
                    "span": span,
                    "path": path,
                    "name": name,
                    "size": size,
                    "color": PIE_COLORS[idx % len(PIE_COLORS)],
                }
            )
            start += span
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        if not self.slices or self.total <= 0:
            painter.setPen(QColor("#D1D5DB"))
            painter.drawText(QRectF(16, 20, self.width() - 32, 60), Qt.AlignLeft, "Run a scan to display the largest-folders pie chart.")
            return

        width = self.width()
        height = self.height()
        cx = int(width * 0.30)
        cy = int(height * 0.52)
        radius = min(180, int(min(width, height) * 0.31))
        pie_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

        for index, s in enumerate(self.slices):
            painter.setBrush(QColor(s["color"]))
            painter.setPen(QPen(QColor("#111827"), 1))
            painter.drawPie(pie_rect, int(s["start"] * 16), int(s["span"] * 16))

            legend_x = int(width * 0.58)
            legend_y = 24 + index * 30
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(s["color"]))
            painter.drawRect(legend_x, legend_y + 4, 14, 14)

            percent = (s["size"] / self.total) * 100.0
            text = f"{index + 1}. {s['name'][:40]} - {human_bytes(s['size'])} ({percent:.1f}%)"
            painter.setPen(QColor("#E5E7EB"))
            painter.drawText(QRectF(legend_x + 20, legend_y, width - legend_x - 24, 24), Qt.AlignLeft | Qt.AlignVCenter, text)

    def mousePressEvent(self, event):
        if not self.slices or self.total <= 0:
            return

        width = self.width()
        height = self.height()
        cx = int(width * 0.30)
        cy = int(height * 0.52)
        radius = min(180, int(min(width, height) * 0.31))

        dx = event.position().x() - cx
        dy = event.position().y() - cy
        dist_sq = dx * dx + dy * dy
        if dist_sq > radius * radius:
            return

        import math

        angle = math.degrees(math.atan2(-dy, dx))
        angle = (angle + 360.0) % 360.0
        qt_angle = (360.0 - angle) % 360.0

        for s in self.slices:
            start = s["start"] % 360.0
            end = (s["start"] + s["span"]) % 360.0
            if s["span"] >= 360.0:
                self.sliceActivated.emit(s["path"])
                return
            if start <= end:
                hit = start <= qt_angle <= end
            else:
                hit = qt_angle >= start or qt_angle <= end
            if hit:
                self.sliceActivated.emit(s["path"])
                return


class ScanWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(list, dict, float)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, scan_path: str, options: ScanOptions):
        super().__init__()
        self.scan_path = scan_path
        self.options = options
        self._cancel_requested = False

    def cancel(self):
        self._cancel_requested = True

    def _is_cancelled(self) -> bool:
        return self._cancel_requested

    def run(self):
        try:
            started = time.time()

            def report(count: int, message: str):
                self.progress.emit(count, message)

            records = scan_files(self.scan_path, self.options, report, self._is_cancelled)
            if self._is_cancelled():
                self.cancelled.emit()
                return

            analysis = analyze(records, self.options, report, self._is_cancelled, root_path=self.scan_path)
            if self._is_cancelled():
                self.cancelled.emit()
                return

            elapsed = time.time() - started
            self.finished.emit(records, analysis, elapsed)
        except Exception as ex:
            self.failed.emit(str(ex))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("StorageKiller Analytics (PySide6)")
        self.resize(1200, 820)

        self.thread: QThread | None = None
        self.worker: ScanWorker | None = None
        self.records = []
        self.analysis = None

        self.scan_path_input = QLineEdit(os.path.expanduser("~"))
        self.quick_mode_checkbox = QCheckBox("Quick duplicate mode")
        self.quick_mode_checkbox.setChecked(True)
        self.min_dup_size_spin = QSpinBox()
        self.min_dup_size_spin.setRange(1, 10_000_000)
        self.min_dup_size_spin.setValue(256)
        self.skip_dirs_input = QLineEdit(", ".join(sorted(DEFAULT_SKIP_DIR_NAMES)))
        self.skip_ext_input = QLineEdit(", ".join(sorted(DEFAULT_SKIP_EXTENSIONS)))

        self.status_label = QLabel("Pick a folder, then click Analyze.")
        self.progress_label = QLabel("Ready")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)

        self.summary_text = QTextEdit()
        self.summary_text.setReadOnly(True)
        self.summary_text.setFixedHeight(120)

        self.insights_text = QTextEdit()
        self.insights_text.setReadOnly(True)

        self.card_total = self._build_card("Files scanned", "--")
        self.card_footprint = self._build_card("Known footprint", "--")
        self.card_dupes = self._build_card("Duplicate savings", "--")
        self.card_duplicate_groups = self._build_card("Duplicate groups", "--")
        self.card_issues = self._build_card("Metadata issues", "--")
        self.card_hash_candidates = self._build_card("Duplicate candidates", "--")
        self.card_largest_folder = self._build_card("Largest folder", "--")
        self.card_largest_file = self._build_card("Largest file", "--")
        self.kpi_cards = [
            self.card_total,
            self.card_footprint,
            self.card_dupes,
            self.card_duplicate_groups,
            self.card_issues,
            self.card_hash_candidates,
            self.card_largest_folder,
            self.card_largest_file,
        ]

        self.ext_filter_input = QLineEdit()
        self.ext_filter_input.setPlaceholderText("Filter extensions...")
        self.dupe_filter_input = QLineEdit()
        self.dupe_filter_input.setPlaceholderText("Filter duplicates by path...")
        self.meta_filter_input = QLineEdit()
        self.meta_filter_input.setPlaceholderText("Filter metadata issues...")
        self.files_filter_input = QLineEdit()
        self.files_filter_input.setPlaceholderText("Filter largest files by path...")
        self.folders_filter_input = QLineEdit()
        self.folders_filter_input.setPlaceholderText("Filter largest folders by path...")

        self.ext_table = self._build_table(["Extension", "Total Size"])
        self.dupe_table = self._build_table(["Reclaimable", "File Size", "Copies", "Sample Path"])
        self.meta_table = self._build_table(["Status", "Path", "Error"])
        self.files_table = self._build_table(["Size", "Modified", "Path"])
        self.folders_table = self._build_table(["Size", "Folder Path"])
        self.pie_chart = PieChartWidget()
        self.pie_hint = QLabel("Click a slice to open its folder location.")
        self.folder_pie_chart = FolderPieChartWidget()
        self.folder_pie_hint = QLabel("Click a slice to open that folder.")

        self._build_ui()
        self._wire_table_open_location()
        self._wire_filters()

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        container = QVBoxLayout(root)
        container.setContentsMargins(14, 14, 14, 14)
        container.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Scan path:"))
        top.addWidget(self.scan_path_input, stretch=1)
        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self.pick_folder)
        self.analyze_btn = QPushButton("Analyze")
        self.analyze_btn.clicked.connect(self.start_scan)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel_scan)
        self.cancel_btn.setEnabled(False)
        top.addWidget(browse_btn)
        top.addWidget(self.analyze_btn)
        top.addWidget(self.cancel_btn)
        container.addLayout(top)

        options = QHBoxLayout()
        options.addWidget(self.quick_mode_checkbox)
        options.addWidget(QLabel("Min duplicate size (KB):"))
        options.addWidget(self.min_dup_size_spin)
        options.addStretch(1)
        container.addLayout(options)

        filters = QHBoxLayout()
        filters.addWidget(QLabel("Skip dirs:"))
        filters.addWidget(self.skip_dirs_input, stretch=1)
        filters.addWidget(QLabel("Skip ext:"))
        filters.addWidget(self.skip_ext_input, stretch=1)
        container.addLayout(filters)

        container.addWidget(self.status_label)
        container.addWidget(self.progress_label)
        container.addWidget(self.progress)

        tabs = QTabWidget()
        container.addWidget(tabs, stretch=1)

        insights_tab = QWidget()
        i_layout = QVBoxLayout(insights_tab)
        i_layout.addWidget(QLabel("Dashboard KPIs"))
        cards = QGridLayout()
        cards.addWidget(self.card_total, 0, 0)
        cards.addWidget(self.card_footprint, 0, 1)
        cards.addWidget(self.card_dupes, 0, 2)
        cards.addWidget(self.card_duplicate_groups, 0, 3)
        cards.addWidget(self.card_issues, 1, 0)
        cards.addWidget(self.card_hash_candidates, 1, 1)
        cards.addWidget(self.card_largest_folder, 1, 2)
        cards.addWidget(self.card_largest_file, 1, 3)
        i_layout.addLayout(cards)
        i_layout.addWidget(QLabel("Summary"))
        i_layout.addWidget(self.summary_text)
        i_layout.addWidget(QLabel("Top insights"))
        i_layout.addWidget(self.insights_text, stretch=1)
        i_layout.addWidget(QLabel("Top extensions"))
        i_layout.addWidget(self.ext_filter_input)
        i_layout.addWidget(self.ext_table, stretch=1)

        dup_tab = QWidget()
        d_layout = QVBoxLayout(dup_tab)
        d_layout.addWidget(self.dupe_filter_input)
        d_layout.addWidget(self.dupe_table)

        meta_tab = QWidget()
        m_layout = QVBoxLayout(meta_tab)
        m_layout.addWidget(self.meta_filter_input)
        m_layout.addWidget(self.meta_table)

        files_tab = QWidget()
        f_layout = QVBoxLayout(files_tab)
        f_layout.addWidget(self.files_filter_input)
        f_layout.addWidget(self.files_table)

        folders_tab = QWidget()
        fo_layout = QVBoxLayout(folders_tab)
        fo_layout.addWidget(self.folders_filter_input)
        fo_layout.addWidget(self.folders_table)

        pie_tab = QWidget()
        p_layout = QVBoxLayout(pie_tab)
        p_layout.addWidget(self.pie_hint)
        p_layout.addWidget(self.pie_chart)

        folder_pie_tab = QWidget()
        fp_layout = QVBoxLayout(folder_pie_tab)
        fp_layout.addWidget(self.folder_pie_hint)
        fp_layout.addWidget(self.folder_pie_chart)

        tabs.addTab(insights_tab, "Insights")
        tabs.addTab(dup_tab, "Duplicates")
        tabs.addTab(meta_tab, "Metadata Issues")
        tabs.addTab(files_tab, "Largest Files")
        tabs.addTab(folders_tab, "Largest Folders")
        tabs.addTab(pie_tab, "Largest Files Pie")
        tabs.addTab(folder_pie_tab, "Largest Folders Pie")

    def _build_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSortingEnabled(True)
        table.horizontalHeader().setStretchLastSection(True)
        table.verticalHeader().setVisible(False)
        return table

    def _build_card(self, title: str, value: str) -> QFrame:
        card = QFrame()
        card.setObjectName("insightCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        label = QLabel(title)
        label.setObjectName("insightCardTitle")
        value_label = QLabel(value)
        value_label.setObjectName("insightCardValue")
        layout.addWidget(label)
        layout.addWidget(value_label)
        card._value_label = value_label  # simple internal handle
        return card

    def _set_card_value(self, card: QFrame, text: str):
        value_label = getattr(card, "_value_label", None)
        if value_label:
            value_label.setText(text)

    def _wire_table_open_location(self):
        self.path_column_index = {
            self.dupe_table: 3,
            self.meta_table: 1,
            self.files_table: 2,
            self.folders_table: 1,
        }
        for table in self.path_column_index:
            table.cellDoubleClicked.connect(lambda row, _col, t=table: self._open_table_row_location(t, row))
            table.setContextMenuPolicy(Qt.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda pos, t=table: self._show_context_menu(t, pos))
        self.pie_chart.sliceActivated.connect(self._open_file_location)
        self.folder_pie_chart.sliceActivated.connect(self._open_file_location)

    def _wire_filters(self):
        self.ext_filter_input.textChanged.connect(lambda text: self._filter_table(self.ext_table, text))
        self.dupe_filter_input.textChanged.connect(lambda text: self._filter_table(self.dupe_table, text))
        self.meta_filter_input.textChanged.connect(lambda text: self._filter_table(self.meta_table, text))
        self.files_filter_input.textChanged.connect(lambda text: self._filter_table(self.files_table, text))
        self.folders_filter_input.textChanged.connect(lambda text: self._filter_table(self.folders_table, text))

    def _filter_table(self, table: QTableWidget, text: str):
        needle = text.strip().lower()
        for row in range(table.rowCount()):
            visible = True
            if needle:
                row_text_parts = []
                for col in range(table.columnCount()):
                    item = table.item(row, col)
                    if item:
                        row_text_parts.append(item.text().lower())
                visible = needle in " | ".join(row_text_parts)
            table.setRowHidden(row, not visible)

    def _show_context_menu(self, table: QTableWidget, pos):
        row = table.rowAt(pos.y())
        if row < 0:
            return
        table.selectRow(row)
        menu = QMenu(self)
        action = menu.addAction("Open file location")
        if action:
            action.triggered.connect(lambda: self._open_table_row_location(table, row))
        menu.exec(table.viewport().mapToGlobal(pos))

    def _open_table_row_location(self, table: QTableWidget, row: int):
        col = self.path_column_index.get(table)
        if col is None:
            return
        item = table.item(row, col)
        if not item:
            return
        path = item.text().strip()
        if not path:
            return
        self._open_file_location(path)

    def _open_file_location(self, path: str):
        normalized = os.path.normpath(path)
        if os.path.isfile(normalized):
            subprocess.Popen(["explorer", f"/select,{normalized}"])
            return
        if os.path.isdir(normalized):
            subprocess.Popen(["explorer", normalized])
            return
        QMessageBox.warning(self, "Path not found", f"This item no longer exists:\n{path}")

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose folder to scan", self.scan_path_input.text().strip())
        if folder:
            self.scan_path_input.setText(folder)

    def _build_options(self) -> ScanOptions | None:
        path = self.scan_path_input.text().strip()
        if not path or not os.path.isdir(path):
            QMessageBox.critical(self, "Invalid path", "Please pick a valid folder path.")
            return None

        min_kb = int(self.min_dup_size_spin.value())
        skip_dirs = {d.strip().lower() for d in self.skip_dirs_input.text().split(",") if d.strip()}

        skip_ext = set()
        for part in self.skip_ext_input.text().split(","):
            token = part.strip().lower()
            if not token:
                continue
            if not token.startswith("."):
                token = f".{token}"
            skip_ext.add(token)

        return ScanOptions(
            quick_mode=self.quick_mode_checkbox.isChecked(),
            min_dup_size_bytes=min_kb * 1024,
            skip_dir_names=skip_dirs,
            skip_extensions=skip_ext,
        )

    def start_scan(self):
        if self.thread:
            return

        options = self._build_options()
        if not options:
            return

        path = self.scan_path_input.text().strip()
        self._clear_results()
        self._set_running(True)
        self.status_label.setText(f"Analyzing {path} ...")
        self.progress_label.setText("Preparing scan...")
        self.progress.setRange(0, 0)

        self.thread = QThread(self)
        self.worker = ScanWorker(path, options)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_progress)
        self.worker.finished.connect(self.on_finished)
        self.worker.failed.connect(self.on_failed)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.finished.connect(self._cleanup_worker)
        self.worker.failed.connect(self._cleanup_worker)
        self.worker.cancelled.connect(self._cleanup_worker)
        self.thread.start()

    def cancel_scan(self):
        if self.worker:
            self.worker.cancel()
            self.progress_label.setText("Cancelling scan...")

    def _cleanup_worker(self, *_):
        if self.thread:
            self.thread.quit()
            self.thread.wait()
        self.thread = None
        self.worker = None
        self._set_running(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)

    def _set_running(self, running: bool):
        self.analyze_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    def _clear_results(self):
        self.summary_text.clear()
        self.insights_text.clear()
        for table in (self.ext_table, self.dupe_table, self.meta_table, self.files_table, self.folders_table):
            table.setRowCount(0)
        self.pie_chart.set_files([])
        self.folder_pie_chart.set_folders([])
        for card in self.kpi_cards:
            self._set_card_value(card, "--")

    def on_progress(self, count: int, message: str):
        self.progress_label.setText(f"{message} (items processed: {count:,})")

    def on_finished(self, records, analysis, elapsed: float):
        self.records = records
        self.analysis = analysis
        self.status_label.setText("Analysis complete.")
        self.progress_label.setText(f"Finished in {elapsed:.1f}s")

        summary_lines = [
            f"Files scanned: {analysis['total_files']:,}",
            f"Known size footprint: {human_bytes(analysis['total_size_known'])}",
            f"Duplicate groups: {len(analysis['duplicate_groups']):,} (reclaimable: {human_bytes(analysis['duplicate_reclaimable'])})",
            f"Metadata issues: {len(analysis['metadata_issues']):,}",
            f"Duplicate candidates: {analysis['hash_candidates']:,} (prefiltered checks: {analysis['sampled_candidates']:,})",
        ]
        self.summary_text.setPlainText("\n".join(summary_lines))
        self._set_card_value(self.card_total, f"{analysis['total_files']:,}")
        self._set_card_value(self.card_footprint, human_bytes(analysis["total_size_known"]))
        self._set_card_value(self.card_dupes, human_bytes(analysis["duplicate_reclaimable"]))
        self._set_card_value(self.card_duplicate_groups, f"{len(analysis['duplicate_groups']):,}")
        self._set_card_value(self.card_issues, f"{len(analysis['metadata_issues']):,}")
        self._set_card_value(self.card_hash_candidates, f"{analysis['hash_candidates']:,}")
        if analysis["top_folders"]:
            largest_folder_path, largest_folder_size = analysis["top_folders"][0]
            folder_name = os.path.basename(largest_folder_path.rstrip("\\/")) or largest_folder_path
            self._set_card_value(self.card_largest_folder, f"{folder_name} ({human_bytes(largest_folder_size)})")
        else:
            self._set_card_value(self.card_largest_folder, "--")
        if analysis["top_files"]:
            largest_file = analysis["top_files"][0]
            file_name = os.path.basename(largest_file.path) or largest_file.path
            self._set_card_value(self.card_largest_file, f"{file_name} ({human_bytes(largest_file.size)})")
        else:
            self._set_card_value(self.card_largest_file, "--")

        if analysis["insight_cards"]:
            lines = []
            for idx, (title, body) in enumerate(analysis["insight_cards"], start=1):
                lines.append(f"{idx}. {title}\n   {body}")
            self.insights_text.setPlainText("\n\n".join(lines))
        else:
            self.insights_text.setPlainText("No high-priority issues found in this scan.")

        for ext, size in analysis["top_extensions"]:
            self._append_row(
                self.ext_table,
                [ext, human_bytes(size)],
                numeric_columns={1: float(size)},
            )

        for group in analysis["duplicate_groups"][:300]:
            size = group[0].size or 0
            copies = len(group)
            waste = size * (copies - 1)
            self._append_row(
                self.dupe_table,
                [human_bytes(waste), human_bytes(size), str(copies), group[0].path],
                numeric_columns={0: float(waste), 1: float(size), 2: float(copies)},
            )

        for rec in analysis["metadata_issues"][:1000]:
            self._append_row(self.meta_table, [rec.status, rec.path, rec.error])

        for rec in analysis["top_files"][:1000]:
            modified = "Unknown"
            if rec.modified_ts is not None:
                modified = datetime.fromtimestamp(rec.modified_ts).strftime("%Y-%m-%d %H:%M")
            self._append_row(
                self.files_table,
                [human_bytes(rec.size), modified, rec.path],
                numeric_columns={0: float(rec.size or 0)},
            )
        for folder, size in analysis["top_folders"][:1000]:
            self._append_row(
                self.folders_table,
                [human_bytes(size), folder],
                numeric_columns={0: float(size)},
            )
        self.pie_chart.set_files(analysis["top_files"][:10])
        self.folder_pie_chart.set_folders(analysis["top_folders"][:10])

    def on_failed(self, error: str):
        self.status_label.setText("Scan failed.")
        QMessageBox.critical(self, "Scan failed", error)

    def on_cancelled(self):
        self.status_label.setText("Scan cancelled.")
        self.progress_label.setText("Cancelled by user.")

    def _append_row(self, table: QTableWidget, values: list[str], numeric_columns: dict[int, float] | None = None):
        row = table.rowCount()
        table.insertRow(row)
        numeric_columns = numeric_columns or {}
        for col, value in enumerate(values):
            if col in numeric_columns:
                table.setItem(row, col, SortableNumericItem(value, numeric_columns[col]))
            else:
                table.setItem(row, col, QTableWidgetItem(value))


def load_stylesheet(app: QApplication):
    style_path = os.path.join(os.path.dirname(__file__), "theme.qss")
    if not os.path.isfile(style_path):
        return
    with open(style_path, "r", encoding="utf-8") as handle:
        app.setStyleSheet(handle.read())


def main():
    qt_app = QApplication(sys.argv)
    load_stylesheet(qt_app)
    window = MainWindow()
    window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()

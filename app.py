import csv
import hashlib
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from tkinter import filedialog, messagebox, ttk


HASH_CHUNK_SIZE = 1024 * 1024
SAMPLE_CHUNK_SIZE = 64 * 1024
DEFAULT_SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "__pycache__",
    "node_modules",
    ".git",
    ".venv",
}
DEFAULT_SKIP_EXTENSIONS = {
    ".tmp",
    ".log",
    ".cache",
}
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


@dataclass
class FileRecord:
    path: str
    size: int | None
    extension: str
    modified_ts: float | None
    status: str
    error: str = ""
    sha256: str = ""


@dataclass
class ScanOptions:
    quick_mode: bool
    min_dup_size_bytes: int
    skip_dir_names: set[str]
    skip_extensions: set[str]


def human_bytes(value: int | None) -> str:
    if value is None:
        return "Unknown"
    if value < 0:
        return "Invalid"
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(value)
    idx = 0
    while size >= 1024 and idx < len(units) - 1:
        size /= 1024
        idx += 1
    return f"{size:,.2f} {units[idx]}"


def hash_file(path: str) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as file_handle:
        while True:
            chunk = file_handle.read(HASH_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def sample_signature(path: str, size: int) -> str:
    hasher = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as file_handle:
        if size <= SAMPLE_CHUNK_SIZE * 2:
            while True:
                chunk = file_handle.read(HASH_CHUNK_SIZE)
                if not chunk:
                    break
                hasher.update(chunk)
        else:
            head = file_handle.read(SAMPLE_CHUNK_SIZE)
            hasher.update(head)
            file_handle.seek(max(0, size - SAMPLE_CHUNK_SIZE))
            tail = file_handle.read(SAMPLE_CHUNK_SIZE)
            hasher.update(tail)
    return hasher.hexdigest()


def scan_files(root_path: str, options: ScanOptions, progress_callback, is_cancelled) -> list[FileRecord]:
    records: list[FileRecord] = []
    scanned = 0
    last_update = time.time()

    for current_root, dir_names, files in os.walk(root_path):
        if is_cancelled():
            break
        dir_names[:] = [d for d in dir_names if d.lower() not in options.skip_dir_names]
        for filename in files:
            if is_cancelled():
                break
            full_path = os.path.join(current_root, filename)
            ext = os.path.splitext(filename)[1].lower() or "<none>"
            if ext in options.skip_extensions:
                continue
            try:
                stat = os.stat(full_path)
                size = stat.st_size if isinstance(stat.st_size, int) else None
                modified = stat.st_mtime if isinstance(stat.st_mtime, (int, float)) else None
                status = "ok" if size is not None and size >= 0 else "missing_size"
                record = FileRecord(
                    path=full_path,
                    size=size,
                    extension=ext,
                    modified_ts=modified,
                    status=status,
                )
            except Exception as ex:
                record = FileRecord(
                    path=full_path,
                    size=None,
                    extension=ext,
                    modified_ts=None,
                    status="metadata_error",
                    error=str(ex),
                )
            records.append(record)
            scanned += 1

            now = time.time()
            if now - last_update > 0.15:
                progress_callback(scanned, f"Scanning: {full_path}")
                last_update = now

    progress_callback(scanned, "Scan complete. Building insights...")
    return records


def analyze(records: list[FileRecord], options: ScanOptions, progress_callback, is_cancelled, root_path: str | None = None) -> dict:
    total_files = len(records)
    metadata_issues = [r for r in records if r.status != "ok"]

    size_groups: dict[int, list[FileRecord]] = defaultdict(list)
    total_size_known = 0
    for rec in records:
        if rec.size is not None and rec.size >= 0:
            size_groups[rec.size].append(rec)
            total_size_known += rec.size

    candidate_groups = [
        group
        for group in size_groups.values()
        if len(group) > 1 and group[0].size and group[0].size >= options.min_dup_size_bytes
    ]
    candidate_count = sum(len(group) for group in candidate_groups)

    sampled = 0
    prefiltered_groups: list[list[FileRecord]] = []
    if options.quick_mode:
        for group in candidate_groups:
            sig_groups: dict[str, list[FileRecord]] = defaultdict(list)
            for rec in group:
                if is_cancelled():
                    break
                try:
                    sig = sample_signature(rec.path, rec.size or 0)
                    sig_groups[f"{rec.size}:{sig}"].append(rec)
                except Exception as ex:
                    rec.status = "hash_error"
                    rec.error = str(ex)
                sampled += 1
                progress_callback(total_files + sampled, f"Prefiltering duplicates: {rec.path}")
            prefiltered_groups.extend([g for g in sig_groups.values() if len(g) > 1])
            if is_cancelled():
                break
    else:
        prefiltered_groups = candidate_groups

    hashed = 0
    hash_groups: dict[str, list[FileRecord]] = defaultdict(list)
    for group in prefiltered_groups:
        for rec in group:
            if is_cancelled():
                break
            try:
                rec.sha256 = hash_file(rec.path)
                hash_groups[f"{rec.size}:{rec.sha256}"].append(rec)
            except Exception as ex:
                rec.status = "hash_error"
                rec.error = str(ex)
            hashed += 1
            progress_callback(total_files + hashed, f"Hashing for duplicates: {rec.path}")
        if is_cancelled():
            break

    duplicate_groups = [group for group in hash_groups.values() if len(group) > 1]
    duplicate_groups.sort(key=lambda g: (g[0].size or 0) * (len(g) - 1), reverse=True)

    duplicate_reclaimable = sum((group[0].size or 0) * (len(group) - 1) for group in duplicate_groups)

    top_files = [r for r in records if r.size is not None and r.size >= 0]
    top_files.sort(key=lambda r: r.size or 0, reverse=True)
    top_files = top_files[:100]

    folder_sizes: dict[str, int] = defaultdict(int)
    for rec in records:
        if rec.size is not None and rec.size >= 0:
            folder_sizes[os.path.dirname(rec.path)] += rec.size

    all_top_folders = sorted(folder_sizes.items(), key=lambda item: item[1], reverse=True)
    excluded_root = ""
    if root_path:
        excluded_root = os.path.normcase(os.path.normpath(root_path))
    elif records:
        try:
            excluded_root = os.path.normcase(os.path.normpath(os.path.commonpath([r.path for r in records])))
        except Exception:
            excluded_root = ""
    top_folders = [
        (folder, size)
        for folder, size in all_top_folders
        if os.path.normcase(os.path.normpath(folder)) != excluded_root
    ][:100]

    ext_totals: dict[str, int] = defaultdict(int)
    for rec in records:
        if rec.size is not None and rec.size >= 0:
            ext_totals[rec.extension] += rec.size
    top_extensions = sorted(ext_totals.items(), key=lambda item: item[1], reverse=True)[:25]

    insight_cards = []
    if duplicate_reclaimable > 0:
        insight_cards.append(
            (
                "Remove duplicate files first",
                f"Potential savings: {human_bytes(duplicate_reclaimable)} across {len(duplicate_groups)} groups.",
            )
        )
    if top_folders:
        insight_cards.append(
            (
                "Review your largest folder",
                f"{top_folders[0][0]} is using {human_bytes(top_folders[0][1])}.",
            )
        )
    if metadata_issues:
        insight_cards.append(
            (
                "Investigate metadata issues",
                f"{len(metadata_issues)} files had unreadable or missing metadata.",
            )
        )

    return {
        "total_files": total_files,
        "total_size_known": total_size_known,
        "metadata_issues": metadata_issues,
        "duplicate_groups": duplicate_groups,
        "duplicate_reclaimable": duplicate_reclaimable,
        "top_files": top_files,
        "top_folders": top_folders,
        "top_extensions": top_extensions,
        "insight_cards": insight_cards,
        "hash_candidates": candidate_count,
        "sampled_candidates": sampled,
    }


class StorageKillerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("StorageKiller Analytics")
        self.root.geometry("1150x760")
        self.root.minsize(1000, 680)

        self.scan_path = tk.StringVar(value=os.path.expanduser("~"))
        self.status_text = tk.StringVar(value="Pick a folder, then click Analyze.")
        self.progress_text = tk.StringVar(value="Ready")
        self.quick_mode = tk.BooleanVar(value=True)
        self.min_dup_size_kb = tk.IntVar(value=256)
        self.skip_dirs_text = tk.StringVar(value=", ".join(sorted(DEFAULT_SKIP_DIR_NAMES)))
        self.skip_ext_text = tk.StringVar(value=", ".join(sorted(DEFAULT_SKIP_EXTENSIONS)))
        self.scan_running = False
        self._cancel = False
        self.worker_thread: threading.Thread | None = None
        self.event_queue: queue.Queue = queue.Queue()
        self.records: list[FileRecord] = []
        self.analysis: dict | None = None

        self._build_ui()
        self._pump_queue()

    def _build_ui(self):
        top_frame = ttk.Frame(self.root, padding=12)
        top_frame.pack(fill=tk.X)

        ttk.Label(top_frame, text="Scan path:").pack(side=tk.LEFT)
        entry = ttk.Entry(top_frame, textvariable=self.scan_path)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8))

        ttk.Button(top_frame, text="Browse", command=self._pick_folder).pack(side=tk.LEFT)
        self.analyze_btn = ttk.Button(top_frame, text="Analyze", command=self._start_scan)
        self.analyze_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.cancel_btn = ttk.Button(top_frame, text="Cancel", command=self._cancel_scan, state=tk.DISABLED)
        self.cancel_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.export_btn = ttk.Button(top_frame, text="Export CSV", command=self._export_csv, state=tk.DISABLED)
        self.export_btn.pack(side=tk.LEFT, padx=(8, 0))

        options_frame = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        options_frame.pack(fill=tk.X)
        ttk.Checkbutton(
            options_frame,
            text="Quick duplicate mode (sample prefilter)",
            variable=self.quick_mode,
        ).pack(side=tk.LEFT)
        ttk.Label(options_frame, text="Min duplicate size (KB):").pack(side=tk.LEFT, padx=(18, 6))
        ttk.Spinbox(options_frame, from_=1, to=10_000_000, textvariable=self.min_dup_size_kb, width=9).pack(side=tk.LEFT)

        filter_frame = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        filter_frame.pack(fill=tk.X)
        ttk.Label(filter_frame, text="Skip dirs (comma-separated):").pack(side=tk.LEFT)
        ttk.Entry(filter_frame, textvariable=self.skip_dirs_text).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 12))
        ttk.Label(filter_frame, text="Skip ext:").pack(side=tk.LEFT)
        ttk.Entry(filter_frame, textvariable=self.skip_ext_text, width=30).pack(side=tk.LEFT, padx=(6, 0))

        status_frame = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        status_frame.pack(fill=tk.X)
        ttk.Label(status_frame, textvariable=self.status_text).pack(anchor=tk.W)
        ttk.Label(status_frame, textvariable=self.progress_text, foreground="#555").pack(anchor=tk.W, pady=(2, 0))

        self.progressbar = ttk.Progressbar(self.root, mode="indeterminate")
        self.progressbar.pack(fill=tk.X, padx=12, pady=(0, 12))

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

        self.dashboard_tab = ttk.Frame(self.tabs, padding=10)
        self.dupes_tab = ttk.Frame(self.tabs, padding=10)
        self.metadata_tab = ttk.Frame(self.tabs, padding=10)
        self.files_tab = ttk.Frame(self.tabs, padding=10)
        self.chart_tab = ttk.Frame(self.tabs, padding=10)

        self.tabs.add(self.dashboard_tab, text="Insights")
        self.tabs.add(self.dupes_tab, text="Duplicates")
        self.tabs.add(self.metadata_tab, text="Metadata Issues")
        self.tabs.add(self.files_tab, text="Largest Files")
        self.tabs.add(self.chart_tab, text="Largest Files Pie")

        self.summary_label = ttk.Label(self.dashboard_tab, text="No scan yet.", justify=tk.LEFT)
        self.summary_label.pack(anchor=tk.W, pady=(0, 10))

        self.card_text = tk.Text(self.dashboard_tab, height=12, wrap=tk.WORD, state=tk.DISABLED)
        self.card_text.pack(fill=tk.X, pady=(0, 10))

        self.ext_tree = self._make_tree(
            self.dashboard_tab,
            columns=("extension", "size"),
            headings=("Extension", "Total Size"),
        )
        self.ext_tree.pack(fill=tk.BOTH, expand=True)

        self.dupes_tree = self._make_tree(
            self.dupes_tab,
            columns=("waste", "size", "copies", "sample"),
            headings=("Reclaimable", "File Size", "Copies", "Sample Path"),
        )
        self.dupes_tree.pack(fill=tk.BOTH, expand=True)

        self.meta_tree = self._make_tree(
            self.metadata_tab,
            columns=("status", "path", "error"),
            headings=("Status", "Path", "Error"),
        )
        self.meta_tree.pack(fill=tk.BOTH, expand=True)

        self.files_tree = self._make_tree(
            self.files_tab,
            columns=("size", "modified", "path"),
            headings=("Size", "Modified", "Path"),
        )
        self.files_tree.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            self.chart_tab,
            text="Top largest files by size (double-click rows in Largest Files to open location).",
        ).pack(anchor=tk.W, pady=(0, 8))
        self.pie_canvas = tk.Canvas(self.chart_tab, height=420, background="white", highlightthickness=1, highlightbackground="#ddd")
        self.pie_canvas.pack(fill=tk.BOTH, expand=True)

        self._setup_location_actions()

    def _make_tree(self, parent, columns, headings):
        tree = ttk.Treeview(parent, columns=columns, show="headings")
        for col, heading in zip(columns, headings):
            tree.heading(col, text=heading)
            tree.column(col, width=180, anchor=tk.W)
        scroll_y = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scroll_y.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        return tree

    def _pick_folder(self):
        picked = filedialog.askdirectory(initialdir=self.scan_path.get() or os.path.expanduser("~"))
        if picked:
            self.scan_path.set(picked)

    def _start_scan(self):
        path = self.scan_path.get().strip()
        if not path or not os.path.isdir(path):
            messagebox.showerror("Invalid path", "Please pick a valid folder path to scan.")
            return
        if self.scan_running:
            return

        options = self._build_scan_options()
        if options is None:
            return

        self.scan_running = True
        self._cancel = False
        self.records = []
        self.analysis = None
        self._set_controls_running(True)
        self.status_text.set(f"Analyzing {path} ...")
        self.progress_text.set("Preparing scan...")
        self.progressbar.start(10)
        self._clear_tables()

        self.worker_thread = threading.Thread(target=self._worker_scan_and_analyze, args=(path, options), daemon=True)
        self.worker_thread.start()

    def _cancel_scan(self):
        self._cancel = True
        self.progress_text.set("Cancelling scan...")

    def _is_cancelled(self) -> bool:
        return self._cancel

    def _build_scan_options(self) -> ScanOptions | None:
        try:
            min_kb = int(self.min_dup_size_kb.get())
        except Exception:
            messagebox.showerror("Invalid option", "Min duplicate size must be a whole number.")
            return None
        if min_kb < 1:
            messagebox.showerror("Invalid option", "Min duplicate size must be at least 1 KB.")
            return None

        skip_dirs = {d.strip().lower() for d in self.skip_dirs_text.get().split(",") if d.strip()}
        skip_ext = set()
        for item in self.skip_ext_text.get().split(","):
            token = item.strip().lower()
            if not token:
                continue
            if not token.startswith("."):
                token = f".{token}"
            skip_ext.add(token)

        return ScanOptions(
            quick_mode=bool(self.quick_mode.get()),
            min_dup_size_bytes=min_kb * 1024,
            skip_dir_names=skip_dirs,
            skip_extensions=skip_ext,
        )

    def _worker_scan_and_analyze(self, path: str, options: ScanOptions):
        try:
            started = time.time()

            def report(count: int, msg: str):
                self.event_queue.put(("progress", count, msg))

            records = scan_files(path, options, report, self._is_cancelled)
            if self._is_cancelled():
                self.event_queue.put(("cancelled",))
                return

            analysis = analyze(records, options, report, self._is_cancelled, root_path=path)
            if self._is_cancelled():
                self.event_queue.put(("cancelled",))
                return

            elapsed = time.time() - started
            self.event_queue.put(("done", records, analysis, elapsed))
        except Exception as ex:
            self.event_queue.put(("error", str(ex)))

    def _pump_queue(self):
        try:
            while True:
                item = self.event_queue.get_nowait()
                msg_type = item[0]
                if msg_type == "progress":
                    _, count, msg = item
                    self.progress_text.set(f"{msg} (items processed: {count:,})")
                elif msg_type == "done":
                    _, records, analysis, elapsed = item
                    self.records = records
                    self.analysis = analysis
                    self._render_analysis(elapsed)
                    self.scan_running = False
                    self._set_controls_running(False)
                    self.progressbar.stop()
                    self.export_btn.configure(state=tk.NORMAL)
                elif msg_type == "error":
                    _, err = item
                    self.scan_running = False
                    self._set_controls_running(False)
                    self.progressbar.stop()
                    messagebox.showerror("Scan failed", f"An error occurred:\n{err}")
                elif msg_type == "cancelled":
                    self.scan_running = False
                    self._set_controls_running(False)
                    self.progressbar.stop()
                    self.status_text.set("Scan cancelled.")
                    self.progress_text.set("Cancelled by user.")
        except queue.Empty:
            pass
        self.root.after(120, self._pump_queue)

    def _set_controls_running(self, running: bool):
        if running:
            self.analyze_btn.configure(state=tk.DISABLED)
            self.cancel_btn.configure(state=tk.NORMAL)
            self.export_btn.configure(state=tk.DISABLED)
        else:
            self.analyze_btn.configure(state=tk.NORMAL)
            self.cancel_btn.configure(state=tk.DISABLED)

    def _clear_tables(self):
        for tree in (self.ext_tree, self.dupes_tree, self.meta_tree, self.files_tree):
            for row in tree.get_children():
                tree.delete(row)
        self.summary_label.configure(text="No scan yet.")
        self._set_card_text("")
        self._draw_largest_files_pie([])

    def _set_card_text(self, text: str):
        self.card_text.configure(state=tk.NORMAL)
        self.card_text.delete("1.0", tk.END)
        self.card_text.insert("1.0", text)
        self.card_text.configure(state=tk.DISABLED)

    def _render_analysis(self, elapsed: float):
        if not self.analysis:
            return

        total_files = self.analysis["total_files"]
        total_size_known = self.analysis["total_size_known"]
        metadata_issues = self.analysis["metadata_issues"]
        duplicate_groups = self.analysis["duplicate_groups"]
        duplicate_reclaimable = self.analysis["duplicate_reclaimable"]
        hash_candidates = self.analysis["hash_candidates"]
        sampled_candidates = self.analysis["sampled_candidates"]

        self.status_text.set("Analysis complete.")
        self.progress_text.set(f"Finished in {elapsed:.1f}s")

        summary = (
            f"Files scanned: {total_files:,}\n"
            f"Known size footprint: {human_bytes(total_size_known)}\n"
            f"Duplicate groups: {len(duplicate_groups):,} (reclaimable: {human_bytes(duplicate_reclaimable)})\n"
            f"Metadata issues: {len(metadata_issues):,}\n"
            f"Duplicate candidates: {hash_candidates:,} (prefiltered checks: {sampled_candidates:,})"
        )
        self.summary_label.configure(text=summary)

        if self.analysis["insight_cards"]:
            lines = []
            for idx, (title, body) in enumerate(self.analysis["insight_cards"], start=1):
                lines.append(f"{idx}. {title}\n   {body}")
            self._set_card_text("\n\n".join(lines))
        else:
            self._set_card_text("No high-priority issues found in this scan.")

        for ext, size in self.analysis["top_extensions"]:
            self.ext_tree.insert("", tk.END, values=(ext, human_bytes(size)))

        for group in duplicate_groups[:300]:
            size = group[0].size or 0
            copies = len(group)
            waste = size * (copies - 1)
            sample = group[0].path
            self.dupes_tree.insert("", tk.END, values=(human_bytes(waste), human_bytes(size), copies, sample))

        for rec in metadata_issues[:1000]:
            self.meta_tree.insert("", tk.END, values=(rec.status, rec.path, rec.error))

        for rec in self.analysis["top_files"][:1000]:
            modified = "Unknown"
            if rec.modified_ts is not None:
                modified = datetime.fromtimestamp(rec.modified_ts).strftime("%Y-%m-%d %H:%M")
            self.files_tree.insert("", tk.END, values=(human_bytes(rec.size), modified, rec.path))
        self._draw_largest_files_pie(self.analysis["top_files"][:10])

    def _setup_location_actions(self):
        self.tree_path_column_index = {
            self.dupes_tree: 3,
            self.meta_tree: 1,
            self.files_tree: 2,
        }
        self.location_menu = tk.Menu(self.root, tearoff=0)
        self.location_menu.add_command(label="Open file location", command=self._open_selected_location_from_menu)
        self._menu_tree: ttk.Treeview | None = None
        self._menu_item = ""

        for tree in self.tree_path_column_index:
            tree.bind("<Double-1>", self._on_tree_open_location, add="+")
            tree.bind("<Button-3>", self._on_tree_context_menu, add="+")

    def _on_tree_open_location(self, event):
        tree = event.widget
        item = tree.identify_row(event.y)
        if not item:
            return
        tree.selection_set(item)
        path = self._extract_path_from_item(tree, item)
        if path:
            self._open_file_location(path)

    def _on_tree_context_menu(self, event):
        tree = event.widget
        item = tree.identify_row(event.y)
        if not item:
            return
        tree.selection_set(item)
        self._menu_tree = tree
        self._menu_item = item
        try:
            self.location_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.location_menu.grab_release()

    def _open_selected_location_from_menu(self):
        if not self._menu_tree or not self._menu_item:
            return
        path = self._extract_path_from_item(self._menu_tree, self._menu_item)
        if path:
            self._open_file_location(path)

    def _extract_path_from_item(self, tree: ttk.Treeview, item: str) -> str:
        idx = self.tree_path_column_index.get(tree)
        if idx is None:
            return ""
        values = tree.item(item, "values")
        if not values or len(values) <= idx:
            return ""
        return str(values[idx]).strip()

    def _open_file_location(self, path: str):
        if not path:
            return
        normalized = os.path.normpath(path)
        if os.path.isfile(normalized):
            subprocess.Popen(["explorer", f"/select,{normalized}"])
            return
        if os.path.isdir(normalized):
            subprocess.Popen(["explorer", normalized])
            return
        messagebox.showwarning("Path not found", f"This item no longer exists:\n{path}")

    def _draw_largest_files_pie(self, top_files: list[FileRecord]):
        self.pie_canvas.delete("all")
        if not top_files:
            self.pie_canvas.create_text(16, 20, anchor=tk.NW, text="Run a scan to display the largest-files pie chart.", fill="#444")
            return

        sizes = [(rec.path, rec.size or 0) for rec in top_files if (rec.size or 0) > 0]
        total = sum(size for _, size in sizes)
        if total <= 0:
            self.pie_canvas.create_text(16, 20, anchor=tk.NW, text="No non-zero file sizes available for charting.", fill="#444")
            return

        width = max(self.pie_canvas.winfo_width(), 700)
        height = max(self.pie_canvas.winfo_height(), 420)
        cx = int(width * 0.30)
        cy = int(height * 0.50)
        radius = min(180, int(min(width, height) * 0.32))
        legend_x = int(width * 0.58)
        legend_y = 24

        start = 0.0
        for i, (path, size) in enumerate(sizes):
            extent = 360.0 * (size / total)
            color = PIE_COLORS[i % len(PIE_COLORS)]
            self.pie_canvas.create_arc(
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
                start=start,
                extent=extent,
                fill=color,
                outline="white",
            )
            start += extent

            percent = (size / total) * 100.0
            short_name = os.path.basename(path) or path
            if len(short_name) > 42:
                short_name = short_name[:39] + "..."
            line = f"{i + 1}. {short_name} - {human_bytes(size)} ({percent:.1f}%)"
            self.pie_canvas.create_rectangle(legend_x, legend_y + i * 28 + 3, legend_x + 12, legend_y + i * 28 + 15, fill=color, outline="")
            self.pie_canvas.create_text(legend_x + 18, legend_y + i * 28, anchor=tk.NW, text=line, fill="#222")

    def _export_csv(self):
        if not self.records or not self.analysis:
            messagebox.showwarning("Nothing to export", "Run an analysis before exporting.")
            return

        default_name = f"storagekiller-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
        output_path = filedialog.asksaveasfilename(
            title="Export report CSV",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not output_path:
            return

        with open(output_path, "w", newline="", encoding="utf-8") as file_handle:
            writer = csv.writer(file_handle)
            writer.writerow(["section", "metric", "value"])
            writer.writerow(["summary", "files_scanned", self.analysis["total_files"]])
            writer.writerow(["summary", "known_size_bytes", self.analysis["total_size_known"]])
            writer.writerow(["summary", "duplicate_groups", len(self.analysis["duplicate_groups"])])
            writer.writerow(["summary", "duplicate_reclaimable_bytes", self.analysis["duplicate_reclaimable"]])
            writer.writerow(["summary", "metadata_issues", len(self.analysis["metadata_issues"])])
            writer.writerow([])

            writer.writerow(["top_extensions", "extension", "total_size_bytes"])
            for ext, size in self.analysis["top_extensions"]:
                writer.writerow(["top_extensions", ext, size])
            writer.writerow([])

            writer.writerow(["top_folders", "folder", "total_size_bytes"])
            for folder, size in self.analysis["top_folders"][:500]:
                writer.writerow(["top_folders", folder, size])
            writer.writerow([])

            writer.writerow(["duplicate_group", "file_size_bytes", "copies", "reclaimable_bytes", "path"])
            for group in self.analysis["duplicate_groups"]:
                size = group[0].size or 0
                copies = len(group)
                waste = size * (copies - 1)
                for rec in group:
                    writer.writerow(["duplicate_group", size, copies, waste, rec.path])
            writer.writerow([])

            writer.writerow(["metadata_issue", "status", "path", "error"])
            for rec in self.analysis["metadata_issues"]:
                writer.writerow(["metadata_issue", rec.status, rec.path, rec.error])

        messagebox.showinfo("Export complete", f"Report saved to:\n{output_path}")


def main():
    root = tk.Tk()
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    app = StorageKillerApp(root)
    _ = app
    root.mainloop()


if __name__ == "__main__":
    main()

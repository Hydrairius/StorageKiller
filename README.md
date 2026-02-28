# StorageKiller Analytics

StorageKiller is a local Windows desktop app for storage intelligence and cleanup planning.

It helps you quickly identify:
- duplicate files (content-based matching)
- metadata anomalies (including unreadable file metadata)
- the largest files and folders consuming space
- high-priority cleanup opportunities through KPI cards and insights

---

## Current App Versions

- `app.py` - Tkinter version (lightweight, no extra dependencies)
- `app_qt.py` - PySide6 version (modern UI, stylesheet support, dashboard experience)

The PySide6 app is the recommended UI.

---

## Key Features

- Local-only scan and analysis (no cloud upload)
- Configurable scan scope and speed:
  - quick duplicate prefilter mode
  - minimum duplicate file size threshold
  - skip directories and extensions
- Duplicate detection pipeline:
  1. group by size
  2. optional sample-signature prefilter
  3. full SHA-256 hash verification for likely matches
- KPI dashboard on Insights page (PySide6)
- Sortable/filterable analytics tables (PySide6)
- Largest files and largest folders analytics
- Interactive pie charts for files and folders (PySide6)
- Open file/folder location directly from rows and chart slices
- CSV export for report sharing

---

## Requirements

- Windows 10/11
- Python 3.10+ (tested with Python 3.12)

For Tkinter app:
- no extra package required (standard library)

For PySide6 app:
- `PySide6`

For packaging to `.exe`:
- `PyInstaller`
- `Pillow` (used to process/validate icon data during build)

---

## Installation

From the project root:

```powershell
py -3 -m pip install PySide6 pyinstaller Pillow
```

---

## Run

Tkinter app:

```powershell
py -3 app.py
```

PySide6 app:

```powershell
py -3 app_qt.py
```

---

## Using the App

1. Click **Browse** and select the scan root.
2. Optional: tune performance controls (quick mode, min duplicate size, skip lists).
3. Click **Analyze**.
4. Review:
   - **Insights** (KPI dashboard + high-level summaries)
   - **Duplicates**
   - **Metadata Issues**
   - **Largest Files**
   - **Largest Folders**
   - **Largest Files Pie**
   - **Largest Folders Pie**
5. Click **Export CSV** if needed.

Open location actions:
- table rows: double-click or right-click -> **Open file location**
- pie chart slices (PySide6): click slice to open related location

---

## Insight Rules and Behavior

- Duplicate reclaimable space = `file_size * (copy_count - 1)`  
  (assumes one copy is retained).
- Largest-folder rankings **exclude the selected scan root itself** so insights focus on subfolders.
- Restricted/locked files are shown under metadata issues.

---

## Build Executables

### One-file executable (recommended for sharing)

```powershell
py -3 -m PyInstaller --noconfirm --windowed --onefile --name StorageKiller app_qt.py --add-data "theme.qss;." --icon "assets\app.ico"
```

Output:
- `dist\StorageKiller.exe`

### One-dir executable

```powershell
py -3 -m PyInstaller --noconfirm --windowed --name StorageKiller app_qt.py --add-data "theme.qss;." --icon "assets\app.ico"
```

Output:
- `dist\StorageKiller\StorageKiller.exe`

Important:
- Use executables from `dist\...`, not `build\...` (build artifacts are intermediate and may fail at runtime).

---

## Icon Setup

- Place icon at: `assets\app.ico`
- The project spec files are already configured to use this icon for future builds.

---

## Project Licensing

- Project license: MIT (`LICENSE`)
- Third-party notices: `THIRD_PARTY_NOTICES.md`

If distributing binaries, include both files and preserve dependency notices/licenses included in packaged output.

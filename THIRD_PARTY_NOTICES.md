# Third-Party Notices

This project is licensed under the MIT License (see `LICENSE`).

Third-party software used by this project may be distributed under different
licenses. If you distribute packaged binaries (for example from `dist/`), keep
all required third-party notices and license files.

## Runtime and Packaging Components

- Python standard library (`tkinter`)
  - Included with Python distribution
  - License terms are provided by Python Software Foundation and Python docs
- Tcl/Tk runtime files (bundled when packaging GUI apps)
  - License terms are typically included in packaged output (for example
    `license.terms`)
- PySide6 (optional UI in `app_qt.py`)
  - Licensed by The Qt Company / Qt for Python terms
  - Typically LGPL/commercial licensing applies depending on usage
  - Review and comply with the current Qt/PySide6 distribution requirements

## Distributor Checklist

When shipping binaries/installers:

- Include this file and the project `LICENSE`
- Preserve third-party license files copied into packaged output
- Provide attribution/notice files required by dependency licenses
- Validate obligations for dynamic linking, reverse-engineering notice, and
  replacement rights where applicable (for LGPL-licensed components)

## Source of Truth

You are responsible for verifying the current license terms of all
dependencies at release time.

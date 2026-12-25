# MabuSnip

[English](README.md) | [日本語](README.ja.md)

![MabuSnip icon](assets/mabusnip.png)

A screenshot tool for Windows: select a region, annotate it on the spot,
then save, copy, or pin it. All monitors are frozen while you select,
and a toolbar appears right after selection for editing.

![Resident window](docs/images/control-window.png)

![Editing toolbar](docs/images/toolbar.png)

## Features

- Press `F1` to freeze all monitors and select a region (multi-monitor support)
- Toolbar appears immediately after selection for in-place editing
- Rectangle, ellipse, arrow, line, pen, highlighter, text, numbered step markers, mosaic, blur, and eraser tools
- Color and thickness changes, undo / redo, clear all annotations
- `Ctrl+S` to save as, `Ctrl+Shift+S` for quick save, `Ctrl+C` / `Enter` to copy
- Pin the edited result always-on-top; `F3` pins the clipboard image too
- Pinned images can be dragged, resized with the wheel, made transparent with `Ctrl+wheel`, and closed with a double-click
- System tray residency, background startup, single-instance guard
- Toggle startup registration and desktop icon creation from the resident window or tray menu
- If a hotkey conflicts with another app, it automatically falls back to an alternate key
- No network communication: captured images and settings are never sent anywhere

![Annotation sample](docs/images/annotation-sample.png)

## Usage

With the standalone executable, just double-click `MabuSnip.exe`.
No Python or PySide6 installation is needed.

To run from source, double-click `run_windows.bat` in an environment
with Python 3.12. It creates `.venv` and installs the required packages.
Use `run_background.bat` to start in the background.

| Action | Key |
| --- | --- |
| Select region and edit | `F1` (`Ctrl+Alt+A` on conflict) |
| Pin clipboard image | `F3` (`Ctrl+Alt+P` on conflict) |
| Save as | `Ctrl+S` |
| Quick save | `Ctrl+Shift+S` |
| Copy and finish | `Ctrl+C` / `Enter` |
| Cancel | `Esc` |
| Undo / redo | `Ctrl+Z` / `Ctrl+Y` |

Editing tool shortcuts: `V` select, `R` rectangle, `O` ellipse,
`A` arrow, `L` line, `P` pen, `H` highlighter, `T` text, `N` numbered marker, `M` mosaic,
`B` blur, `E` eraser.

Command-line operation is also available:

```text
MabuSnip.exe --background
MabuSnip.exe --capture
MabuSnip.exe --pin
MabuSnip.exe --close-pins
MabuSnip.exe --enable-startup
MabuSnip.exe --create-desktop-shortcut
MabuSnip.exe --quit
```

## Configuration

The quick-save directory defaults to `Pictures\MabuSnip`.
Place a `mabusnip.json` next to the executable to change it;
see `mabusnip.example.json`.

```json
{
  "quick_save_dir": "C:\\Users\\you\\Pictures\\MabuSnip",
  "capture_hotkey": "Ctrl+Shift+A",
  "pin_hotkey": "Ctrl+Shift+P",
  "start_in_background": false
}
```

## Building

Run `build_windows.bat` to build the standalone executable.
PyInstaller produces `dist\MabuSnip.exe` and a portable ZIP.

If Inno Setup is installed, `build_installer.bat` also builds an
installer, which can optionally create a desktop icon and register
startup on install.

The GitHub Actions workflow (`.github/workflows/build-windows.yml`)
can also build the standalone executable on Windows automatically.
Pushing a tag attaches the executable to the release.

## Development

```text
python -m pip install -r requirements.txt
python src/mabusnip.py
python -m unittest discover -s tests
```

## Not implemented

- Automatic detection of windows or UI elements
- Scrolling capture
- OCR
- Capture history
- Hotkey settings UI (currently changed via `mabusnip.json`)

## License

MIT License. See [LICENSE](LICENSE) for details.

MabuSnip is an independent implementation and is not affiliated with Snipaste.

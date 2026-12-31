# 📌 Windows連携とスタートアップ登録
# 💡 src/mabusnip.py から再公開される

from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction, QBrush, QColor, QCursor, QDesktopServices, QFont, QGuiApplication,
    QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygon,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QFrame, QGraphicsDropShadowEffect,
    QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton,
    QSizePolicy, QSpacerItem, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget,
)

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageGrab

from mabusnip_core import (
    APP_NAME,
    IS_WINDOWS,
    app_dir,
)
from mabusnip_theme import (
    resource_path,
)

# 📌 Windows連携


def enable_dpi_awareness() -> None:
    """高DPI環境で座標と実ピクセルを一致させる。"""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen_bounds() -> tuple[int, int, int, int]:
    """全モニターを包む仮想画面の原点と大きさを返す。"""
    if IS_WINDOWS:
        user32 = ctypes.windll.user32
        return (
            user32.GetSystemMetrics(76),   # SM_XVIRTUALSCREEN
            user32.GetSystemMetrics(77),   # SM_YVIRTUALSCREEN
            user32.GetSystemMetrics(78),   # SM_CXVIRTUALSCREEN
            user32.GetSystemMetrics(79),   # SM_CYVIRTUALSCREEN
        )
    return (0, 0, 0, 0)


def grab_all_screens() -> tuple[Image.Image, tuple[int, int]]:
    """全モニターを凍結画像として取得する。"""
    if IS_WINDOWS:
        image = ImageGrab.grab(all_screens=True)
        x, y, _w, _h = virtual_screen_bounds()
        return image.convert("RGB"), (x, y)
    image = ImageGrab.grab()
    return image.convert("RGB"), (0, 0)


def copy_image_to_clipboard(image: Image.Image) -> None:
    """画像をWindowsクリップボードへ CF_DIB 形式で入れる。"""
    if not IS_WINDOWS:
        raise RuntimeError("クリップボードへの画像コピーはWindows版で対応します")
    import io

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "BMP")
    dib = buffer.getvalue()[14:]  # BMPファイルヘッダーを除く
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if not user32.OpenClipboard(None):
        raise RuntimeError("クリップボードを開けませんでした")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(dib))  # GMEM_MOVEABLE
        if not handle:
            raise RuntimeError("クリップボード用メモリを確保できませんでした")
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, dib, len(dib))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(8, handle):  # CF_DIB
            kernel32.GlobalFree(handle)
            raise RuntimeError("クリップボードへ画像を入れられませんでした")
    finally:
        user32.CloseClipboard()


def parse_hotkey(spec: str) -> tuple[int, int, str]:
    """「Ctrl+Shift+A」形式をWin32の修飾キーと仮想キーへ変換する。"""
    parts = [part.strip() for part in spec.split("+") if part.strip()]
    if not parts:
        raise ValueError("ホットキーが空です")
    modifiers = 0x4000  # MOD_NOREPEAT
    labels: list[str] = []
    key_name = ""
    for part in parts:
        upper = part.upper()
        if upper in ("CTRL", "CONTROL"):
            modifiers |= 0x0002
            labels.append("Ctrl")
        elif upper == "ALT":
            modifiers |= 0x0001
            labels.append("Alt")
        elif upper == "SHIFT":
            modifiers |= 0x0004
            labels.append("Shift")
        elif upper in ("WIN", "WINDOWS", "META"):
            modifiers |= 0x0008
            labels.append("Win")
        else:
            key_name = upper
    if not key_name:
        raise ValueError(f"キーがありません: {spec}")
    if key_name.startswith("F") and key_name[1:].isdigit():
        number = int(key_name[1:])
        if not 1 <= number <= 24:
            raise ValueError(f"対応していないファンクションキーです: {spec}")
        vk = 0x70 + number - 1
        labels.append(f"F{number}")
    elif len(key_name) == 1 and key_name.isalnum():
        vk = ord(key_name)
        labels.append(key_name)
    else:
        named = {
            "PRINTSCREEN": (0x2C, "PrintScreen"),
            "PRTSC": (0x2C, "PrintScreen"),
            "SPACE": (0x20, "Space"),
            "TAB": (0x09, "Tab"),
            "ESC": (0x1B, "Esc"),
            "ESCAPE": (0x1B, "Esc"),
            "HOME": (0x24, "Home"),
            "END": (0x23, "End"),
            "INSERT": (0x2D, "Insert"),
            "DELETE": (0x2E, "Delete"),
        }
        if key_name not in named:
            raise ValueError(f"対応していないキーです: {spec}")
        vk, label = named[key_name]
        labels.append(label)
    return modifiers, vk, "+".join(labels)


class HotkeyThread(threading.Thread):
    """撮影・ピン留めのグローバルホットキー待受。

    F1/F3が他アプリと競合していたら、自動で代替キーへ切り替える。
    """

    FALLBACKS = {1: "Ctrl+Alt+A", 2: "Ctrl+Alt+P"}

    def __init__(self, events: "queue.Queue[str]", capture_hotkey: str = "F1",
                 pin_hotkey: str = "F3") -> None:
        super().__init__(daemon=True)
        self.events = events
        self.specs = {1: capture_hotkey, 2: pin_hotkey}

    def run(self) -> None:
        if not IS_WINDOWS:
            return
        user32 = ctypes.windll.user32
        labels: dict[int, str] = {}
        fallback_used: dict[int, bool] = {}
        for hotkey_id, spec in self.specs.items():
            registered = False
            for candidate in (spec, self.FALLBACKS[hotkey_id]):
                try:
                    modifiers, vk, label = parse_hotkey(candidate)
                except ValueError:
                    continue
                if user32.RegisterHotKey(None, hotkey_id, modifiers, vk):
                    labels[hotkey_id] = label
                    fallback_used[hotkey_id] = candidate != spec
                    registered = True
                    break
            if not registered:
                labels[hotkey_id] = "未登録"
                fallback_used[hotkey_id] = True
        self.events.put(
            "hotkey_status:"
            f"{labels[1]}|{labels[2]}|{int(fallback_used[1])}|{int(fallback_used[2])}"
        )
        if labels[1] == "未登録" and labels[2] == "未登録":
            return

        class Msg(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p),
                ("message", ctypes.c_uint),
                ("wparam", ctypes.c_size_t),
                ("lparam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint),
                ("pt_x", ctypes.c_long),
                ("pt_y", ctypes.c_long),
            ]

        msg = Msg()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.events.put("capture" if msg.wparam == 1 else "pin_clipboard")


# 📌 スタートアップ登録（Windows）

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command() -> str:
    """スタートアップに登録するコマンドを作る。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    script = Path(__file__).resolve()
    return f'"{pythonw}" "{script}" --background'


def startup_shortcut_path() -> Path:
    """スタートアップフォルダー内のショートカット場所を返す。"""
    appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return (
        appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        / "Startup" / f"{APP_NAME}.lnk"
    )


def _create_shortcut(shortcut: Path, arguments: str, description: str) -> None:
    """自作アイコン付きショートカットを作る。"""
    shortcut.parent.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False):
        target = sys.executable
        working_dir = str(Path(sys.executable).resolve().parent)
        full_arguments = arguments
    else:
        target = str(Path(sys.executable).with_name("pythonw.exe"))
        working_dir = str(app_dir())
        full_arguments = f'"{Path(__file__).resolve()}" {arguments}'.strip()
    icon = resource_path("assets/mabusnip.ico")
    icon_location = str(icon) if icon.exists() else target

    def ps_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        f"$shortcut = $shell.CreateShortcut({ps_quote(str(shortcut))}); "
        f"$shortcut.TargetPath = {ps_quote(target)}; "
        f"$shortcut.Arguments = {ps_quote(full_arguments)}; "
        f"$shortcut.WorkingDirectory = {ps_quote(working_dir)}; "
        f"$shortcut.IconLocation = {ps_quote(icon_location)}; "
        f"$shortcut.Description = {ps_quote(description)}; "
        "$shortcut.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        check=True, capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _create_startup_shortcut() -> None:
    """スタートアップフォルダーへ背景起動ショートカットを作る。"""
    _create_shortcut(
        startup_shortcut_path(), "--background", f"{APP_NAME} バックグラウンド実行"
    )


def desktop_dir() -> Path:
    """デスクトップフォルダーの場所を返す。OneDrive配下にも対応する。"""
    if IS_WINDOWS:
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _kind = winreg.QueryValueEx(key, "Desktop")
                return Path(os.path.expandvars(str(value)))
        except OSError:
            pass
    return Path.home() / "Desktop"


def desktop_shortcut_path() -> Path:
    """デスクトップアイコンの場所を返す。"""
    return desktop_dir() / f"{APP_NAME}.lnk"


def is_desktop_shortcut_enabled() -> bool:
    """デスクトップアイコンがあるか調べる。"""
    return IS_WINDOWS and desktop_shortcut_path().exists()


def set_desktop_shortcut(enabled: bool) -> None:
    """デスクトップアイコンを作成または削除する。"""
    if not IS_WINDOWS:
        raise RuntimeError("デスクトップアイコンはWindows版で対応します")
    if enabled:
        _create_shortcut(desktop_shortcut_path(), "", f"{APP_NAME} スクリーンショット")
    else:
        desktop_shortcut_path().unlink(missing_ok=True)


def is_autostart_enabled() -> bool:
    """スタートアップ登録が有効か調べる。"""
    if not IS_WINDOWS:
        return False
    if startup_shortcut_path().exists():
        return True
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, APP_NAME)
            return bool(value)
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    """スタートアップ登録を切り替える。

    レジストリRunキーとスタートアップフォルダーの両方へ登録し、
    解除時は両方消す。どちらか片方でも成功すれば有効とみなす。
    """
    if not IS_WINDOWS:
        raise RuntimeError("スタートアップ登録はWindows版で対応します")
    import winreg

    errors: list[str] = []
    if enabled:
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, autostart_command())
        except OSError as exc:
            errors.append(str(exc))
        try:
            _create_startup_shortcut()
        except Exception as exc:
            errors.append(str(exc))
        if errors and not is_autostart_enabled():
            raise RuntimeError(" / ".join(errors))
    else:
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        except OSError as exc:
            errors.append(str(exc))
        try:
            startup_shortcut_path().unlink(missing_ok=True)
        except OSError as exc:
            errors.append(str(exc))
        if errors and is_autostart_enabled():
            raise RuntimeError(" / ".join(errors))

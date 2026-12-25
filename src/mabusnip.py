#!/usr/bin/env python3
# 📌 MabuSnip
# Snipaste風の「範囲選択 -> その場で注釈 -> 保存/コピー/ピン留め」を
# Windows向けに小さく実装した試作品。
# UIは PySide6、画像処理は Pillow。グローバルホットキーは Win32 API を直接使う。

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

APP_NAME = "MabuSnip"
APP_VERSION = "0.5.0"
IS_WINDOWS = sys.platform.startswith("win")
UI_FONT = "Yu Gothic UI"


# 📌 データモデル


@dataclass
class Annotation:
    """1件の注釈。座標は選択範囲の左上を原点とする。"""

    kind: str
    points: list[tuple[int, int]]
    color: str = "#ff3b30"
    width: int = 4
    text: str = ""


@dataclass
class Settings:
    """保存先などの最小設定。"""

    quick_save_dir: str = str(Path.home() / "Pictures" / APP_NAME)
    capture_hotkey: str = "F1"
    pin_hotkey: str = "F3"
    start_in_background: bool = False

    @classmethod
    def load(cls) -> "Settings":
        path = app_dir() / "mabusnip.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                defaults = cls()
                return cls(
                    quick_save_dir=str(data.get("quick_save_dir") or defaults.quick_save_dir),
                    capture_hotkey=str(data.get("capture_hotkey") or defaults.capture_hotkey),
                    pin_hotkey=str(data.get("pin_hotkey") or defaults.pin_hotkey),
                    start_in_background=bool(data.get("start_in_background", False)),
                )
            except Exception:
                pass
        return cls()


def app_dir() -> Path:
    """実行ファイルまたはスクリプトのあるフォルダーを返す。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


# 🎨 幾何と描画


def normalize_rect(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int, int, int]:
    """2点から左上・右下の矩形を作る。"""
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def clamp_point(point: tuple[int, int], width: int, height: int) -> tuple[int, int]:
    """点を画像範囲内へ収める。"""
    return (max(0, min(width - 1, point[0])), max(0, min(height - 1, point[1])))


def annotation_bbox(ann: Annotation) -> tuple[int, int, int, int]:
    """注釈のおおよその外接矩形を返す。消しゴム判定用。"""
    if not ann.points:
        return (0, 0, 0, 0)
    xs = [p[0] for p in ann.points]
    ys = [p[1] for p in ann.points]
    pad = max(8, ann.width * 2)
    if ann.kind == "step":
        radius = max(14, ann.width * 4)
        return (xs[0] - radius, ys[0] - radius, xs[0] + radius, ys[0] + radius)
    if ann.kind == "text":
        return (xs[0] - pad, ys[0] - pad, xs[0] + max(80, len(ann.text) * 18), ys[0] + 44)
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def next_step_number(annotations: list[Annotation]) -> int:
    """番号マーカーの次の番号を返す。削除後は最大値の次から続ける。"""
    numbers = [
        int(ann.text)
        for ann in annotations
        if ann.kind == "step" and ann.text.isdigit()
    ]
    return max(numbers, default=0) + 1


def load_font(size: int) -> ImageFont.ImageFont:
    """Windowsの日本語フォントを優先して読み込む。"""
    candidates = [
        r"C:\Windows\Fonts\YuGothM.ttc",
        r"C:\Windows\Fonts\meiryo.ttc",
        r"C:\Windows\Fonts\msgothic.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def hex_to_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """#RRGGBB を RGBA へ変換する。"""
    value = color.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), alpha)


def draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int],
               color: str, width: int) -> None:
    """矢印を描く。"""
    draw.line([start, end], fill=hex_to_rgba(color), width=width)
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    head = max(14, width * 4)
    for delta in (2.65, -2.65):
        point = (
            int(end[0] + head * math.cos(angle + delta)),
            int(end[1] + head * math.sin(angle + delta)),
        )
        draw.line([end, point], fill=hex_to_rgba(color), width=width)


def apply_region_effect(image: Image.Image, rect: tuple[int, int, int, int],
                        kind: str, width: int) -> None:
    """モザイクまたはぼかしを画像へ直接適用する。"""
    x0, y0, x1, y1 = rect
    x0, y0 = clamp_point((x0, y0), image.width, image.height)
    x1, y1 = clamp_point((x1, y1), image.width, image.height)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    crop = image.crop((x0, y0, x1, y1))
    if kind == "mosaic":
        block = max(6, width * 3)
        small = crop.resize(
            (max(1, crop.width // block), max(1, crop.height // block)),
            Image.Resampling.BOX,
        )
        crop = small.resize(crop.size, Image.Resampling.NEAREST)
    else:
        crop = crop.filter(ImageFilter.GaussianBlur(radius=max(5, width * 2)))
    image.paste(crop, (x0, y0))


def render_annotations(base: Image.Image, annotations: list[Annotation]) -> Image.Image:
    """元画像へ注釈を焼き込んだ新しい画像を返す。"""
    image = base.convert("RGBA").copy()
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for ann in annotations:
        if ann.kind in ("mosaic", "blur") and len(ann.points) >= 2:
            # 📌 領域効果は下地へ先に適用する
            image.alpha_composite(overlay)
            overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            apply_region_effect(image, normalize_rect(ann.points[0], ann.points[1]), ann.kind, ann.width)
            continue
        if len(ann.points) < 1:
            continue
        color = hex_to_rgba(ann.color)
        if ann.kind == "rectangle" and len(ann.points) >= 2:
            draw.rectangle(normalize_rect(ann.points[0], ann.points[1]), outline=color, width=ann.width)
        elif ann.kind == "ellipse" and len(ann.points) >= 2:
            draw.ellipse(normalize_rect(ann.points[0], ann.points[1]), outline=color, width=ann.width)
        elif ann.kind == "line" and len(ann.points) >= 2:
            draw.line([ann.points[0], ann.points[1]], fill=color, width=ann.width)
        elif ann.kind == "arrow" and len(ann.points) >= 2:
            draw_arrow(draw, ann.points[0], ann.points[1], ann.color, ann.width)
        elif ann.kind == "pen" and len(ann.points) >= 2:
            draw.line(ann.points, fill=color, width=ann.width, joint="curve")
        elif ann.kind == "marker" and len(ann.points) >= 2:
            draw.line(ann.points, fill=hex_to_rgba(ann.color, 110),
                      width=max(10, ann.width * 4), joint="curve")
        elif ann.kind == "step" and ann.text:
            # 💡 手順説明用の自動採番マーカー
            radius = max(14, ann.width * 4)
            x, y = ann.points[0]
            draw.ellipse(
                (x - radius, y - radius, x + radius, y + radius),
                fill=color,
                outline=(255, 255, 255, 255),
                width=2,
            )
            font = load_font(max(16, radius))
            bbox = draw.textbbox((0, 0), ann.text, font=font)
            draw.text(
                (x - (bbox[2] - bbox[0]) / 2 - bbox[0],
                 y - (bbox[3] - bbox[1]) / 2 - bbox[1]),
                ann.text,
                fill=(255, 255, 255, 255),
                font=font,
            )
        elif ann.kind == "text" and ann.text:
            font = load_font(max(18, ann.width * 6 + 12))
            x, y = ann.points[0]
            bbox = draw.textbbox((x, y), ann.text, font=font)
            pad = 6
            draw.rounded_rectangle(
                (bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad),
                radius=6,
                fill=(255, 255, 255, 225),
            )
            draw.text((x, y), ann.text, fill=color, font=font)

    image.alpha_composite(overlay)
    return image.convert("RGB")


def unique_path(directory: Path, prefix: str = "snip") -> Path:
    """日時ベースの重複しない保存パスを作る。"""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = directory / f"{prefix}_{stamp}.png"
    index = 2
    while path.exists():
        path = directory / f"{prefix}_{stamp}_{index}.png"
        index += 1
    return path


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


# 📌 Qtテーマとアイコン

TOOLS = [
    ("select", "範囲", "v"),
    ("rectangle", "四角", "r"),
    ("ellipse", "丸", "o"),
    ("arrow", "矢印", "a"),
    ("line", "線", "l"),
    ("pen", "ペン", "p"),
    ("marker", "蛍光", "h"),
    ("text", "文字", "t"),
    ("step", "番号", "n"),
    ("mosaic", "モザイク", "m"),
    ("blur", "ぼかし", "b"),
    ("eraser", "消す", "e"),
]
COLORS = ["#ff3b30", "#ff9500", "#ffcc00", "#34c759", "#007aff", "#af52de", "#000000", "#ffffff"]
ACCENT = "#00a8e8"

APP_QSS = """
QWidget { font-family: "Yu Gothic UI", "Noto Sans CJK JP", sans-serif; color: #f4f6f8; }
QToolTip {
    background: #101318; color: #f4f6f8; border: 1px solid #454e5d;
    border-radius: 6px; padding: 5px 8px; font-size: 12px;
}
QPushButton {
    background: #2a2f38; color: #f4f6f8; border: 1px solid transparent;
    border-radius: 8px; padding: 6px 12px; font-size: 13px;
}
QPushButton:hover { background: #363d49; }
QPushButton:pressed { background: #20242b; }
QPushButton#primary { background: #00a8e8; font-weight: 700; }
QPushButton#primary:hover { background: #19b5ef; }
QPushButton#primary:pressed { background: #0077b6; }
QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
}
QToolButton:hover { background: #363d49; }
QToolButton:checked { background: #00a8e8; border-color: #54c8f5; }
QFrame#panel {
    background: rgba(28, 32, 39, 245); border: 1px solid #454e5d; border-radius: 14px;
}
QFrame#card {
    background: #20242b; border: 1px solid #343b47; border-radius: 12px;
}
QLabel#muted { color: #aab3c0; }
QLabel#pill {
    background: #2a2f38; color: #aab3c0; border-radius: 8px;
    padding: 3px 8px; font-size: 11px; font-weight: 700;
}
QMenu { background: #20242b; border: 1px solid #454e5d; border-radius: 8px; padding: 5px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 5px; }
QMenu::item:selected { background: #00a8e8; }
"""


def pil_to_qimage(image: Image.Image) -> QImage:
    """Pillow画像をQt画像へ変換する。"""
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4,
                  QImage.Format.Format_RGBA8888).copy()


def qimage_to_pil(image: QImage) -> Image.Image:
    """Qt画像をPillow画像へ変換する。"""
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(rgba.bits())
    return Image.frombytes("RGBA", (rgba.width(), rgba.height()), data).convert("RGB")


def resource_path(relative: str) -> Path:
    """同梱リソースの場所を返す。PyInstaller実行時にも対応する。"""
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / relative


def make_app_icon() -> QIcon:
    """自作アイコンを読み込む。無ければ簡易アイコンを描く。"""
    for relative in ("assets/mabusnip.ico", "assets/mabusnip.png"):
        path = resource_path(relative)
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(ACCENT))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(2, 2, 60, 60, 14, 14)
    painter.setPen(QColor("white"))
    painter.setFont(QFont(UI_FONT, 30, QFont.Weight.Bold))
    painter.drawText(QRect(0, 0, 64, 64), Qt.AlignmentFlag.AlignCenter, "✂")
    painter.end()
    return QIcon(pixmap)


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


def tool_icon(tool: str) -> QIcon:
    """ツール用アイコンをベクター風に描く。"""
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#eef3f8"), 2.6, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if tool == "select":
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRect(9, 9, 26, 26)
    elif tool == "rectangle":
        painter.drawRect(8, 12, 28, 20)
    elif tool == "ellipse":
        painter.drawEllipse(8, 11, 28, 22)
    elif tool == "arrow":
        painter.drawLine(11, 33, 32, 12)
        painter.drawLine(32, 12, 21, 13)
        painter.drawLine(32, 12, 31, 23)
    elif tool == "line":
        painter.drawLine(10, 34, 34, 10)
    elif tool == "pen":
        painter.drawPolyline(QPolygon([QPoint(9, 33), QPoint(18, 17),
                                       QPoint(25, 28), QPoint(35, 12)]))
    elif tool == "marker":
        painter.setPen(QPen(QColor("#ffcc00"), 9, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(10, 30, 34, 14)
    elif tool == "text":
        painter.setFont(QFont(UI_FONT, 24, QFont.Weight.Bold))
        painter.drawText(QRect(0, 0, 44, 44), Qt.AlignmentFlag.AlignCenter, "T")
    elif tool == "step":
        painter.setBrush(QColor("#ff3b30"))
        painter.setPen(QPen(QColor("white"), 2))
        painter.drawEllipse(QPoint(22, 22), 13, 13)
        painter.setFont(QFont(UI_FONT, 16, QFont.Weight.Bold))
        painter.drawText(QRect(0, 0, 44, 44), Qt.AlignmentFlag.AlignCenter, "1")
    elif tool == "mosaic":
        painter.setPen(Qt.PenStyle.NoPen)
        shades = ["#8e9aab", "#d7dee8", "#5b6675", "#aeb9c8"]
        for row in range(3):
            for col in range(3):
                painter.setBrush(QColor(shades[(row * 3 + col) % len(shades)]))
                painter.drawRect(9 + col * 9, 9 + row * 9, 8, 8)
    elif tool == "blur":
        painter.setPen(Qt.PenStyle.NoPen)
        for x, y, r, alpha in [(16, 18, 9, 150), (28, 16, 8, 110),
                               (22, 29, 10, 130), (32, 29, 7, 90)]:
            color = QColor(220, 232, 245, alpha)
            painter.setBrush(color)
            painter.drawEllipse(QPoint(x, y), r, r)
    elif tool == "eraser":
        painter.setBrush(QColor("#eef3f8"))
        painter.drawPolygon(QPolygon([QPoint(13, 32), QPoint(27, 12),
                                       QPoint(36, 19), QPoint(24, 35)]))
        painter.drawLine(9, 38, 36, 38)
    painter.end()
    return QIcon(pixmap)


def add_shadow(widget: QWidget, blur: int = 24, alpha: int = 150) -> None:
    """浮遊パネルへ影を付ける。"""
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur)
    shadow.setOffset(0, 6)
    shadow.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(shadow)


# 📌 ピン留めウィンドウ


class PinWindow(QWidget):
    """画像を最前面へ貼り付けるウィンドウ。"""

    def __init__(self, image: Image.Image, settings: Settings) -> None:
        super().__init__(None)
        self.original = image.convert("RGB")
        self.settings = settings
        self.scale = 1.0
        self.opacity = 1.0
        self._drag_offset: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.setToolTip("ドラッグで移動 / ホイールで拡大縮小 / Ctrl+ホイールで透明度 / ダブルクリックで閉じる")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        self.label = QLabel(self)
        layout.addWidget(self.label)
        add_shadow(self, blur=28, alpha=170)
        self._render()
        self.show()

    def _render(self) -> None:
        width = max(40, int(self.original.width * self.scale))
        height = max(30, int(self.original.height * self.scale))
        pixmap = QPixmap.fromImage(pil_to_qimage(self.original)).scaled(
            width, height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.label.setPixmap(pixmap)
        self.setWindowOpacity(self.opacity)
        self.adjustSize()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(ACCENT))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, _event: Any) -> None:
        self._drag_offset = None

    def mouseDoubleClickEvent(self, _event: Any) -> None:
        self.close()

    def wheelEvent(self, event: Any) -> None:
        step = 1 if event.angleDelta().y() > 0 else -1
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.opacity = max(0.25, min(1.0, self.opacity + step * 0.08))
        else:
            self.scale = max(0.2, min(3.0, self.scale * (1.1 if step > 0 else 0.9)))
        self._render()

    def contextMenuEvent(self, event: Any) -> None:
        menu = QMenu(self)
        copy_action = menu.addAction("コピー")
        save_action = menu.addAction("クイック保存")
        menu.addSeparator()
        close_action = menu.addAction("閉じる")
        chosen = menu.exec(event.globalPos())
        if chosen == copy_action:
            QGuiApplication.clipboard().setImage(pil_to_qimage(self.original))
        elif chosen == save_action:
            path = unique_path(Path(self.settings.quick_save_dir), "pin")
            self.original.save(path)
        elif chosen == close_action:
            self.close()


# 📌 編集ツールバー


class Toolbar(QWidget):
    """選択範囲のそばへ浮かぶ編集ツールバー。"""

    def __init__(self, overlay: "CaptureOverlay") -> None:
        super().__init__(None)
        self.overlay = overlay
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        panel = QFrame(self)
        panel.setObjectName("panel")
        add_shadow(panel, blur=26, alpha=175)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 9, 10, 8)
        layout.setSpacing(7)

        # 📌 ツール行
        tool_row = QHBoxLayout()
        tool_row.setSpacing(3)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_buttons: dict[str, QToolButton] = {}
        for tool, label, key in TOOLS:
            button = QToolButton(panel)
            button.setIcon(tool_icon(tool))
            button.setIconSize(QRect(0, 0, 23, 23).size())
            button.setFixedSize(38, 38)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setToolTip(f"{label} ({key.upper()})")
            button.clicked.connect(lambda _checked=False, t=tool: overlay.set_tool(t))
            self.tool_group.addButton(button)
            self.tool_buttons[tool] = button
            tool_row.addWidget(button)
        tool_row.addStretch(1)
        layout.addLayout(tool_row)

        divider = QFrame(panel)
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color: #343b47; background: #343b47; max-height: 1px;")
        layout.addWidget(divider)

        # 📌 色・太さ・完了操作の行
        action_row = QHBoxLayout()
        action_row.setSpacing(4)
        self.color_group = QButtonGroup(self)
        self.color_group.setExclusive(True)
        self.color_buttons: dict[str, QPushButton] = {}
        for color in COLORS:
            button = QPushButton(panel)
            button.setFixedSize(23, 23)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setToolTip(color)
            button.setStyleSheet(
                f"QPushButton {{ background: {color}; border: 2px solid transparent;"
                " border-radius: 11px; padding: 0; }"
                "QPushButton:hover { border-color: #8e9aab; }"
                "QPushButton:checked { border-color: white; }"
            )
            button.clicked.connect(lambda _checked=False, c=color: overlay.set_color(c))
            self.color_group.addButton(button)
            self.color_buttons[color] = button
            action_row.addWidget(button)

        action_row.addSpacing(8)
        width_label = QLabel("太さ", panel)
        width_label.setObjectName("muted")
        action_row.addWidget(width_label)
        minus = self._action_button(panel, "−", lambda: overlay.change_width(-1), "細くする")
        action_row.addWidget(minus)
        self.width_value = QLabel(str(overlay.line_width), panel)
        self.width_value.setFixedWidth(20)
        self.width_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.width_value.setStyleSheet("font-weight: 700; font-size: 14px;")
        action_row.addWidget(self.width_value)
        plus = self._action_button(panel, "＋", lambda: overlay.change_width(1), "太くする")
        action_row.addWidget(plus)

        action_row.addSpacing(8)
        for label, command, tip, primary in [
            ("↶", overlay.undo, "元に戻す (Ctrl+Z)", False),
            ("↷", overlay.redo, "やり直す (Ctrl+Y)", False),
            ("全消去", overlay.clear_annotations, "注釈をすべて消す", False),
            ("ピン", overlay.pin_and_close, "最前面へピン留め", False),
            ("コピー", overlay.copy_and_close, "コピーして閉じる (Ctrl+C)", False),
            ("保存", overlay.save_as, "名前を付けて保存 (Ctrl+S)", True),
            ("×", overlay.close_overlay, "キャンセル (Esc)", False),
        ]:
            action_row.addWidget(self._action_button(panel, label, command, tip, primary))
        layout.addLayout(action_row)

        self.status_label = QLabel(
            "Ctrl+S 保存 ・ Ctrl+Shift+S クイック保存 ・ Ctrl+C コピー ・ Esc キャンセル",
            panel,
        )
        self.status_label.setObjectName("muted")
        self.status_label.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.status_label)
        self.sync_state()

    def _action_button(self, parent: QWidget, label: str, command: Any,
                       tip: str, primary: bool = False) -> QPushButton:
        button = QPushButton(label, parent)
        if primary:
            button.setObjectName("primary")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setToolTip(tip)
        button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        button.clicked.connect(lambda _checked=False: command())
        return button

    def sync_state(self) -> None:
        """オーバーレイ側の状態をボタン表示へ反映する。"""
        if self.overlay.tool in self.tool_buttons:
            self.tool_buttons[self.overlay.tool].setChecked(True)
        if self.overlay.color in self.color_buttons:
            self.color_buttons[self.overlay.color].setChecked(True)
        self.width_value.setText(str(self.overlay.line_width))

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)


# 📌 撮影オーバーレイ


class CaptureOverlay(QWidget):
    """凍結画面の上で範囲選択と注釈を行う。"""

    def __init__(self, app: "MabuSnipApp", screenshot: Image.Image,
                 origin: tuple[int, int]) -> None:
        super().__init__(None)
        self.app = app
        self.screenshot = screenshot
        self.origin = origin
        self.qimage = pil_to_qimage(screenshot)
        dim = ImageEnhance.Brightness(
            ImageEnhance.Color(screenshot).enhance(0.72)
        ).enhance(0.48)
        self.dim_qimage = pil_to_qimage(dim)
        self.selection: QRect | None = None
        self.annotations: list[Annotation] = []
        self.undo_stack: list[list[Annotation]] = []
        self.redo_stack: list[list[Annotation]] = []
        self.tool = "rectangle"
        self.color = COLORS[0]
        self.line_width = 4
        self.toolbar: Toolbar | None = None
        self._drag_start: QPoint | None = None
        self._pen_points: list[tuple[int, int]] = []
        self._preview: Annotation | None = None
        self._select_mode: str | None = None
        self._select_start_rect: QRect | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setGeometry(origin[0], origin[1], screenshot.width, screenshot.height)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # 🎨 描画

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawImage(0, 0, self.dim_qimage)
        if self.selection is None:
            self._draw_hint(painter)
            return
        rect = self.selection
        painter.drawImage(rect, self.qimage, rect)
        painter.save()
        painter.setClipRect(rect)
        for ann in self.annotations:
            self._draw_annotation(painter, ann)
        if self._preview is not None:
            self._draw_annotation(painter, self._preview)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("white"), 4))
        painter.drawRect(rect)
        painter.setPen(QPen(QColor(ACCENT), 2))
        painter.drawRect(rect)
        if not self.annotations:
            painter.setBrush(QColor("white"))
            painter.setPen(QPen(QColor(ACCENT), 2))
            for point in [rect.topLeft(), rect.topRight(),
                          rect.bottomLeft(), rect.bottomRight()]:
                painter.drawEllipse(point, 6, 6)
        self._draw_size_pill(painter, rect)

    def _draw_hint(self, painter: QPainter) -> None:
        text = "ドラッグで範囲を選択    Esc キャンセル"
        font = QFont(UI_FONT, 13, QFont.Weight.Bold)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 44
        x = max(16, (self.width() - width) // 2)
        pill = QRect(x, 18, width, 42)
        painter.setBrush(QColor(16, 19, 24, 235))
        painter.setPen(QPen(QColor("#454e5d"), 1))
        painter.drawRoundedRect(pill, 12, 12)
        painter.setPen(QColor("white"))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_size_pill(self, painter: QPainter, rect: QRect) -> None:
        text = f"{rect.width()} × {rect.height()}"
        font = QFont(UI_FONT, 11, QFont.Weight.Bold)
        painter.setFont(font)
        width = max(86, painter.fontMetrics().horizontalAdvance(text) + 24)
        y = rect.top() - 36 if rect.top() >= 44 else rect.top() + 8
        pill = QRect(rect.left(), y, width, 28)
        painter.setBrush(QColor(16, 19, 24, 235))
        painter.setPen(QPen(QColor("#454e5d"), 1))
        painter.drawRoundedRect(pill, 8, 8)
        painter.setPen(QColor("white"))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_annotation(self, painter: QPainter, ann: Annotation) -> None:
        assert self.selection is not None
        origin = self.selection.topLeft()
        points = [QPoint(origin.x() + x, origin.y() + y) for x, y in ann.points]
        color = QColor(ann.color)
        pen = QPen(color, ann.width, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if ann.kind in ("mosaic", "blur") and len(ann.points) >= 2:
            crop = self.screenshot.crop((
                self.selection.left(), self.selection.top(),
                self.selection.right() + 1, self.selection.bottom() + 1,
            ))
            rect = normalize_rect(ann.points[0], ann.points[1])
            apply_region_effect(crop, rect, ann.kind, ann.width)
            piece = crop.crop(rect)
            painter.drawImage(
                QRect(origin.x() + rect[0], origin.y() + rect[1],
                      rect[2] - rect[0], rect[3] - rect[1]),
                pil_to_qimage(piece),
            )
        elif ann.kind == "rectangle" and len(points) >= 2:
            painter.drawRect(QRect(points[0], points[1]).normalized())
        elif ann.kind == "ellipse" and len(points) >= 2:
            painter.drawEllipse(QRect(points[0], points[1]).normalized())
        elif ann.kind == "line" and len(points) >= 2:
            painter.drawLine(points[0], points[1])
        elif ann.kind == "arrow" and len(points) >= 2:
            painter.drawLine(points[0], points[1])
            angle = math.atan2(points[1].y() - points[0].y(),
                               points[1].x() - points[0].x())
            head = max(14, ann.width * 4)
            for delta in (2.65, -2.65):
                painter.drawLine(
                    points[1],
                    QPoint(int(points[1].x() + head * math.cos(angle + delta)),
                           int(points[1].y() + head * math.sin(angle + delta))),
                )
        elif ann.kind == "pen" and len(points) >= 2:
            painter.drawPolyline(QPolygon(points))
        elif ann.kind == "marker" and len(points) >= 2:
            marker_color = QColor(color)
            marker_color.setAlpha(110)
            painter.setPen(QPen(marker_color, max(10, ann.width * 4),
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.drawPolyline(QPolygon(points))
        elif ann.kind == "step" and ann.text and points:
            radius = max(14, ann.width * 4)
            painter.setBrush(color)
            painter.setPen(QPen(QColor("white"), 2))
            painter.drawEllipse(points[0], radius, radius)
            painter.setPen(QColor("white"))
            painter.setFont(QFont(UI_FONT, max(13, radius - 2), QFont.Weight.Bold))
            painter.drawText(
                QRect(points[0].x() - radius, points[0].y() - radius,
                      radius * 2, radius * 2),
                Qt.AlignmentFlag.AlignCenter,
                ann.text,
            )
        elif ann.kind == "text" and ann.text and points:
            font = QFont(UI_FONT, max(16, ann.width * 5 + 10), QFont.Weight.Bold)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            text_rect = QRect(points[0].x() - 7, points[0].y() - 5,
                              metrics.horizontalAdvance(ann.text) + 14,
                              metrics.height() + 10)
            painter.setBrush(QColor(255, 255, 255, 228))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(text_rect, 7, 7)
            painter.setPen(color)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, ann.text)

    # 📌 マウス操作

    def _relative(self, point: QPoint) -> tuple[int, int]:
        assert self.selection is not None
        return (point.x() - self.selection.left(), point.y() - self.selection.top())

    def mousePressEvent(self, event: Any) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position().toPoint()
        self._drag_start = point
        if self.toolbar is None:
            self.selection = QRect(point, point)
            self.update()
            return
        if self.selection is None:
            return
        if self.tool == "select":
            self._begin_select_drag(point)
            return
        rel = self._relative(point)
        if self.tool == "step":
            self._push_undo()
            self.annotations.append(Annotation(
                "step", [rel], self.color, self.line_width,
                str(next_step_number(self.annotations)),
            ))
            self.update()
            self._drag_start = None
            return
        if self.tool == "text":
            text, ok = QInputDialog.getText(self, "文字", "入れる文字")
            if ok and text:
                self._push_undo()
                self.annotations.append(Annotation("text", [rel], self.color, self.line_width, text))
                self.update()
            self._drag_start = None
            return
        if self.tool == "eraser":
            for ann in reversed(self.annotations):
                x0, y0, x1, y1 = annotation_bbox(ann)
                if x0 <= rel[0] <= x1 and y0 <= rel[1] <= y1:
                    self._push_undo()
                    self.annotations.remove(ann)
                    self.update()
                    break
            self._drag_start = None
            return
        self._pen_points = [rel]

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_start is None:
            return
        point = event.position().toPoint()
        if self.toolbar is None:
            self.selection = QRect(self._drag_start, point).normalized()
            self.update()
            return
        if self.selection is None:
            return
        if self.tool == "select":
            self._update_select_drag(point)
            return
        if self.tool in ("text", "step", "eraser"):
            return
        rel = self._relative(point)
        if self.tool in ("pen", "marker"):
            if not self._pen_points or math.dist(self._pen_points[-1], rel) >= 2:
                self._pen_points.append(rel)
            self._preview = Annotation(self.tool, list(self._pen_points), self.color, self.line_width)
        else:
            self._preview = Annotation(
                self.tool, [self._relative(self._drag_start), rel], self.color, self.line_width
            )
        self.update()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._drag_start is None:
            return
        point = event.position().toPoint()
        if self.toolbar is None:
            rect = QRect(self._drag_start, point).normalized()
            self._drag_start = None
            if rect.width() < 8 or rect.height() < 8:
                self.selection = None
                self.update()
                return
            self.selection = rect
            self._show_toolbar()
            self.update()
            return
        if self.tool == "select":
            self._select_mode = None
            self._drag_start = None
            self._place_toolbar()
            return
        if self.tool in ("text", "step", "eraser") or self.selection is None:
            self._drag_start = None
            return
        rel = self._relative(point)
        if self.tool in ("pen", "marker"):
            points = list(self._pen_points)
            if len(points) < 2:
                self._preview = None
                self._drag_start = None
                self.update()
                return
        else:
            points = [self._relative(self._drag_start), rel]
            if math.dist(points[0], points[1]) < 3:
                self._preview = None
                self._drag_start = None
                self.update()
                return
        self._push_undo()
        self.annotations.append(Annotation(self.tool, points, self.color, self.line_width))
        self._preview = None
        self._pen_points = []
        self._drag_start = None
        self.update()

    def _begin_select_drag(self, point: QPoint) -> None:
        if self.annotations:
            if self.toolbar is not None:
                self.toolbar.set_status("注釈後は範囲を固定します。範囲変更は注釈を消してから")
            self._select_mode = None
            return
        assert self.selection is not None
        rect = self.selection
        self._select_start_rect = QRect(rect)
        corners = {
            "nw": rect.topLeft(), "ne": rect.topRight(),
            "sw": rect.bottomLeft(), "se": rect.bottomRight(),
        }
        for name, corner in corners.items():
            if math.dist((point.x(), point.y()), (corner.x(), corner.y())) <= 14:
                self._select_mode = name
                return
        self._select_mode = "move" if rect.contains(point) else None

    def _update_select_drag(self, point: QPoint) -> None:
        if not self._select_mode or self._select_start_rect is None or self._drag_start is None:
            return
        rect = QRect(self._select_start_rect)
        dx = point.x() - self._drag_start.x()
        dy = point.y() - self._drag_start.y()
        if self._select_mode == "move":
            rect.moveLeft(max(0, min(self.width() - rect.width(), rect.left() + dx)))
            rect.moveTop(max(0, min(self.height() - rect.height(), rect.top() + dy)))
        else:
            if "w" in self._select_mode:
                rect.setLeft(max(0, min(rect.right() - 8, rect.left() + dx)))
            if "e" in self._select_mode:
                rect.setRight(min(self.width() - 1, max(rect.left() + 8, rect.right() + dx)))
            if "n" in self._select_mode:
                rect.setTop(max(0, min(rect.bottom() - 8, rect.top() + dy)))
            if "s" in self._select_mode:
                rect.setBottom(min(self.height() - 1, max(rect.top() + 8, rect.bottom() + dy)))
        self.selection = rect
        self.update()

    # 🔄 キーボードと状態変更

    def keyPressEvent(self, event: Any) -> None:
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Escape:
            self.close_overlay()
        elif ctrl and key == Qt.Key.Key_Z:
            self.undo()
        elif ctrl and key == Qt.Key.Key_Y:
            self.redo()
        elif ctrl and shift and key == Qt.Key.Key_S:
            self.quick_save()
        elif ctrl and key == Qt.Key.Key_S:
            self.save_as()
        elif ctrl and key == Qt.Key.Key_C:
            self.copy_and_close()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.copy_and_close()
        else:
            text = event.text().lower()
            for tool, _label, shortcut in TOOLS:
                if text == shortcut:
                    self.set_tool(tool)
                    break

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        cursors = {
            "select": Qt.CursorShape.SizeAllCursor,
            "text": Qt.CursorShape.IBeamCursor,
            "eraser": Qt.CursorShape.PointingHandCursor,
        }
        self.setCursor(QCursor(cursors.get(tool, Qt.CursorShape.CrossCursor)))
        if self.toolbar is not None:
            self.toolbar.sync_state()
        self.update()
        self.setFocus()

    def set_color(self, color: str) -> None:
        self.color = color
        if self.toolbar is not None:
            self.toolbar.sync_state()
        self.setFocus()

    def change_width(self, delta: int) -> None:
        self.line_width = max(1, min(12, self.line_width + delta))
        if self.toolbar is not None:
            self.toolbar.sync_state()
        self.setFocus()

    def _push_undo(self) -> None:
        self.undo_stack.append([
            Annotation(a.kind, list(a.points), a.color, a.width, a.text)
            for a in self.annotations
        ])
        self.redo_stack.clear()

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(self.annotations)
            self.annotations = self.undo_stack.pop()
            self.update()

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(self.annotations)
            self.annotations = self.redo_stack.pop()
            self.update()

    def clear_annotations(self) -> None:
        if self.annotations:
            self._push_undo()
            self.annotations.clear()
            self.update()

    # 📌 ツールバー配置

    def _show_toolbar(self) -> None:
        if self.toolbar is None:
            self.toolbar = Toolbar(self)
        self.toolbar.adjustSize()
        self._place_toolbar()
        self.toolbar.show()
        self.toolbar.raise_()
        self.setFocus()

    def _place_toolbar(self) -> None:
        if self.toolbar is None or self.selection is None:
            return
        self.toolbar.adjustSize()
        bar_w = self.toolbar.width()
        bar_h = self.toolbar.height()
        rect = self.selection
        centered_x = rect.left() - max(0, (bar_w - rect.width()) // 2)
        x = self.origin[0] + max(0, min(self.width() - bar_w, centered_x))
        below = self.origin[1] + rect.bottom() + 10
        above = self.origin[1] + rect.top() - bar_h - 10
        if below + bar_h <= self.origin[1] + self.height():
            y = below
        elif above >= self.origin[1]:
            y = above
        else:
            y = self.origin[1] + max(0, rect.bottom() - bar_h - 10)
        self.toolbar.move(x, y)

    # 📌 完了操作

    def rendered_image(self) -> Image.Image:
        assert self.selection is not None
        rect = self.selection
        crop = self.screenshot.crop((rect.left(), rect.top(), rect.right() + 1, rect.bottom() + 1))
        return render_annotations(crop, self.annotations)

    def save_as(self) -> None:
        if self.selection is None:
            return
        initial = unique_path(Path(self.app.settings.quick_save_dir))
        path, _selected = QFileDialog.getSaveFileName(
            self, "スクリーンショットを保存", str(initial),
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;すべて (*.*)",
        )
        if path:
            self.rendered_image().save(path)
            self.close_overlay()

    def quick_save(self) -> None:
        if self.selection is None:
            return
        path = unique_path(Path(self.app.settings.quick_save_dir))
        self.rendered_image().save(path)
        self.close_overlay()

    def copy_and_close(self) -> None:
        if self.selection is None:
            return
        QGuiApplication.clipboard().setImage(pil_to_qimage(self.rendered_image()))
        self.close_overlay()

    def pin_and_close(self) -> None:
        if self.selection is None:
            return
        image = self.rendered_image()
        self.close_overlay()
        self.app.add_pin(PinWindow(image, self.app.settings))

    def close_overlay(self) -> None:
        if self.toolbar is not None:
            self.toolbar.close()
            self.toolbar = None
        self.close()
        self.app.overlay = None
        self.app.control.show()
        self.app.control.raise_()


# 📌 常駐ウィンドウとアプリ本体


class ControlWindow(QWidget):
    """撮影開始と保存先確認のための小さな常駐ウィンドウ。"""

    def __init__(self, app: "MabuSnipApp") -> None:
        super().__init__(None)
        self.app = app
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.setWindowIcon(make_app_icon())
        self.setFixedSize(460, 416)
        self.setStyleSheet("ControlWindow { background: #17191d; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        header = QHBoxLayout()
        icon_label = QLabel(self)
        icon_label.setPixmap(make_app_icon().pixmap(52, 52))
        header.addWidget(icon_label)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel(APP_NAME, self)
        title.setStyleSheet("font-size: 26px; font-weight: 800;")
        titles.addWidget(title)
        subtitle = QLabel("範囲選択 → 編集 → 保存・コピー・ピン留め", self)
        subtitle.setObjectName("muted")
        subtitle.setStyleSheet("font-size: 12px;")
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        version = QLabel(f"v{APP_VERSION}", self)
        version.setObjectName("pill")
        header.addWidget(version, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.capture_button = QPushButton("⛶  範囲を撮影    F1", self)
        capture = self.capture_button
        capture.setObjectName("primary")
        capture.setMinimumHeight(48)
        capture.setStyleSheet("font-size: 15px;")
        capture.clicked.connect(app.start_capture)
        actions.addWidget(capture, 1)
        self.pin_button = QPushButton("📌  ピン留め    F3", self)
        pin = self.pin_button
        pin.setMinimumHeight(48)
        pin.setStyleSheet("font-size: 14px;")
        pin.clicked.connect(app.pin_clipboard)
        actions.addWidget(pin, 1)
        layout.addLayout(actions)

        card = QFrame(self)
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 11, 14, 11)
        card_layout.setSpacing(3)
        save_title = QLabel("クイック保存先", card)
        save_title.setObjectName("muted")
        save_title.setStyleSheet("font-size: 11px; font-weight: 700;")
        card_layout.addWidget(save_title)
        save_row = QHBoxLayout()
        save_path = QLabel(app.settings.quick_save_dir, card)
        save_path.setStyleSheet("font-size: 13px; font-family: Consolas, monospace;")
        save_row.addWidget(save_path, 1)
        open_button = QPushButton("開く", card)
        open_button.clicked.connect(app.open_save_dir)
        save_row.addWidget(open_button)
        card_layout.addLayout(save_row)
        layout.addWidget(card)

        background_row = QHBoxLayout()
        background_row.setSpacing(10)
        self.autostart_button = QPushButton("スタートアップ: OFF", self)
        self.autostart_button.setCheckable(True)
        self.autostart_button.setToolTip("Windowsログイン時にバックグラウンドで自動起動します")
        self.autostart_button.clicked.connect(app.toggle_autostart)
        background_row.addWidget(self.autostart_button, 1)
        hide_button = QPushButton("トレイへ隠す", self)
        hide_button.setToolTip("ウィンドウを閉じてバックグラウンド実行を続けます")
        hide_button.clicked.connect(app.hide_to_tray)
        background_row.addWidget(hide_button, 1)
        layout.addLayout(background_row)

        self.desktop_button = QPushButton("デスクトップアイコン: OFF", self)
        self.desktop_button.setCheckable(True)
        self.desktop_button.setToolTip("デスクトップへ自作アイコンのショートカットを作成します")
        self.desktop_button.clicked.connect(app.toggle_desktop_shortcut)
        layout.addWidget(self.desktop_button)

        footer = QHBoxLayout()
        dot = QLabel("●", self)
        dot.setStyleSheet("color: #34c759; font-size: 13px;")
        footer.addWidget(dot)
        self.status_label = QLabel("準備できています。閉じるとトレイへ常駐します", self)
        self.status_label.setObjectName("muted")
        self.status_label.setStyleSheet("font-size: 12px;")
        footer.addWidget(self.status_label, 1)
        esc = QLabel("Esc キャンセル", self)
        esc.setObjectName("muted")
        esc.setStyleSheet("font-size: 11px;")
        footer.addWidget(esc)
        layout.addLayout(footer)

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def set_hotkey_labels(self, capture_label: str, pin_label: str) -> None:
        self.capture_button.setText(f"⛶  範囲を撮影    {capture_label}")
        self.pin_button.setText(f"📌  ピン留め    {pin_label}")

    def set_autostart_state(self, enabled: bool) -> None:
        self.autostart_button.setChecked(enabled)
        self.autostart_button.setText(f"スタートアップ: {'ON' if enabled else 'OFF'}")

    def set_desktop_state(self, enabled: bool) -> None:
        self.desktop_button.setChecked(enabled)
        self.desktop_button.setText(f"デスクトップアイコン: {'ON' if enabled else 'OFF'}")

    def closeEvent(self, event: Any) -> None:
        if self.app.tray is not None and self.app.tray.isVisible() and not self.app.quitting:
            event.ignore()
            self.hide()
            self.app.tray.showMessage(
                APP_NAME, "トレイへ常駐しています。F1で撮影できます",
                QSystemTrayIcon.MessageIcon.Information, 2500,
            )
        else:
            event.accept()


class MabuSnipApp:
    """Qtアプリ、トレイ、ホットキーを管理する。"""

    def __init__(self, qt_app: QApplication, background: bool = False) -> None:
        self.qt_app = qt_app
        self.background = background
        self.settings = Settings.load()
        self.overlay: CaptureOverlay | None = None
        self.pins: list[PinWindow] = []
        self.quitting = False
        self.events: queue.Queue[str] = queue.Queue()
        self.control = ControlWindow(self)
        self.tray = self._make_tray()
        self.local_server = self._make_local_server()
        self.control.set_autostart_state(is_autostart_enabled())
        self.control.set_desktop_state(is_desktop_shortcut_enabled())
        HotkeyThread(self.events, self.settings.capture_hotkey, self.settings.pin_hotkey).start()
        self.timer = QTimer()
        self.timer.timeout.connect(self._poll_events)
        self.timer.start(80)

    def _make_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(make_app_icon(), self.control)
        tray.setToolTip(f"{APP_NAME} - {self.settings.capture_hotkey}で撮影")
        menu = QMenu()
        self.tray_capture_action = QAction("範囲を撮影 (F1)", menu)
        capture = self.tray_capture_action
        capture.triggered.connect(self.start_capture)
        menu.addAction(capture)
        self.tray_pin_action = QAction("クリップボードをピン留め (F3)", menu)
        pin = self.tray_pin_action
        pin.triggered.connect(self.pin_clipboard)
        menu.addAction(pin)
        close_pins = QAction("ピン留めをすべて閉じる", menu)
        close_pins.triggered.connect(self.close_all_pins)
        menu.addAction(close_pins)
        menu.addSeparator()
        show = QAction("ウィンドウを表示", menu)
        show.triggered.connect(self.show_control)
        menu.addAction(show)
        self.tray_autostart_action = QAction("スタートアップに登録", menu)
        self.tray_autostart_action.setCheckable(True)
        self.tray_autostart_action.setChecked(is_autostart_enabled())
        self.tray_autostart_action.triggered.connect(self.toggle_autostart)
        menu.addAction(self.tray_autostart_action)
        self.tray_desktop_action = QAction("デスクトップアイコンを作成", menu)
        self.tray_desktop_action.setCheckable(True)
        self.tray_desktop_action.setChecked(is_desktop_shortcut_enabled())
        self.tray_desktop_action.triggered.connect(self.toggle_desktop_shortcut)
        menu.addAction(self.tray_desktop_action)
        quit_action = QAction("終了", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_activated)
        tray.show()
        return tray

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_control()

    def _make_local_server(self) -> QLocalServer:
        """二重起動を防ぎ、後から起動した側の指示を受け取る。"""
        server = QLocalServer(self.control)
        QLocalServer.removeServer(APP_NAME)
        server.listen(APP_NAME)
        server.newConnection.connect(self._local_connection)
        return server

    def _local_connection(self) -> None:
        socket = self.local_server.nextPendingConnection()
        if socket is None:
            return
        socket.waitForReadyRead(500)
        command = bytes(socket.readAll()).decode("utf-8", "ignore").strip()
        socket.disconnectFromServer()
        if command == "capture":
            self.start_capture()
        elif command == "pin":
            self.pin_clipboard()
        elif command == "close_pins":
            self.close_all_pins()
        elif command == "quit":
            self.quit()
        elif command == "enable_startup":
            if not is_autostart_enabled():
                self.toggle_autostart()
            self.show_control()
        elif command == "disable_startup":
            if is_autostart_enabled():
                self.toggle_autostart()
            self.show_control()
        elif command == "create_desktop":
            if not is_desktop_shortcut_enabled():
                self.toggle_desktop_shortcut()
            self.show_control()
        elif command == "remove_desktop":
            if is_desktop_shortcut_enabled():
                self.toggle_desktop_shortcut()
            self.show_control()
        else:
            self.show_control()

    def hide_to_tray(self) -> None:
        self.control.hide()
        if self.tray is not None:
            self.tray.showMessage(
                APP_NAME, "バックグラウンドで実行中です。トレイアイコンから操作できます",
                QSystemTrayIcon.MessageIcon.Information, 2500,
            )

    def toggle_autostart(self, checked: bool = False) -> None:
        enabled = not is_autostart_enabled()
        try:
            set_autostart(enabled)
        except Exception as exc:
            QMessageBox.warning(self.control, APP_NAME, f"スタートアップを設定できませんでした: {exc}")
            enabled = is_autostart_enabled()
        self.control.set_autostart_state(enabled)
        if self.tray is not None:
            self.tray_autostart_action.setChecked(enabled)
        self.control.set_status(
            "スタートアップに登録しました。次回ログインから背景で待機します" if enabled
            else "スタートアップ登録を解除しました"
        )

    def toggle_desktop_shortcut(self, checked: bool = False) -> None:
        enabled = not is_desktop_shortcut_enabled()
        try:
            set_desktop_shortcut(enabled)
        except Exception as exc:
            QMessageBox.warning(
                self.control, APP_NAME, f"デスクトップアイコンを設定できませんでした: {exc}"
            )
            enabled = is_desktop_shortcut_enabled()
        self.control.set_desktop_state(enabled)
        if self.tray is not None:
            self.tray_desktop_action.setChecked(enabled)
        self.control.set_status(
            "デスクトップにアイコンを作成しました" if enabled
            else "デスクトップアイコンを削除しました"
        )

    def show_control(self) -> None:
        self.control.show()
        self.control.raise_()
        self.control.activateWindow()

    def add_pin(self, pin: PinWindow) -> None:
        self.pins.append(pin)

    def close_all_pins(self) -> None:
        """表示中のピン留めをすべて閉じる。"""
        pins = [pin for pin in self.pins if pin.isVisible()]
        for pin in pins:
            pin.close()
        self.pins.clear()
        self.control.set_status(f"ピン留めを {len(pins)} 件閉じました")

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                if event == "capture":
                    self.start_capture()
                elif event == "pin_clipboard":
                    self.pin_clipboard()
                elif event.startswith("hotkey_status:"):
                    capture_label, pin_label, capture_fb, pin_fb = event.split(":", 1)[1].split("|")
                    self.control.set_hotkey_labels(capture_label, pin_label)
                    if self.tray is not None:
                        self.tray.setToolTip(f"{APP_NAME} - {capture_label}で撮影")
                        self.tray_capture_action.setText(f"範囲を撮影 ({capture_label})")
                        self.tray_pin_action.setText(f"クリップボードをピン留め ({pin_label})")
                    if capture_label == "未登録" and pin_label == "未登録":
                        self.control.set_status("ホットキーを登録できませんでした。ボタンから撮影できます")
                    elif capture_fb == "1" or pin_fb == "1":
                        self.control.set_status(
                            f"競合のため代替キーで待受中: 撮影 {capture_label} / ピン {pin_label}"
                        )
                    else:
                        self.control.set_status(
                            f"準備できています。{capture_label}で撮影、{pin_label}でピン留め"
                        )
        except queue.Empty:
            pass

    def start_capture(self) -> None:
        if self.overlay is not None:
            return
        self.control.hide()
        QTimer.singleShot(180, self._capture_now)

    def _capture_now(self) -> None:
        try:
            screenshot, origin = grab_all_screens()
        except Exception as exc:
            self.show_control()
            QMessageBox.critical(self.control, APP_NAME, f"撮影できませんでした: {exc}")
            return
        self.overlay = CaptureOverlay(self, screenshot, origin)

    def pin_clipboard(self) -> None:
        clipboard = QGuiApplication.clipboard()
        image = clipboard.image()
        if not image.isNull():
            self.add_pin(PinWindow(qimage_to_pil(image), self.settings))
            return
        mime = clipboard.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                path = url.toLocalFile()
                if path:
                    try:
                        self.add_pin(PinWindow(Image.open(path), self.settings))
                        return
                    except Exception:
                        continue
        self.control.set_status("クリップボードに画像がありません")
        self.show_control()

    def open_save_dir(self) -> None:
        path = Path(self.settings.quick_save_dir)
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def quit(self) -> None:
        self.quitting = True
        if self.tray is not None:
            self.tray.hide()
        self.qt_app.quit()


def send_to_running_instance(command: str) -> bool:
    """既に起動しているMabuSnipへ指示を送れたらTrueを返す。"""
    socket = QLocalSocket()
    socket.connectToServer(APP_NAME)
    if not socket.waitForConnected(300):
        return False
    socket.write(command.encode("utf-8"))
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def main() -> None:
    # 🗺️ 撮影座標を実ピクセルへそろえる
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
    enable_dpi_awareness()
    args = set(sys.argv[1:])
    background = bool(args & {"--background", "--minimized", "--tray"})
    command = "show"
    if "--capture" in args:
        command = "capture"
    elif "--pin" in args:
        command = "pin"
    elif "--close-pins" in args:
        command = "close_pins"
    elif "--quit" in args:
        command = "quit"
    elif "--enable-startup" in args:
        command = "enable_startup"
    elif "--disable-startup" in args:
        command = "disable_startup"
    elif "--create-desktop-shortcut" in args:
        command = "create_desktop"
    elif "--remove-desktop-shortcut" in args:
        command = "remove_desktop"

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationVersion(APP_VERSION)
    qt_app.setWindowIcon(make_app_icon())
    qt_app.setStyleSheet(APP_QSS)
    qt_app.setQuitOnLastWindowClosed(False)

    # 🚀 二重起動時は既存プロセスへ指示だけ送る
    if send_to_running_instance(command):
        return
    if command in ("enable_startup", "disable_startup"):
        set_autostart(command == "enable_startup")
        if not background:
            return
    if command in ("create_desktop", "remove_desktop"):
        set_desktop_shortcut(command == "create_desktop")
        if not background:
            return

    app = MabuSnipApp(qt_app, background=background)
    if background or app.settings.start_in_background:
        app.hide_to_tray()
    else:
        app.show_control()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()

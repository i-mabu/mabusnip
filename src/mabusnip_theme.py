# 🎨 Qtテーマとアイコン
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
    UI_FONT,
    app_dir,
)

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



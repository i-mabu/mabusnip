# 📌 ピン留め・ツールバー・撮影オーバーレイ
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
    Annotation,
    Settings,
    UI_FONT,
    annotation_bbox,
    apply_region_effect,
    next_step_number,
    normalize_rect,
    render_annotations,
    unique_path,
)
from mabusnip_theme import (
    ACCENT,
    COLORS,
    TOOLS,
    add_shadow,
    pil_to_qimage,
    tool_icon,
)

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



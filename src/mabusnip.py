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

APP_VERSION = "0.5.0"

from mabusnip_core import (
    APP_NAME,
    Annotation,
    IS_WINDOWS,
    Settings,
    UI_FONT,
    annotation_bbox,
    app_dir,
    apply_region_effect,
    clamp_point,
    draw_arrow,
    hex_to_rgba,
    load_font,
    next_step_number,
    normalize_rect,
    render_annotations,
    unique_path,
)
from mabusnip_theme import (
    ACCENT,
    APP_QSS,
    COLORS,
    TOOLS,
    add_shadow,
    make_app_icon,
    pil_to_qimage,
    qimage_to_pil,
    resource_path,
    tool_icon,
)
from mabusnip_windows import (
    AUTOSTART_KEY,
    HotkeyThread,
    _create_shortcut,
    _create_startup_shortcut,
    autostart_command,
    copy_image_to_clipboard,
    desktop_dir,
    desktop_shortcut_path,
    enable_dpi_awareness,
    grab_all_screens,
    is_autostart_enabled,
    is_desktop_shortcut_enabled,
    parse_hotkey,
    set_autostart,
    set_desktop_shortcut,
    startup_shortcut_path,
    virtual_screen_bounds,
)
from mabusnip_widgets import (
    CaptureOverlay,
    PinWindow,
    Toolbar,
)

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

# 📌 データモデルと幾何・描画（Qt非依存）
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

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageGrab


APP_NAME = "MabuSnip"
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



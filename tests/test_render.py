# 🧪 描画テスト

import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from mabusnip import (  # noqa: E402
    Annotation,
    next_step_number,
    normalize_rect,
    render_annotations,
)


class RenderTest(unittest.TestCase):
    def test_normalize_rect(self) -> None:
        self.assertEqual(normalize_rect((30, 40), (10, 5)), (10, 5, 30, 40))

    def test_annotations_change_pixels(self) -> None:
        base = Image.new("RGB", (240, 160), "white")
        result = render_annotations(base, [
            Annotation("rectangle", [(20, 20), (120, 90)], "#ff0000", 4),
            Annotation("arrow", [(30, 130), (180, 60)], "#007aff", 5),
            Annotation("text", [(130, 110)], "#000000", 3, "確認"),
        ])
        self.assertEqual(result.size, base.size)
        self.assertNotEqual(result.getpixel((20, 50)), (255, 255, 255))

    def test_step_marker(self) -> None:
        base = Image.new("RGB", (120, 80), "white")
        anns = [Annotation("step", [(30, 30)], "#ff3b30", 4, "1")]
        self.assertEqual(next_step_number(anns), 2)
        self.assertEqual(next_step_number([]), 1)
        result = render_annotations(base, anns)
        self.assertNotEqual(result.getpixel((30, 18)), (255, 255, 255))

    def test_mosaic_and_blur(self) -> None:
        base = Image.new("RGB", (120, 80), "white")
        for x in range(120):
            for y in range(80):
                base.putpixel((x, y), (x * 2 % 256, y * 3 % 256, 128))
        result = render_annotations(base, [
            Annotation("mosaic", [(10, 10), (60, 50)], width=4),
            Annotation("blur", [(65, 10), (110, 50)], width=4),
        ])
        self.assertEqual(result.size, base.size)
        self.assertNotEqual(list(result.getdata()), list(base.getdata()))


if __name__ == "__main__":
    unittest.main()

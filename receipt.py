"""Render the customer waiting slip and send one copy through the photobooth BK3 SDK."""
import json
import argparse
import os
import sys
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
WIDTH = int(os.environ.get("PRINT_WIDTH", "512"))  # Same raster width as photobooth.
FONT = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "malgunbd.ttf"
LABELS = {
    "ko": ("대기번호", "실시간 대기번호 확인하기", FONT),
    "en": ("Your queue number", "Check your queue number in real time", FONT),
    "cn": ("排队号码", "查看当前排队号码", ROOT / "assets/receipt-sc.ttf"),
    "jp": ("整理番号", "現在の整理番号を確認", ROOT / "assets/receipt-jp.ttf"),
}


def render(index, url, language="ko"):
    if WIDTH not in (432, 512):
        raise ValueError("PRINT_WIDTH must be 432 or 512")
    if type(index) is not int or not 1 <= index <= 2**53 - 1:
        raise ValueError("Invalid waiting number")
    # PickPod print_service uses qrcode.make; preserve a four-module quiet zone on paper.
    qr = qrcode.make(url, box_size=6, border=4).convert("1")
    if qr.width > WIDTH:
        raise ValueError("QR exceeds the printable width")
    with Image.open(ROOT / "assets/wishful-holiday.png") as logo:
        # The BIXOLON raster converter inverts literal pixel values. White must be 255.
        image = Image.new("1", (WIDTH, 342 + qr.height + 60), "white")
        image.paste(logo, ((WIDTH - logo.width) // 2, 16))
    draw = ImageDraw.Draw(image)
    heading, caption, font_path = LABELS.get(language, LABELS["ko"])
    def centered(y, text, size):
        font = ImageFont.truetype(str(font_path), size)
        while draw.textlength(text, font=font) > WIDTH - 30:
            size -= 1
            font = ImageFont.truetype(str(font_path), size)
        draw.text((WIDTH // 2, y), text, fill=0, font=font, anchor="mt")
    centered(192, heading, 26)
    centered(236, str(index), 76)
    image.paste(qr, ((WIDTH - qr.width) // 2, 342))
    centered(342 + qr.height + 6, caption, 20)
    return image


def run():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--test-print", action="store_true")
    parser.add_argument("--language", choices=LABELS, default="ko")
    args = parser.parse_args()
    data = ({"index": 37, "url": "https://shinsegae-wishgarden.web.app/", "language": args.language}
            if args.preview or args.test_print else json.load(sys.stdin))
    image = render(data["index"], data["url"], data.get("language", "ko"))
    if args.preview:
        image.save(ROOT / "receipt-preview.png")
        return 0
    sdk_dir = ROOT / "printer-sdk"
    sys.path.insert(0, str(sdk_dir))
    from bk3_print import BixolonPrinter, CUT_PARTIAL
    printer = BixolonPrinter(str(sdk_dir))
    sent = False
    try:
        with printer as opened:
            opened.check()
            sent = True
            opened.print_image(image, align=0, copies=1, feed_lines=2, cut=CUT_PARTIAL)
            state = opened.full_status()
            if state["fatal"] or state["paper_jam"]:
                return 3
    except Exception:
        return 3 if sent else 2
    return 0


if __name__ == "__main__":
    try:
        code = run()
    except Exception:
        code = 2
    sys.exit(code)

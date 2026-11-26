"""Compare the USB payload with the visible slip, including text, logo and QR."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "printer-sdk"))
from receipt import LABELS, render
from bk3_print import BixolonPrinter


class RasterCapture(BixolonPrinter):
    def __init__(self):
        self.payload = bytearray()

    def _write(self, band):
        assert band[:4] == bytes([29, 118, 48, 0])
        self.payload.extend(band[8:])


class ReceiptTest(unittest.TestCase):
    def test_paper_matches_preview(self):
        for language in LABELS:
            slip = render(37, "https://shinsegae-wishgarden.web.app/", language)
            capture = RasterCapture()
            capture._raster(slip, align=0)
            self.assertEqual(capture.payload, bytes(b ^ 255 for b in slip.tobytes()))
            self.assertEqual(capture.payload[0], 0)
            self.assertEqual(slip.crop((0, 236, slip.width, 330)).getextrema(), (0, 255))


if __name__ == "__main__":
    unittest.main()

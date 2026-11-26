# -*- coding: utf-8 -*-
"""
bk3_print.py — 빅솔론 BK3-21 파이썬 인쇄 모듈
백엔드에서 결과지 렌더링 + 인쇄까지 한 번에 처리.

요구사항:
  - Windows, 64비트 Python 권장 (32비트면 BXLPAPI.dll 사용)
  - pip install pillow
  - 이 파일과 같은 폴더(또는 dll_dir 지정)에 BXLPAPI_x64.dll / BXLPAPI.dll
    (SDK 01.bin 폴더에 그대로 두고 dll_dir로 경로만 넘겨도 됨)

핵심 개념:
  - 텍스트는 mode "1"(1비트) 캔버스에 직접 그려서 안티앨리어싱 없이
    도트 그리드에 딱 떨어지게 렌더링 → 프린터 내장 폰트급 선명도
  - 배경(그래픽)은 고해상도 PNG를 폭에 맞춰 축소 후 임계값/디더링 변환
  - 최종 1비트 이미지를 BMP로 저장해 PrintBitmapW로 전송

사용 예시는 파일 맨 아래 __main__ 참고.
"""
import ctypes
import os
import struct
import tempfile
import threading
import time
import unicodedata

from PIL import (Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter,
                 ImageFont, ImageOps)

import charts

# ---------------------------------------------------------------- 기기 프로파일
# papers: 용지폭 → 인쇄 도트수. max_dots는 기본 용지 기준(하위 호환용).
DEVICES = {
    "BK3-21": {
        "dpi": 203, "max_dots": 432, "default_paper": "57mm", "head_dots": 432,
        # 급지 가이드가 고정식이라 57/59mm 모두 인쇄폭 54mm(432dot)로 쓴다.
        # 프린터에 48mm(384dot) 모드도 있지만 글자가 11% 작아져서 쓰지 않음.
        "papers": {"59mm": 432, "57mm": 432},
    },
}


def device_width(device, paper=None):
    """기기+용지 조합의 인쇄 도트수. paper 생략 시 기기 기본 용지."""
    dev = DEVICES[device]
    if not paper:
        return dev["papers"][dev["default_paper"]]
    p = str(paper)
    if not p.endswith("mm"):
        p += "mm"
    if p not in dev["papers"]:
        raise ValueError("%s 미지원 용지 %r (지원: %s)" %
                         (device, paper, ", ".join(dev["papers"])))
    return dev["papers"][p]


def dots_per_mm(device):
    return DEVICES[device]["dpi"] / 25.4


def offset_image(img, dx, device):
    """인쇄물을 좌우로 dx dot 이동. +면 오른쪽, -면 왼쪽.

    용지 위치가 헤드 기준으로 치우쳤을 때 물리 급지 대신 소프트웨어로 보정한다.
    align=0(왼쪽 정렬)로 인쇄할 때만 의미가 있다. 헤드 최대폭을 넘는 만큼은 잘린다.
    """
    dx = int(round(dx))
    if dx == 0:
        return img
    head = DEVICES[device]["head_dots"]
    if dx < 0:                                   # 왼쪽으로: 앞쪽을 잘라냄
        dx = max(dx, -img.width)
        return img.crop((-dx, 0, img.width, img.height))
    w = min(img.width + dx, head)                # 오른쪽으로: 왼쪽에 흰 여백 추가
    out = Image.new(img.mode, (w, img.height), 1 if img.mode == "1" else 255)
    out.paste(img, (dx, 0))
    return out


_SCALE_TPL_KEYS = ("margin", "flow_start", "bottom_margin")
_SCALE_EL_KEYS = ("x", "y", "w", "h", "size", "gap",
                  "line_spacing", "letter_spacing", "left_bar_gap",
                  "pad_top", "pad_bottom", "stitch", "frame_bottom")


def scale_template(template, ratio):
    """배치 전체를 ratio 배 스케일한 사본 반환 — 폭이 다른 기기/용지로 출력할 때 사용."""
    import copy
    t = copy.deepcopy(template)
    for k in _SCALE_TPL_KEYS:
        if isinstance(t.get(k), (int, float)):
            t[k] = int(round(t[k] * ratio))
    for el in t.get("elements", []):
        for k in _SCALE_EL_KEYS:
            if isinstance(el.get(k), (int, float)):
                el[k] = int(round(el[k] * ratio))
        if "size" in el:
            el["size"] = max(1, el["size"])
    return t

CUT_NONE, CUT_PARTIAL, CUT_FULL = 0, 1, 2

# 연결 뒤 프린터의 첫 상태 알림(ASB)을 기다리는 시간 — 11-04 DLL 기록에서 알림을 켠 뒤 0.08~0.12초에 왔다
ASB_SETTLE_SECONDS = 0.5

# 상태 비트 — SDK 원본(bxlconst.h)의 BXL_STS_* 정의 그대로.
STATUS_BITS = [
    (1, "용지 없음"), (2, "커버 열림"), (4, "용지 곧 소진"), (8, "오토커터 오류"),
    (16, "금전함 신호(HIGH)"), (32, "프린터 오류"), (64, "포트 안 열림"),
    (128, "배터리 부족"), (256, "출력물 회수 대기"), (512, "금전함 신호(LOW)"),
    (1024, "헤드 과열"), (2048, "알 수 없음"), (4096, "복구 불가 오류"),
    (8192, "용지 감지됨"), (16384, "스태커 가득참"), (32768, "스태커 오류"),
]
# 인쇄를 막아야 하는 비트만. 금전함(16/512)·니어엔드(4)·용지감지(8192) 등은 정상 동작 중에도 뜬다.
FATAL_STATUS = 1 | 2 | 8 | 32 | 64 | 1024 | 4096 | 32768


def status_text(s):
    """상태 비트 → 사람이 읽는 문자열."""
    if s == 0:
        return "정상"
    hit = [name for bit, name in STATUS_BITS if s & bit]
    return ", ".join(hit) if hit else "알 수 없는 코드 %d" % s


class PrinterConnectError(RuntimeError):
    """ConnectUsb 실패. connect_code = DLL 반환값 (-100 = USB 장치를 열지 못함)."""

    def __init__(self, code):
        super().__init__("프린터 연결 실패 (code %d) — 케이블/전원, 다른 프로그램 점유 확인" % code)
        self.connect_code = code


class BixolonPrinter:
    """BXLPAPI DLL 래퍼. with 문 사용 권장."""

    def __init__(self, dll_dir=None):
        is64 = struct.calcsize("P") == 8
        name = "BXLPAPI_x64.dll" if is64 else "BXLPAPI.dll"
        path = os.path.join(dll_dir, name) if dll_dir else name
        self.dll = ctypes.WinDLL(path)

    # -- 연결 --
    def __enter__(self):
        r = self.dll.ConnectUsb()
        if r != 0:
            raise PrinterConnectError(r)
        # 상태는 DLL이 프린터의 자동 상태 알림(ASB)으로 받아 둔 값이다. 연결마다 프린터가 지금 상태를 보내지만
        # 연결이 끝난 뒤 0.1초쯤 늦게 오기도 해서, 바로 읽으면 이 프로세스가 전에 받은 값을 읽는다
        # (11-11 개발 PC 실측: 롤을 갈아도 곧 소진, 덮개를 열어도 정상이 서비스를 다시 시작할 때까지 남았다)
        time.sleep(ASB_SETTLE_SECONDS)
        return self

    def __exit__(self, *a):
        self.dll.PrinterClose()

    def close(self):
        """연결에 실패한 뒤 DLL이 잡고 있을 수 있는 USB를 놓는다 (Windows USB 경로로 직접 열기 전에)."""
        self.dll.PrinterClose()

    # -- 상태 --
    def status(self):
        """0=정상. 비트 의미는 STATUS_BITS 참조."""
        return self.dll.GetPrinterCurrentStatus()

    def presenter_status(self):
        """배출부(프리젠터) 상태. 비트: 1=니어엔드 4=용지없음 8=용지 물림 128=용지 잼."""
        return self.dll.GetPresenterStatus()

    def check(self):
        """인쇄를 막는 상태면 예외. 경고성 비트(금전함·니어엔드 등)는 문자열로 반환."""
        s = self.status()
        if s & FATAL_STATUS:
            raise RuntimeError("프린터 상태 이상 (status=%d): %s" % (s, status_text(s)))
        p = self.presenter_status()
        if p >= 0 and p & 128:      # 음수 = 프리젠터 없음/미지원 → 무시
            raise RuntimeError("용지 잼 (presenter=%d) — 걸린 용지를 제거해 주세요" % p)
        warn = status_text(s) if s else ""
        if p >= 0 and p & 8:
            warn = (warn + ", " if warn else "") + "이전 출력물이 배출구에 남아 있음"
        return warn

    def full_status(self):
        """상태 요약 dict — /status 응답과 인쇄 결과 기록에 사용."""
        s = self.status()
        p = self.presenter_status()
        has_presenter = p >= 0
        return {"status": s, "status_text": status_text(s),
                "presenter": p if has_presenter else None,
                "paper_jam": has_presenter and bool(p & 128),
                "paper_in_exit": has_presenter and bool(p & 8),
                "fatal": bool(s & FATAL_STATUS)}

    # -- 인쇄 --
    # 품질 비교(path_test.py) 결과: SDK PrintBitmapW는 BMP 변환에서 품질이 깎임.
    # GS v 0 라스터를 WriteBuff로 직접 보내는 쪽이 확연히 낫다 → 기본 경로.
    RASTER_BAND = 400          # 밴드(행) 단위 전송 — 프린터 버퍼 30KB 이내(54B*400=21.6KB)

    def _raster(self, img, align=1):
        """PIL '1' 이미지를 GS v 0 라스터로 전송. align: 0 좌 1 중 2 우 (헤드 HEAD_DOTS 기준)."""
        if img.mode != "1":
            img = img.convert("1")
        head_w = HEAD_DOTS
        if img.width < head_w and align != 0:      # 정렬은 여백 패딩으로 구현
            x = (head_w - img.width) if align == 2 else (head_w - img.width) // 2
            padded = Image.new("1", (head_w, img.height), 1)
            padded.paste(img, (x, 0))
            img = padded
        inv = img.point(lambda p: 255 - p)          # GS v 0: 비트 1 = 검정
        bpr = (img.width + 7) // 8
        raw = inv.tobytes()
        for y0 in range(0, img.height, self.RASTER_BAND):
            h = min(self.RASTER_BAND, img.height - y0)
            band = raw[y0 * bpr:(y0 + h) * bpr]
            self._write(bytes([0x1D, 0x76, 0x30, 0x00,
                               bpr & 255, bpr >> 8, h & 255, h >> 8]) + band)

    def _bitmap(self, img, align, idx=0):
        """(구경로) SDK PrintBitmapW — 품질 저하로 미사용. 문제 시 대조용으로만."""
        if img.mode != "RGB":
            img = img.convert("RGB")
        tmp = os.path.join(tempfile.gettempdir(), "bk3_py_print%d.bmp" % idx)
        img.save(tmp, "BMP")
        r = self.dll.PrintBitmapW(ctypes.c_wchar_p(tmp),
                                  ctypes.c_long(-2),      # BXL_WIDTH_NONE: 원본 크기
                                  ctypes.c_long(align),   # 0 좌 1 중 2 우
                                  ctypes.c_long(50),      # level 중립(변환 완료 상태)
                                  ctypes.c_bool(False))   # dithering off
        if r != 0:
            raise RuntimeError("인쇄 실패 (code %d)" % r)

    def _cut(self, cut):
        if cut == CUT_PARTIAL:
            self._write(b"\x1d\x56\x42\x00")   # GS V 66 0
        elif cut == CUT_FULL:
            self._write(b"\x1d\x56\x41\x00")   # GS V 65 0

    def print_image(self, img, align=1, feed_lines=2, cut=CUT_PARTIAL, copies=1,
                    cuts=None, mid_cut=CUT_PARTIAL):
        """PIL Image를 인쇄. 이미 폭이 맞고 1비트로 변환돼 있어야 함.

        cuts: 중간 절단할 y좌표 목록 (배치의 cut 요소가 넣어준다).
              생략하면 img.cut_ys 를 쓴다. 구간마다 잘라 떼어 쓸 수 있게 출력.
        """
        if cuts is None:
            cuts = getattr(img, "cut_ys", None) or []
        ys = sorted({int(c) for c in cuts if 0 < int(c) < img.height})
        segs, prev = [], 0
        for c in ys:
            segs.append(img.crop((0, prev, img.width, c)))
            prev = c
        segs.append(img.crop((0, prev, img.width, img.height)))

        for _ in range(copies):
            for i, seg in enumerate(segs):
                last = (i == len(segs) - 1)
                self._raster(seg, align)
                if feed_lines and last:      # 중간 절단에는 피드 생략 (조각 하단 공백 최소화)
                    self.dll.LineFeed(ctypes.c_int(feed_lines))
                self._cut(cut if last else mid_cut)

    def _write(self, data):
        written = ctypes.c_long(0)
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        r = self.dll.WriteBuff(buf, ctypes.c_long(len(data)), ctypes.byref(written))
        if r != 0 or written.value != len(data):
            raise RuntimeError("전송 실패 (code %d, %d/%d바이트) — 용지 잼/연결 확인"
                               % (r, written.value, len(data)))


# ---------------------------------------------------------------- 이미지 변환
def prep_gray(img, width, brightness=1.0, contrast=1.0, gamma=1.0,
              autocontrast=False, sharpen=False):
    """이미지를 폭에 맞춘 그레이스케일로. 이미지별 톤 보정을 여기서 끝낸다.

    감열은 중간톤이 뭉치므로 사진마다 밝기/대비를 따로 잡아야 한다.
    brightness>1 밝게, contrast>1 대비 강하게, gamma>1 중간톤 밝게.
    """
    if img.mode != "L":
        if img.mode in ("RGBA", "LA", "P"):        # 투명 배경 → 흰색 합성
            base = Image.new("RGB", img.size, "white")
            base.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
            img = base
        img = img.convert("L")
    if img.width != width:
        h = max(1, round(img.height * width / img.width))
        img = img.resize((width, h), Image.LANCZOS)
    if autocontrast:
        img = ImageOps.autocontrast(img, cutoff=2)
    if contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast)
    if brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(brightness)
    if gamma != 1.0:
        lut = [min(255, int(round(255 * (i / 255.0) ** (1.0 / gamma)))) for i in range(256)]
        img = img.point(lut)
    if sharpen:
        img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=110, threshold=3))
    return img


def is_hi_contrast(img, ratio=0.70):
    """이미 1비트에 가깝게 가공된 아트워크인지 판정 (극단값 비율)."""
    h = img.convert("L").histogram()
    tot = sum(h) or 1
    return (sum(h[:16]) + sum(h[240:])) / tot >= ratio


def to_mono(img, width, threshold=128, dither=False, **tone):
    """배경/그래픽용: 폭에 맞춰 축소 + 톤 보정 후 1비트 변환.

    dither="auto": 원본이 이미 고대비 아트워크(감열용 가공본)면 임계값,
    일반 사진이면 디더링. 소스가 섞여 들어와도 알아서 맞춘다.
    """
    if dither == "auto":
        dither = not is_hi_contrast(img)
        if not dither:
            tone = {}                    # 가공본은 톤 보정 없이 원본 그대로
    img = prep_gray(img, width, **tone)
    if dither:
        return img.convert("1")                    # Floyd-Steinberg
    return img.point(lambda p: 255 if p >= threshold else 0).convert("1")


# 이미지 요소에서 읽는 톤 보정 키
_TONE_KEYS = ("brightness", "contrast", "gamma", "autocontrast", "sharpen")


def _tone(el):
    return {k: el[k] for k in _TONE_KEYS if k in el}


# ---------------------------------------------------------------- 폰트 해석
HERE = os.path.dirname(os.path.abspath(__file__))
# 맑은고딕이 없는 PC를 위한 대체 순서 (굵게/보통 각각)
_FALLBACK = {
    "bold": ["malgunbd.ttf", "NanumGothicBold.ttf", "NanumBarunGothicBold.ttf",
             "gulim.ttc", "batang.ttc", "arialbd.ttf"],
    "regular": ["malgun.ttf", "NanumGothic.ttf", "NanumBarunGothic.ttf",
                "gulim.ttc", "batang.ttc", "arial.ttf"],
}
_FONT_CACHE = {}
_FONT_WARNED = set()

# 대체 글리프 폰트: HG꼬딕씨는 한자와 완성형(KS X 1001 2,350자) 밖 한글 자리에 빈 글자를
# 넣어 두었고('화(  )'), Ä·Å·Ö 같은 악센트 알파벳은 글자 자체가 없다('SOTEN□S').
# 본 폰트가 못 그리는 글자만 저장소 웹 에셋의 NotoSansKR로 그린다. 굵은 80g 줄은
# SemiBold, 나머지는 Regular. 굵기 파일이 없으면 Regular, Regular도 없으면 경고 한 번
# 남기고 예전처럼 본 폰트로 그린다 (렌더는 죽지 않는다)
_ALT_GLYPH_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "src", "assets", "fonts"))
ALT_GLYPH_FONT = os.path.join(_ALT_GLYPH_DIR, "NotoSansKR-Regular.ttf")
ALT_GLYPH_WEIGHTS = {  # 본 폰트 파일명(소문자) → 그 굵기에 맞춘 대체 폰트
    "hgggothicssi_pro_80g.otf": os.path.join(_ALT_GLYPH_DIR, "NotoSansKR-SemiBold.ttf"),
}
_ALT_WARNED = set()
_GLYPH_PROBES = {}   # 폰트 파일 → (검사용 48pt 폰트, '글자 없음' 상자 픽셀)
_GLYPH_OK = {}       # (폰트 파일, 글자) → 그 폰트에 글자 모양이 있는지
_GLYPH_LOCK = threading.Lock()  # 미리보기·인쇄 스레드가 검사용 폰트를 같이 쓰지 않게


def _glyph_ink(probe, ch):
    """검사용 폰트로 그려 본 글자의 픽셀. 아무것도 안 찍히면 None"""
    im = Image.new("L", (128, 96), 0)
    ImageDraw.Draw(im).text((24, 8), ch, font=probe, fill=255)
    return im.tobytes() if im.getbbox() else None


def has_glyph(path, ch):
    """path 폰트가 ch를 그릴 수 있는지. 빈 글자나 '글자 없음' 상자(□)로 찍히면 False"""
    key = (path, ch)
    ok = _GLYPH_OK.get(key)
    if ok is None:
        with _GLYPH_LOCK:
            probe = _GLYPH_PROBES.get(path)
            if probe is None:
                font = ImageFont.truetype(path, 48)
                # U+10FFFF는 어느 폰트에도 없는 코드라 '글자 없음' 상자가 그려진다
                probe = _GLYPH_PROBES[path] = (font, _glyph_ink(font, "\U0010FFFF"))
            ink = _glyph_ink(probe[0], ch)
        ok = _GLYPH_OK[key] = ink is not None and ink != probe[1]
    return ok


def needs_alt_glyph(path, ch):
    """본 폰트(path)가 못 그리는 글자인지. 공백·제어·결합 문자는 본 폰트에 맡긴다"""
    if unicodedata.category(ch)[0] in "ZCM":
        return False
    return not has_glyph(path, ch)


def alt_glyph_font(size, base_path=""):
    """본 폰트(base_path) 굵기에 맞춘 대체 글리프 폰트 (size pt). 파일이 없으면 None"""
    for path in (ALT_GLYPH_WEIGHTS.get(os.path.basename(base_path).lower()), ALT_GLYPH_FONT):
        if not path:
            continue
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
        if path not in _ALT_WARNED:
            _ALT_WARNED.add(path)
            print("[WARN] 대체 글리프 폰트 없음 → Regular, 본 폰트 순으로 대신 그림: %s" % path)
    return None


def resolve_font(path):
    """폰트 경로 해석. 지정 경로 → 동봉 fonts/ → 윈도우 폰트 → 대체 폰트 순.

    배포 PC에 맑은고딕이 없어도 렌더가 죽지 않게 한다.
    fonts/ 폴더에 TTF를 넣어두면 그걸 먼저 쓴다.
    """
    if path in _FONT_CACHE:
        return _FONT_CACHE[path]
    base = os.path.basename(str(path))
    bold = "bd" in base.lower() or "bold" in base.lower()
    cands = [str(path), os.path.join(HERE, "fonts", base),
             os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", base)]
    for name in _FALLBACK["bold" if bold else "regular"]:
        cands.append(os.path.join(HERE, "fonts", name))
        cands.append(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name))
    for c in cands:
        if c and os.path.exists(c):
            if c != str(path) and path not in _FONT_WARNED:
                _FONT_WARNED.add(path)
                print("[WARN] 폰트 %s 없음 → %s 사용" % (path, c))
            _FONT_CACHE[path] = c
            return c
    raise RuntimeError(
        "폰트를 찾을 수 없음: %s\n"
        "  → 이 폴더의 fonts/ 안에 한글 TTF를 넣거나 맑은고딕을 설치하세요." % path)


# ---------------------------------------------------------------- 텍스트 렌더링
def _even_lines(words, measure, max_width):
    """폭에 들어가는 최소 줄 수로, 줄 길이가 가장 고른 곳에서 나눈다.
    한 단어가 폭을 넘으면 None (호출하는 쪽의 글자 단위 줄바꿈에 맡긴다)."""
    count = len(words)
    width = {}
    for start in range(count):
        for end in range(start + 1, count + 1):
            size = measure(" ".join(words[start:end]))
            if size > max_width:
                break
            width[start, end] = size
    if not count or any((i, i + 1) not in width for i in range(count)):
        return None
    rows, start = 0, 0
    while start < count:
        end = start + 1
        while (start, end + 1) in width:
            end += 1
        rows, start = rows + 1, end
    target = measure(" ".join(words)) / rows
    best = {0: (0, [])}
    for _ in range(rows):
        step = {}
        for start, (cost, ends) in best.items():
            for end in range(start + 1, count + 1):
                if (start, end) not in width:
                    break
                value = cost + (width[start, end] - target) ** 2
                if end not in step or value < step[end][0]:
                    step[end] = (value, ends + [end])
        best = step
    lines, start = [], 0
    for end in best[count][1]:
        lines.append(" ".join(words[start:end]))
        start = end
    return lines


def draw_text(canvas, xy, text, font_path, size,
              letter_spacing=0, line_spacing=None, align="left", max_width=None,
              mode=None, threshold=165, exact_text_width=False, even_lines=False):
    """
    1비트 캔버스에 안티앨리어싱 없이 텍스트를 그린다 (내장 폰트급 선명도).
      canvas: mode "1" PIL Image
      xy: (x, y) 시작 좌표 (dot)
      letter_spacing: 자간 (dot, 음수 가능)
      line_spacing: 행간 (dot, 기본 = 글자크기 * 1.4)
      align: left / center / right  (center/right는 max_width 기준)
      max_width: 정렬 기준 폭 (없으면 캔버스 폭 - x)
      even_lines: 글의 줄바꿈을 무시하고 줄 길이가 고르게 나눈다
    """
    draw = ImageDraw.Draw(canvas)
    base_path = resolve_font(font_path)
    font = ImageFont.truetype(base_path, size)
    x0, y = xy
    if max_width is None:
        max_width = canvas.width - x0
    if line_spacing is None:
        line_spacing = int(size * 1.4)
    # 본 폰트가 못 그리는 글자가 있는 텍스트만 대체 폰트를 쓴다.
    # 없는 줄은 아래 기존 경로 그대로 그린다
    alt_font = (alt_glyph_font(size, base_path)
                if any(needs_alt_glyph(base_path, c) for c in text) else None)

    def is_alt(ch):
        return (alt_font is not None and needs_alt_glyph(base_path, ch)
                and has_glyph(alt_font.path, ch))

    def font_for(ch):
        return alt_font if is_alt(ch) else font

    def has_alt(s):
        return any(is_alt(c) for c in s)

    def runs(s):
        """같은 폰트끼리 묶은 [(글자들, 대체 폰트 여부)]"""
        out = []
        for ch in s:
            alt = is_alt(ch)
            if out and out[-1][1] == alt:
                out[-1][0] += ch
            else:
                out.append([ch, alt])
        return out

    # 자동 줄바꿈: max_width 초과 시 공백 우선, 없으면 글자 단위로 분리
    def measure(s):
        if exact_text_width and letter_spacing == 0:
            if has_alt(s):
                # 폰트가 섞인 줄은 각 묶음의 진행 폭을 더한다
                return int(round(sum((alt_font if alt else font).getlength(seg)
                                     for seg, alt in runs(s))))
            bbox = draw.textbbox((0, 0), s, font=font)
            return bbox[2] - bbox[0]
        w = 0
        for ch in s:
            bbox = draw.textbbox((0, 0), ch, font=font_for(ch))
            w += (bbox[2] - bbox[0] if ch != " " else font.getbbox("i")[2] + size // 4) + letter_spacing
        return w - (letter_spacing if s else 0)

    even = _even_lines(text.split(), measure, max_width) if even_lines else None
    lines = even or []
    for raw in ([] if even else text.split("\n")):
        if measure(raw) <= max_width:
            lines.append(raw)
            continue
        cur = ""
        for ch in raw:
            if measure(cur + ch) > max_width and cur:
                sp = cur.rfind(" ")
                if sp > 0 and len(cur) - sp < 12:
                    lines.append(cur[:sp])
                    cur = cur[sp + 1:] + ch
                else:
                    lines.append(cur)
                    cur = "" if ch == " " else ch   # 줄 첫머리 공백은 버린다
            else:
                cur += ch
        if cur:
            lines.append(cur)

    # 실물 비교(text_quality_test) 결론: 본문은 2배 슈퍼샘플+th165(F),
    # 볼드는 AA+th210(D)이 가장 깨끗 → 줄 단위로 그 방식대로 이진화해 붙인다.
    # mode=None이면 기존 AA 그대로 (미리보기 캔버스용).
    def _draw_mixed(d, line, widths, x, yy, base, alt, scale):
        """대체 폰트 글자가 섞인 줄: 본 폰트는 기존처럼 위쪽 기준, 대체 글자는 본 폰트의
        바닥선에 맞춰 그린다 (두 폰트의 위쪽 높이가 달라 위쪽 기준이면 대체 글자가 처진다)"""
        baseline = yy + base.getmetrics()[0]
        if letter_spacing == 0:
            cx = x
            for seg, seg_alt in runs(line):
                if seg_alt:
                    d.text((cx, baseline), seg, font=alt, fill=0, anchor="ls")
                    cx += alt.getlength(seg)
                else:
                    d.text((cx, yy), seg, font=base, fill=0)
                    cx += base.getlength(seg)
            return
        cx = x
        for ch, w in zip(line, widths):
            if alt is not None and is_alt(ch):
                d.text((cx, baseline), ch, font=alt, fill=0, anchor="ls")
            else:
                d.text((cx, yy), ch, font=base, fill=0)
            cx += (w + letter_spacing) * scale

    def _paste_line(line, widths, line_w, x, yy):
        mixed = has_alt(line)
        if mode is None or canvas.mode != "L":
            if mixed:
                _draw_mixed(draw, line, widths, x, yy, font, alt_font, 1)
            elif letter_spacing == 0:
                draw.text((x, yy), line, font=font, fill=0)
            else:
                cx = x
                for ch, w in zip(line, widths):
                    draw.text((cx, yy), ch, font=font, fill=0)
                    cx += w + letter_spacing
            return
        ss = 2 if mode == "ss2" else 1
        pad = size
        # 대체 폰트의 Å·Ö 같은 글자는 본 폰트 위쪽 높이를 넘어 올라가므로
        # 섞인 줄만 띠 위에 여유를 둔다 (없으면 점·고리가 잘려 찍힌다)
        top = pad if mixed else 0
        sw, sh = (line_w + pad * 2) * ss, (line_spacing + pad + top) * ss
        strip = Image.new("L", (max(1, sw), sh), 255)
        sd = ImageDraw.Draw(strip)
        f2 = font if ss == 1 else ImageFont.truetype(resolve_font(font_path), size * ss)
        if mixed:
            alt2 = alt_font if ss == 1 else alt_glyph_font(size * ss, base_path)
            _draw_mixed(sd, line, widths, pad * ss, top * ss, f2, alt2, ss)
        elif letter_spacing == 0:
            sd.text((pad * ss, 0), line, font=f2, fill=0)
        else:
            cx = pad * ss
            for ch, w in zip(line, widths):
                sd.text((cx, 0), ch, font=f2, fill=0)
                cx += (w + letter_spacing) * ss
        if ss > 1:
            strip = strip.resize((sw // ss, sh // ss), Image.LANCZOS)
        mono = strip.point(lambda p: 0 if p < threshold else 255)
        bx, by = x - pad, yy - top
        box = (max(0, bx), max(0, by),
               min(canvas.width, bx + mono.width), min(canvas.height, by + mono.height))
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        crop = mono.crop((box[0] - bx, box[1] - by,
                          box[2] - bx, box[3] - by))
        canvas.paste(ImageChops.darker(canvas.crop(box), crop), box)

    for line in lines:
        # 자간 적용 라인 폭 계산
        widths = []
        for ch in line:
            bbox = draw.textbbox((0, 0), ch, font=font_for(ch))
            widths.append(bbox[2] - bbox[0] if ch != " " else font.getbbox("i")[2] + size // 4)
        line_w = measure(line)

        if align == "center":
            x = x0 + (max_width - line_w) // 2
        elif align == "right":
            x = x0 + max_width - line_w
        else:
            x = x0

        if exact_text_width and letter_spacing == 0 and line:
            if has_alt(line):
                x -= draw.textbbox((0, 0), line[0], font=font_for(line[0]))[0]
            else:
                x -= draw.textbbox((0, 0), line, font=font)[0]
        _paste_line(line, widths, line_w, x, y)
        y += line_spacing
    return y  # 다음 줄 시작 y


# 크리스마스 편지 프레임의 모서리 십자수 무늬 (왼쪽 위 기준, xmas_decor.js FOLK17과 같다)
_STITCH_CORNER = (
    "XX...XX...XXXX.XX", "XXX.X.XX.XX..XX..", ".XX.X.XX.XX..XX..", "....XX..XX.......", ".XXX.XXXX........",
    "X..XX....X.......", "XXX.X.XXXX.......", ".XX.X.XX.........", "...XX.X.X........", ".XXX.XX..X.......",
    "XXX..............", "X................", "X................", "XXX..............", ".XX..............",
    "X................", "X................",
)


def _stitch_x(draw, x, y, cell):
    draw.line([x, y, x + cell - 1, y + cell - 1], fill=0)
    draw.line([x + cell - 1, y, x, y + cell - 1], fill=0)


def _stitch_run(start, end, cell):
    """start~end 가운데에 두 땀 잇고 한 칸 쉬는 땀 줄의 자리들 (양 끝이 두 땀으로 끝나 좌우 대칭)."""
    pitch = cell + 1
    count = (end - start + 1) // pitch
    count -= (count - 2) % 3
    first = start + ((end - start + 1) - (count * pitch - 1)) // 2
    return [first + i * pitch for i in range(count) if i % 3 < 2]


def draw_stitch_frame(draw, x0, y0, x1, y1, cell=4):
    """네 모서리 십자수 무늬를 끊긴 땀 줄로 잇는 테두리."""
    for r, row in enumerate(_STITCH_CORNER):
        for c, mark in enumerate(row):
            if mark == "X":
                for x in (x0 + c * cell, x1 - cell - c * cell):
                    for y in (y0 + r * cell, y1 - cell - r * cell):
                        _stitch_x(draw, x, y, cell)
    reach = (len(_STITCH_CORNER) + 1) * cell + 2
    for x in _stitch_run(x0 + reach, x1 - reach, cell):
        _stitch_x(draw, x, y0, cell)
        _stitch_x(draw, x, y1 - cell, cell)
    for y in _stitch_run(y0 + reach, y1 - reach, cell):
        _stitch_x(draw, x0, y, cell)
        _stitch_x(draw, x1 - cell, y, cell)


# ---------------------------------------------------------------- 템플릿 렌더링
def render_template(template, values, device="BK3-21"):
    """
    template 예시:
    {
      "background": "bg_432.png",          # 선택. 텍스트 뺀 디자인 (고해상도 가능)
      "bg_dither": False,                  # 배경에 사진 있으면 True
      "height": None,                      # 고정 높이(dot). None이면 배경 높이 또는 자동
      "fields": [
        {"text": "{{name}} 님의 결과", "x": 0, "y": 40, "font": "C:/Windows/Fonts/malgunbd.ttf",
         "size": 30, "letter_spacing": 0, "line_spacing": 42, "align": "center"},
        ...
      ]
    }
    values: {"name": "홍길동", ...}
    반환: 인쇄 준비된 mode "1" PIL Image
    """
    width = DEVICES[device]["max_dots"]

    if template.get("background"):
        bg = Image.open(template["background"])
        canvas = to_mono(bg, width, dither=template.get("bg_dither", False))
    else:
        h = template.get("height") or 600
        canvas = Image.new("1", (width, h), 1)

    for f in template.get("fields", []):
        text = f["text"]
        for k, v in values.items():
            text = text.replace("{{%s}}" % k, str(v))
        draw_text(canvas, (f.get("x", 0), f.get("y", 0)), text,
                  f["font"], f["size"],
                  letter_spacing=f.get("letter_spacing", 0),
                  line_spacing=f.get("line_spacing"),
                  align=f.get("align", "left"),
                  max_width=f.get("max_width"))
    return canvas




# ---------------------------------------------------------------- 레이아웃(배치) 렌더링
def _dash_h(dr, x0, x1, y, h=2, on=4, off=3):
    """가로 점선"""
    x = x0
    while x < x1:
        dr.rectangle([x, y, min(x + on, x1) - 1, y + h - 1], fill=0)
        x += on + off


def _dash_v(dr, y0, y1, x, w=2, on=4, off=3):
    """세로 점선 (조언 블록 왼쪽 테두리 등)"""
    y = y0
    while y < y1:
        dr.rectangle([x, y, x + w - 1, min(y + on, y1) - 1], fill=0)
        y += on + off


def to_gray(img, width):
    """미리보기용: 폭에 맞춰 축소만 하고 회색조 유지 (1비트 변환 없음)."""
    if img.mode in ("RGBA", "LA", "P"):
        base = Image.new("RGB", img.size, "white")
        base.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
        img = base
    img = img.convert("L")
    if img.width != width:
        h = max(1, round(img.height * width / img.width))
        img = img.resize((width, h), Image.LANCZOS)
    return img


# 정렬 패딩 기준 헤드 도트수. 80mm 테스트 프린터에서 가운데 정렬하려면
# print_service가 service_config의 print_head_dots로 바꿔 넣는다 (기본 432 = BK3-21)
HEAD_DOTS = 432


def render_layout(template, values, device=None, paper=None, preview=False,
                  x_offset=None, scale=1.0):
    """
    배치 파일(JSON dict) 기반 렌더링. 요소에 "y"가 있으면 절대 배치,
    없으면 위에서 아래로 흘려 쌓기(flow). 높이는 내용에 맞춰 자동.

    device/paper 인자를 주면 배치가 만들어진 폭과 다를 때 전체를 비율
    스케일해서 렌더한다 (배치 JSON은 그대로 두고 출력 기기만 바꾸는 용도).

    template = {
      "device": "BK3-21",
      "paper": "57mm",               # 생략 시 기기 기본 용지
      "x_offset": 0,                 # 출력 좌우 미세조정(dot). +오른쪽 / -왼쪽
      "margin": 10,                # flow 좌우 여백(dot)
      "flow_start": 480,           # flow 시작 y (절대 배치 요소 아래부터)
      "elements": [
        {"type":"image", "key":"photo", "x":8, "y":8, "w":280, "dither":true},
        {"type":"image", "key":"qr", "x":308, "y":190, "w":108},
        {"type":"text", "text":"궁합 · 포토카드", "x":300, "y":160, "w":124,
         "font":"...ttf", "size":15, "align":"center"},
        {"type":"text", "text":"{{type_title}}", "font":"...ttf", "size":28, "gap":30},
        {"type":"spacer", "h":20},
        ...
      ]
    }
    values: {"type_title":"선명주도형", "photo":"C:/.../photo.png", ...}
            (image 요소의 key는 values에서 파일 경로를 찾음)
    """
    tpl_dev = template.get("device", "BK3-21")
    design_width = device_width(tpl_dev, template.get("paper"))
    dev = device or tpl_dev
    # 기기만 바꾸고 용지를 안 줬으면: 같은 기기면 배치의 용지 유지, 다른 기기면 그 기기 기본 용지
    tgt_paper = paper or (template.get("paper") if dev == tpl_dev else None)
    width = device_width(dev, tgt_paper)
    # 인쇄 배율 — 폭에 곱해 전체 배치를 비율로 줄인다 (80mm 테스트 프린터에서
    # 58mm 실물 크기로 뽑는 용도, service_config print_scale)
    if scale and scale != 1.0:
        width = max(8, int(round(width * float(scale))))
    if width != design_width:
        template = scale_template(template, width / design_width)
    margin = template.get("margin", 10)
    H = template.get("max_height", 8000)
    # L(그레이) 캔버스에 안티앨리어싱으로 그린 뒤, 마지막에 글자 임계값으로 1비트 변환.
    # text_threshold(기본 165)를 올리면 가는 획이 살아나며 진해지고, 내리면 얇아짐.
    canvas = Image.new("L", (width, H), 255)
    # preview=True면 모니터용 캔버스를 같이 만든다: 이미지는 회색조 그대로,
    # 텍스트는 안티앨리어싱 유지 (1비트 변환 안 함) → 화면에서 깨져 보이지 않음
    pcanvas = Image.new("L", (width, H), 255) if preview else None
    cur_y = template.get("flow_start", margin)
    bottom = 0
    cuts = []
    frame_top = frame_bottom = 0

    def subst(s):
        for k, v in values.items():
            s = s.replace("{{%s}}" % k, str(v))
        return s

    for el in template.get("elements", []):
        when_key = el.get("when")
        if when_key and not values.get(when_key):
            continue
        et = el.get("type", "text")
        absolute = "y" in el

        if et == "spacer":
            cur_y += el.get("h", 20)
            bottom = max(bottom, cur_y)
            continue

        if et == "cut":     # 용지 절단 — 여기서 끊어 떼어 쓸 수 있게
            cur_y += el.get("gap", 0)
            # 커터는 헤드보다 위에 있어 절단선 근처가 밀린다 → 위아래 여백을 준다
            cur_y += el.get("pad_before", 24)
            cuts.append(cur_y)
            cur_y += el.get("pad_after", 8)
            bottom = max(bottom, cur_y)
            continue

        if et == "frame_open":   # 십자수 테두리 시작 — 높이는 닫을 때 안다
            frame_top = cur_y + el.get("gap", 0)
            cur_y = frame_top + el.get("pad_top", 0)
            continue

        if et == "frame_close":
            frame_bottom = cur_y + el.get("pad_bottom", 0)
            x, w = el.get("x", margin), el.get("w", width - 2 * margin)
            for cv_ in ([canvas] if pcanvas is None else [canvas, pcanvas]):
                draw_stitch_frame(ImageDraw.Draw(cv_), x, frame_top, x + w, frame_bottom, el.get("stitch", 4))
            cur_y = frame_bottom
            bottom = max(bottom, cur_y)
            continue

        if et == "line":   # 가로 구분선 ("dash": true → 점선)
            w = el.get("w", width - 2 * margin)
            h = el.get("h", 2)
            if absolute:
                x, y = el.get("x", margin), el["y"]
            else:
                y = cur_y + el.get("gap", 0)
                align = el.get("align", "center")
                x = margin if align == "left" else \
                    (width - w if align == "right" else (width - w) // 2)
                cur_y = y + h
            for cv_ in ([canvas] if pcanvas is None else [canvas, pcanvas]):
                dr = ImageDraw.Draw(cv_)
                if el.get("dash"):
                    _dash_h(dr, x, x + w, y, h)
                else:
                    dr.rectangle([x, y, x + w - 1, y + h - 1], fill=0)
            bottom = max(bottom, y + h)
            continue

        if et == "chart":   # 도면풍 차트 (radar / samjeong / lifeline)
            # 인생 그래프 점수가 잘못 들어오면 난수로 메우지 말고 통째로 생략한다
            if el.get("chart") == "lifeline" and values.get("lifeline_hide"):
                continue
            w = el.get("w", width - 2 * margin)
            cimg = charts.render(el.get("chart", "radar"), w, values, el)
            if absolute:
                x, y = el.get("x", margin), el["y"]
            else:
                y = cur_y + el.get("gap", 0)
                align = el.get("align", "center")
                x = margin if align == "left" else \
                    (width - w if align == "right" else (width - w) // 2)
                cur_y = y + cimg.height
            # 1비트 변환은 마지막 text_threshold에 맡긴다 (얇은 선·작은 글자 보존)
            canvas.paste(cimg, (x, y))
            if pcanvas is not None:
                pcanvas.paste(cimg, (x, y))
            bottom = max(bottom, y + cimg.height)
            continue

        if et == "image":
            path = el.get("path") or values.get(el.get("key", ""))
            if not path or not os.path.exists(str(path)):
                continue  # 이미지 없으면 건너뜀
            img = Image.open(str(path))
            w = el.get("w", width - 2 * margin)
            tone = _tone(el)
            mono = to_mono(img, w, threshold=el.get("threshold", 128),
                           dither=el.get("dither", False), **tone)
            if "frame_bottom" in el:   # 방금 닫은 테두리의 안쪽 아래에 겹쳐 찍는다 (흐름은 그대로)
                x, y = el.get("x", margin), frame_bottom - el["frame_bottom"] - mono.height
                box = (x, y, x + mono.width, y + mono.height)
                for cv_ in ([canvas] if pcanvas is None else [canvas, pcanvas]):
                    cv_.paste(ImageChops.darker(cv_.crop(box), mono.convert("L")), box)
                continue
            if absolute:
                x, y = el.get("x", margin), el["y"]
            else:
                y = cur_y + el.get("gap", 0)
                align = el.get("align", "center")
                x = margin if align == "left" else \
                    (width - w if align == "right" else (width - w) // 2)
                cur_y = y + mono.height
            canvas.paste(mono.convert("L"), (x, y))
            if pcanvas is not None:
                pcanvas.paste(prep_gray(Image.open(str(path)), w, **tone), (x, y))
            bottom = max(bottom, y + mono.height)
            continue

        if et == "phone_qr":
            # 투명 폰 프레임 안에 세션별 QR을 합성한다.
            # QR 자체를 에셋에 굽지 않아 출력코드/링크가 세션마다 유지된다.
            frame_path = el.get("path") or values.get(el.get("frame_key", "phone_frame"))
            qr_path = values.get(el.get("qr_key", "qr"))
            if not frame_path or not qr_path \
                    or not os.path.exists(str(frame_path)) \
                    or not os.path.exists(str(qr_path)):
                continue
            w = el.get("w", 250)
            frame = to_mono(Image.open(str(frame_path)), w,
                            threshold=el.get("threshold", 128))
            qr_w = el.get("qr_w", int(round(w * 0.60)))
            qr = to_mono(Image.open(str(qr_path)), qr_w,
                         threshold=el.get("qr_threshold", 128))
            block = Image.new("1", frame.size, 1)
            block.paste(frame, (0, 0))
            qx = el.get("qr_x", (w - qr.width) // 2)
            qy = el.get("qr_y", int(round(frame.height * 0.29)))
            block.paste(qr, (qx, qy))
            if absolute:
                x, y = el.get("x", margin), el["y"]
            else:
                y = cur_y + el.get("gap", 0)
                align = el.get("align", "center")
                x = margin if align == "left" else \
                    (width - w if align == "right" else (width - w) // 2)
                cur_y = y + block.height
            canvas.paste(block.convert("L"), (x, y))
            if pcanvas is not None:
                pcanvas.paste(block.convert("L"), (x, y))
            bottom = max(bottom, y + block.height)
            continue

        if et == "vtext":
            # 세로쓰기 텍스트 — 가로로 그린 뒤 90도 회전해서 붙인다.
            # (시안 우측의 ANALYSIS STATUS / REPORT NO. / ISSUED 처럼)
            #   rotate: 90 = 아래에서 위로 읽음(반시계), -90 = 위에서 아래로(시계)
            text = subst(el.get("text", ""))
            if not text.strip():
                continue
            fs_ = template.get("font_scale", 1.0)
            size_ = max(6, int(round(el.get("size", 14) * fs_)))
            lsp_ = int(round(el.get("line_spacing", size_ * 1.4) * fs_))
            length = el.get("length", 300)          # 세로 방향 길이(=가로 렌더 폭)
            lines = text.split("\n")
            band_h = lsp_ * len(lines) + 6
            band = Image.new("L", (length, band_h), 255)
            yy = 0
            for line in lines:
                draw_text(band, (0, yy), line, el["font"], size_,
                          letter_spacing=el.get("letter_spacing", 0),
                          line_spacing=lsp_, align=el.get("align", "left"),
                          max_width=length,
                          mode=el.get("render", "aa"),
                          threshold=el.get("text_th", 175))
                yy += lsp_
            rot = band.rotate(90 if el.get("rotate", 90) >= 0 else -90, expand=True)
            if absolute:
                x, y = el.get("x", margin), el["y"]
            else:
                y = cur_y + el.get("gap", 0)
                x = el.get("x", margin)
                cur_y = y + rot.height
            canvas.paste(ImageChops.darker(
                canvas.crop((x, y, x + rot.width, y + rot.height)), rot), (x, y))
            if pcanvas is not None:
                pcanvas.paste(ImageChops.darker(
                    pcanvas.crop((x, y, x + rot.width, y + rot.height)), rot), (x, y))
            bottom = max(bottom, y + rot.height)
            continue

        if et == "icon_text":
            # [이모지] │ 요약문장 — 감정 태그 이모지 + 세로 구분선 + 헤드라인
            text = subst(el.get("text", ""))
            if not text.strip():
                continue
            fs_ = template.get("font_scale", 1.0)
            size_ = max(6, int(round(el.get("size", 18) * fs_)))
            lsp_ = int(round((el.get("line_spacing") or size_ * 1.4) * fs_)) \
                if el.get("line_spacing") else int(size_ * 1.4)
            y = cur_y + el.get("gap", 0)
            icon_path = values.get(el.get("key", ""))
            iw = el.get("icon_w", 46)
            pad = el.get("icon_gap", 12)          # 아이콘-선, 선-텍스트 간격
            if icon_path and os.path.exists(str(icon_path)):
                tx = margin + iw + pad * 2 + 2
            else:
                icon_path = None
                tx = el.get("x", margin)
            mw = width - tx - margin
            fname = os.path.basename(str(el["font"])).lower()
            bold_ = el.get("bold") or any(k in fname for k in ("bd", "bold", "black", "heavy"))
            kw = dict(letter_spacing=el.get("letter_spacing", 0),
                      line_spacing=lsp_, align="left", max_width=mw,
                      mode=el.get("render", "aa" if bold_ else "ss2"),
                      threshold=el.get("text_th", 175 if bold_ else 155))
            end_y = draw_text(canvas, (tx, y), text, el["font"], size_, **kw)
            if pcanvas is not None:
                draw_text(pcanvas, (tx, y), text, el["font"], size_, **kw)
            block_h = max(end_y - y - lsp_ + size_, iw if icon_path else 0)
            if icon_path:
                ic = Image.open(str(icon_path))
                if ic.mode in ("RGBA", "LA", "P"):
                    base = Image.new("RGB", ic.size, "white")
                    base.paste(ic.convert("RGBA"), mask=ic.convert("RGBA").split()[-1])
                    ic = base
                ic = ic.convert("L").resize((iw, iw), Image.LANCZOS)
                mono = ic.point(lambda p: 0 if p < el.get("icon_th", 150) else 255)
                iy = y + max(0, (block_h - iw) // 2)
                bx = margin + iw + pad
                for cv_ in ([canvas] if pcanvas is None else [canvas, pcanvas]):
                    cv_.paste(ImageChops.darker(cv_.crop((margin, iy, margin + iw, iy + iw)),
                                                mono), (margin, iy))
                    if el.get("bar_dash"):        # 조언 블록과 같은 점선 세로바
                        _dash_v(ImageDraw.Draw(cv_), y + 1, y + block_h - 1, bx, 2)
                    else:
                        ImageDraw.Draw(cv_).line([bx, y + 1, bx, y + block_h - 1],
                                                 fill=0, width=2)
            cur_y = max(end_y, y + block_h)
            bottom = max(bottom, cur_y)
            continue

        # text
        text = subst(el.get("text", ""))
        if not absolute and not text.strip():
            continue                              # 빈 치환값: 줄/간격 자체를 생략
        fs = template.get("font_scale", 1.0)     # 전체 글자 크기 배율
        size = max(6, int(round(el.get("size", 20) * fs)))
        lsp = el.get("line_spacing")
        if lsp:
            lsp = int(round(lsp * fs))
        if absolute:
            x, y = el.get("x", margin), el["y"]
            mw = el.get("w", width - x - margin)
        else:
            y = cur_y + el.get("gap", 0)
            x = el.get("x", margin)
            mw = el.get("w", width - x - margin)
        # 실물 비교 결론: 볼드=AA+th210, 본문=2x슈퍼샘플+th165 (text_quality_test)
        fname = os.path.basename(str(el["font"])).lower()
        bold = el.get("bold") or any(k in fname for k in
                                     ("bd", "bold", "black", "heavy", "80g", "99g"))
        end_y = draw_text(canvas, (x, y), text, el["font"], size,
                          letter_spacing=el.get("letter_spacing", 0),
                          line_spacing=lsp,
                          align=el.get("align", "left"), max_width=mw,
                          mode=el.get("render", "aa" if bold else "ss2"),
                          threshold=el.get("text_th", 175 if bold else 155),
                          exact_text_width=el.get("exact_text_width", False),
                          even_lines=el.get("even_lines", False))
        if pcanvas is not None:
            draw_text(pcanvas, (x, y), text, el["font"], size,
                      letter_spacing=el.get("letter_spacing", 0),
                      line_spacing=lsp,
                      align=el.get("align", "left"), max_width=mw,
                      exact_text_width=el.get("exact_text_width", False),
                      even_lines=el.get("even_lines", False))
        # 조언 블록: 텍스트 왼쪽에 세로 점선 테두리
        if el.get("left_bar") and text.strip() and end_y > y:
            bx = max(0, x - el.get("left_bar_gap", 16))
            for cv_ in ([canvas] if pcanvas is None else [canvas, pcanvas]):
                _dash_v(ImageDraw.Draw(cv_), y + 2,
                        end_y - int(lsp or size * 1.4) + size, bx, 2)
        if not absolute:
            cur_y = end_y
        bottom = max(bottom, end_y)

    t = template.get("text_threshold", 165)
    crop = (0, 0, width, min(H, bottom + template.get("bottom_margin", 30)))
    print_img = canvas.crop(crop).point(lambda p: 0 if p < t else 255).convert("1")
    dx = template.get("x_offset", 0) if x_offset is None else x_offset
    if dx:
        print_img = offset_image(print_img, dx, dev)
    cut_ys = [c for c in cuts if 0 < c < print_img.height]
    print_img.cut_ys = cut_ys
    if pcanvas is not None:
        pimg = pcanvas.crop(crop)
        if dx:
            pimg = offset_image(pimg, dx, dev)
        pimg.cut_ys = cut_ys
        return print_img, pimg
    return print_img


def make_test_strip(device="BK3-21", paper=None, x_offset=0):
    """용지 정렬 확인용 스트립. 테두리가 용지 좌우 끝과 맞으면 폭·위치 OK."""
    w = device_width(device, paper)
    h = 260
    img = Image.new("1", (w, h), 1)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=0, width=3)
    for x in range(0, w, 48):                       # 상단 눈금 (48dot 간격)
        d.line([x, 0, x, 14], fill=0, width=2)
    f = ImageFont.truetype(resolve_font("C:/Windows/Fonts/malgunbd.ttf"), 30)
    t = "%s %ddot x%+d" % (paper or DEVICES[device]["default_paper"], w, x_offset)
    d.text(((w - d.textlength(t, font=f)) // 2, 60), t, font=f)
    f2 = ImageFont.truetype(resolve_font("C:/Windows/Fonts/malgun.ttf"), 22)
    t2 = "테두리가 용지 양끝과 일치하면 OK"
    d.text(((w - d.textlength(t2, font=f2)) // 2, 130), t2, font=f2)
    d.text((10, 180), "L", font=f)
    d.text((w - 34, 180), "R", font=f)
    return offset_image(img, x_offset, device) if x_offset else img


def make_ruler(device="BK3-21"):
    """헤드 전체 폭에 mm 눈금을 찍는 보정용 눈금자 (1장이면 위치 파악 끝).

    헤드 원점(0mm)부터 눈금이 찍히는데, 용지 밖 영역은 인쇄되지 않는다.
    따라서 **용지 왼쪽 끝에 보이는 숫자 = 필요한 오프셋(mm)**.
    """
    w = DEVICES[device]["head_dots"]
    dpm = dots_per_mm(device)
    h = 150
    img = Image.new("1", (w, h), 1)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(resolve_font("C:/Windows/Fonts/malgunbd.ttf"), 18)
    fs = ImageFont.truetype(resolve_font("C:/Windows/Fonts/malgun.ttf"), 20)
    d.line([0, 0, w, 0], fill=0, width=3)
    mm = 0
    while True:
        x = int(round(mm * dpm))
        if x >= w:
            break
        if mm % 10 == 0:
            d.line([x, 0, x, 46], fill=0, width=3)
            d.text((x + 4, 50), str(mm), font=f)
        elif mm % 5 == 0:
            d.line([x, 0, x, 34], fill=0, width=2)
        else:
            d.line([x, 0, x, 20], fill=0, width=1)
        mm += 1
    d.text((6, 84), "용지 왼쪽 끝 숫자를", font=fs)
    d.text((6, 110), "GUI에 입력하세요", font=fs)
    return img


def render_layout_file(template_path, values, device=None, paper=None, preview=False,
                       x_offset=None, scale=1.0):
    import json
    with open(template_path, encoding="utf-8-sig") as f:
        return render_layout(json.load(f), values, device, paper, preview=preview,
                             x_offset=x_offset, scale=scale)

# ---------------------------------------------------------------- 사용 예시
if __name__ == "__main__":
    # 배치 파일 데모: layout_result.json + 샘플 사진/QR이 있으면 그걸로 출력
    import json as _json
    _here = os.path.dirname(os.path.abspath(__file__))
    _layout = os.path.join(_here, "layout_result.json")
    if os.path.exists(_layout):
        SDK_BIN = _here
        vals = {
            "photo": os.path.join(_here, "photo_sample.png"),
            "qr": os.path.join(_here, "qr_sample.png"),
            "type_title": "선명주도형",
            "type_desc": "균형 잡힌 구조와 강한 표현력을 바탕으로 사람들 사이에서 주도적으로 기회를 만들어가는 유형이에요. 둥글고 곡선적인 얼굴과 높은 광대, 크고 상승한 눈이 밝고 선명한 존재감을 만들어요.",
            "overall": "주변의 분위기와 변화를 빠르게 읽고, 자신이 원하는 방향으로 흐름을 이끌어가는 힘이 돋보여요. 새로운 기회가 나타났을 때 오래 고민하기보다 먼저 움직일수록 좋은 결과를 얻는 편이에요.",
            "love": "밝고 생기 있는 분위기와 솔직한 표현이 상대방의 호감을 자연스럽게 끌어내는 애정운이에요.",
            "money": "가만히 기다리기보다 새로운 기회를 찾아 직접 움직일 때 재물의 흐름이 활발해지는 유형이에요.",
            "health": "활동적인 생활을 할 때 몸과 마음의 에너지가 살아나는 편이에요.",
            "study": "배우는 목적과 목표가 분명할수록 이해력과 집중력이 빠르게 높아지는 학업운이에요.",
            "elder": "젊은 시절부터 쌓아온 경험과 인간관계가 든든한 자산으로 작용하는 운이에요.",
        }
        img = render_layout_file(_layout, vals)
        img.save(os.path.join(_here, "preview.png"))
        print("preview.png 저장됨 (%dx%d)" % img.size)
        with BixolonPrinter(dll_dir=SDK_BIN) as p:
            p.print_image(img, cut=CUT_PARTIAL)
        print("인쇄 완료")
        raise SystemExit


    SDK_BIN = r"C:\Users\user\Desktop\Software_Windows_POS_SDK_V1.2.7\01.bin"

    template = {
        "background": None,      # 배경 PNG 경로 (텍스트 제외 디자인). 없으면 흰 캔버스
        "height": 400,
        "fields": [
            {"text": "픽팟 체험 결과", "x": 0, "y": 30,
             "font": r"C:\Windows\Fonts\malgunbd.ttf", "size": 34, "align": "center"},
            {"text": "{{name}} 님", "x": 0, "y": 100,
             "font": r"C:\Windows\Fonts\malgun.ttf", "size": 26, "align": "center"},
            {"text": "{{result}}", "x": 20, "y": 170,
             "font": r"C:\Windows\Fonts\malgun.ttf", "size": 22,
             "letter_spacing": 1, "line_spacing": 34},
        ],
    }

    img = render_template(template, {"name": "홍길동", "result": "오늘의 운세는 맑음입니다.\n두 번째 줄 테스트."},
                          device="BK3-21")
    img.save("preview.png")      # 인쇄 전 미리보기 확인용
    print("preview.png 저장됨 (%dx%d)" % img.size)

    with BixolonPrinter(dll_dir=SDK_BIN) as p:
        p.print_image(img, cut=CUT_PARTIAL)
    print("인쇄 완료")

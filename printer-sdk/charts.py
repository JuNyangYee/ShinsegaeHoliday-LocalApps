# -*- coding: utf-8 -*-
"""charts.py — 결과지용 차트 렌더러 (facereading-web 디자인 복제).

facereading-web-dev.web.app 결과 페이지의 인라인 SVG 3종
(오행 5각 레이더 / 삼정 얼굴 계측 / 인생 흐름 그래프)을
실제 DOM에서 추출한 좌표 그대로 감열 1비트용 PIL로 재구현.

반환값은 "L"(그레이) 이미지 — 최종 1비트화는 렌더러의 text_threshold가 담당.
값 영역 채움은 감열에서 뭉치지 않도록 사선 해칭(웹의 fill-opacity 대응).
"""
import math

from PIL import Image, ImageDraw, ImageFont

FONT_R = "fonts/Pretendard-Regular.ttf"
FONT_M = "fonts/Pretendard-Medium.ttf"
FONT_B = "fonts/Pretendard-Bold.ttf"
FONT_EB = "fonts/Pretendard-ExtraBold.ttf"

_FONTS = {}


def _f(path, size):
    key = (path, size)
    if key not in _FONTS:
        import bk3_print
        _FONTS[key] = ImageFont.truetype(bk3_print.resolve_font(path), size)
    return _FONTS[key]


DEFAULT_RADAR = [("목", 86), ("화", 71), ("토", 74), ("금", 82), ("수", 69)]
DEFAULT_SAMJEONG = [("상정", 78), ("중정", 92), ("하정", 76)]
DEFAULT_LIFELINE = [(0, .30), (.18, .36), (.35, .55), (.5, .78),
                    (.62, .84), (.8, .76), (1, .70)]

# 차트별 세로/가로 비율 (웹 viewBox 그대로; 레이아웃 편집기와 공유)
FS = 1.3          # 차트 내 글자 배율 (배치 font_scale과 동일)
RATIO = {"radar": 1.0, "lifeline": 320 / 460.0, "samjeong": 340 / 380.0}


# ---------------------------------------------------------------- 그리기 유틸
def _dash(d, p0, p1, dash=4, gap=4, width=1, fill=0):
    x0, y0 = p0
    x1, y1 = p1
    total = math.hypot(x1 - x0, y1 - y0)
    if total < 1:
        return
    ux, uy = (x1 - x0) / total, (y1 - y0) / total
    t = 0.0
    while t < total:
        e = min(t + dash, total)
        d.line([x0 + ux * t, y0 + uy * t, x0 + ux * e, y0 + uy * e],
               fill=fill, width=width)
        t = e + gap


def _cross(d, x, y, arm=3.5, width=1):
    d.line([x - arm, y, x + arm, y], fill=0, width=width)
    d.line([x, y - arm, x, y + arm], fill=0, width=width)


def _hatch_mask(img, mask, spacing=5, width=1):
    w, h = img.size
    layer = Image.new("L", (w, h), 255)
    ld = ImageDraw.Draw(layer)
    for i in range(-h, w + h, spacing):
        ld.line([i, 0, i + h, h], fill=0, width=width)
    img.paste(layer, (0, 0), mask)


def _hatch_poly(img, pts, spacing=5, width=1):
    """폴리곤 내부 사선 해칭 (웹 fill-opacity 대응)."""
    mask = Image.new("1", img.size, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=1)
    _hatch_mask(img, mask, spacing, width)


def _canvas(w, h):
    img = Image.new("L", (w, max(1, h)), 255)
    return img, ImageDraw.Draw(img)


# ---------------------------------------------------------------- 오행 레이더
def radar(values=None, w=380, caption=None, primary=None):
    """웹 five-elements 차트 재현: viewBox 0 0 360 360, 중심(180,190), R=126,
    5겹 오각 그리드 + 스포크 + 값 폴리곤(해칭) + 노드 + 바깥 라벨."""
    vals = values or DEFAULT_RADAR
    n = len(vals)
    s = w / 360.0
    img, d = _canvas(w, int(w * RATIO["radar"]))
    cx, cy, R = 180 * s, 190 * s, 126 * s

    def pt(i, r):
        a = -math.pi / 2 + i * 2 * math.pi / n
        return (cx + r * math.cos(a), cy + r * math.sin(a))

    vp = [pt(i, R * v[1] / 100.0) for i, v in enumerate(vals)]
    _hatch_poly(img, vp, spacing=5)             # 해칭 먼저, 선은 그 위에
    for k in range(1, 6):                       # 그리드 5겹
        ring = [pt(i, R * k / 5.0) for i in range(n)]
        d.polygon(ring, outline=0)
    for i in range(n):                          # 스포크
        sp = pt(i, R)
        d.line([cx, cy, sp[0], sp[1]], fill=0, width=1)
    d.line(vp + [vp[0]], fill=0, width=2)
    for x, y in vp:                             # 노드
        d.ellipse([x - 3 * s, y - 3 * s, x + 3 * s, y + 3 * s], fill=0)

    # 라벨 — 웹 좌표/앵커 그대로 (목 위, 화 우, 토 우하, 금 좌하, 수 좌)
    lab = [((180, 45), "ma"), ((330, 151), "rm"), ((274, 316), "ma"),
           ((86, 316), "ma"), ((30, 151), "lm")]
    _EMAP = {"wood": 0, "fire": 1, "earth": 2, "metal": 3, "water": 4}
    p_idx = _EMAP.get(primary, -1)
    for i, (label, val) in enumerate(vals):
        (lx, ly), anchor = lab[i % 5]
        f = _f(FONT_EB if i == p_idx else FONT_B, max(11, int(13 * s * FS)))
        d.text((lx * s, ly * s), "%s %d" % (label, val), font=f, fill=0,
               anchor=anchor)
    return img


# ---------------------------------------------------------------- 삼정 계측
# 웹 three-sections SVG의 실좌표 (viewBox 0 40 380 340)
_FACE = [(190, 80), (157, 78), (129, 86), (107, 104), (98, 130), (95, 160),
         (96, 198), (100, 235), (108, 266), (122, 291), (141, 310), (164, 323),
         (190, 329), (216, 323), (239, 310), (258, 291), (272, 266), (280, 235),
         (284, 198), (285, 160), (282, 130), (273, 104), (251, 86), (223, 78)]
_LANDMARKS = [
    (False, [(112, 156), (140, 148), (166, 155)]),            # 눈썹 좌
    (False, [(214, 155), (240, 148), (268, 156)]),            # 눈썹 우
    (True,  [(108, 181), (132, 171), (154, 175), (170, 184), (154, 193), (131, 192)]),   # 눈 좌
    (True,  [(210, 184), (226, 175), (248, 171), (272, 181), (249, 192), (226, 193)]),   # 눈 우
    (False, [(190, 180), (178, 221), (172, 239), (183, 247), (190, 250),
             (197, 247), (208, 239), (202, 221)]),            # 코
    (False, [(172, 239), (183, 248), (197, 248), (208, 239)]),  # 콧볼
    (True,  [(150, 274), (169, 266), (190, 270), (211, 266), (230, 274),
             (210, 286), (190, 290), (170, 286)]),            # 입 외곽
    (False, [(170, 274), (190, 278), (210, 274)]),            # 입 윗선
    (False, [(170, 286), (190, 283), (210, 286)]),            # 입 아랫선
]
_GRID_V = [95, 142, 190, 238, 285]
_GRID_H = [160, 250]
_ZONES = [70.0, 160.0, 250.0, 340.0]          # 상/중/하 경계 (드래프트 그리드 기준)


def samjeong(values=None, w=400, caption=None, primary=None):
    """웹 three-sections 차트 재현: 얼굴 도면 + 삼정 구획 + 주축 브래킷 + 우측 라벨.
    primary: 'upper'|'middle'|'lower' = 해당 구획 강조, 'balanced' = 강조 없음,
    None = 최고값 자동."""
    vals = values or DEFAULT_SAMJEONG
    s = w / 380.0

    def S(p):
        return (p[0] * s, (p[1] - 40) * s)     # viewBox y=40 오프셋

    img, d = _canvas(w, int(w * RATIO["samjeong"]))

    for gx in _GRID_V:                          # 드래프트 그리드
        _dash(d, S((gx, 50)), S((gx, 365)), dash=3, gap=4)
    for gy in _GRID_H:
        _dash(d, S((48, gy)), S((332, gy)), dash=3, gap=4)

    # 주축 구획 해칭 — 얼굴 폴리곤과 교차 영역만
    _PMAP = {"upper": 0, "middle": 1, "lower": 2}
    if primary == "balanced":
        pi = None
    elif primary in _PMAP:
        pi = _PMAP[primary]
    else:
        pi = max(range(len(vals[:3])), key=lambda i: vals[i][1])
    zy1, zy2 = (_ZONES[pi], _ZONES[pi + 1]) if pi is not None else (None, None)
    face_mask = Image.new("1", img.size, 0)
    ImageDraw.Draw(face_mask).polygon([S(p) for p in _FACE], fill=1)
    if pi is not None:
        zone = Image.new("1", img.size, 0)
        ImageDraw.Draw(zone).rectangle([S((96, zy1)), S((284, zy2))], fill=1)
        inter = Image.composite(zone, Image.new("1", img.size, 0), face_mask)
        _hatch_mask(img, inter, spacing=5)

    face_pts = [S(p) for p in _FACE]
    d.line(face_pts + [face_pts[0]], fill=0, width=1)   # 얼굴 윤곽
    for closed, pts in _LANDMARKS:
        sp = [S(p) for p in pts]
        d.line(sp + ([sp[0]] if closed else []), fill=0, width=1)
    for p in _FACE:                             # 십자 포인트
        _cross(d, S(p)[0], S(p)[1], arm=3.5 * s)
    for _, pts in _LANDMARKS:
        for p in pts:
            _cross(d, S(p)[0], S(p)[1], arm=3.5 * s)

    for zy in _ZONES:                           # 구획 경계선
        d.line([S((48, zy)), S((332, zy))], fill=0, width=1)

    # 주축 브래킷 + 캡션 (좌측) — balanced면 생략
    if pi is not None:
        d.line([S((88, zy1)), S((80, zy1))], fill=0, width=1)
        d.line([S((80, zy1)), S((80, zy2))], fill=0, width=1)
        d.line([S((80, zy2)), S((88, zy2))], fill=0, width=1)
        d.text(S((74, (zy1 + zy2) / 2)), "주축",
               font=_f(FONT_B, max(10, int(12 * s * FS))), fill=0, anchor="rm")

    # 우측 라벨 (구획 중앙)
    for i, (label, val) in enumerate(vals[:3]):
        mid = (_ZONES[i] + _ZONES[i + 1]) / 2
        f = _f(FONT_EB if i == pi else FONT_B, max(11, int(13 * s * FS)))
        d.text(S((298, mid)), "%s %d" % (label, val), font=f, fill=0, anchor="lm")
    return img


# ---------------------------------------------------------------- 인생 흐름
def lifeline(points=None, w=420, caption=None, base_label="평운", scores=None):
    """웹 life-chart 재현: viewBox 0 0 460 320 (padL24 padR34 padT44 padB46).
    scores: 랜딩 buildLifeFlowScores()가 만든 0~100 점수 8개 — 있으면 웹과
    동일한 좌표 매핑. 없으면 points(0~1 정규화)로 폴백."""
    s = w / 460.0
    img, d = _canvas(w, int(w * RATIO["lifeline"]))
    L, Rx = 24 * s, (460 - 34) * s
    pT, B = 44 * s, (320 - 46) * s
    T = 36 * s

    def X(t):
        return L + t * (Rx - L)

    def Y(v):
        return B - v * (B - T - 24 * s)

    if scores:
        inner_h = B - pT
        pts01 = None
        pts = [(L + (Rx - L) * i / (len(scores) - 1),
                pT + (1 - sc / 100.0) * inner_h) for i, sc in enumerate(scores)]
    else:
        pts01 = points or DEFAULT_LIFELINE
        pts = None

    if pts is None:
        pts = [(X(p[0]), Y(p[1])) for p in pts01]
    _hatch_poly(img, pts + [(Rx, B), (L, B)], spacing=7)  # 해칭 먼저
    d.line([L, T, L, B], fill=0, width=2)               # 축
    d.line([L, B, Rx, B], fill=0, width=2)
    for gx in (158, 292):                               # 구간 경계 점선
        _dash(d, (gx * s, 44 * s), (gx * s, B), dash=4, gap=4)
    for gy in (25, 75):                                 # 25/75점 보조선 (웹과 동일)
        _dash(d, (L, (274 - gy * 2.30) * s), (Rx, (274 - gy * 2.30) * s),
              dash=3, gap=6)
    _dash(d, (L, 159 * s), (Rx, 159 * s), dash=6, gap=4)  # 평운(점수 50)
    d.text((457 * s, 163 * s), base_label, font=_f(FONT_M, max(9, int(10 * s * FS))),
           fill=0, anchor="rm")
    d.line(pts, fill=0, width=2)
    for x, y in pts:
        d.ellipse([x - 3 * s, y - 3 * s, x + 3 * s, y + 3 * s], fill=0)

    fb = _f(FONT_EB, max(11, int(12 * s * FS)))
    for tx, label in ((91, "초년"), (225, "중년"), (359, "말년")):
        d.text((tx * s, 296 * s), label, font=fb, fill=0, anchor="ma")
    return img


# ---------------------------------------------------------------- 디스패치
def render(kind, w, values=None, el=None):
    el = el or {}
    v = values or {}
    if kind == "radar":
        data = el.get("data") or v.get("radar_values") or DEFAULT_RADAR
        return radar([tuple(x) for x in data], w, primary=v.get("ohaeng_primary"))
    if kind == "samjeong":
        data = el.get("data") or v.get("samjeong_values") or DEFAULT_SAMJEONG
        return samjeong([tuple(x) for x in data], w, primary=v.get("samjeong_primary"))
    if kind == "lifeline":
        if v.get("lifeline_scores"):
            return lifeline(w=w, scores=v["lifeline_scores"])
        data = el.get("data") or v.get("lifeline_points") or DEFAULT_LIFELINE
        return lifeline([tuple(x) for x in data], w)
    raise ValueError("알 수 없는 chart 종류: %r" % kind)

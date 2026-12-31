#!/usr/bin/env python3
"""확장보드 V1.1 KiCad 풋프린트 라이브러리 `ArduinoUnoQV1.1-import-fps` 생성 (이슈 #29).

`ArduinoUnoQV1.1.kicad_sch`의 부품 78개는 `Footprint` 필드가
`ArduinoUnoQV1.1-import-fps:<이름>`을 가리키지만 레포에 그 라이브러리가 없었다.
이 스크립트가 공개된 거버·드릴·CPL에서 풋프린트 25종을 만들어
`ArduinoUnoQV1.1-import-fps.pretty/`와 `fp-lib-table`, 점검 보고서
`footprint_check_report.txt`를 쓴다. 회로도 필드는 바꾸지 않는다.

패드 핀 번호·중심은 `PCBA/order/V1.1/verify_v1_1.py`의 `FOOTPRINTS`를 그대로 따른다
(그 파일은 고치지 않고 파일 경로로 불러 쓴다). 그 표의 폭·높이는 솔더마스크 개구라서
구리 크기로 쓰지 않는다. 구리 크기는 `.GTL/.GBL`의 구리 플래시에서, 마스크·페이스트는
`.GTS/.GBS`·`.GTP/.GBP`에서 읽어 패드별 여유(margin)로 기록하고, 관통홀 드릴은 도금 드릴
파일에서 읽는다. 구리가 영역·풀에 묻혀 분리되지 않는 패드는 마스크 개구에서 여유를 뺀
값으로 추정하고 그 근거를 적는다.

    python3 -I PCBA/kicad/V1.1/make_footprints_v1_1.py              # 라이브러리·표·보고서 쓰기
    python3 -I PCBA/kicad/V1.1/make_footprints_v1_1.py --check      # 파일과 바이트 비교
    python3 -I PCBA/kicad/V1.1/make_footprints_v1_1.py --self-test  # 자체 시험
    python3 -I PCBA/kicad/V1.1/make_footprints_v1_1.py --kicad-cli  # kicad-cli 확인(선택)

`--kicad-cli`는 KiCad 10 이상의 `kicad-cli`가 있을 때만 동작하고 결과를 화면에만 출력한다
(임시 폴더만 쓰며 설치·저장소 쓰기는 하지 않는다). 표준 라이브러리만 쓰고 같은 입력이면
출력이 바이트 단위로 같다.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import importlib.util
import json
import math
import re
import shutil
import statistics
import subprocess
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KICAD_SCH = HERE / "ArduinoUnoQV1.1.kicad_sch"
KICAD_PRO = HERE / "ArduinoUnoQV1.1.kicad_pro"
NICK = "ArduinoUnoQV1.1-import-fps"
LIB_DIR = HERE / f"{NICK}.pretty"
LIB_TABLE = HERE / "fp-lib-table"
REPORT = HERE / "footprint_check_report.txt"
VERIFY = ROOT / "PCBA/order/V1.1/verify_v1_1.py"
VERIFY_REPORT = ROOT / "PCBA/order/V1.1/verify_report.txt"
CHECK_SCH = HERE / "check_sch_v1_1.py"

# /usr/share/kicad/footprints 의 KiCad 10.0.9 풋프린트 파일에서 가져온 형식 버전.
KICAD_MOD_VERSION = "20260206"
GENERATOR = "make_footprints_v1_1.py"

DEFAULT_MASK_EXPANSION = 0.1016  # mm/변, 이 보드의 마스크 개구 − 구리 (R0603 등에서 관측)
COURTYARD_MARGIN = 0.25  # mm
COVERAGE_MIN = 0.95  # 구리가 묻힌 패드: 구리 영역이 패드 사각형을 덮는 비율의 하한
CONFLICT_TOL = 0.003  # mm, 같은 풋프린트의 인스턴스끼리 크기·여유가 같다고 볼 오차
DRILL_TOL = 0.02  # mm
FLASH_TOL = 0.06  # mm, 표의 패드 중심 주변에서 구리 플래시를 찾는 반경
RECT_RATIO = 0.98  # 마스크 영역의 면적/외곽사각형이 이보다 작으면 사각형이 아닌 윤곽(custom 패드)으로 본다
SIMPLIFY_TOL = 0.003  # mm, 윤곽 점을 줄일 때 허용하는 벗어남
SHAPE_TOL = 0.03  # mm, custom 패드 윤곽과 거버 마스크 영역 윤곽의 허용 어긋남
ANCHOR_SIZE = 0.1  # mm, custom 패드 기준(anchor) 사각형 한 변. 윤곽 안쪽 패드 중심에 둔다

MATCH, MISMATCH, TODO = "일치", "불일치", "확인 필요"
SHAPES = {"R": "rect", "C": "circle", "O": "oval"}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


V = load_module("verify_v1_1", VERIFY)
CS = load_module("check_sch_v1_1", CHECK_SCH)
TOL_POS, TOL_SIZE = V.TOL_POS, V.TOL_SIZE


# --------------------------------------------------------------------------
# 서식
# --------------------------------------------------------------------------
def fnum(x, nd=4):
    s = f"{x:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def natural(pin):
    return (int(pin), pin) if pin.isdigit() else (10**6, pin)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return str(Path(path).resolve().relative_to(ROOT))


# --------------------------------------------------------------------------
# 입력: 거버 층, 드릴, CPL
# --------------------------------------------------------------------------
class Layers:
    """구리·마스크·페이스트 개구와 드릴. side는 "Top" 또는 "Bottom"."""

    EXT = {
        "cu": {"Top": "GTL", "Bottom": "GBL"},
        "mask": {"Top": "GTS", "Bottom": "GBS"},
        "paste": {"Top": "GTP", "Bottom": "GBP"},
    }

    def __init__(self, objects, holes):
        self.objects = objects  # {확장자: parse_gerber 결과}
        self.holes = holes
        self.open = {ext: V.openings_of(obj) for ext, obj in objects.items()}
        self._raster = {}

    @classmethod
    def from_files(cls):
        exts = [e for kind in cls.EXT.values() for e in kind.values()]
        return cls({e: V.load_gerber(e) for e in exts}, V.load_drills())

    def get(self, kind, side):
        return self.open.get(self.EXT[kind][side], [])

    def raster(self, side):
        ext = self.EXT["cu"][side]
        if ext not in self._raster:
            self._raster[ext] = V.rasterise(self.objects[ext], 100)
        return self._raster[ext]


def coverage(raster, rect, g=100):
    """rect=(x0, y0, x1, y1) mm 안의 격자 셀 중 구리로 덮인 비율."""
    x0, y0, x1, y1 = (round(c * V.UNIT) for c in rect)
    i0 = math.ceil((x0 - g / 2) / g)
    i1 = math.floor((x1 - g / 2) / g) + 1
    total = cov = 0
    if i1 <= i0:
        return 0.0
    for j in range(math.ceil((y0 - g / 2) / g), math.floor((y1 - g / 2) / g) + 1):
        total += i1 - i0
        for a, b in raster.get(j, ()):
            lo, hi = max(a, i0), min(b, i1)
            if hi > lo:
                cov += hi - lo
    return cov / total if total else 0.0


def swapped(rot):
    return rot % 180 == 90


def nearest(openings, x, y, tol, want=None, skip_regions=False, used=None):
    """중심이 (x, y)에서 tol 이내인 개구 중 가장 가까운 것. want=(w, h)면 크기도 TOL_SIZE 이내.

    used(집합)를 주면 이미 다른 패드가 쓴 개구는 건너뛰고, 고른 개구를 거기에 넣는다.
    """
    best = None
    for o in openings:
        if skip_regions and o["shape"] == "G":
            continue
        if used is not None and id(o) in used:
            continue
        d = math.hypot(o["x"] - x, o["y"] - y)
        if d > tol:
            continue
        if want and not (abs(o["w"] - want[0]) <= TOL_SIZE and abs(o["h"] - want[1]) <= TOL_SIZE):
            continue
        if best is None or d < best[0]:
            best = (d, o)
    if best and used is not None:
        used.add(id(best[1]))
    return best[1] if best else None


def find_hole(holes, x, y, tol=TOL_POS):
    """도금 드릴 중 중심(슬롯은 양 끝의 중간)이 가장 가까운 것: (지름, |dx|, |dy|, 거리) mm."""
    best = None
    for d, p0, p1 in holes:
        hx, hy = V.mm(p0[0] + p1[0]) / 2, V.mm(p0[1] + p1[1]) / 2
        dist = math.hypot(hx - x, hy - y)
        if dist <= tol and (best is None or dist < best[3]):
            best = (V.mm(d), V.mm(abs(p1[0] - p0[0])), V.mm(abs(p1[1] - p0[1])), dist)
    return best


# --------------------------------------------------------------------------
# 사각형이 아닌 마스크 영역(열쇠구멍 모양 등): 윤곽 다각형 처리
# --------------------------------------------------------------------------
def ring_area(pts):
    """부호 있는 면적(반시계가 +). 점 목록은 닫히지 않은(끝점 반복 없는) 고리."""
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def clean_ring(pts, eps=1e-4):
    """이웃한 같은 점과 닫는 끝점 반복을 없앤 고리."""
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > eps:
            out.append(p)
    while len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def _dp_keep(chain, tol):
    """열린 점 사슬의 Douglas-Peucker. 남길 인덱스 집합(양 끝 포함)."""
    keep = {0, len(chain) - 1}
    stack = [(0, len(chain) - 1)]
    while stack:
        i, j = stack.pop()
        best, k = 0.0, None
        for n in range(i + 1, j):
            d = V.segment_distance(chain[n][0], chain[n][1], chain[i], chain[j])
            if d > best:
                best, k = d, n
        if k is not None and best > tol:
            keep.add(k)
            stack += [(i, k), (k, j)]
    return keep


def simplify_ring(pts, tol):
    """닫힌 고리를 윤곽에서 tol(mm) 넘게 벗어나지 않게 줄인다(원호를 이룬 조각 점이 많다)."""
    n = len(pts)
    if n <= 4:
        return list(pts)
    far = max(range(1, n), key=lambda i: math.hypot(pts[i][0] - pts[0][0], pts[i][1] - pts[0][1]))
    first = pts[: far + 1]
    second = pts[far:] + pts[:1]
    keep1 = _dp_keep(first, tol)
    keep2 = _dp_keep(second, tol)
    out = [first[i] for i in sorted(keep1)]
    out += [second[i] for i in sorted(keep2) if 0 < i < len(second) - 1]
    return out


def _line_intersection(l1, l2):
    """두 직선((점), (단위 방향))의 교점. 거의 평행이면 None."""
    (px, py), (ux, uy) = l1
    (qx, qy), (vx, vy) = l2
    cross = ux * vy - uy * vx
    if abs(cross) < 1e-9:
        return None
    t = ((qx - px) * vy - (qy - py) * vx) / cross
    return px + t * ux, py + t * uy


def offset_ring_inward(pts, d):
    """고리를 안쪽으로 d(mm) 줄인다. 모서리는 각진 채로 둔다(마이터).

    반지름이 d보다 작은 모서리나 d보다 짧은 변은 줄이면 뒤집힌다. 줄인 변의 방향이 원래와
    반대가 되면 그 변을 버리고 이웃한 두 변의 교점으로 잇는다(가장 심하게 뒤집힌 변부터).
    결과가 스스로 교차하면 ValueError.
    """
    sign = 1.0 if ring_area(pts) > 0 else -1.0
    lines = []  # (오프셋한 변 위의 한 점, 단위 방향, 원래 변의 시작점)
    for a, b in zip(pts, pts[1:] + pts[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        ux, uy = dx / ln, dy / ln
        lines.append(((a[0] + d * -sign * uy, a[1] + d * sign * ux), (ux, uy), a))
    while True:
        m = len(lines)
        verts = []
        for k in range(m):
            pt = _line_intersection(lines[k - 1][:2], lines[k][:2])
            verts.append(pt if pt is not None else lines[k][0])
        worst = None
        for k in range(m):
            nx, ny = verts[(k + 1) % m]
            ux, uy = lines[k][1]
            along = (nx - verts[k][0]) * ux + (ny - verts[k][1]) * uy
            if along < 1e-6 and (worst is None or along < worst[0]):
                worst = (along, k)
        if worst is None or m <= 3:
            break
        del lines[worst[1]]
    if not ring_is_simple(verts):
        raise ValueError("안쪽으로 줄인 윤곽이 스스로 교차함")
    return verts


def ring_is_simple(pts):
    """고리의 두 변이 서로 교차하지 않는지(이웃한 변은 끝점만 공유)."""

    def ccw(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    n = len(pts)
    edges = list(zip(pts, pts[1:] + pts[:1]))
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            (a, b), (c, d_) = edges[i], edges[j]
            if ccw(a, b, c) * ccw(a, b, d_) < 0 and ccw(c, d_, a) * ccw(c, d_, b) < 0:
                return False
    return True


def ring_bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def covered_at(raster, x, y, g=100):
    i, j = round(x * V.UNIT / g), round(y * V.UNIT / g)
    return any(a <= i < b for a, b in raster.get(j, ()))


def poly_coverage(raster, ring, step=0.05):
    """고리 안쪽 격자점(간격 step mm) 중 구리로 덮인 비율."""
    x0, y0, x1, y1 = ring_bbox(ring)
    total = cov = 0
    ny, nx = int((y1 - y0) / step), int((x1 - x0) / step)
    for a in range(ny + 1):
        y = y0 + step / 2 + a * step
        for b in range(nx + 1):
            x = x0 + step / 2 + b * step
            if V.point_in_polygon(x, y, ring):
                total += 1
                cov += covered_at(raster, x, y)
    return cov / total if total else 0.0


def ring_distance(x, y, ring):
    return min(V.segment_distance(x, y, a, b) for a, b in zip(ring, ring[1:] + ring[:1]))


def mask_region_ring(o):
    """마스크 영역 개구의 윤곽(mm 고리)과 면적/외곽사각형 비. 사각형에 가깝거나 윤곽이 둘 이상이면 None."""
    if o is None or o["shape"] != "G" or o.get("obj") is None or len(o["obj"][2]) != 1:
        return None
    ring = clean_ring([(V.mm(x), V.mm(y)) for x, y in o["obj"][2][0]])
    ratio = abs(ring_area(ring)) / (o["w"] * o["h"])
    return None if ratio >= RECT_RATIO else (ring, ratio)


def poly_shape_deviation(pad_ring, mask_ring, margin):
    """배치된 custom 패드 윤곽과 거버 마스크 영역 윤곽의 어긋남(mm).

    (a) 패드 꼭짓점은 마스크 영역 안쪽에 있고 경계에서 margin(변) ~ margin×√2(마스크의 안쪽으로 파인
        직각 모서리, 마이터로 줄인 곳) 떨어져 있어야 한다.
    (b) 마스크 꼭짓점은 패드 윤곽에서 margin(변) ~ margin×√2(마스크의 바깥쪽 모서리) 떨어져 있어야 한다.
    범위를 벗어난 만큼의 최댓값을 돌려준다. 안쪽에 있어야 할 꼭짓점이 바깥이면 큰 값.
    마스크 모서리에서는 KiCad가 여유만큼 넓힐 때 모서리가 둥글어져 원본보다 최대 (√2−1)×margin 작아질 수 있다
    (직각 모서리 기준 0.042 mm). 이 오차는 --kicad-cli 단계에서 KiCad가 실제로 낸 마스크 윤곽과 대조한다.
    """
    dev = 0.0
    lo, hi = margin, margin * math.sqrt(2)
    for x, y in pad_ring:
        if not V.point_in_polygon(x, y, mask_ring):
            dev = max(dev, 1.0)
        else:
            dist = ring_distance(x, y, mask_ring)
            dev = max(dev, lo - dist, dist - hi)
    for x, y in mask_ring:
        dist = ring_distance(x, y, pad_ring)
        dev = max(dev, lo - dist, dist - hi)
    return dev


# --------------------------------------------------------------------------
# 패드 측정 (거버 → 풋프린트 로컬 좌표)
# --------------------------------------------------------------------------
def measure_pad(part, pad, table_exp, is_th, layers):
    """한 부품의 한 패드를 거버에서 읽는다. 크기는 보드 좌표 방향 그대로 돌려준다.

    pad = (핀, px, py, w, h)는 verify_v1_1.FOOTPRINTS 한 줄(로컬, Y 위쪽, 마스크 개구 크기).
    table_exp는 이 풋프린트에서 이미 구리를 분리해 낸 패드의 (마스크 − 구리)/2 값 목록.
    """
    pin, px, py, w, h = pad
    side, rot = part["side"], part["rot"]
    other = "Bottom" if side == "Top" else "Top"
    x, y = V.place(part, px, py)
    want = (h, w) if swapped(rot) else (w, h)
    out = {"pin": pin, "x": x, "y": y, "notes": []}

    mask = nearest(layers.get("mask", side), x, y, TOL_POS, want)
    out["mask"] = mask
    if mask is None:
        out["notes"].append("마스크 개구를 찾지 못함")

    # 구리: 마스크 개구 안에 들어가는 플래시 중 중심에 가장 가까운 것
    cands = []
    for o in layers.get("cu", side):
        if o["shape"] == "G":
            continue
        if math.hypot(o["x"] - x, o["y"] - y) <= FLASH_TOL:
            if mask is None or (o["w"] <= mask["w"] + 0.01 and o["h"] <= mask["h"] + 0.01):
                cands.append(o)
    cands.sort(key=lambda o: math.hypot(o["x"] - x, o["y"] - y))
    cu_ext = Layers.EXT["cu"][side]
    if cands:
        cu = cands[0]
        out["cu"] = {"shape": SHAPES[cu["shape"]], "w": cu["w"], "h": cu["h"], "estimated": False}
        out["cu_basis"] = f"구리 플래시 {cu['shape']} ({cu_ext})"
        if len({(c["shape"], round(c["w"], 3), round(c["h"], 3)) for c in cands}) > 1:
            out["notes"].append("구리 플래시 후보가 여러 개(가장 가까운 것 사용)")
    else:
        # 영역·풀에 묻힘 → 마스크 개구에서 여유를 뺀다
        exp = statistics.median(table_exp) if table_exp else DEFAULT_MASK_EXPANSION
        exp_src = "같은 풋프린트 다른 패드의 여유" if table_exp else "이 보드의 기본 여유"
        if mask is None:
            raise ValueError(f"{pin}: 구리도 마스크도 찾지 못함")
        rp = mask_region_ring(mask)
        if rp:
            # 마스크 개구가 사각형이 아닌 영역(예: Q3 탭의 열쇠구멍 모양): 외곽사각형이 아니라 윤곽을 따른다
            ring = simplify_ring(rp[0], SIMPLIFY_TOL)
            inner = offset_ring_inward(ring, exp)
            bx0, by0, bx1, by1 = ring_bbox(inner)
            cov = poly_coverage(layers.raster(side), inner)
            out["cu"] = {"shape": "custom", "w": bx1 - bx0, "h": by1 - by0, "estimated": True, "poly": inner}
            out["cu_basis"] = (
                f"추정: 구리가 {cu_ext}의 영역·풀에 묻혀 분리 불가 → 사각형이 아닌 마스크 영역 윤곽"
                f"(꼭짓점 {len(rp[0])}개, 외곽사각형 면적의 {rp[1]:.0%})을 {fnum(exp)} 안쪽으로 줄인 다각형"
                f"(꼭짓점 {len(inner)}개)을 custom 패드로 사용 ({exp_src}), 구리 영역이 이 다각형의 {cov:.0%}를 덮음"
            )
            out["mask_poly"] = {"vertices": len(rp[0]), "ratio": rp[1], "margin": exp}
        else:
            cw, ch = mask["w"] - 2 * exp, mask["h"] - 2 * exp
            rect = (x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2)
            cov = coverage(layers.raster(side), rect)
            out["cu"] = {"shape": "rect", "w": cw, "h": ch, "estimated": True}
            out["cu_basis"] = (
                f"추정: 구리가 {cu_ext}의 영역·풀에 묻혀 분리 불가 → 마스크 개구 − 2×{fnum(exp)} "
                f"({exp_src}), 구리 영역이 이 사각형의 {cov:.0%}를 덮음"
            )
        out["coverage"] = cov

    cu = out["cu"]
    # 마스크 여유 = 개구와 구리의 차이(두 방향 평균)
    if "mask_poly" in out:
        out["mask_margin"] = out["mask_poly"]["margin"]
        out["mask_spread"] = 0.0
        out["mask_open"] = (mask["w"], mask["h"])
    elif mask:
        mw, mh = (mask["w"] - cu["w"]) / 2, (mask["h"] - cu["h"]) / 2
        out["mask_margin"] = (mw + mh) / 2
        out["mask_spread"] = abs(mw - mh)
        out["mask_open"] = (mask["w"], mask["h"])
    else:
        out["mask_margin"] = DEFAULT_MASK_EXPANSION
        out["mask_spread"] = 0.0

    # 페이스트: 중심이 맞는 개구(주 개구)와, 패드 면적과 겹치지만 중심이 떨어진 개구(추가 개구)를 구분한다.
    # 겹침은 verify의 overlaps()와 같은 기준이다. 중심 거리만 보면 한쪽에 치우친 개구를 놓친다.
    paste = None if is_th else nearest(layers.get("paste", side), x, y, TOL_POS)
    out["paste"] = paste
    box = {"x": x, "y": y, "w": want[0], "h": want[1]}
    extras = [o for o in layers.get("paste", side) if o is not paste and V.overlaps(box, o)]
    out["paste_extra"] = []
    if is_th:
        if extras or nearest(layers.get("paste", side), x, y, TOL_POS):
            out["notes"].append("관통홀 패드인데 페이스트 개구가 있음")
        out["paste_margin"] = None
        out["paste_basis"] = "관통홀: 페이스트 없음"
    else:
        if paste:
            pw, ph = (paste["w"] - cu["w"]) / 2, (paste["h"] - cu["h"]) / 2
            out["paste_margin"] = (pw + ph) / 2
            out["paste_spread"] = abs(pw - ph)
            out["paste_basis"] = f"{Layers.EXT['paste'][side]} {paste['shape']} {fnum(paste['w'])}×{fnum(paste['h'])}"
        else:
            out["paste_margin"] = None
            out["paste_basis"] = f"{Layers.EXT['paste'][side]}에 패드 중심과 맞는 개구 없음"
        for o in sorted(extras, key=lambda o: (round(o["x"] - x, 4), round(o["y"] - y, 4))):
            out["paste_extra"].append({"dx": o["x"] - x, "dy": o["y"] - y, "shape": o["shape"], "w": o["w"], "h": o["h"]})
        if extras:
            desc = ", ".join(
                f"{o['shape']} {fnum(o['w'])}×{fnum(o['h'])} 중심이 패드 중심에서 거버 좌표로 ({round(o['x'] - x, 3) + 0.0:+.3f}, {round(o['y'] - y, 3) + 0.0:+.3f}) mm"
                for o in extras
            )
            out["paste_basis"] += (
                f" + {Layers.EXT['paste'][side]}에 패드와 겹치지만 중심이 떨어진 개구 {len(extras)}개({desc})"
                " → 페이스트 전용 패드로 재현"
            )
        elif not paste:
            out["paste_basis"] += " → 페이스트 없음"

    # 관통홀: 드릴과 반대면 구리
    if is_th:
        hole = find_hole(layers.holes, x, y)
        if hole is None:
            raise ValueError(f"{pin}: 도금 드릴을 찾지 못함")
        d, dx, dy, dist = hole
        out["drill"] = (d, dx, dy)
        oc = nearest(layers.get("cu", other), x, y, FLASH_TOL, skip_regions=True)
        if oc is None:
            out["notes"].append(f"반대면({Layers.EXT['cu'][other]})에 구리 플래시 없음")
            out["cu_other"] = None
        else:
            out["cu_other"] = (SHAPES[oc["shape"]], oc["w"], oc["h"])
            if (
                oc["shape"] != {"rect": "R", "circle": "C", "oval": "O"}[cu["shape"]]
                or abs(oc["w"] - cu["w"]) > CONFLICT_TOL
                or abs(oc["h"] - cu["h"]) > CONFLICT_TOL
            ):
                out["notes"].append(
                    f"반대면 구리 {oc['shape']} {fnum(oc['w'])}×{fnum(oc['h'])}가 부품면과 다름(부품면 크기 사용)"
                )
    return out


def to_local(part, m, pad):
    """측정값(보드 방향)을 풋프린트 로컬(KiCad Y 아래쪽, 0° 방향)로."""
    _, px, py, _, _ = pad
    sw = swapped(part["rot"])
    cu = m["cu"]
    w, h = (cu["h"], cu["w"]) if sw else (cu["w"], cu["h"])
    local = {
        "pin": m["pin"],
        "x": px,
        "y": -py + 0.0,
        "shape": cu["shape"],
        "w": w,
        "h": h,
        "estimated": cu["estimated"],
        "mask_margin": m["mask_margin"],
        "paste_margin": m["paste_margin"],
        "drill": None,
        "poly": None,
    }
    # 페이스트 전용 개구: 보드 방향 오프셋을 풋프린트 로컬(0°, KiCad Y 아래쪽) 위치로 되돌린다.
    ox, oy = V.place(part, 0.0, 0.0)
    ex = tuple(a - b for a, b in zip(V.place(part, 1.0, 0.0), (ox, oy)))
    ey = tuple(a - b for a, b in zip(V.place(part, 0.0, 1.0), (ox, oy)))
    if cu.get("poly"):
        # custom 패드 윤곽: 보드 좌표 점을 패드 중심 기준 로컬(KiCad Y 아래쪽) 상대 좌표로
        pts = []
        for wx, wy in cu["poly"]:
            dx, dy = wx - m["x"], wy - m["y"]
            pts.append((round(dx * ex[0] + dy * ex[1], 4) + 0.0, round(-(dx * ey[0] + dy * ey[1]), 4) + 0.0))
        bx0, by0, bx1, by1 = ring_bbox(pts)
        local.update(poly=pts, w=bx1 - bx0, h=by1 - by0)
    extras = []
    for e in m.get("paste_extra", []):
        lx = e["dx"] * ex[0] + e["dy"] * ex[1]
        ly = e["dx"] * ey[0] + e["dy"] * ey[1]
        ew, eh = (e["h"], e["w"]) if sw else (e["w"], e["h"])
        extras.append(
            {"shape": SHAPES.get(e["shape"], "rect"), "x": px + lx, "y": -(py + ly) + 0.0, "w": ew, "h": eh}
        )
    local["paste_extra"] = extras
    if "drill" in m:
        d, dx, dy = m["drill"]
        ex, ey = d + dx, d + dy
        if sw:
            ex, ey = ey, ex
        local["drill"] = ("round", d) if dx < 1e-6 and dy < 1e-6 else ("oval", ex, ey)
    return local


def same_value(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, tuple):
        return len(a) == len(b) and a[0] == b[0] and all(abs(x - y) <= DRILL_TOL for x, y in zip(a[1:], b[1:]))
    if isinstance(a, str):
        return a == b
    return abs(a - b) <= CONFLICT_TOL


def same_poly(a, b):
    if a is None or b is None:
        return a is b
    return len(a) == len(b) and all(abs(p[0] - q_[0]) <= CONFLICT_TOL and abs(p[1] - q_[1]) <= CONFLICT_TOL for p, q_ in zip(a, b))


def same_extras(a, b):
    key = lambda e: (round(e["x"], 3), round(e["y"], 3))
    a, b = sorted(a, key=key), sorted(b, key=key)
    return len(a) == len(b) and all(
        x["shape"] == y["shape"] and all(abs(x[k] - y[k]) <= CONFLICT_TOL for k in ("x", "y", "w", "h"))
        for x, y in zip(a, b)
    )


def aggregate(fp, observations):
    """한 풋프린트의 모든 인스턴스를 패드별로 합친다. 서로 다르면 conflicts에 남긴다."""
    pads, conflicts = [], []
    npads = len(observations[0][2])
    for i in range(npads):
        first = observations[0][2][i]
        merged = dict(first)
        merged["basis"] = observations[0][3][i]
        merged["notes"] = list(observations[0][4][i])
        merged["n"] = len(observations)
        for ref, _part, locs, _b, _n in observations[1:]:
            for key in ("shape", "w", "h", "mask_margin", "paste_margin", "drill"):
                if not same_value(first[key], locs[i][key]):
                    conflicts.append((fp, first["pin"], ref, key, first[key], locs[i][key]))
            if not same_poly(first["poly"], locs[i]["poly"]):
                conflicts.append((fp, first["pin"], ref, "poly", first["poly"], locs[i]["poly"]))
            if not same_extras(first["paste_extra"], locs[i]["paste_extra"]):
                conflicts.append((fp, first["pin"], ref, "paste_extra", first["paste_extra"], locs[i]["paste_extra"]))
        pads.append(merged)
    return pads, conflicts


def measure_footprint(fp, parts, layers):
    """parts: [(ref, part)] 같은 풋프린트 이름을 쓰는 모든 부품."""
    table = V.FOOTPRINTS[fp]
    is_th = fp in V.THROUGH_HOLE
    observations = []
    for ref, part in sorted(parts, key=lambda rp: V.natural_key(rp[0])):
        # 같은 풋프린트의 다른 패드에서 구한 마스크 여유(구리가 묻힌 패드의 추정에 쓴다)
        first_pass = []
        for pad in table:
            try:
                m = measure_pad(part, pad, [], is_th, layers)
            except ValueError:
                m = None
            first_pass.append(m)
        exps = [
            (m["mask"]["w"] - m["cu"]["w"]) / 2
            for m in first_pass
            if m and m["mask"] and not m["cu"]["estimated"]
        ]
        measured = [measure_pad(part, pad, exps, is_th, layers) for pad in table]
        locs = [to_local(part, m, pad) for m, pad in zip(measured, table)]
        basis = [m["cu_basis"] for m in measured]
        notes = []
        for m in measured:
            n = list(m["notes"])
            if m["mask_spread"] > 0.01:
                n.append(f"마스크 여유가 방향별로 다름(차 {fnum(m['mask_spread'])}): 평균 사용")
            if m.get("paste_spread", 0) > 0.01:
                n.append(f"페이스트 여유가 방향별로 다름(차 {fnum(m['paste_spread'])}): 평균 사용")
            notes.append(n)
        for m, loc, nn in zip(measured, locs, notes):
            loc["measure"] = m
        observations.append((ref, part, locs, basis, notes))
    pads, conflicts = aggregate(fp, observations)
    # 근거 문구는 첫 인스턴스 기준이라, 다른 인스턴스의 보조 정보를 한 곳에 모은다
    for i, p in enumerate(pads):
        m0 = observations[0][2][i]["measure"]
        p["paste_basis"] = m0["paste_basis"]
        p["mask_basis"] = (
            f"{Layers.EXT['mask'][observations[0][1]['side']]} {m0['mask']['shape']} "
            f"{fnum(m0['mask']['w'])}×{fnum(m0['mask']['h'])}"
            if m0["mask"]
            else "마스크 개구 없음"
        )
        if m0.get("mask_poly"):
            mp = m0["mask_poly"]
            p["mask_basis"] += f" (사각형 아님: 꼭짓점 {mp['vertices']}개, 외곽사각형 면적의 {mp['ratio']:.0%}, 윤곽을 따름)"
        p["coverage"] = m0.get("coverage")
        p["cu_other"] = m0.get("cu_other")
    return pads, conflicts, [o[0] for o in observations]


# --------------------------------------------------------------------------
# .kicad_mod 출력
# --------------------------------------------------------------------------
def pad_extent(pads):
    """패드 바깥 사각형. custom 패드는 윤곽 점의 범위를 쓴다."""
    boxes = []
    for p in pads:
        if p.get("poly"):
            bx0, by0, bx1, by1 = ring_bbox(p["poly"])
            boxes.append((p["x"] + bx0, p["y"] + by0, p["x"] + bx1, p["y"] + by1))
        else:
            boxes.append((p["x"] - p["w"] / 2, p["y"] - p["h"] / 2, p["x"] + p["w"] / 2, p["y"] + p["h"] / 2))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def sort_pads(pads):
    return sorted(pads, key=lambda p: (natural(p["pin"]), round(p["y"], 4), round(p["x"], 4)))


def emit_footprint(spec):
    """spec = {name, descr, tags, th, pads:[...]} → .kicad_mod 텍스트."""
    pads = sort_pads(spec["pads"])
    x0, y0, x1, y1 = pad_extent(pads)
    cx0, cy0, cx1, cy1 = (x0 - COURTYARD_MARGIN, y0 - COURTYARD_MARGIN, x1 + COURTYARD_MARGIN, y1 + COURTYARD_MARGIN)
    dup = len({p["pin"] for p in pads}) != len(pads)
    effects = "\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n"
    lines = [
        f"(footprint {q(spec['name'])}\n",
        f"\t(version {KICAD_MOD_VERSION})\n",
        f"\t(generator {q(GENERATOR)})\n",
        '\t(layer "F.Cu")\n',
        f"\t(descr {q(spec['descr'])})\n",
        f"\t(tags {q(spec['tags'])})\n",
        f'\t(property "Reference" "REF**"\n\t\t(at 0 {fnum(cy0 - 1.0)} 0)\n\t\t(layer "F.SilkS")\n{effects}\t)\n',
        f'\t(property "Value" {q(spec["name"])}\n\t\t(at 0 {fnum(cy1 + 1.0)} 0)\n\t\t(layer "F.Fab")\n{effects}\t)\n',
        f"\t(attr {'through_hole' if spec['th'] else 'smd'})\n",
        f"\t(duplicate_pad_numbers_are_jumpers {'yes' if dup else 'no'})\n",
        f"\t(fp_rect\n\t\t(start {fnum(cx0)} {fnum(cy0)})\n\t\t(end {fnum(cx1)} {fnum(cy1)})\n"
        '\t\t(stroke\n\t\t\t(width 0.05)\n\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n\t\t(layer "F.CrtYd")\n\t)\n',
    ]
    for p in pads:
        if p["drill"]:
            kind = "thru_hole"
            layers = '"*.Cu" "*.Mask"'
        else:
            kind = "smd"
            layers = '"F.Cu" "F.Mask"' + (' "F.Paste"' if p["paste_margin"] is not None else "")
        custom = bool(p.get("poly"))
        size = (ANCHOR_SIZE, ANCHOR_SIZE) if custom else (p["w"], p["h"])
        s = (
            f"\t(pad {q(p['pin'])} {kind} {p['shape']}\n"
            f"\t\t(at {fnum(p['x'])} {fnum(p['y'])})\n"
            f"\t\t(size {fnum(size[0])} {fnum(size[1])})\n"
        )
        if p["drill"]:
            d = p["drill"]
            s += f"\t\t(drill {fnum(d[1])})\n" if d[0] == "round" else f"\t\t(drill oval {fnum(d[1])} {fnum(d[2])})\n"
        s += f"\t\t(layers {layers})\n"
        s += f"\t\t(solder_mask_margin {fnum(p['mask_margin'])})\n"
        if p["paste_margin"] is not None:
            s += f"\t\t(solder_paste_margin {fnum(p['paste_margin'])})\n"
        if p["drill"]:
            s += "\t\t(remove_unused_layers no)\n"
        if custom:
            # 구리 윤곽은 기준(anchor) 위에 얹은 다각형(패드 중심 기준 상대 좌표). 마스크는 여유값이 윤곽을 바깥으로 넓힌다.
            s += "\t\t(options\n\t\t\t(clearance outline)\n\t\t\t(anchor rect)\n\t\t)\n"
            s += "\t\t(primitives\n\t\t\t(gr_poly\n\t\t\t\t(pts\n"
            s += "".join(f"\t\t\t\t\t(xy {fnum(a)} {fnum(b)})\n" for a, b in p["poly"])
            s += "\t\t\t\t)\n\t\t\t\t(width 0)\n\t\t\t\t(fill yes)\n\t\t\t)\n\t\t)\n"
        s += "\t)\n"
        lines.append(s)
    # 페이스트 전용 개구: 구리·마스크 없이 페이스트 층에만 있는 번호 없는 패드
    for p in pads:
        for e in sorted(p.get("paste_extra", []), key=lambda e: (round(e["y"], 4), round(e["x"], 4))):
            lines.append(
                f'\t(pad "" smd {e["shape"]}\n'
                f"\t\t(at {fnum(e['x'])} {fnum(e['y'])})\n"
                f"\t\t(size {fnum(e['w'])} {fnum(e['h'])})\n"
                '\t\t(layers "F.Paste")\n'
                "\t\t(solder_paste_margin 0)\n"
                "\t)\n"
            )
    lines.append("\t(embedded_fonts no)\n)\n")
    return "".join(lines)


def parse_footprint(text):
    """.kicad_mod 텍스트를 읽어 패드 목록을 돌려준다(점검은 이 결과로 한다)."""
    root = CS.parse_sexp(text)
    if root[0] != "footprint":
        raise CS.SexpError("not a footprint")
    pads, paste_only = [], []
    for pad in CS.kids(root, "pad"):
        at = CS.kid(pad, "at")
        size = CS.kid(pad, "size")
        drill = CS.kid(pad, "drill")
        d = None
        if drill:
            d = ("oval", float(drill[2]), float(drill[3])) if drill[1] == "oval" else ("round", float(drill[1]))
        smm = CS.kid(pad, "solder_mask_margin")
        spm = CS.kid(pad, "solder_paste_margin")
        poly = None
        if pad[3] == "custom":
            prims = CS.kid(pad, "primitives")
            gp = CS.kid(prims, "gr_poly")
            poly = [(float(xy[1]), float(xy[2])) for xy in CS.kids(CS.kid(gp, "pts"), "xy")]
        w_, h_ = float(size[1]), float(size[2])
        if poly:
            bx0, by0, bx1, by1 = ring_bbox(poly)
            w_, h_ = bx1 - bx0, by1 - by0
        (paste_only if pad[1] == "" else pads).append(
            {
                "pin": pad[1],
                "type": pad[2],
                "shape": pad[3],
                "x": float(at[1]),
                "y": float(at[2]),
                "w": w_,
                "h": h_,
                "poly": poly,
                "drill": d,
                "layers": list(CS.kid(pad, "layers")[1:]),
                "mask_margin": float(smm[1]) if smm else 0.0,
                "paste_margin": float(spm[1]) if spm else None,
            }
        )
    return {
        "name": root[1],
        "attr": CS.kid(root, "attr")[1],
        "descr": CS.kid(root, "descr")[1],
        "pads": pads,
        "paste_only": paste_only,
    }


# --------------------------------------------------------------------------
# CPL → KiCad 배치 규칙과 점검
# --------------------------------------------------------------------------
_CS = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}


def kicad_place(part, lx, ly):
    """풋프린트 로컬 점(KiCad, Y 아래쪽)을 CPL 행대로 놓았을 때의 거버 좌표 (x, y) mm.

    규칙(문서 3절): 풋프린트 `(at X -Y A)`, X·Y는 CPL 중심(mm), A는 CPL 회전.
    - Top: 패드 그대로, 방향 A.
    - Bottom: KiCad "뒤집기"(패드 (x, y) → (x, −y), 층 F↔B)를 하고 방향을 (A + 180) mod 360.
      물리적으로는 로컬 x를 뒤집은 뒤 A만큼 위에서 보아 반시계로 돌린 것과 같다.
    KiCad는 Y가 아래쪽이므로 마지막에 y를 다시 뒤집어 거버(Y 위쪽) 좌표로 돌려준다.
    """
    X, Yk = V.mm(part["x"]), -V.mm(part["y"])
    if part["side"] == "Bottom":
        ly = -ly
        a = (part["rot"] + 180) % 360
    else:
        a = part["rot"]
    c, s = _CS[a]
    kx = X + lx * c + ly * s
    ky = Yk + (-lx * s + ly * c)
    return kx, -ky


def placed_angle(part):
    return (part["rot"] + 180) % 360 if part["side"] == "Bottom" else part["rot"]


def check_part(ref, part, fp, layers):
    """풋프린트 모델(fp)을 CPL 행대로 놓고 거버와 맞대 본다."""
    side = part["side"]
    other = "Bottom" if side == "Top" else "Top"
    sw = swapped(placed_angle(part))
    used = {k: set() for k in ("cu", "mask", "paste", "other", "hole")}  # 개구 하나는 패드 하나만 쓴다
    res = {"ref": ref, "n": len(fp["pads"]), "cu": 0, "mask": 0, "paste": 0, "paste_only": 0, "drill": 0, "th": 0, "other": 0,
           "pos": 0.0, "size": 0.0, "problems": [], "region_cu": 0, "poly": 0, "poly_n": 0, "poly_dev": 0.0}
    boxes, no_paste = [], []
    for p in fp["pads"]:
        x, y = kicad_place(part, p["x"], p["y"])
        w, h = (p["h"], p["w"]) if sw else (p["w"], p["h"])
        th = p["drill"] is not None
        tag = f"패드 {p['pin']}"
        if p.get("poly"):
            # custom 패드: 윤곽을 배치해 구리 영역·마스크 영역 윤곽과 대조한다
            ring = [kicad_place(part, p["x"] + a, p["y"] + b) for a, b in p["poly"]]
            bx0, by0, bx1, by1 = ring_bbox(ring)
            boxes.append({"x": (bx0 + bx1) / 2, "y": (by0 + by1) / 2, "w": bx1 - bx0, "h": by1 - by0})
            res["poly_n"] += 1
            cov = poly_coverage(layers.raster(side), ring)
            if cov >= COVERAGE_MIN:
                res["cu"] += 1
                res["region_cu"] += 1
            else:
                res["problems"].append(f"{tag}: {Layers.EXT['cu'][side]} 구리 영역이 custom 윤곽의 {cov:.0%}만 덮음")
            m = p["mask_margin"]
            best = None
            for o in layers.get("mask", side):
                if id(o) in used["mask"] or math.hypot(o["x"] - x, o["y"] - y) > TOL_POS:
                    continue
                mr = mask_region_ring(o)
                if mr is None:
                    continue
                dev = poly_shape_deviation(ring, mr[0], m)
                if best is None or dev < best[0]:
                    best = (dev, o)
            if best is None:
                res["problems"].append(f"{tag}: {Layers.EXT['mask'][side]}에 사각형이 아닌 마스크 영역 개구가 ({x:.3f}, {y:.3f}) 근처에 없음")
            elif best[0] > SHAPE_TOL:
                res["problems"].append(f"{tag}: custom 윤곽과 마스크 영역 윤곽이 {best[0]:.3f} mm 어긋남(허용 {SHAPE_TOL})")
            else:
                used["mask"].add(id(best[1]))
                res["mask"] += 1
                res["poly"] += 1
                res["poly_dev"] = max(res["poly_dev"], best[0])
            no_paste.append((tag, boxes[-1]))
            continue
        boxes.append({"x": x, "y": y, "w": w, "h": h})
        # 구리
        cu = None
        for o in layers.get("cu", side):
            if o["shape"] == "G" or SHAPES.get(o["shape"]) != p["shape"]:
                continue
            if id(o) in used["cu"]:
                continue
            if math.hypot(o["x"] - x, o["y"] - y) <= TOL_POS and abs(o["w"] - w) <= TOL_SIZE and abs(o["h"] - h) <= TOL_SIZE:
                if cu is None or math.hypot(o["x"] - x, o["y"] - y) < math.hypot(cu["x"] - x, cu["y"] - y):
                    cu = o
        if cu:
            used["cu"].add(id(cu))
            res["cu"] += 1
            res["pos"] = max(res["pos"], math.hypot(cu["x"] - x, cu["y"] - y))
            res["size"] = max(res["size"], abs(cu["w"] - w), abs(cu["h"] - h))
        elif fp.get("estimated", {}).get(p["pin"]) is not None and (
            coverage(layers.raster(side), (x - w / 2, y - h / 2, x + w / 2, y + h / 2)) >= COVERAGE_MIN
        ):
            res["cu"] += 1
            res["region_cu"] += 1
        else:
            res["problems"].append(f"{tag}: {Layers.EXT['cu'][side]}에 구리 {p['shape']} {fnum(w)}×{fnum(h)}가 ({x:.3f}, {y:.3f}) 근처에 없음")
        # 마스크
        m = p["mask_margin"]
        mo = nearest(layers.get("mask", side), x, y, TOL_POS, (w + 2 * m, h + 2 * m), used=used["mask"])
        if mo:
            res["mask"] += 1
        else:
            res["problems"].append(f"{tag}: {Layers.EXT['mask'][side]}에 마스크 개구 {fnum(w + 2 * m)}×{fnum(h + 2 * m)}가 없음")
        # 페이스트: 층이 있는 패드는 바로 대조하고, 층이 없는 패드는 아래에서 겹치는 개구가 없는지 본다
        pm = p["paste_margin"]
        has_layer = any("Paste" in l for l in p["layers"])
        if has_layer:
            po = nearest(layers.get("paste", side), x, y, TOL_POS, used=used["paste"])
            if po and abs(po["w"] - (w + 2 * pm)) <= TOL_SIZE and abs(po["h"] - (h + 2 * pm)) <= TOL_SIZE:
                res["paste"] += 1
            else:
                res["problems"].append(f"{tag}: {Layers.EXT['paste'][side]}에 페이스트 개구 {fnum(w + 2 * pm)}×{fnum(h + 2 * pm)}가 없음")
        else:
            no_paste.append((tag, {"x": x, "y": y, "w": w, "h": h}))
        # 관통홀
        if th:
            res["th"] += 1
            hole = find_hole(layers.holes, x, y)
            d = p["drill"]
            ew, eh = (d[1], d[1]) if d[0] == "round" else ((d[2], d[1]) if sw else (d[1], d[2]))
            if hole and abs(hole[0] + hole[1] - ew) <= DRILL_TOL and abs(hole[0] + hole[2] - eh) <= DRILL_TOL:
                res["drill"] += 1
            else:
                res["problems"].append(f"{tag}: 도금 드릴 {fnum(ew)}×{fnum(eh)}가 없음")
            oc = nearest(layers.get("cu", other), x, y, TOL_POS, (w, h), skip_regions=True, used=used["other"])
            if oc:
                res["other"] += 1
            else:
                res["problems"].append(f"{tag}: 반대면({Layers.EXT['cu'][other]}) 구리가 없음")
    # 페이스트 전용 패드(번호 없음): 같은 위치·크기의 개구가 있어야 한다
    paste_ext = Layers.EXT["paste"][side]
    for e in fp.get("paste_only", []):
        ex, ey = kicad_place(part, e["x"], e["y"])
        ew, eh = (e["h"], e["w"]) if sw else (e["w"], e["h"])
        if nearest(layers.get("paste", side), ex, ey, TOL_POS, (ew, eh), used=used["paste"]):
            res["paste_only"] += 1
        else:
            res["problems"].append(f"페이스트 전용 패드: {paste_ext}에 개구 {fnum(ew)}×{fnum(eh)}가 ({ex:.3f}, {ey:.3f}) 근처에 없음")
    # 어떤 패드의 개구로도 대응되지 않았는데 패드 면적과 겹치는 페이스트 개구는 불일치
    stray = {}
    for o in layers.get("paste", side):
        if id(o) in used["paste"]:
            continue
        for box in boxes:
            if V.overlaps(box, o):
                stray[id(o)] = o
    for o in stray.values():
        res["problems"].append(
            f"{paste_ext}의 개구 {o['shape']} {fnum(o['w'])}×{fnum(o['h'])} ({o['x']:.3f}, {o['y']:.3f})가 "
            "패드와 겹치는데 풋프린트의 어느 페이스트 개구와도 대응하지 않음"
        )
    for tag, box in no_paste:
        if not any(V.overlaps(box, o) for o in stray.values()):
            res["paste"] += 1
    return res


def verdict(res, weak):
    if res["problems"]:
        return MISMATCH
    return TODO if weak else MATCH


# --------------------------------------------------------------------------
# 회로도 입력과 라이브러리 구성
# --------------------------------------------------------------------------
def schematic_footprints():
    model = CS.read_kicad(KICAD_SCH.read_text(encoding="utf-8"))
    parts = {}
    for ref, p in model["parts"].items():
        lib, _, name = p["footprint"].partition(":")
        if lib != NICK:
            raise SystemExit(f"{ref}: Footprint 필드 {p['footprint']!r}의 라이브러리 이름이 {NICK}가 아님")
        parts[ref] = {"name": name, "pins": set(p["pins"])}
    return parts


def descr_for(fp, refs, is_weak, pads):
    base = (
        f"ArduinoUnoQV1.1 V1.1 확장보드 원본 거버에서 재구성한 풋프린트 {fp}. "
        f"원점=CPL 중심, 0°=CPL 회전 0. 구리는 .GTL/.GBL, 마스크·페이스트는 패드별 여유값. "
        f"실크 도면은 복사하지 않음. 부품 {len(refs)}개({' '.join(refs)})."
    )
    if any(p["estimated"] for p in pads):
        base += " 일부 패드 구리 크기는 마스크 개구에서 추정(근거는 footprint_check_report.txt)."
    for p in pads:
        if p.get("poly"):
            base += f" 패드 {p['pin']}은 사각형이 아닌 마스크 영역 윤곽을 따르는 custom 패드."
    if is_weak:
        base += f" 핀 번호 대응 {TODO}: {V.PIN_BASIS[fp]}"
    return base


def build_library(layers, cpl, sch_parts):
    """풋프린트 25종을 만든다. {이름: spec}, 충돌 목록, 인스턴스 참조 목록을 돌려준다."""
    by_fp = {}
    for ref, part in cpl.items():
        by_fp.setdefault(part["footprint"], []).append((ref, part))
    specs, conflicts, instances, measured = {}, [], {}, {}
    for fp in sorted(by_fp):
        pads, conf, refs = measure_footprint(fp, by_fp[fp], layers)
        conflicts += conf
        instances[fp] = refs
        measured[fp] = pads
        is_weak = fp in V.WEAK_FOOTPRINTS
        specs[fp] = {
            "name": fp,
            "descr": descr_for(fp, refs, is_weak, pads),
            "tags": f"ArduinoUnoQV1.1 import {TODO if is_weak else ''}".strip(),
            "th": fp in V.THROUGH_HOLE,
            "pads": [
                {k: p[k] for k in ("pin", "x", "y", "shape", "w", "h", "mask_margin", "paste_margin", "drill", "paste_extra", "poly")}
                for p in pads
            ],
        }
    # 회로도의 핀 번호 집합과 비교
    for ref, sp in sorted(sch_parts.items(), key=lambda kv: V.natural_key(kv[0])):
        pins = {p["pin"] for p in specs[sp["name"]]["pads"]}
        if pins != sp["pins"]:
            raise SystemExit(f"{ref}: 풋프린트 {sp['name']}의 패드 번호 {sorted(pins)}가 회로도 핀 {sorted(sp['pins'])}와 다름")
    return specs, conflicts, instances, measured


def lib_table_text():
    return (
        "(fp_lib_table\n"
        "  (version 7)\n"
        f'  (lib (name "{NICK}")(type "KiCad")(uri "${{KIPRJMOD}}/{NICK}.pretty")(options "")'
        '(descr "ArduinoUnoQV1.1 V1.1 expansion board footprints rebuilt from the published Gerbers by '
        'make_footprints_v1_1.py"))\n'
        ")\n"
    )


# --------------------------------------------------------------------------
# 보고서
# --------------------------------------------------------------------------
def nonpolar_swapped():
    text = VERIFY_REPORT.read_text(encoding="utf-8")
    m = re.search(r"무극성 부품 중 표의 1·2번을 바꿔 놓고 비교한 것: (.*)", text)
    return m.group(1).split() if m else []


def input_files():
    gerber = [V.SRC_GERBER / f"{V.PREFIX}.{e}" for e in ("GTL", "GBL", "GTS", "GBS", "GTP", "GBP")]
    drills = [V.SRC_GERBER / f"{V.PREFIX}-{n}-Plated.TXT" for n in ("RoundHoles", "SlotHoles")]
    return gerber + drills + [V.SRC_CPL, KICAD_SCH, VERIFY, VERIFY_REPORT]


def pad_line(p):
    drill = "-"
    if p["drill"]:
        d = p["drill"]
        drill = f"ø{fnum(d[1])}" if d[0] == "round" else f"슬롯 {fnum(d[1])}×{fnum(d[2])}"
    paste = "없음" if p["paste_margin"] is None else f"{p['paste_margin']:+.4f}"
    return (
        f"  {p['pin']:<3} {p['x']:>8.3f} {p['y']:>8.3f}  {p['shape']:<6} {fnum(p['w']):>6}×{fnum(p['h']):<6} "
        f"{p['mask_margin']:+.4f}  {paste:<8} {drill:<14}"
    )


def build_report(specs, conflicts, instances, measured, results, cpl, sch_parts):
    out = []
    w = out.append
    w("확장보드 V1.1 KiCad 풋프린트 점검 보고서 (이슈 #29)")
    w("=" * 60)
    w("make_footprints_v1_1.py가 만든다. 손으로 고치지 않는다. 같은 입력이면 같은 내용이 나온다.")
    w("")
    w("입력 파일 SHA-256")
    for path in input_files():
        w(f"  {sha256(path)}  {rel(path)}")
    w("")
    weak = V.WEAK_FOOTPRINTS
    n_match = sum(1 for r in results if verdict(r, cpl[r["ref"]]["footprint"] in weak) == MATCH)
    n_bad = sum(1 for r in results if r["problems"])
    n_todo = sum(1 for r in results if not r["problems"] and cpl[r["ref"]]["footprint"] in weak)
    pads_total = sum(r["n"] for r in results)
    est = sum(1 for fp in measured for p in measured[fp] if p["estimated"])
    w("요약")
    w(f"  풋프린트 {len(specs)}종, 부품 {len(results)}개, 패드 {pads_total}개 (부품 기준 합계)")
    w(f"  부품 판정: {MATCH} {n_match}, {MISMATCH} {n_bad}, {TODO} {n_todo}")
    w(f"  패드 구리 위치·크기 일치 {sum(r['cu'] for r in results)}/{pads_total}"
      f" (그중 구리가 묻혀 영역 덮임으로 확인한 것 {sum(r['region_cu'] for r in results)})")
    w(f"  패드 마스크 개구 일치 {sum(r['mask'] for r in results)}/{pads_total}")
    w(f"  패드 페이스트 일치 {sum(r['paste'] for r in results)}/{pads_total}")
    extra_fp = {fp: sum(len(p["paste_extra"]) for p in measured[fp]) for fp in measured}
    extra_total = sum(extra_fp[cpl[r["ref"]]["footprint"]] for r in results)
    w(f"  페이스트 전용 패드(번호 없음, 패드 중심과 떨어진 원본 개구) 일치 {sum(r['paste_only'] for r in results)}/{extra_total}"
      f" (풋프린트 기준 {sum(extra_fp.values())}개)")
    th_total = sum(r["th"] for r in results)
    w(f"  관통홀 패드 드릴 일치 {sum(r['drill'] for r in results)}/{th_total}, 반대면 구리 {sum(r['other'] for r in results)}/{th_total}")
    w(f"  구리 크기를 추정한 풋프린트 패드(마스크 − 여유): {est}개 (풋프린트 기준)")
    poly_fp = sum(1 for fp in measured for p in measured[fp] if p["poly"])
    poly_total = sum(r["poly_n"] for r in results)
    w(f"  사각형이 아닌 마스크 영역 윤곽을 따르는 custom 패드 윤곽 일치 {sum(r['poly'] for r in results)}/{poly_total}"
      f" (풋프린트 기준 {poly_fp}개), 윤곽이 허용 범위를 벗어난 양의 최댓값 {max([r['poly_dev'] for r in results] + [0.0]):.3f} mm (허용 {SHAPE_TOL})")
    w(f"  인스턴스 간 불일치: {len(conflicts)}건")
    w(f"  최대 구리 위치 오차 {max(r['pos'] for r in results):.3f} mm (허용 {TOL_POS}), "
      f"최대 구리 크기 오차 {max(r['size'] for r in results):.3f} mm (허용 {TOL_SIZE})")
    w(f"  {MISMATCH} 0건이 아니면 아래 '불일치' 절에 사유가 있다: {'없음' if n_bad == 0 else str(n_bad) + '건'}")
    w("")
    w("판정 기준")
    w("  배치 규칙: 풋프린트 (at X -Y A) = CPL 중심 X, 거버 Y를 뒤집은 값, CPL 회전 A. Bottom은 뒤집기 + 방향 A+180.")
    w(f"  구리: 부품이 놓인 면의 구리 층에 같은 모양·크기(±{TOL_SIZE})의 플래시가 중심 ±{TOL_POS} mm 안에 있다.")
    w("  구리가 풀에 묻힌 패드는 같은 위치의 구리 영역이 추정한 사각형의 95% 이상을 덮는다.")
    w(f"  마스크·페이스트: 구리 크기 + 2×여유와 같은 크기(±{TOL_SIZE})의 개구가 ±{TOL_POS} mm 안에 있다.")
    w("  페이스트 층 개구가 패드 면적과 겹치는데(verify의 overlaps와 같은 기준) 풋프린트의 어떤 페이스트 개구와도 대응하지 않으면 불일치.")
    w("  패드 중심과 떨어진 개구는 번호 없는 페이스트 전용 패드(F.Paste만)로 재현하고, 그 위치·크기도 거버와 대조한다.")
    w("  관통홀: 도금 드릴(지름·슬롯 길이 ±0.02 mm)과 반대면 구리 플래시가 있다.")
    w("  custom 패드(마스크 개구가 사각형이 아닌 영역): 배치한 구리 윤곽의 꼭짓점이 모두 거버 마스크 영역 안쪽에 있고, 경계에서 여유(변)~여유×√2(직각 모서리)")
    w(f"    떨어져 있으며, 마스크 영역의 꼭짓점도 윤곽에서 그 범위 안에 있다(범위 밖으로 벗어나는 양의 허용치 {SHAPE_TOL} mm). 구리 영역은 윤곽 안쪽 격자점의 95% 이상을 덮는다.")
    w(f"  {TODO}: 기하는 맞지만 핀 번호 대응 근거가 약한 풋프린트(CN2, Q3).")
    w("")
    w("풋프린트별 패드 표 (로컬 좌표 mm, KiCad Y 아래쪽, 0° = CPL 회전 0)")
    for fp in sorted(specs):
        refs = instances[fp]
        basis = "무극성(1·2번 순서 구분 없음)" if fp in V.NONPOLAR else V.PIN_BASIS[fp]
        flag = f"  [{TODO}]" if fp in weak else ""
        w("")
        w(f"[{fp}] 부품 {len(refs)}개: {' '.join(refs)}{flag}")
        w(f"  속성 {'through_hole' if specs[fp]['th'] else 'smd'}, 핀 번호 근거: {basis}")
        w("  핀      x        y   형상        구리 w×h     마스크여유 페이스트여유 드릴")
        for p, sp in zip(sort_pads(measured[fp]), sort_pads(specs[fp]["pads"])):
            w(pad_line(p))
            w(f"        구리: {p['basis']}")
            w(f"        마스크: {p['mask_basis']} / 페이스트: {p['paste_basis']}")
            if p["poly"]:
                w(f"        custom 패드: 기준 사각형 {fnum(ANCHOR_SIZE)}×{fnum(ANCHOR_SIZE)} + gr_poly 윤곽 꼭짓점 {len(p['poly'])}개"
                  f" (패드 중심 기준 상대 좌표), 마스크 여유 {p['mask_margin']:+.4f}가 윤곽을 바깥으로 넓혀 원본 마스크 영역을 만든다")
            for e in p["paste_extra"]:
                w(f"        페이스트 전용 패드(번호 없음, F.Paste만): {e['shape']} {fnum(e['w'])}×{fnum(e['h'])} "
                  f"위치 ({fnum(e['x'])}, {fnum(e['y'])})")
            if p["cu_other"]:
                o = p["cu_other"]
                w(f"        반대면 구리: {o[0]} {fnum(o[1])}×{fnum(o[2])}")
            for n in p["notes"]:
                w(f"        주의: {n}")
    w("")
    w("부품별 배치 대조 (CPL 행대로 놓은 풋프린트 패드 vs 거버)")
    w("  부품  풋프린트                                   면      회전  패드  구리 마스크 페이스트 최대위치오차  판정")
    for r in results:
        part = cpl[r["ref"]]
        fp = part["footprint"]
        v_ = verdict(r, fp in weak)
        w(
            f"  {r['ref']:<5} {fp:<42.42} {part['side']:<7} {part['rot']:>3}  {r['n']:>3}  "
            f"{r['cu']:>3}/{r['n']:<3} {r['mask']:>3}/{r['n']:<3} {r['paste']:>3}/{r['n']:<3}   {r['pos']:.3f} mm   {v_}"
        )
    w("")
    w(f"{MISMATCH}")
    bad = [r for r in results if r["problems"]]
    if not bad:
        w("  없음 (0건)")
    for r in bad:
        for pr in r["problems"]:
            w(f"  {r['ref']}: {pr}")
    w("")
    w("인스턴스 간 불일치 (같은 풋프린트 이름인데 부품마다 다르게 읽힌 값)")
    if not conflicts:
        w("  없음 (0건)")
    for fp, pin, ref, key, a, b in conflicts:
        w(f"  {fp} 핀 {pin}: {ref}의 {key} = {b} (첫 인스턴스 {a})")
    w("")
    w("구리 크기를 추정한 패드 (구리가 영역·풀에 묻혀 분리할 수 없음)")
    any_est = False
    for fp in sorted(measured):
        for p in measured[fp]:
            if p["estimated"]:
                any_est = True
                w(f"  {fp} 핀 {p['pin']}: {fnum(p['w'])}×{fnum(p['h'])} — {p['basis']}")
    if not any_est:
        w("  없음")
    w("")
    sw = nonpolar_swapped()
    w("무극성 부품 중 verify_v1_1.py가 표의 1·2번을 바꿔 놓고 비교한 것 (verify_report.txt에서 읽음)")
    w(f"  {len(sw)}개: {' '.join(sw)}")
    w("  verify는 이 부품들에서 표의 1·2번을 바꿔야 회로도·원본 구리와의 충돌이 줄어든다고 판단했다.")
    w("  무극성이라 회로 동작은 같다. 원본 구리를 그대로 따라 배선하려면 두 패드를 서로 바꿔 이어야 할 수 있다.")
    w("")
    w(f"{TODO} 항목")
    for fp in sorted(weak):
        refs = " ".join(instances[fp])
        w(f"  {fp} ({refs}): {V.PIN_BASIS[fp]}")
    w("  DC1: 드릴 파일에 NPTH 파일이 없고 도금 구멍은 패드, 지름 0.3 mm 비아, 지름 3.0 mm 구멍뿐이다.")
    w("       DC1 패드 바깥에서 위치 결정용으로 보이는 구멍을 찾지 못해 풋프린트에는 패드 6개만 있다.")
    w("       위치 결정 구멍이 필요한지는 데이터시트 도면으로 정해야 한다.")
    w("")
    w("검증하지 못한 것")
    w("  실크 도면(윤곽·핀 1 표시)은 거버에서 복사하지 않았다. 3D 모델은 넣지 않았다.")
    w("  패드 위치는 verify_v1_1.FOOTPRINTS의 이상적인 표를 따른다(관측과 최대 차이는 위 요약의 최대 위치 오차).")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# 전체 만들기
# --------------------------------------------------------------------------
def build_all(layers=None):
    layers = layers or Layers.from_files()
    cpl = V.read_source_cpl()
    sch = schematic_footprints()
    names = {p["name"] for p in sch.values()}
    if not (names == {p["footprint"] for p in cpl.values()} == set(V.FOOTPRINTS)):
        raise SystemExit("회로도·CPL·verify 표의 풋프린트 이름 집합이 다름")
    for ref, sp in sch.items():
        if cpl[ref]["footprint"] != sp["name"]:
            raise SystemExit(f"{ref}: CPL 풋프린트와 회로도 Footprint 필드가 다름")
    if set(sch) != set(cpl):
        raise SystemExit("회로도와 CPL의 부품 번호 집합이 다름")
    specs, conflicts, instances, measured = build_library(layers, cpl, sch)
    files = {}
    texts = {}
    for fp, spec in specs.items():
        texts[fp] = emit_footprint(spec)
        files[f"{LIB_DIR.name}/{fp}.kicad_mod"] = texts[fp]
    files["fp-lib-table"] = lib_table_text()
    results = []
    for ref in sorted(cpl, key=V.natural_key):
        fp = cpl[ref]["footprint"]
        model = parse_footprint(texts[fp])
        model["estimated"] = {p["pin"]: True for p in measured[fp] if p["estimated"]}
        results.append(check_part(ref, cpl[ref], model, layers))
    files[REPORT.name] = build_report(specs, conflicts, instances, measured, results, cpl, sch)
    estimated = {(fp, p["pin"]) for fp in measured for p in measured[fp] if p["estimated"]}
    return files, results, conflicts, texts, cpl, layers, estimated


def write_all(files):
    LIB_DIR.mkdir(exist_ok=True)
    for name, text in files.items():
        path = HERE / name
        path.write_text(text, encoding="utf-8", newline="\n")


def check_all(files):
    bad = []
    for name, text in files.items():
        path = HERE / name
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            bad.append(name)
    expected = {Path(n).name for n in files if n.endswith(".kicad_mod")}
    present = {p.name for p in LIB_DIR.glob("*")} if LIB_DIR.is_dir() else set()
    bad += [f"{LIB_DIR.name}/{n} (예상에 없는 파일)" for n in sorted(present - expected)]
    return bad


# --------------------------------------------------------------------------
# kicad-cli 확인 (화면 출력 전용)
# --------------------------------------------------------------------------
def kicad_pcb_text(texts, cpl):
    """CPL 규칙대로 78개를 놓은 임시 .kicad_pcb (패드를 직접 담는다)."""
    head = [
        "(kicad_pcb\n\t(version 20260206)\n\t(generator \"pcbnew\")\n\t(generator_version \"10.0\")\n",
        "\t(general\n\t\t(thickness 1.6)\n\t\t(legacy_teardrops no)\n\t)\n\t(paper \"A4\")\n",
        "\t(layers\n\t\t(0 \"F.Cu\" signal)\n\t\t(2 \"B.Cu\" signal)\n\t\t(13 \"F.Paste\" user)\n\t\t(15 \"B.Paste\" user)\n"
        "\t\t(1 \"F.Mask\" user)\n\t\t(3 \"B.Mask\" user)\n\t\t(25 \"Edge.Cuts\" user)\n\t)\n",
        "\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t)\n",
    ]
    body = []
    flip = {"F.Cu": "B.Cu", "F.Mask": "B.Mask", "F.Paste": "B.Paste"}
    for ref in sorted(cpl, key=V.natural_key):
        part = cpl[ref]
        model = parse_footprint(texts[part["footprint"]])
        bottom = part["side"] == "Bottom"
        a = placed_angle(part)
        X, Yk = V.mm(part["x"]), -V.mm(part["y"])
        uid = lambda s: str(uuid.uuid5(uuid.NAMESPACE_URL, f"{NICK}/{ref}/{s}"))
        s = (
            f"\t(footprint {q(NICK + ':' + part['footprint'])}\n"
            f"\t\t(layer {q('B.Cu' if bottom else 'F.Cu')})\n"
            f"\t\t(uuid {q(uid('fp'))})\n"
            f"\t\t(at {fnum(X, 6)} {fnum(Yk, 6)} {a})\n"
            f"\t\t(attr {model['attr']})\n"
        )
        for i, p in enumerate(model["pads"] + model["paste_only"]):
            lay = [flip.get(l, l) if bottom else l for l in p["layers"]]
            ly = -p["y"] if bottom else p["y"]
            kind = "thru_hole" if p["drill"] else "smd"
            size = (ANCHOR_SIZE, ANCHOR_SIZE) if p["poly"] else (p["w"], p["h"])
            s += (
                f"\t\t(pad {q(p['pin'])} {kind} {p['shape']}\n"
                f"\t\t\t(at {fnum(p['x'])} {fnum(ly)} {a})\n"
                f"\t\t\t(size {fnum(size[0])} {fnum(size[1])})\n"
            )
            if p["drill"]:
                d = p["drill"]
                s += f"\t\t\t(drill {fnum(d[1])})\n" if d[0] == "round" else f"\t\t\t(drill oval {fnum(d[1])} {fnum(d[2])})\n"
            s += f"\t\t\t(layers {' '.join(q(l) for l in lay)})\n"
            if p["mask_margin"]:
                s += f"\t\t\t(solder_mask_margin {fnum(p['mask_margin'])})\n"
            if p["poly"]:
                # 뒤집힌(Bottom) 풋프린트는 풋프린트 안의 모든 좌표의 y가 뒤집혀 저장된다
                pts = "".join(f"\t\t\t\t\t\t(xy {fnum(a_)} {fnum(-b_ if bottom else b_)})\n" for a_, b_ in p["poly"])
                s += (
                    "\t\t\t(options\n\t\t\t\t(clearance outline)\n\t\t\t\t(anchor rect)\n\t\t\t)\n"
                    f"\t\t\t(primitives\n\t\t\t\t(gr_poly\n\t\t\t\t\t(pts\n{pts}\t\t\t\t\t)\n"
                    "\t\t\t\t\t(width 0)\n\t\t\t\t\t(fill yes)\n\t\t\t\t)\n\t\t\t)\n"
                )
            s += f"\t\t\t(uuid {q(uid(str(i)))})\n\t\t)\n"
        body.append(s + "\t)\n")
    return "".join(head) + "".join(body) + ")\n"


def read_kicad_flashes(text):
    """KiCad가 낸 거버의 플래시: [(x, y, 모양, w, h, 윤곽)] mm. 좌표 형식은 4.6.

    custom 패드는 `FreePoly` 매크로 조리개의 플래시로 나온다: 모양 "P", w·h는 외곽사각형,
    윤곽은 플래시 위치를 더한 꼭짓점 목록. 다른 모양의 윤곽은 None.
    """
    apertures, flashes = {}, []
    macros = {}
    for m in re.finditer(r"%AM(FreePoly\w*)\*\s*(.*?)\*%", text, re.S):
        nums = [t for t in m.group(2).replace("\n", "").split(",") if t.strip()]
        vals = [float(t) for t in nums[3:-1]]  # 4,1,<개수>, x1,y1,..., $1(회전)
        macros[m.group(1)] = [(vals[i], vals[i + 1]) for i in range(0, len(vals) - 1, 2)]
    cur = None
    x = y = 0
    for raw in text.splitlines():
        line = raw.strip()
        m = re.fullmatch(r"%ADD(\d+)(FreePoly\w*),[\d.]+\*%", line)
        if m:
            apertures[int(m.group(1))] = ("P", macros[m.group(2)])
            continue
        m = re.fullmatch(r"%ADD(\d+)([CRO]),([\d.]+)(?:X([\d.]+))?\*%", line)
        if m:
            code, shape, a, b = m.groups()
            apertures[int(code)] = (shape, float(a), float(b) if b else float(a))
            continue
        m = re.fullmatch(r"(?:G54)?D(\d+)\*", line)
        if m and int(m.group(1)) >= 10:
            cur = int(m.group(1))
            continue
        m = re.fullmatch(r"(?:X(-?\d+))?(?:Y(-?\d+))?D03\*", line)
        if m:
            if m.group(1) is not None:
                x = int(m.group(1)) / 1e6
            if m.group(2) is not None:
                y = int(m.group(2)) / 1e6
            if cur not in apertures:
                continue  # 구리 층에는 없는 조리개 종류(마스크 층의 RoundRect 등)
            if apertures[cur][0] == "P":
                ring = clean_ring([(x + a, y + b) for a, b in apertures[cur][1]])
                bx0, by0, bx1, by1 = ring_bbox(ring)
                flashes.append((x, y, "P", bx1 - bx0, by1 - by0, ring))
                continue
            shape, w, h = apertures[cur]
            flashes.append((x, y, shape, w, h, None))
            continue
        m = re.fullmatch(r"(?:X(-?\d+))?(?:Y(-?\d+))?D0[12]\*", line)
        if m:
            if m.group(1) is not None:
                x = int(m.group(1)) / 1e6
            if m.group(2) is not None:
                y = int(m.group(2)) / 1e6
    return flashes


def run_cli(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=300)


def erc_counts(exe, workdir, label):
    out = workdir / f"erc_{label}.json"
    r = run_cli([exe, "sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(workdir / KICAD_SCH.name)], workdir)
    if not out.is_file():
        return None, r.stderr.strip() or r.stdout.strip()
    data = json.loads(out.read_text(encoding="utf-8"))
    counts = {}

    def walk(node):
        if isinstance(node, dict):
            if "type" in node and "severity" in node and "description" in node:
                counts[node["type"]] = counts.get(node["type"], 0) + 1
            for v_ in node.values():
                walk(v_)
        elif isinstance(node, list):
            for v_ in node:
                walk(v_)

    walk(data)
    return counts, None


def kicad_cli_check(files, texts, cpl, layers, estimated):
    exe = shutil.which("kicad-cli")
    if not exe:
        print("kicad-cli가 없어 교차 확인을 하지 않음 (설치하지 않았다).")
        return 0
    ver = run_cli([exe, "version"], None).stdout.strip()
    try:
        major = int(ver.split(".")[0])
    except ValueError:
        major = 0
    if major < 10:
        print(f"kicad-cli {ver or '?'}: KiCad 10 미만이라 교차 확인을 하지 않음.")
        return 0
    print(f"kicad-cli {ver}")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="fpcheck_") as tmp:
        tmp = Path(tmp)
        # (a) 풋프린트 읽기
        svg = tmp / "svg"
        svg.mkdir()
        r = run_cli([exe, "fp", "export", "svg", "-o", str(svg), str(LIB_DIR)], tmp)
        n = len(list(svg.glob("*.svg")))
        ok = r.returncode == 0 and n == len(texts)
        failures += not ok
        print(f"(a) fp export svg: 풋프린트 {n}/{len(texts)}개 읽음 {'— 통과' if ok else '— 실패 ' + r.stderr.strip()[:200]}")
        # (b) ERC 풋프린트 링크
        for label, with_lib in (("before", False), ("after", True)):
            d = tmp / label
            d.mkdir()
            shutil.copy(KICAD_SCH, d)
            shutil.copy(KICAD_PRO, d)
            if with_lib:
                (d / "fp-lib-table").write_text(files["fp-lib-table"], encoding="utf-8")
                shutil.copytree(LIB_DIR, d / LIB_DIR.name)
            counts, err = erc_counts(exe, d, label)
            if counts is None:
                failures += 1
                print(f"(b) ERC {label}: 실행 실패 {err[:200]}")
                continue
            link = counts.get("footprint_link_issues", 0)
            print(f"(b) ERC {'라이브러리 없이' if label == 'before' else '라이브러리와 함께'}: "
                  f"footprint_link_issues {link}건 / 전체 {sum(counts.values())}건 {dict(sorted(counts.items()))}")
            if label == "after" and link != 0:
                failures += 1
        # (c) 임시 보드로 거버를 내 원본과 비교
        pcb = tmp / "throwaway.kicad_pcb"
        pcb.write_text(kicad_pcb_text(texts, cpl), encoding="utf-8")
        gdir = tmp / "gerber"
        gdir.mkdir()
        r = run_cli([exe, "pcb", "export", "gerbers", "--layers", "F.Cu,B.Cu", "--no-x2", "--no-protel-ext",
                     "-o", str(gdir), str(pcb)], tmp)
        found = {p.name: p for p in gdir.glob("*.gbr")}
        if r.returncode != 0 or not found:
            failures += 1
            print(f"(c) 임시 보드 거버 내보내기 실패: {r.stderr.strip()[:300]}")
        else:
            failures += not compare_kicad_gerbers(found, texts, cpl, layers, estimated)
        # (d) 마스크: custom 패드의 마스크 윤곽을 KiCad가 낸 B/F.Mask와 원본 .GTS/.GBS 영역에서 대조
        mdir = tmp / "mask"
        mdir.mkdir()
        r = run_cli([exe, "pcb", "export", "gerbers", "--layers", "F.Mask,B.Mask", "--no-x2", "--no-protel-ext",
                     "-o", str(mdir), str(pcb)], tmp)
        mfound = {p.name: p for p in mdir.glob("*.gbr")}
        if r.returncode != 0 or not mfound:
            failures += 1
            print(f"(d) 마스크 거버 내보내기 실패: {r.stderr.strip()[:300]}")
        else:
            failures += not compare_kicad_masks(mfound, texts, cpl, layers)
    print("kicad-cli 확인 " + ("모두 통과" if failures == 0 else f"실패 {failures}건"))
    return 1 if failures else 0


def compare_kicad_gerbers(found, texts, cpl, layers, estimated):
    """estimated: {(풋프린트, 핀)} 구리를 추정한 패드. 원본에 플래시가 없어 원본과의 비교에서 뺀다."""
    ok_all = True
    for kicad_layer, side in (("F_Cu", "Top"), ("B_Cu", "Bottom")):
        path = next((p for n, p in found.items() if kicad_layer in n), None)
        if path is None:
            print(f"(c) {kicad_layer} 거버를 찾지 못함: {sorted(found)}")
            return False
        flashes = read_kicad_flashes(path.read_text(encoding="utf-8", errors="replace"))
        # 기대값: 이 면에 구리가 있는 패드(SMD는 부품이 그 면에 있을 때, 관통홀은 양면)
        expected = []
        for ref in sorted(cpl, key=V.natural_key):
            part = cpl[ref]
            model = parse_footprint(texts[part["footprint"]])
            sw = swapped(placed_angle(part))
            for p in model["pads"]:
                if part["side"] != side and not p["drill"]:
                    continue
                x, y = kicad_place(part, p["x"], p["y"])
                w, h = (p["h"], p["w"]) if sw else (p["w"], p["h"])
                ring = None
                if p["poly"]:
                    ring = clean_ring([kicad_place(part, p["x"] + a, p["y"] + b) for a, b in p["poly"]])
                    bx0, by0, bx1, by1 = ring_bbox(ring)
                    w, h = bx1 - bx0, by1 - by0
                expected.append((x, y, w, h, (part["footprint"], p["pin"]) in estimated, ring))
        # KiCad의 거버는 Y 위쪽이라 우리의 거버 좌표 (x, y)와 같다
        used, miss_doc, matched = set(), 0, []
        for x, y, w, h, est, ring in expected:
            best = None
            for i, (fx, fy, shape, fw, fh, fring) in enumerate(flashes):
                if i in used or (shape == "P") != (ring is not None):
                    continue
                d = math.hypot(fx - x, fy - y)
                if d <= 0.005 and abs(fw - w) <= 0.005 and abs(fh - h) <= 0.005 and (best is None or d < best[0]):
                    if ring is not None and not (
                        len(ring) == len(fring)
                        and all(any(math.hypot(a - c, b - e) <= 0.005 for c, e in fring) for a, b in ring)
                    ):
                        continue  # custom 패드는 윤곽의 모든 꼭짓점이 같아야 한다
                    best = (d, i)
            if best:
                used.add(best[1])
                matched.append((best[1], est))
            else:
                miss_doc += 1
        orig = [o for o in layers.get("cu", side) if o["shape"] != "G"]
        near = skipped = 0
        for i, est in matched:
            fx, fy, shape, fw, fh, _ring = flashes[i]
            if est:
                skipped += 1
            elif any(
                math.hypot(o["x"] - fx, o["y"] - fy) <= TOL_POS and abs(o["w"] - fw) <= TOL_SIZE and abs(o["h"] - fh) <= TOL_SIZE
                for o in orig
            ):
                near += 1
        compared = len(matched) - skipped
        good = miss_doc == 0 and len(flashes) == len(expected) and near == compared
        ok_all &= good
        print(
            f"(c) {kicad_layer}: KiCad 플래시 {len(flashes)}개, 문서 규칙의 기대 {len(expected)}개 중 못 찾은 것 {miss_doc}개, "
            f"원본 {Layers.EXT['cu'][side]} 플래시와 위치·크기가 맞는 것 {near}/{compared}"
            f"{f' (구리 추정 패드 {skipped}개는 원본에 플래시가 없어 제외)' if skipped else ''} "
            f"{'— 통과' if good else '— 실패'}"
        )
    return ok_all


def compare_kicad_masks(found, texts, cpl, layers):
    """custom 패드의 마스크: KiCad가 낸 마스크 윤곽(FreePoly)과 원본 마스크 영역 윤곽의 최대 거리."""
    ok_all, n = True, 0
    for kicad_layer, side in (("F_Mask", "Top"), ("B_Mask", "Bottom")):
        path = next((p for name, p in found.items() if kicad_layer in name), None)
        if path is None:
            print(f"(d) {kicad_layer} 거버를 찾지 못함: {sorted(found)}")
            return False
        polys = [f for f in read_kicad_flashes(path.read_text(encoding="utf-8", errors="replace")) if f[2] == "P"]
        for ref in sorted(cpl, key=V.natural_key):
            part = cpl[ref]
            if part["side"] != side:
                continue
            for p in parse_footprint(texts[part["footprint"]])["pads"]:
                if not p["poly"]:
                    continue
                n += 1
                x, y = kicad_place(part, p["x"], p["y"])
                kr = next((f for f in polys if math.hypot(f[0] - x, f[1] - y) <= 0.005), None)
                orig = next((mask_region_ring(o) for o in layers.get("mask", side)
                             if math.hypot(o["x"] - x, o["y"] - y) <= TOL_POS and mask_region_ring(o)), None)
                if kr is None or orig is None:
                    ok_all = False
                    print(f"(d) {ref} 패드 {p['pin']}: KiCad {kicad_layer}의 윤곽 또는 원본 영역을 찾지 못함")
                    continue
                d1 = max(ring_distance(a, b, orig[0]) for a, b in kr[5])
                d2 = max(ring_distance(a, b, kr[5]) for a, b in orig[0])
                good = max(d1, d2) <= SHAPE_TOL
                ok_all &= good
                print(
                    f"(d) {ref} 패드 {p['pin']} {kicad_layer}: KiCad 마스크 윤곽과 원본 {Layers.EXT['mask'][side]} 영역의 최대 거리 "
                    f"{max(d1, d2):.3f} mm (면적 {abs(ring_area(kr[5])):.3f} vs {abs(ring_area(orig[0])):.3f} mm²) "
                    f"{'— 통과' if good else '— 실패'}"
                )
    if n == 0:
        print("(d) custom 패드가 없음")
    return ok_all


# --------------------------------------------------------------------------
# 자체 시험
# --------------------------------------------------------------------------
def _gerber(apertures, flashes, extra=""):
    lines = ["%FSLAX44Y44*%", "%MOMM*%"]
    lines += [f"%ADD{code}{spec}*%" for code, spec in apertures.items()]
    lines.append("%LPD*%")
    for code, x, y in flashes:
        lines += [f"D{code}*", f"X{round(x * 1e4)}Y{round(y * 1e4)}D03*"]
    return "\n".join(lines) + "\n" + extra + "M02*\n"


def _region_gerber(points):
    """점 목록(mm, 닫히지 않은 고리) 하나로 된 영역 거버(4.4 형식)."""
    xy = [f"X{round(x * 1e4)}Y{round(y * 1e4)}" for x, y in points]
    lines = ["%FSLAX44Y44*%", "%MOMM*%", "%LPD*%", "G36*", xy[0] + "D02*", "G01*"]
    lines += [c + "D01*" for c in xy[1:] + xy[:1]]
    return "\n".join(lines + ["G37*", "M02*"]) + "\n"


def _layers(cu=(), mask=(), paste=(), side="Top", holes=(), region_cu=None, region_mask=None):
    ext = Layers.EXT
    objs = {e: V.parse_gerber(_gerber({}, [])) for kind in ext.values() for e in kind.values()}
    for kind, spec in (("cu", cu), ("mask", mask), ("paste", paste)):
        if spec:
            apertures, flashes = spec
            objs[ext[kind][side]] = V.parse_gerber(_gerber(apertures, flashes))
    if region_cu:
        objs[ext["cu"][side]] = V.parse_gerber(region_cu)
    if region_mask:
        objs[ext["mask"][side]] = V.parse_gerber(region_mask)
    return Layers(objs, list(holes))


def self_test():
    failures = []

    def expect(cond, msg):
        if not cond:
            failures.append(msg)

    def close(a, b, t=1e-6):
        return abs(a - b) <= t

    # 1. 구리 1.0×1.1 위의 마스크 1.2032×1.3032 → 구리 크기 1.0×1.1, 마스크 여유 0.1016
    part = {"x": 100000, "y": 200000, "side": "Top", "rot": 0}
    pad = ("1", 0.0, 0.0, 1.2032, 1.3032)
    L = _layers(
        cu=({10: "R,1.0X1.1"}, [(10, 10.0, 20.0)]),
        mask=({10: "R,1.2032X1.3032"}, [(10, 10.0, 20.0)]),
        paste=({10: "R,1.0X1.1"}, [(10, 10.0, 20.0)]),
    )
    m = measure_pad(part, pad, [], False, L)
    expect(m["cu"]["w"] == 1.0 and m["cu"]["h"] == 1.1 and not m["cu"]["estimated"], f"구리 크기 {m['cu']}")
    expect(close(m["mask_margin"], 0.1016), f"마스크 여유 {m['mask_margin']}")
    expect(close(m["paste_margin"], 0.0), f"페이스트 여유 {m['paste_margin']}")

    # 2. 구리가 영역에만 있으면 추정 근거가 붙는다(마스크 − 2×여유)
    region = "\n".join(
        ["%FSLAX44Y44*%", "%MOMM*%", "%LPD*%", "G36*", "X80000Y180000D02*", "G01*", "X120000Y180000D01*",
         "X120000Y220000D01*", "X80000Y220000D01*", "X80000Y180000D01*", "G37*", "M02*"]
    ) + "\n"
    L = _layers(mask=({10: "R,1.2032X1.3032"}, [(10, 10.0, 20.0)]), region_cu=region)
    m = measure_pad(part, pad, [], False, L)
    expect(m["cu"]["estimated"] and close(m["cu"]["w"], 1.2032 - 2 * DEFAULT_MASK_EXPANSION), f"추정 크기 {m['cu']}")
    expect("추정" in m["cu_basis"] and m["coverage"] >= COVERAGE_MIN, "추정 근거 문구")
    m2 = measure_pad(part, pad, [0.05], False, L)
    expect(close(m2["cu"]["w"], 1.2032 - 0.1), "같은 풋프린트 여유를 우선 사용")

    # 3. 슬롯 드릴 → 타원 드릴, 90°면 가로·세로가 바뀐다
    holes = [(12000, (240000, 95500), (240000, 104500))]  # 1.2 mm 슬롯, 길이 0.9 → 외곽 1.2×2.1 (세로)
    L = _layers(
        cu=({10: "R,1.7X2.5"}, [(10, 24.0, 10.0)]),
        mask=({10: "R,1.9X2.7"}, [(10, 24.0, 10.0)]),
        holes=holes,
    )
    L.open["GBL"] = V.openings_of(V.parse_gerber(_gerber({10: "R,1.7X2.5"}, [(10, 24.0, 10.0)])))
    th_part = {"x": 240000, "y": 100000, "side": "Top", "rot": 0}
    th_pad = ("2", 0.0, 0.0, 1.9, 2.7)
    m = measure_pad(th_part, th_pad, [], True, L)
    loc = to_local(th_part, m, th_pad)
    expect(loc["drill"][0] == "oval" and close(loc["drill"][1], 1.2) and close(loc["drill"][2], 2.1), f"슬롯 {loc['drill']}")
    th90 = dict(th_part, rot=90)
    loc90 = to_local(th90, dict(m, cu=dict(m["cu"], w=m["cu"]["h"], h=m["cu"]["w"])), th_pad)
    expect(loc90["w"] == m["cu"]["w"], "90° 부품의 구리 크기는 로컬에서 되돌려진다")

    # 4. 배치 규칙: 독립적인 Altium식 계산(V.place)과 KiCad 규칙이 같은지
    for side in ("Top", "Bottom"):
        for rot in (0, 90, 180, 270):
            pt = {"x": 123400, "y": 56700, "side": side, "rot": rot}
            for lx, ly in ((1.0, 2.0), (-3.0, 0.5), (0.0, -1.25)):
                a = V.place(pt, lx, -ly)  # verify 로컬은 Y 위쪽
                b = kicad_place(pt, lx, ly)
                expect(close(a[0], b[0]) and close(a[1], b[1]), f"{side} {rot}°: {a} != {b}")

    # 5. 비대칭 풋프린트: Top 90°와 Bottom 180°는 올바른 변환에서만 일치, 틀린 면·회전은 불일치
    spec = {
        "name": "T", "descr": "t", "tags": "t", "th": False,
        "pads": [
            {"pin": "1", "x": 1.0, "y": 2.0, "shape": "rect", "w": 1.0, "h": 0.5, "mask_margin": 0.1, "paste_margin": 0.0, "drill": None},
            {"pin": "2", "x": 3.0, "y": -1.0, "shape": "rect", "w": 0.8, "h": 0.4, "mask_margin": 0.1, "paste_margin": 0.0, "drill": None},
        ],
    }
    model = parse_footprint(emit_footprint(spec))
    for side, rot in (("Top", 90), ("Bottom", 180), ("Bottom", 90), ("Top", 270)):
        part = {"x": 100000, "y": 100000, "side": side, "rot": rot}
        cu, mask, paste = [], [], []
        for p in spec["pads"]:
            x, y = V.place(part, p["x"], -p["y"])  # 독립적인 기대 위치
            w, h = (p["h"], p["w"]) if swapped(rot) else (p["w"], p["h"])
            cu.append((f"R,{w}X{h}", x, y))
            mask.append((f"R,{w + 0.2}X{h + 0.2}", x, y))
            paste.append((f"R,{w}X{h}", x, y))

        def build(items, side_=side):
            aps = {10 + i: spec_ for i, (spec_, _, _) in enumerate(items)}
            return (aps, [(10 + i, x, y) for i, (_, x, y) in enumerate(items)])

        L = _layers(cu=build(cu), mask=build(mask), paste=build(paste), side=side)
        res = check_part("T1", part, model, L)
        expect(not res["problems"], f"{side} {rot}°가 일치해야 함: {res['problems']}")
        wrong_side = dict(part, side="Top" if side == "Bottom" else "Bottom")
        wrong_rot = dict(part, rot=(rot + 90) % 360)
        wrong_rot2 = dict(part, rot=(rot + 180) % 360)
        for name, bad in (("면", wrong_side), ("회전 +90", wrong_rot), ("회전 +180", wrong_rot2)):
            res = check_part("T1", bad, model, L)
            expect(bool(res["problems"]), f"{side} {rot}°에서 틀린 {name}는 불일치여야 함")

    # 5b. 패드 두 개가 같은 자리에 겹치면(개구 하나를 둘이 쓰면) 불일치
    part = {"x": 100000, "y": 100000, "side": "Top", "rot": 0}
    stacked = dict(spec, pads=[spec["pads"][0], dict(spec["pads"][1], x=1.0, y=2.0, w=1.0, h=0.5)])
    L1 = _layers(
        cu=({10: "R,1.0X0.5"}, [(10, 11.0, 8.0)]),
        mask=({10: "R,1.2X0.7"}, [(10, 11.0, 8.0)]),
        paste=({10: "R,1.0X0.5"}, [(10, 11.0, 8.0)]),
    )
    res = check_part("T1", part, parse_footprint(emit_footprint(stacked)), L1)
    expect(len(res["problems"]) >= 3, f"겹친 패드는 불일치여야 함: {res['problems']}")

    # 5c. 패드 중심에서 떨어진 페이스트 개구(Q3 탭 같은 경우): 중심 거리만 보면 놓친다
    for side, rot in (("Bottom", 180), ("Top", 90)):
        part = {"x": 100000, "y": 100000, "side": side, "rot": rot}
        tab = ("2", 0.0, 0.0, 5.0, 2.0)
        ex, ey = V.place(part, 0.8, 0.0)  # 탭 안쪽, 중심에서 0.8 mm 떨어진 작은 개구
        cx, cy = V.place(part, 0.0, 0.0)
        tw, th_ = (2.0, 5.0) if swapped(rot) else (5.0, 2.0)
        L = _layers(
            mask=({10: f"R,{tw}X{th_}"}, [(10, cx, cy)]),
            paste=({10: "C,0.38"}, [(10, ex, ey)]),
            side=side,
        )
        L.open[Layers.EXT["cu"][side]] = []
        L.open[Layers.EXT["mask"][side]] = [
            {"x": cx, "y": cy, "w": tw, "h": th_, "shape": "R", "obj": None}
        ]
        m = measure_pad(part, tab, [], False, L)
        expect(m["paste"] is None and len(m["paste_extra"]) == 1, f"{side} {rot}°: 떨어진 페이스트 개구를 추가 개구로 읽어야 함 {m['paste_extra']}")
        expect(m["paste_margin"] is None and "페이스트 전용" in m["paste_basis"], f"근거 문구: {m['paste_basis']}")
        loc = to_local(part, m, tab)
        expect(len(loc["paste_extra"]) == 1 and loc["paste_extra"][0]["shape"] == "circle", f"로컬 변환: {loc['paste_extra']}")
        spec_q = {"name": "Q", "descr": "t", "tags": "t", "th": False, "pads": [loc]}
        text = emit_footprint(spec_q)
        expect('(pad "" smd circle' in text and '(layers "F.Paste")' in text, "페이스트 전용 패드가 출력되어야 함")
        model_q = parse_footprint(text)
        expect(len(model_q["pads"]) == 1 and len(model_q["paste_only"]) == 1, "읽을 때 번호 없는 패드는 따로 둔다")
        L.open[Layers.EXT["cu"][side]] = [
            {"x": cx, "y": cy, "w": tw - 0.2, "h": th_ - 0.2, "shape": "R", "obj": None}
        ]
        L.open[Layers.EXT["mask"][side]] = [
            {"x": cx, "y": cy, "w": tw, "h": th_, "shape": "R", "obj": None}
        ]
        res = check_part("Q", part, model_q, L)
        expect(not res["problems"] and res["paste_only"] == 1 and res["paste"] == 1, f"{side} {rot}°: 페이스트 전용 패드가 일치해야 함 {res['problems']}")
        # 페이스트 전용 패드를 빼면(= 이전 동작) 겹치는 개구가 대응 없이 남아 불일치
        bare = dict(model_q, paste_only=[])
        res = check_part("Q", part, bare, L)
        expect(any("대응하지 않음" in pr for pr in res["problems"]) and res["paste"] == 0, f"{side} {rot}°: 빠진 페이스트 개구는 불일치여야 함 {res['problems']}")

    # 5d. 사각형이 아닌 마스크 영역(열쇠구멍): 안쪽으로 줄인 윤곽은 단순하고 경계에서 d만큼 떨어져 있다
    key = [(8.05, 19.6), (10, 19.6), (10, 19.0), (14, 19.0), (14, 21.0), (10, 21.0), (10, 20.4), (8.05, 20.4), (8, 20.35), (8, 19.65)]
    d = 0.1016
    inner = offset_ring_inward(key, d)
    expect(ring_is_simple(inner) and len(inner) < len(key), f"모서리 0.05 mm가 d보다 작아 사라져야 함: {len(inner)}")
    expect(all(d - 1e-3 <= ring_distance(x, y, key) <= d * math.sqrt(2) + 1e-3 for x, y in inner), "줄인 윤곽의 꼭짓점은 원래 경계에서 d~d√2 떨어져 있어야 함")
    box = offset_ring_inward([(0, 0), (4, 0), (4, 2), (0, 2)], 0.1)
    bx = ring_bbox(box)
    expect(close(bx[2] - bx[0], 3.8) and close(bx[3] - bx[1], 1.8), f"사각형은 사각형으로 줄어야 함 {bx}")
    expect(not ring_is_simple([(0, 0), (2, 2), (2, 0), (0, 2)]), "나비매듭은 단순하지 않다")
    expect(mask_region_ring({"shape": "G", "obj": ("region", True, [[(round(x * 1e4), round(y * 1e4)) for x, y in key]]),
                              "w": 6.0, "h": 2.0}) is not None, "열쇠구멍 영역은 사각형이 아님")
    expect(mask_region_ring({"shape": "R", "obj": None, "w": 6.0, "h": 2.0}) is None, "플래시는 사각형")
    local_key = [(x - 11.0, y - 20.0) for x, y in key]  # 외곽사각형 중심이 원점(verify 로컬, Y 위쪽)
    for side, rot in (("Top", 0), ("Top", 90), ("Bottom", 180), ("Bottom", 270)):
        part = {"x": 110000, "y": 200000, "side": side, "rot": rot}
        pad = ("2", 0.0, 0.0, 6.0, 2.0)
        world = [V.place(part, a, b) for a, b in local_key]
        c0 = V.place(part, 0.0, 0.0)
        big = [(c0[0] - 8, c0[1] - 8), (c0[0] + 8, c0[1] - 8), (c0[0] + 8, c0[1] + 8), (c0[0] - 8, c0[1] + 8)]
        L = _layers(side=side, region_mask=_region_gerber(world), region_cu=_region_gerber(big))
        m = measure_pad(part, pad, [d], False, L)
        expect(m["cu"]["shape"] == "custom" and m["cu"]["estimated"] and close(m["mask_margin"], d), f"{side} {rot}°: custom 패드로 읽어야 함 {m['cu']['shape']}")
        expect(m["coverage"] >= COVERAGE_MIN and "윤곽" in m["cu_basis"], f"{side} {rot}°: 근거 문구")
        loc = to_local(part, m, pad)
        expect(loc["shape"] == "custom" and loc["poly"] and len(loc["poly"]) == len(inner), f"{side} {rot}°: 로컬 윤곽")
        spec_k = {"name": "K", "descr": "t", "tags": "t", "th": False, "pads": [loc]}
        text = emit_footprint(spec_k)
        expect(text == emit_footprint(spec_k) and "(pad \"2\" smd custom" in text and "(gr_poly" in text, "custom 패드 출력")
        model_k = parse_footprint(text)
        expect(model_k["pads"][0]["shape"] == "custom" and len(model_k["pads"][0]["poly"]) == len(inner), "custom 패드 왕복")
        res = check_part("K", part, model_k, L)
        expect(not res["problems"] and res["poly"] == 1 and res["mask"] == 1 and res["poly_dev"] <= SHAPE_TOL,
               f"{side} {rot}°: custom 패드가 일치해야 함 {res['problems']} {res['poly_dev']}")
        for name, bad in (("면", dict(part, side="Top" if side == "Bottom" else "Bottom")),
                          ("회전 +90", dict(part, rot=(rot + 90) % 360)), ("회전 +180", dict(part, rot=(rot + 180) % 360))):
            res = check_part("K", bad, model_k, L)
            expect(bool(res["problems"]), f"{side} {rot}°에서 틀린 {name}는 불일치여야 함")
        # 윤곽이 마스크 영역과 어긋나면(예: 외곽사각형으로 대체) 불일치
        rect_pad = dict(loc, poly=[(-2.9, -0.9), (2.9, -0.9), (2.9, 0.9), (-2.9, 0.9)])
        res = check_part("K", part, parse_footprint(emit_footprint(dict(spec_k, pads=[rect_pad]))), L)
        expect(any("어긋남" in pr or "덮음" in pr for pr in res["problems"]), f"{side} {rot}°: 외곽사각형 윤곽은 불일치여야 함 {res['problems']}")

    # 6. 서식과 읽기 왕복
    expect(fnum(-0.0) == "0" and fnum(1.5) == "1.5" and fnum(0.10160) == "0.1016", "fnum")
    expect(emit_footprint(spec) == emit_footprint(spec), "출력이 결정적이어야 함")
    expect([p["pin"] for p in sort_pads([{"pin": "10", "x": 0, "y": 0}, {"pin": "2", "x": 0, "y": 0}, {"pin": "0", "x": 0, "y": 0}])] == ["0", "2", "10"], "패드 정렬")
    expect(model["pads"][0]["mask_margin"] == 0.1 and model["pads"][1]["x"] == 3.0, "왕복")
    dup = dict(spec, pads=spec["pads"] + [dict(spec["pads"][0], x=-1.0)])
    expect("duplicate_pad_numbers_are_jumpers yes" in emit_footprint(dup), "중복 패드 번호 표시")

    if failures:
        print("자체 시험 실패:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


# --------------------------------------------------------------------------
def main(argv):
    args = argv[1:]
    if args == ["--self-test"]:
        return self_test()
    if args not in ([], ["--check"], ["--kicad-cli"]):
        print(__doc__)
        return 2
    files, results, conflicts, texts, cpl, layers, estimated = build_all()
    if args == ["--check"]:
        bad = check_all(files)
        for name in bad:
            print(f"다름: {name}")
        if not bad:
            print(f"OK: {len(files)}개 파일이 생성 결과와 바이트 단위로 같음")
        return 1 if bad else 0
    if args == ["--kicad-cli"]:
        return kicad_cli_check(files, texts, cpl, layers, estimated)
    write_all(files)
    bad = [r for r in results if r["problems"]]
    print(f"풋프린트 {len(texts)}종, 부품 {len(results)}개 점검: 불일치 {len(bad)}건, 인스턴스 간 불일치 {len(conflicts)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

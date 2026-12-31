#!/usr/bin/env python3
"""확장보드 V1.1 원본 레이아웃의 데이터시트 준수 검토용 측정 스크립트 (이슈 #30).

원본 거버·드릴·CPL·회로도에서 U3 TPS566238, U2 LM74502 + Q1, U1 QMI8658A,
Q3 AMS1117-3.3, SN1 SN74LVC1G126, SN2 SN74LVC1G125 주변의 거리·배선 폭·비아 수·
동박 면적·내층 GND 덮임을 **잰다**. 합격/불합격 판정은 하지 않는다(판정과 근거 문서는
docs/LAYOUT_REVIEW_V1.1.md). 거버 읽기·동박 연결·패드 표는 같은 폴더의
`verify_v1_1.py`를 파일 경로로 불러 쓰며 그 파일은 고치지 않는다.
표준 라이브러리만 쓰고, 같은 입력이면 출력은 바이트까지 같다.

    python3 -I PCBA/order/V1.1/layout_review_v1_1.py              layout_review_report.txt 쓰기
    python3 -I PCBA/order/V1.1/layout_review_v1_1.py --check      커밋된 보고서와 바이트 비교
    python3 -I PCBA/order/V1.1/layout_review_v1_1.py --self-test  자체 시험

좌표는 모두 거버 원점 기준 mm. 패드 사각형은 솔더마스크 개구(동박 패드와 같거나 조금 큼)다.
읽는 파일은 쓰지 않으며, 쓰는 파일은 layout_review_report.txt 하나다.
"""
import sys

sys.dont_write_bytecode = True

import bisect
import hashlib
import importlib.util
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERIFY = HERE / "verify_v1_1.py"
REPORT = HERE / "layout_review_report.txt"


def load_verify():
    spec = importlib.util.spec_from_file_location("verify_v1_1", VERIFY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_v1_1"] = mod
    spec.loader.exec_module(mod)
    return mod


V = load_verify()
UNIT = V.UNIT
LAYERS = ("Top", "G1", "G2", "Bottom")  # copper index 0..3 = .GTL .G1 .G2 .GBL
THROUGH = V.THROUGH_HOLE

# 보고 때 고른 값(판정 기준이 아니라 "어디까지 보여 줄지"의 선택)
VIA_RADII = (1.0, 2.0, 3.0)      # mm, 패드 가장자리에서 비아 중심까지
MARGIN_NEAR = 3.0                # mm, IC 패드 묶음 둘레 창
MARGIN_FAR = 6.0                 # mm, 방열 구리 면적용 창
VOID_REPORT_MIN = 1.0            # mm², 내층 빈 곳 중 개별로 적는 최소 면적
MIL15 = 15 * 0.0254              # mm, TI TPS566238 레이아웃 지침의 15 mil
MIL8, MIL12 = 8 * 0.0254, 12 * 0.0254  # mm, TI SN74LVC1G12x 레이아웃 지침의 8~12 mil


# --------------------------------------------------------------------------
# 순수 기하 함수 (자체 시험 대상)
# --------------------------------------------------------------------------
def rect_gap(a, b):
    """두 사각형 (x0, y0, x1, y1) 가장자리 사이의 거리. 겹치면 0."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def rect_centre(r):
    return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2


def rect_union(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def rect_grow(r, m):
    return (r[0] - m, r[1] - m, r[2] + m, r[3] + m)


def rect_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def point_rect_distance(x, y, r):
    return math.hypot(max(r[0] - x, x - r[2], 0.0), max(r[1] - y, y - r[3], 0.0))


def seg_point_distance(p, a, b):
    return V.segment_distance(p[0], p[1], a, b)


def segment_hits_rect(a, b, r):
    """선분이 사각형과 만나는가 (Liang-Barsky)."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - r[0]), (dx, r[2] - x0), (-dy, y0 - r[1]), (dy, r[3] - y0)):
        if p == 0:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def seg_rect_distance(a, b, r):
    """선분과 사각형 사이의 최소 거리 (만나면 0)."""
    if segment_hits_rect(a, b, r):
        return 0.0
    corners = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    return min(
        [point_rect_distance(a[0], a[1], r), point_rect_distance(b[0], b[1], r)]
        + [seg_point_distance(c, a, b) for c in corners]
    )


def draw_touches(draw, rect, tol=0.0):
    """draw = {"width": mm, "pts": [(x, y), ...]} 의 중심선이 두께만큼 부풀어 사각형에 닿는가."""
    r = draw["width"] / 2 + tol
    return any(seg_rect_distance(a, b, rect) <= r for a, b in zip(draw["pts"], draw["pts"][1:]))


def draw_length(draw):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(draw["pts"], draw["pts"][1:]))


def width_text(draws):
    """폭(mm)별 개수 문자열: '0.254×3, 0.381×1'."""
    counts = {}
    for d in draws:
        key = round(d["width"], 4)
        counts[key] = counts.get(key, 0) + 1
    return ", ".join(f"{w:.3f}×{n}" for w, n in sorted(counts.items())) or "없음"


def vias_within(vias, rect, radius):
    """사각형 가장자리에서 radius 안의 비아 [(거리, via)] (가까운 순)."""
    out = []
    for v in vias:
        d = point_rect_distance(v["x"], v["y"], rect)
        if d <= radius:
            out.append((d, v))
    out.sort(key=lambda t: (round(t[0], 6), t[1]["x"], t[1]["y"]))
    return out


def corner_list(draws):
    """같은 끝점을 공유하는 선분 2개로 이루어진 꺾임 [(x, y, 종류)]: 종류는 '90', '45', '기타'."""
    ends = {}
    for d in draws:
        for a, b in zip(d["pts"], d["pts"][1:]):
            if a == b:
                continue
            ends.setdefault((round(a[0], 3), round(a[1], 3)), []).append((b[0] - a[0], b[1] - a[1]))
            ends.setdefault((round(b[0], 3), round(b[1], 3)), []).append((a[0] - b[0], a[1] - b[1]))
    out = []
    for (x, y), vecs in sorted(ends.items()):
        if len(vecs) != 2:
            continue
        (ax, ay), (bx, by) = vecs
        c = (ax * bx + ay * by) / (math.hypot(ax, ay) * math.hypot(bx, by))
        if abs(c) < 0.02:
            out.append((x, y, "90"))
        elif abs(c + math.sqrt(0.5)) < 0.02:
            out.append((x, y, "45"))
        elif c > -0.98:
            out.append((x, y, "기타"))
    return out


def corner_counts(draws):
    out = {"90": 0, "45": 0, "기타": 0}
    for _, _, kind in corner_list(draws):
        out[kind] += 1
    return out


def span_components(rows):
    """{행: [(a, b)]} 의 4방향 이웃 덩어리: [{"cells": n, "bbox": [a, j0, b, j1]}]."""
    uf = V.UnionFind()
    prev_j, prev = None, []
    flat = []
    for j in sorted(rows):
        cur = [(a, b, uf.add()) for a, b in sorted(rows[j])]
        if prev_j == j - 1:
            i = k = 0
            while i < len(prev) and k < len(cur):
                pa, pb, pid = prev[i]
                ca, cb, cid = cur[k]
                if pa < cb and ca < pb:
                    uf.union(pid, cid)
                if pb < cb:
                    i += 1
                else:
                    k += 1
        flat += [(j, a, b, i) for a, b, i in cur]
        prev_j, prev = j, cur
    out = {}
    for j, a, b, i in flat:
        d = out.setdefault(uf.find(i), {"cells": 0, "bbox": [a, j, b, j + 1]})
        d["cells"] += b - a
        bb = d["bbox"]
        bb[0], bb[1], bb[2], bb[3] = min(bb[0], a), min(bb[1], j), max(bb[2], b), max(bb[3], j + 1)
    return sorted(out.values(), key=lambda d: (d["bbox"][1], d["bbox"][0]))


def rows_distance(a_rows, b_rows, g):
    """두 셀 집합 {행: [(a, b)]} 의 최소 거리(1e-4 mm 단위). 비어 있으면 inf."""
    if not a_rows or not b_rows:
        return math.inf
    keys = sorted(b_rows)
    best = math.inf
    for j, ss in a_rows.items():
        if best == math.inf:
            cand = keys
        else:
            r = int(best / g) + 2
            cand = keys[bisect.bisect_left(keys, j - r): bisect.bisect_right(keys, j + r)]
        for jb in cand:
            dy = max(abs(jb - j) - 1, 0) * g
            if dy >= best:
                continue
            for a, b in ss:
                for c, d in b_rows[jb]:
                    dx = max(a - d, c - b, 0) * g
                    dist = math.hypot(dx, dy)
                    if dist < best:
                        best = dist
    return best


# --------------------------------------------------------------------------
# 값 읽기
# --------------------------------------------------------------------------
def cap_uf(value):
    m = re.match(r"\s*([\d.]+)\s*(pf|nf|uf)", value.lower())
    if not m:
        return None
    return float(m.group(1)) * {"pf": 1e-6, "nf": 1e-3, "uf": 1.0}[m.group(2)]


def uf_text(x):
    if x is None:
        return "값 불명"
    if x < 0.001:
        return f"{x * 1e6:g} pF"
    if x < 1:
        return f"{x * 1e3:g} nF"
    return f"{x:g} µF"


# --------------------------------------------------------------------------
# 보드 분석기
# --------------------------------------------------------------------------
class Review:
    def __init__(self):
        self.b = V.Board(grids=V.GRIDS[:1])
        b = self.b
        self.g = b.g
        self.cu = b.copper[self.g]
        self.cell_mm2 = V.mm(self.g) ** 2
        self.names = b.island_nets()
        self.pin_net = {p: n for n, d in b.nets.items() for p in d["pins"]}
        self.islands = b.pins[self.g]["islands"]
        objs = [V.load_gerber(e) for e in V.COPPER_EXT]
        self.draws = []
        self.regions = []
        for n, layer in enumerate(objs):
            for o in layer:
                if not o[1]:
                    continue
                if o[0] == "draw":
                    self.draws.append({
                        "layer": n, "width": V.mm(o[2]), "obj": o, "roots": None,
                        "pts": [(V.mm(x), V.mm(y)) for x, y in o[3]],
                    })
                elif o[0] == "region":
                    self.regions.append({"layer": n, "obj": o,
                                         "bbox": tuple(V.mm(v) for v in V.object_bbox(o)),
                                         "contours": [[(V.mm(x), V.mm(y)) for x, y in c] for c in o[2]]})
        exposed = {n for side in b.mask for o in b.mask[side] for n in b.holes_in(o)}
        self.vias = []
        for n, (d, p0, p1) in enumerate(b.holes):
            if d != 3000:
                continue
            root = self.cu.uf.find(self.cu.hole_nodes[n])
            self.vias.append({"n": n, "x": V.mm(p0[0] + p1[0]) / 2, "y": V.mm(p0[1] + p1[1]) / 2,
                              "root": root, "exposed": n in exposed})
        self.vias.sort(key=lambda v: (v["x"], v["y"]))

    # ---- 부품·패드 ----
    def side(self, ref):
        return self.b.parts[ref]["part"]["side"]

    def value(self, ref):
        return self.b.components[ref]["value"]

    def pads(self, ref, pin):
        """회로도 핀 번호가 pin 인 패드의 솔더마스크 개구 사각형 목록."""
        out = []
        for padpin, x, y, o, _ in self.b.parts[ref]["pads"]:
            if o is not None and self.b.pin_name_of(ref, padpin) == pin:
                out.append((o["x"] - o["w"] / 2, o["y"] - o["h"] / 2, o["x"] + o["w"] / 2, o["y"] + o["h"] / 2))
        return out

    def pad(self, ref, pin):
        rs = self.pads(ref, pin)
        assert rs, (ref, pin)
        return rs[0]

    def part_rect(self, ref):
        return rect_union([r for pin in self.pin_list(ref) for r in self.pads(ref, pin)])

    def pin_list(self, ref):
        return sorted(self.b.components[ref]["pins"], key=V.natural_key)

    def pin_roots(self, ref, pin):
        return sorted(self.islands.get((ref, pin), ()))

    def net_of(self, ref, pin):
        return self.pin_net.get((ref, pin), "?")

    def label(self, roots):
        found = sorted({n for r in roots for n in self.names.get(r, ())})
        return ",".join(found) if found else "(부품 핀 없음)"

    def ptxt(self, ref, pin):
        r = self.pad(ref, pin)
        c = rect_centre(r)
        return f"{ref}.{pin}{V.fmt(*c)} {r[2] - r[0]:.2f}×{r[3] - r[1]:.2f}"

    def layers_of(self, ref):
        if self.b.parts[ref]["part"]["footprint"] in THROUGH:
            return [0, 3]
        return [V.OUTER[self.side(ref)]]

    # ---- 거리 ----
    def gap(self, ra, pa, rb, pb):
        best = None
        for x in self.pads(ra, pa):
            for y in self.pads(rb, pb):
                cand = (rect_gap(x, y), math.dist(rect_centre(x), rect_centre(y)))
                if best is None or cand < best:
                    best = cand
        return best

    def gap_line(self, ra, pa, rb, pb):
        gap, cd = self.gap(ra, pa, rb, pb)
        sa, sb = self.side(ra), self.side(rb)
        same = "같은 면" if sa == sb else f"다른 면({ra} {sa} / {rb} {sb})"
        na, nb = self.net_of(ra, pa), self.net_of(rb, pb)
        return (f"{self.ptxt(ra, pa)} [{na}] ↔ {self.ptxt(rb, pb)} [{nb}]: "
                f"가장자리 간격 {gap:.3f} mm, 중심 거리 {cd:.3f} mm, {same}")

    # ---- 거버 배선 ----
    def draw_roots(self, d):
        if d["roots"] is None:
            spans = {}
            V.span_object(spans, d["obj"], self.g)
            d["roots"] = set(self.cu.roots(d["layer"], spans))
        return d["roots"]

    def draws_touching(self, ref, pin):
        roots = set(self.pin_roots(ref, pin))
        out = []
        for r in self.pads(ref, pin):
            for d in self.draws:
                if d["layer"] in self.layers_of(ref) and d not in out and draw_touches(d, r, 0.001) \
                        and self.draw_roots(d) & roots:
                    out.append(d)
        return out

    def regions_at(self, ref, pin):
        """패드 중심이 들어 있는 동박 영역(폴리곤)의 층별 개수."""
        out = {}
        roots = set(self.pin_roots(ref, pin))
        for r in self.pads(ref, pin):
            x, y = rect_centre(r)
            for reg in self.regions:
                bb = reg["bbox"]
                if not (bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3]) or reg["layer"] not in self.layers_of(ref):
                    continue
                inside = sum(1 for c in reg["contours"] if V.point_in_polygon(x, y, c)) % 2 == 1
                if inside:
                    spans = {}
                    V.span_object(spans, reg["obj"], self.g)
                    inside = bool(set(self.cu.roots(reg["layer"], spans)) & roots) if spans else False
                if inside:
                    out[reg["layer"]] = out.get(reg["layer"], 0) + 1
        return out

    def trace_line(self, ref, pin):
        touching = self.draws_touching(ref, pin)
        by = {}
        for d in touching:
            by.setdefault(d["layer"], []).append(d)
        parts = [f"{LAYERS[n]} 폭 {width_text(ds)}" for n, ds in sorted(by.items())]
        regs = self.regions_at(ref, pin)
        regtxt = ", ".join(f"{LAYERS[n]}×{c}" for n, c in sorted(regs.items()))
        inner = f"{ref}.{pin} 닿는 배선(선): " + ("; ".join(parts) if parts else "없음")
        inner += f" / 패드가 들어 있는 동박 영역(면): {regtxt or '없음'}"
        return inner

    def draws_in(self, rect, roots, layer=None):
        roots = set(roots)
        out = []
        for d in self.draws:
            if layer is not None and d["layer"] != layer:
                continue
            xs = [p[0] for p in d["pts"]]
            ys = [p[1] for p in d["pts"]]
            w = d["width"] / 2
            bb = (min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w)
            if rect_overlap(bb, rect) and self.draw_roots(d) & roots:
                out.append(d)
        return out

    def window_widths(self, roots, rect):
        """창 안에서 roots 의 배선(선) 폭을 층별로."""
        out = []
        for n in range(4):
            ds = self.draws_in(rect, roots, n)
            if ds:
                out.append(f"{LAYERS[n]} {width_text(ds)} (선 {len(ds)}개, 중심선 길이 합 {sum(draw_length(d) for d in ds):.2f} mm)")
        return "; ".join(out) or "창 안에 배선(선) 없음"

    # ---- 동박 면적 ----
    def window_spans(self, rect):
        spans = {}
        V.span_rect(spans, rect[0] * UNIT, rect[1] * UNIT, rect[2] * UNIT, rect[3] * UNIT, self.g)
        return spans

    def clip(self, n, rect):
        """층 n 의 창 안 동박 조각 {행: [(a, b, id)]}."""
        win = self.window_spans(rect)
        rows = self.cu.index[n]
        out = {}
        for j, ((wa, wb),) in win.items():
            row = rows.get(j)
            if not row:
                continue
            for a, b, i in row[1]:
                lo, hi = max(a, wa), min(b, wb)
                if lo < hi:
                    out.setdefault(j, []).append((lo, hi, i))
        return out

    def area_by_root(self, n, rect):
        out = {}
        for ss in self.clip(n, rect).values():
            for a, b, i in ss:
                r = self.cu.uf.find(i)
                out[r] = out.get(r, 0) + (b - a)
        return out

    def rows_of(self, n, rect, roots):
        roots = set(roots)
        out = {}
        for j, ss in self.clip(n, rect).items():
            for a, b, i in ss:
                if self.cu.uf.find(i) in roots:
                    out.setdefault(j, []).append((a, b))
        return out

    def island_area(self, roots, n):
        roots = set(roots)
        cells = 0
        for _, cur in self.cu.index[n].values():
            for a, b, i in cur:
                if self.cu.uf.find(i) in roots:
                    cells += b - a
        return cells * self.cell_mm2

    def area_text(self, roots, rect=None):
        parts = []
        for n in range(4):
            if rect is None:
                a = self.island_area(roots, n)
            else:
                by = self.area_by_root(n, rect)
                a = sum(by.get(r, 0) for r in roots) * self.cell_mm2
            parts.append(f"{LAYERS[n]} {a:.2f}")
        return ", ".join(parts) + " mm²"

    def label_areas(self, n, rect):
        by = {}
        for r, c in self.area_by_root(n, rect).items():
            lab = self.label([r])
            by.setdefault(lab, {"cells": 0, "roots": []})
            by[lab]["cells"] += c
            by[lab]["roots"].append(r)
        return by

    def coverage_lines(self, rect, layers=(1, 2)):
        win = self.window_spans(rect)
        total = V.cell_count(win)
        lines = [f"창 X {rect[0]:.3f}~{rect[2]:.3f}, Y {rect[1]:.3f}~{rect[3]:.3f} mm = {total * self.cell_mm2:.2f} mm²"]
        for n in layers:
            by = self.label_areas(n, rect)
            gnd = by.get("GND", {"cells": 0})["cells"]
            used = sum(v["cells"] for v in by.values())
            void = total - used
            lines.append(
                f"  {V.LAYER_NAMES[n]}: GND {gnd * self.cell_mm2:.2f} mm² ({100 * gnd / total:.1f} %), "
                f"다른 네트 {(used - gnd) * self.cell_mm2:.2f} mm², 동박 없음 {void * self.cell_mm2:.2f} mm² ({100 * void / total:.1f} %)"
            )
            for lab, v in sorted(by.items()):
                if lab == "GND":
                    continue
                bb = self.label_bbox(n, rect, v["roots"])
                lines.append(f"    비-GND 동박 {lab}: {v['cells'] * self.cell_mm2:.2f} mm², 범위 X {bb[0]:.3f}~{bb[2]:.3f}, Y {bb[1]:.3f}~{bb[3]:.3f}")
            covered = {}
            for j, ss in self.clip(n, rect).items():
                covered[j] = V.merge_spans([(a, b) for a, b, _ in ss])
            voids = {}
            for j, ((wa, wb),) in win.items():
                left = V.subtract_spans([(wa, wb)], covered.get(j, []))
                if left:
                    voids[j] = left
            comps = span_components(voids)
            big = [c for c in comps if c["cells"] * self.cell_mm2 >= VOID_REPORT_MIN]
            small = [c for c in comps if c["cells"] * self.cell_mm2 < VOID_REPORT_MIN]
            for c in big:
                bb = c["bbox"]
                g = V.mm(self.g)
                lines.append(
                    f"    빈 곳 {c['cells'] * self.cell_mm2:.2f} mm², 범위 X {bb[0] * g:.3f}~{bb[2] * g:.3f}, Y {bb[1] * g:.3f}~{bb[3] * g:.3f}")
            if small:
                lines.append(f"    빈 곳 {VOID_REPORT_MIN:g} mm² 미만(비아·구멍 둘레 등) {len(small)}곳, 합계 {sum(c['cells'] for c in small) * self.cell_mm2:.2f} mm²")
        return lines

    def label_bbox(self, n, rect, roots):
        roots = set(roots)
        xs, ys = [], []
        g = V.mm(self.g)
        for j, ss in self.clip(n, rect).items():
            for a, b, i in ss:
                if self.cu.uf.find(i) in roots:
                    xs += [a * g, b * g]
                    ys += [j * g, (j + 1) * g]
        return (min(xs), min(ys), max(xs), max(ys))

    # ---- 비아 ----
    def via_text(self, ref, pin, radii=VIA_RADII, same_net=True):
        roots = set(self.pin_roots(ref, pin))
        rects = self.pads(ref, pin)
        rect = rects[0]
        vs = [v for v in self.vias if (v["root"] in roots) or not same_net]
        parts = []
        for r in radii:
            hit = vias_within(vs, rect, r)
            ex = sum(1 for _, v in hit if v["exposed"])
            parts.append(f"{r:g} mm 안 {len(hit)}개(마스크 개구 {ex}개)")
        nb = self.nearest_via(ref, pin)
        near = f", 가장 가까운 같은 네트 비아 {nb[0]:.3f} mm {V.fmt(nb[1]['x'], nb[1]['y'])}" if nb else ", 같은 네트 비아(0.3 mm) 없음"
        return f"{ref}.{pin} 패드 가장자리에서 같은 네트({self.net_of(ref, pin)}) 비아: " + ", ".join(parts) + near

    def via_list(self, ref, pin, radius):
        roots = set(self.pin_roots(ref, pin))
        hit = vias_within([v for v in self.vias if v["root"] in roots], self.pad(ref, pin), radius)
        return "; ".join(f"{V.fmt(v['x'], v['y'])} {d:.3f} mm{' 개구' if v['exposed'] else ''}" for d, v in hit) or "없음"

    def vias_in_rect(self, rect):
        return [v for v in self.vias if rect[0] <= v["x"] <= rect[2] and rect[1] <= v["y"] <= rect[3]]

    def via_labels(self, vs):
        by = {}
        for v in vs:
            lab = self.label([v["root"]])
            by[lab] = by.get(lab, 0) + 1
        return ", ".join(f"{k}×{n}" for k, n in sorted(by.items())) or "없음"

    def covered(self, n, x, y, roots):
        g = self.g
        row = self.cu.index[n].get(int(math.floor(y * UNIT / g)))
        if not row:
            return False
        i = int(math.floor(x * UNIT / g))
        k = bisect.bisect_right(row[0], i) - 1
        return k >= 0 and row[1][k][0] <= i < row[1][k][1] and self.cu.uf.find(row[1][k][2]) in roots

    def cross_line(self, ref_a, pin_a, ref_b, pin_b, layer, step=0.1, probe=0.02, reach=8.0):
        """두 패드 중심을 잇는 직선을 따라 같은 섬 동박의 직선 수직 단면 폭을 잰다(근사)."""
        roots = set(self.pin_roots(ref_a, pin_a)) & set(self.pin_roots(ref_b, pin_b))
        ax, ay = rect_centre(self.pad(ref_a, pin_a))
        bx, by = rect_centre(self.pad(ref_b, pin_b))
        length = math.hypot(bx - ax, by - ay)
        head = f"{ref_a}.{pin_a} → {ref_b}.{pin_b} {LAYERS[layer]} 직선 {length:.3f} mm, 네트 {self.net_of(ref_a, pin_a)}"
        if not roots:
            return head + ": 두 패드가 같은 동박 섬이 아님"
        ux, uy = (bx - ax) / length, (by - ay) / length
        nx, ny = -uy, ux
        inside, outside, widths = 0, 0, []
        for k in range(int(length / step) + 1):
            x, y = ax + ux * k * step, ay + uy * k * step
            if not self.covered(layer, x, y, roots):
                outside += 1
                continue
            inside += 1
            w = probe
            for sgn in (1, -1):
                t = probe
                while t < reach and self.covered(layer, x + sgn * nx * t, y + sgn * ny * t, roots):
                    t += probe
                w += t - probe
            widths.append((round(w, 3), k))
        if not widths:
            return head + f": 직선 위 표본 {outside}개 모두 이 층 동박 밖"
        lo = min(widths)
        hi = max(widths)
        x, y = ax + ux * lo[1] * step, ay + uy * lo[1] * step
        return (head + f", 표본 {inside + outside}개 중 동박 위 {inside}개·밖 {outside}개, 단면 폭 최소 {lo[0]:.3f} mm "
                f"{V.fmt(x, y)}, 최대 {hi[0]:.3f} mm")

    def breaks_under(self, n, adj, roots, gnd_roots):
        """층 n 의 roots 배선 중 바로 아래 층 adj 가 gnd_roots 동박이 아닌 곳의 덩어리."""
        roots, gnd_roots = set(roots), set(gnd_roots)
        brk = {}
        for d in self.draws:
            if d["layer"] != n or not (self.draw_roots(d) & roots):
                continue
            spans = {}
            V.span_object(spans, d["obj"], self.g)
            for j, ss in spans.items():
                have = [(c, e) for c, e, i in self.cu.index[adj].get(j, ([], []))[1] if self.cu.uf.find(i) in gnd_roots]
                left = V.subtract_spans(V.merge_spans(ss), V.merge_spans(have) if have else [])
                if left:
                    brk.setdefault(j, []).extend(left)
        return span_components({j: V.merge_spans(v) for j, v in brk.items()})

    def nearest_via(self, ref, pin):
        roots = set(self.pin_roots(ref, pin))
        r = self.pad(ref, pin)
        best = None
        for v in self.vias:
            if v["root"] in roots:
                d = point_rect_distance(v["x"], v["y"], r)
                if best is None or d < best[0]:
                    best = (d, v)
        return best

    # ---- 네트 사이 거리 ----
    def net_distance(self, roots_a, roots_b, rect):
        out = []
        ua, ub = {}, {}
        for n in range(4):
            ra, rb = self.rows_of(n, rect, roots_a), self.rows_of(n, rect, roots_b)
            d = rows_distance(ra, rb, self.g)
            out.append(f"{LAYERS[n]} {V.mm(d):.3f} mm" if d != math.inf else f"{LAYERS[n]} 해당 동박 없음")
            for src, dst in ((ra, ua), (rb, ub)):
                for j, ss in src.items():
                    dst.setdefault(j, []).extend(ss)
        for u in (ua, ub):
            for j in list(u):
                u[j] = V.merge_spans(u[j])
        plan = rows_distance(ua, ub, self.g)
        overlap = V.cell_count(V.clip_cells(ua, ub)) * self.cell_mm2 if ua and ub else 0.0
        plan_txt = f"{V.mm(plan):.3f} mm" if plan != math.inf else "해당 동박 없음"
        return f"같은 층 최소 간격 {', '.join(out)}; 평면(층 무시) 최소 간격 {plan_txt}, 겹치는 면적 {overlap:.2f} mm²"

    def roots_of_pins(self, pins):
        return sorted({r for ref, pin in pins for r in self.pin_roots(ref, pin)})


# --------------------------------------------------------------------------
# 칩별 측정
# --------------------------------------------------------------------------
def nets_text(R, ref, pins):
    return ", ".join(f"{ref}.{p}={R.net_of(ref, p)}" for p in pins)


def section_u3(R):
    L = []
    add = lambda rid, t: L.append(f"  [{rid}] {t}")
    sub = lambda t: L.append(f"       {t}")
    u3 = R.part_rect("U3")
    win0, win3, win6 = u3, rect_grow(u3, MARGIN_NEAR), rect_grow(u3, MARGIN_FAR)
    p = R.b.parts["U3"]["part"]
    L.append(f"U3 TPS566238RQFR: {p['side']}면, CPL 중심 {V.fmt(V.mm(p['x']), V.mm(p['y']))}, 회전 {p['rot']}°, 패드 묶음 X {u3[0]:.3f}~{u3[2]:.3f}, Y {u3[1]:.3f}~{u3[3]:.3f} mm")
    L.append("  핀 네트: " + nets_text(R, "U3", [str(i) for i in range(1, 10)]))

    add("U3-01", "4층·최대 GND면: 동박 거버 4개(GTL, G1, G2, GBL) 있음. U3 패드 묶음 아래 내층 덮임")
    for t in R.coverage_lines(win0):
        sub(t)
    add("U3-01", f"U3 패드 묶음 + {MARGIN_NEAR:g} mm 둘레 내층 덮임")
    for t in R.coverage_lines(win3):
        sub(t)

    add("U3-02", "입력 디커플링 위치 (VIN 5·6 ↔ BAT_IN 쪽 커패시터 패드, PGND 4 ↔ GND 쪽 패드)")
    for cap, hot, cold in (("C12", "2", "1"), ("C13", "1", "2")):
        for vin in ("5", "6"):
            sub(R.gap_line("U3", vin, cap, hot))
        sub(R.gap_line("U3", "4", cap, cold))
    for pin in ("5", "6"):
        sub(R.trace_line("U3", pin))
    sub(R.trace_line("U3", "4"))
    add("U3-02", "VCC 디커플링 위치 (VCC 1 ↔ C14, PGND 4 ↔ C14 GND 쪽)")
    sub(R.gap_line("U3", "1", "C14", "1"))
    sub(R.gap_line("U3", "4", "C14", "2"))
    sub(R.trace_line("U3", "1"))
    sub(R.trace_line("C14", "1"))

    add("U3-03", "인덕터·출력 커패시터·BST 부품이 IC와 같은 면인가, SW 배선")
    L.append("       면: " + ", ".join(f"{r} {R.side(r)}" for r in ("U3", "L1", "C16", "C17", "C8", "C14", "C12", "C13")))
    sub(R.gap_line("U3", "8", "L1", "1"))
    sw_roots = R.pin_roots("U3", "8")
    sw_win = rect_grow(rect_union([R.pad("U3", "8"), R.pad("L1", "1"), R.pad("C8", "2")]), 1.0)
    sub(f"SW 네트({R.label(sw_roots)}) 선 폭, 창 X {sw_win[0]:.3f}~{sw_win[2]:.3f}, Y {sw_win[1]:.3f}~{sw_win[3]:.3f}: {R.window_widths(sw_roots, sw_win)}")
    sub(f"SW 네트 층별 동박 면적: 창 안 {R.area_text(sw_roots, sw_win)}; 섬 전체 {R.area_text(sw_roots)}")
    sub(R.trace_line("U3", "8"))
    sub(R.trace_line("L1", "1"))
    sub("직선 단면(근사): " + R.cross_line("U3", "8", "L1", "1", 3))
    sub(f"SW 네트 비아: {R.via_labels([v for v in R.vias if v['root'] in set(sw_roots)])} (보드 전체 중 SW 섬에 속한 비아의 네트별 개수)")

    add("U3-04", "출력 커패시터 PGND 비아와 거리")
    sub(R.gap_line("L1", "2", "C17", "2"))
    sub(R.gap_line("L1", "2", "C16", "1"))
    sub(R.gap_line("U3", "4", "C17", "1"))
    sub(R.gap_line("U3", "4", "C16", "2"))
    for ref, pin in (("C17", "1"), ("C16", "2")):
        sub(R.via_text(ref, pin))
        sub(R.trace_line(ref, pin))
    sub(R.via_text("U3", "4"))
    sub("직선 단면(근사): " + R.cross_line("L1", "2", "C17", "2", 3))
    sub("직선 단면(근사): " + R.cross_line("C17", "1", "U3", "4", 3))
    sub("VCC5V 쪽 패드의 선: " + R.trace_line("C17", "2") + " | " + R.trace_line("C16", "1"))

    add("U3-05", "BST 커패시터 배치와 배선 폭 (TI 권장 15 mil = 0.381 mm). BST 저항은 회로도에 없음")
    sub(R.gap_line("U3", "7", "C8", "1"))
    sub(R.gap_line("U3", "8", "C8", "2"))
    bst_roots = R.pin_roots("U3", "7")
    bst_win = rect_grow(rect_union([R.pad("U3", "7"), R.pad("C8", "1")]), 1.0)
    sub(f"BST 네트({R.label(bst_roots)}) 선 폭 (15 mil = {MIL15:.3f} mm): {R.window_widths(bst_roots, bst_win)}")
    sub(R.trace_line("U3", "7"))
    sub(R.trace_line("C8", "1"))
    sub(R.trace_line("C8", "2"))
    bst_draws = R.draws_in(bst_win, bst_roots)
    sub(f"BST 선 중 {MIL15:.3f} mm 미만 {sum(1 for d in bst_draws if d['width'] < MIL15 - 1e-6)}개, 이상 {sum(1 for d in bst_draws if d['width'] >= MIL15 - 1e-6)}개")

    add("U3-06", "FB 배선이 SW·BST와 떨어져 있는가 (측정만)")
    fb_roots = R.pin_roots("U3", "2")
    fb_win = rect_grow(rect_union([R.pad("U3", "2"), R.pad("R8", "1"), R.pad("R9", "2"), R.pad("C10", "1")]), 1.0)
    big = rect_union([fb_win, sw_win, bst_win])
    sub(f"FB 네트({R.label(fb_roots)}) 선 폭: {R.window_widths(fb_roots, big)}")
    sub("FB ↔ SW: " + R.net_distance(fb_roots, sw_roots, big))
    sub("FB ↔ BST: " + R.net_distance(fb_roots, bst_roots, big))
    sub(R.gap_line("U3", "2", "R8", "1"))
    sub(R.gap_line("U3", "2", "R9", "2"))
    sub(R.gap_line("U3", "2", "C10", "1"))
    sub(f"FB 섬 층별 동박 면적: {R.area_text(fb_roots)}")
    sub(f"FB 섬의 비아: {R.via_labels([v for v in R.vias if v['root'] in set(fb_roots)])}")

    add("U3-07", "VIN 배선 폭 (BAT_IN)")
    vin_roots = R.pin_roots("U3", "5")
    vin_win = rect_grow(rect_union([R.pad("U3", "5"), R.pad("U3", "6"), R.pad("C12", "2"), R.pad("C13", "1")]), 1.0)
    sub(f"BAT_IN 선 폭, 창 X {vin_win[0]:.3f}~{vin_win[2]:.3f}, Y {vin_win[1]:.3f}~{vin_win[3]:.3f}: {R.window_widths(vin_roots, vin_win)}")
    sub(f"BAT_IN 층별 동박 면적: 창 안 {R.area_text(vin_roots, vin_win)}; 섬 전체 {R.area_text(vin_roots)}")
    sub("직선 단면(근사): " + R.cross_line("C13", "1", "U3", "5", 3))
    sub("직선 단면(근사): " + R.cross_line("C12", "2", "C13", "1", 3))
    sub(f"U3.5·U3.6 같은 섬인가: {'예' if set(R.pin_roots('U3', '5')) == set(R.pin_roots('U3', '6')) else '아니오'}")

    add("U3-08", "VIN·PGND 근처 비아 (IC 아래·입력 커패시터 근처)")
    sub(R.via_text("U3", "5"))
    sub(R.via_text("U3", "6"))
    sub(R.via_text("U3", "4"))
    for ref, pin in (("C12", "1"), ("C13", "2"), ("C12", "2"), ("C13", "1")):
        sub(R.via_text(ref, pin))
    under = R.vias_in_rect(u3)
    sub(f"U3 패드 묶음 안(IC 아래) 비아 {len(under)}개: {R.via_labels(under)}")
    for v in under:
        sub(f"  비아 {V.fmt(v['x'], v['y'])} 네트 {R.label([v['root']])}{' 마스크 개구' if v['exposed'] else ''}")
    near3 = R.vias_in_rect(win3)
    sub(f"패드 묶음 + {MARGIN_NEAR:g} mm 안 비아 {len(near3)}개: {R.via_labels(near3)}")
    sub(f"U3.4(PGND) 같은 네트 비아 위치(3 mm 안): {R.via_list('U3', '4', 3.0)}")
    sub(f"U3.5(VIN) 같은 네트 비아 위치(3 mm 안): {R.via_list('U3', '5', 3.0)}")

    add("U3-09", "SS·FB 복귀 GND를 PGND에 한 점으로 이었는가 (측정만)")
    sub(R.gap_line("U3", "9", "C15", "1"))
    sub(R.gap_line("U3", "4", "C15", "2"))
    sub(R.gap_line("U3", "4", "R9", "1"))
    for ref, pin in (("C15", "2"), ("R9", "1"), ("U3", "4")):
        sub(R.trace_line(ref, pin))
        sub(R.via_text(ref, pin))
    sub("U3.4, C15.2, R9.1 같은 동박 섬: " + ("예(GND 면 하나)" if len({tuple(R.pin_roots(a, b)) for a, b in (("U3", "4"), ("C15", "2"), ("R9", "1"))}) == 1 else "아니오"))

    add("U3-10", "커패시터 값(회로도 값). 데이터시트 권장과의 비교는 문서")
    vin_caps = [("C12", R.value("C12")), ("C13", R.value("C13"))]
    tot = sum(cap_uf(v) or 0 for _, v in vin_caps)
    sub("VIN(BAT_IN)–GND: " + ", ".join(f"{r}={v}({uf_text(cap_uf(v))})" for r, v in vin_caps) + f" → 공칭 합계 {tot:g} µF")
    sub(f"VCC: C14={R.value('C14')}; BST–SW: C8={R.value('C8')}; SS: C15={R.value('C15')}")
    out_caps = [("C16", R.value("C16")), ("C17", R.value("C17"))]
    tot = sum(cap_uf(v) or 0 for _, v in out_caps)
    sub("VCC5V–GND(출력): " + ", ".join(f"{r}={v}({uf_text(cap_uf(v))})" for r, v in out_caps) + f" → 공칭 합계 {tot:g} µF")
    sub(f"L1={R.value('L1')}")

    add("U3-11", "방열: U3 둘레 층별 동박 면적과 네트, 열 비아")
    for n in range(4):
        by = R.label_areas(n, win6)
        gnd = by.get("GND", {"cells": 0})["cells"] * R.cell_mm2
        sub(f"{V.LAYER_NAMES[n]}: 창(패드 묶음 + {MARGIN_FAR:g} mm) 안 GND {gnd:.2f} mm², 전체 동박 {sum(v['cells'] for v in by.values()) * R.cell_mm2:.2f} mm² / 창 {V.cell_count(R.window_spans(win6)) * R.cell_mm2:.2f} mm²")
    return L


def section_u2(R):
    L = []
    add = lambda rid, t: L.append(f"  [{rid}] {t}")
    sub = lambda t: L.append(f"       {t}")
    p = R.b.parts["U2"]["part"]
    q = R.b.parts["Q1"]["part"]
    L.append(f"U2 LM74502DDFR: {p['side']}면, CPL 중심 {V.fmt(V.mm(p['x']), V.mm(p['y']))}, 회전 {p['rot']}°")
    L.append(f"Q1 AOSP36326C: {q['side']}면, CPL 중심 {V.fmt(V.mm(q['x']), V.mm(q['y']))}, 회전 {q['rot']}°")
    L.append("  U2 핀 네트: " + nets_text(R, "U2", [str(i) for i in range(1, 9)]))
    L.append("  Q1 핀 네트: " + nets_text(R, "Q1", [str(i) for i in range(1, 9)]))

    add("U2-01", "입력 커패시터(VS 5 ↔ C2 100 nF, C1 1 µF)와 GND 복귀")
    for cap in ("C2", "C1"):
        sub(R.gap_line("U2", "5", cap, "1"))
        sub(R.gap_line("U2", "2", cap, "2"))
        sub(R.trace_line(cap, "1"))
        sub(R.trace_line(cap, "2"))
    sub(R.trace_line("U2", "5"))
    sub(R.trace_line("U2", "2"))
    sub(f"값: C2={R.value('C2')}, C1={R.value('C1')}")

    add("U2-02", "GATE·SRC 핀과 MOSFET 게이트·소스의 거리")
    sub(R.gap_line("U2", "6", "R5", "2"))
    sub(R.gap_line("R5", "1", "Q1", "4"))
    sub(R.gap_line("U2", "6", "Q1", "4"))
    for pin in ("1", "2", "3"):
        sub(R.gap_line("U2", "8", "Q1", pin))
    sub(R.trace_line("U2", "6"))
    sub(R.trace_line("U2", "8"))
    sub(R.trace_line("Q1", "4"))
    sub(R.trace_line("R5", "1"))
    sub(R.trace_line("R5", "2"))

    add("U2-03", "GATE 배선 길이·폭 (R5 10 Ω 직렬, U2.6–R5.2 / R5.1–Q1.4)")
    for pin_ref in (("U2", "6"), ("Q1", "4")):
        roots = R.pin_roots(*pin_ref)
        win = rect_grow(rect_union([R.part_rect("U2"), R.part_rect("Q1"), R.part_rect("R5")]), 1.0)
        sub(f"네트 {R.label(roots)}: {R.window_widths(roots, win)}; 비아 {R.via_labels([v for v in R.vias if v['root'] in set(roots)])}")
        ds = R.draws_in(win, roots)
        c = corner_counts(ds)
        sub(f"  꺾임: 90° {c['90']}, 45° {c['45']}, 그 밖 {c['기타']}")

    add("U2-04", "Q1 소스(BAT_RAW)·드레인(BAT_SAFE) 배선 폭")
    q1 = R.part_rect("Q1")
    qwin = rect_grow(q1, 1.5)
    for label, pins in (("소스 1~3", ("1", "2", "3")), ("드레인 5~8", ("5", "6", "7", "8"))):
        roots = R.roots_of_pins([("Q1", x) for x in pins])
        sub(f"{label} 네트 {R.label(roots)}: 창 X {qwin[0]:.3f}~{qwin[2]:.3f}, Y {qwin[1]:.3f}~{qwin[3]:.3f} 선 폭 {R.window_widths(roots, qwin)}")
        sub(f"  층별 동박 면적: 창 안 {R.area_text(roots, qwin)}; 섬 전체 {R.area_text(roots)}")
    for pin in ("1", "2", "3", "5", "6", "7", "8"):
        sub(R.trace_line("Q1", pin))
    sub(R.trace_line("U2", "8"))


    add("U2-05", "VCAP 커패시터(C3 220 nF)와 MOSFET 사이 거리 (멀리 두라는 권장)")
    sub(R.gap_line("U2", "4", "C3", "1"))
    sub(R.gap_line("U2", "5", "C3", "2"))
    best = None
    for ref in ("C3",):
        for pin in ("1", "2"):
            for qp in range(1, 9):
                g, cd = R.gap(ref, pin, "Q1", str(qp))
                if best is None or g < best[0]:
                    best = (g, cd, pin, qp)
    sub(f"C3 패드 ↔ Q1 패드 중 가장 가까운 쌍: C3.{best[2]} ↔ Q1.{best[3]} 가장자리 간격 {best[0]:.3f} mm, 중심 거리 {best[1]:.3f} mm")
    sub(f"C3 면 {R.side('C3')}, Q1 면 {R.side('Q1')}, U2 면 {R.side('U2')}")
    sub(f"값: C3={R.value('C3')}({uf_text(cap_uf(R.value('C3')))}), Q1 Ciss(AOS 데이터시트 2쪽) 542 pF → 10×Ciss = {10 * 0.542:.3f} nF")

    add("U2-06", "Q1 방열: 소스·드레인 동박 면적 (AOS RθJA 측정 조건: 1 in² = 645.16 mm², 2 oz)")
    big = rect_grow(q1, MARGIN_FAR)
    for label, pins in (("BAT_RAW", ("1", "2", "3")), ("BAT_SAFE", ("5", "6", "7", "8"))):
        roots = R.roots_of_pins([("Q1", x) for x in pins])
        sub(f"{label} 섬 전체 층별 면적 {R.area_text(roots)}; Q1 패드 묶음 + {MARGIN_FAR:g} mm 창 안 {R.area_text(roots, big)}")
    sub(f"Q1 패드 묶음 + {MARGIN_NEAR:g} mm 안 비아: {R.via_labels(R.vias_in_rect(rect_grow(q1, MARGIN_NEAR)))}")
    for t in R.coverage_lines(q1):
        sub(t)
    return L


def section_u1(R):
    L = []
    add = lambda rid, t: L.append(f"  [{rid}] {t}")
    sub = lambda t: L.append(f"       {t}")
    p = R.b.parts["U1"]["part"]
    u1 = R.part_rect("U1")
    L.append(f"U1 QMI8658A: {p['side']}면, CPL 중심 {V.fmt(V.mm(p['x']), V.mm(p['y']))}, 회전 {p['rot']}°, 패드 묶음 X {u1[0]:.3f}~{u1[2]:.3f}, Y {u1[1]:.3f}~{u1[3]:.3f} mm")
    L.append("  핀 네트: " + nets_text(R, "U1", [str(i) for i in range(1, 15)]))

    add("U1-01", "VDDIO(5)·VDD(8) 100 nF 커패시터 (QST Table 4, Cp1·Cp2): VDD3V3–GND 커패시터와의 거리")
    caps = []
    for ref, comp in sorted(R.b.components.items(), key=lambda kv: V.natural_key(kv[0])):
        if ref[0] != "C" or ref == "":
            continue
        nets = {R.net_of(ref, pn) for pn in comp["pins"]}
        if nets == {"VDD3V3", "GND"}:
            caps.append(ref)
    for ref in caps:
        hot = next(pn for pn in R.b.components[ref]["pins"] if R.net_of(ref, pn) == "VDD3V3")
        cold = "1" if hot == "2" else "2"
        g5 = R.gap("U1", "5", ref, hot)
        g8 = R.gap("U1", "8", ref, hot)
        gg = min(R.gap("U1", "6", ref, cold)[0], R.gap("U1", "7", ref, cold)[0])
        sub(f"{ref} {R.value(ref)}({uf_text(cap_uf(R.value(ref)))}) {R.side(ref)}면 {V.fmt(*rect_centre(R.part_rect(ref)))}: "
            f"U1.5 가장자리 간격 {g5[0]:.3f} mm, U1.8 {g8[0]:.3f} mm, GND 핀(6·7)까지 {gg:.3f} mm, U1과 {'같은 면' if R.side(ref) == R.side('U1') else '다른 면'}")
    for pin in ("5", "8", "6", "7"):
        sub(R.trace_line("U1", pin))
    add("U1-01", "가장 가까운 VDD3V3 커패시터의 패드 선")
    near = min(caps, key=lambda r: (R.gap("U1", "8", r, next(pn for pn in R.b.components[r]["pins"] if R.net_of(r, pn) == "VDD3V3"))[0], r))
    sub(f"U1.8에 가장 가까운 커패시터: {near}")
    for pn in sorted(R.b.components[near]["pins"]):
        sub(R.trace_line(near, pn))

    add("U1-02", "I2C 풀업 저항 (QST Table 4: Rpu 2 kΩ ~ 10 kΩ)")
    for ref, pin in (("R2", "SDA(U1.14)"), ("R3", "SCL(U1.13)")):
        sub(f"{ref}={R.value(ref)} → {pin}, 반대쪽 네트 {R.net_of(ref, '2')}")
    sub(R.gap_line("U1", "14", "R2", "1"))
    sub(R.gap_line("U1", "13", "R3", "1"))

    add("U1-03", "[일반 관행] 내층 GND 면과 열원·가장자리·구멍과의 거리 (측정만)")
    win3 = rect_grow(u1, MARGIN_NEAR)
    for t in R.coverage_lines(u1):
        sub(t)
    sub(f"패드 묶음 + {MARGIN_NEAR:g} mm 둘레")
    for t in R.coverage_lines(win3):
        sub(t)
    for ref in ("U3", "L1", "Q1", "U2", "Q3"):
        sub(f"U1 ↔ {ref} 패드 묶음 가장자리 간격 {rect_gap(u1, R.part_rect(ref)):.3f} mm ({ref} {R.side(ref)}면)")
    outline = (0.0, -0.028, 68.582, 53.315)  # 손으로 옮겨 적은 상수: PCBA_VERIFY_V1.1.md 3.3절의 .GM1 바깥 윤곽
    sub("보드 바깥 윤곽(.GM1) X 0.000~68.582, Y -0.028~53.315 mm 까지: "
        f"왼쪽 {u1[0] - outline[0]:.3f}, 오른쪽 {outline[2] - u1[2]:.3f}, 아래 {u1[1] - outline[1]:.3f}, 위 {outline[3] - u1[3]:.3f} mm")
    mount = sorted((V.mm(p0[0]), V.mm(p0[1])) for d, p0, p1 in R.b.holes if d == 30000)
    for x, y in mount:
        sub(f"고정 구멍 ({x:.3f}, {y:.3f})까지 {point_rect_distance(x, y, u1):.3f} mm")
    return L


def section_q3(R):
    L = []
    add = lambda rid, t: L.append(f"  [{rid}] {t}")
    sub = lambda t: L.append(f"       {t}")
    p = R.b.parts["Q3"]["part"]
    q3 = R.part_rect("Q3")
    L.append(f"Q3 AMS1117-3.3 (SOT-89 풋프린트, 핀 대응이 약함): {p['side']}면, CPL 중심 {V.fmt(V.mm(p['x']), V.mm(p['y']))}, 회전 {p['rot']}°, 패드 묶음 X {q3[0]:.3f}~{q3[2]:.3f}, Y {q3[1]:.3f}~{q3[3]:.3f} mm")
    L.append("  핀 네트: " + nets_text(R, "Q3", ["1", "2", "3"]))

    add("Q3-01", "출력(VDD3V3) 커패시터: Q3.2 탭(VOUT)과의 거리와 값 (종류·ESR은 파일에 없음)")
    caps = []
    for ref, comp in sorted(R.b.components.items(), key=lambda kv: V.natural_key(kv[0])):
        if ref[0] != "C":
            continue
        nets = {R.net_of(ref, pn) for pn in comp["pins"]}
        if nets == {"VDD3V3", "GND"}:
            caps.append(ref)
    tot = 0.0
    rows = []
    for ref in caps:
        hot = next(pn for pn in R.b.components[ref]["pins"] if R.net_of(ref, pn) == "VDD3V3")
        gap, cd = R.gap("Q3", "2", ref, hot)
        rows.append((gap, ref, cd))
        tot += cap_uf(R.value(ref)) or 0
    for gap, ref, cd in sorted(rows):
        sub(f"{ref} {R.value(ref)} {R.side(ref)}면: Q3.2 가장자리 간격 {gap:.3f} mm, 중심 거리 {cd:.3f} mm")
    sub(f"VDD3V3–GND 커패시터 {len(caps)}개 공칭 합계 {tot:g} µF (전체 보드, 위치 무관)")
    near = [r for g, r, c in sorted(rows) if g <= 10.0]
    sub(f"Q3.2에서 10 mm 안(표시용 선택) 커패시터: {', '.join(near) or '없음'}, 공칭 합계 {sum(cap_uf(R.value(r)) or 0 for r in near):g} µF")
    for pin in ("1", "2", "3"):
        sub(R.trace_line("Q3", pin))

    add("Q3-02", "방열 구리 면적 (AMS 열저항 표 1: 면적 vs 접합-주변 열저항)")
    tab = R.pin_roots("Q3", "2")
    win_near, win_far = rect_grow(q3, MARGIN_NEAR), rect_grow(q3, MARGIN_FAR)
    sub(f"탭(Q3.2) 네트 {R.label(tab)}: 섬 전체 층별 면적 {R.area_text(tab)}")
    sub(f"  패드 묶음 + {MARGIN_NEAR:g} mm 창 안 {R.area_text(tab, win_near)}; + {MARGIN_FAR:g} mm 창 안 {R.area_text(tab, win_far)}")
    sub(f"Q3.2 개구 면적 {(R.pad('Q3', '2')[2] - R.pad('Q3', '2')[0]) * (R.pad('Q3', '2')[3] - R.pad('Q3', '2')[1]):.2f} mm²")
    for lbl, roots in (("GND(Q3.1)", R.pin_roots("Q3", "1")), ("VCC5V(Q3.3)", R.pin_roots("Q3", "3"))):
        sub(f"{lbl} 섬 {R.area_text(roots, win_far)} (창 + {MARGIN_FAR:g} mm 안)")

    add("Q3-03", "탭 아래 비아와 내층 구리 (표 1 설명: 방열 구리층이 탭과 전기적으로 이어질 필요는 없음)")
    tabrect = R.pad("Q3", "2")
    inside = R.vias_in_rect(tabrect)
    sub(f"Q3.2 패드 안 비아 {len(inside)}개: {R.via_labels(inside)}")
    for v in inside:
        sub(f"  비아 {V.fmt(v['x'], v['y'])} 네트 {R.label([v['root']])}{' 마스크 개구' if v['exposed'] else ''}")
    sub(R.via_text("Q3", "2"))
    sub(f"Q3.2 패드 묶음 + {MARGIN_NEAR:g} mm 안 비아 전체: {R.via_labels(R.vias_in_rect(win_near))}")
    for t in R.coverage_lines(tabrect):
        sub(t)
    sub(f"패드 묶음 + {MARGIN_NEAR:g} mm 둘레")
    for t in R.coverage_lines(win_near):
        sub(t)
    return L


def section_sn(R, ref, sig_pins):
    L = []
    add = lambda rid, t: L.append(f"  [{rid}] {t}")
    sub = lambda t: L.append(f"       {t}")
    p = R.b.parts[ref]["part"]
    rect = R.part_rect(ref)
    L.append(f"{ref} {R.value(ref)}: {p['side']}면, CPL 중심 {V.fmt(V.mm(p['x']), V.mm(p['y']))}, 회전 {p['rot']}°, 패드 묶음 X {rect[0]:.3f}~{rect[2]:.3f}, Y {rect[1]:.3f}~{rect[3]:.3f} mm")
    L.append("  핀 네트: " + nets_text(R, ref, ["1", "2", "3", "4", "5"]))
    pre = ref

    add(f"{pre}-01", "VCC(5) 바이패스: VDD3V3–GND 커패시터와의 거리, 같은 면, 선 폭")
    caps = []
    for cref, comp in sorted(R.b.components.items(), key=lambda kv: V.natural_key(kv[0])):
        if cref[0] != "C":
            continue
        if {R.net_of(cref, pn) for pn in comp["pins"]} == {"VDD3V3", "GND"}:
            caps.append(cref)
    rows = []
    for cref in caps:
        hot = next(pn for pn in R.b.components[cref]["pins"] if R.net_of(cref, pn) == "VDD3V3")
        gap, cd = R.gap(ref, "5", cref, hot)
        rows.append((gap, cref, hot, cd))
    rows.sort()
    for gap, cref, hot, cd in rows[:3]:
        cold = "1" if hot == "2" else "2"
        gg = R.gap(ref, "3", cref, cold)[0]
        sub(f"{cref} {R.value(cref)}({uf_text(cap_uf(R.value(cref)))}) {R.side(cref)}면: {ref}.5 가장자리 간격 {gap:.3f} mm(중심 {cd:.3f}), {ref}.3(GND) ↔ {cref} GND 패드 {gg:.3f} mm, {ref}와 {'같은 면' if R.side(cref) == R.side(ref) else '다른 면'}")
    best = rows[0][1]
    hot = rows[0][2]
    cold = "1" if hot == "2" else "2"
    sub(f"가장 가까운 {best}의 선: " + R.trace_line(best, hot) + " | " + R.trace_line(best, cold))
    sub(R.trace_line(ref, "5"))
    sub(R.trace_line(ref, "3"))
    sub(R.via_text(ref, "3"))

    add(f"{pre}-02", "신호선 기하 (TI: 폭 8~12 mil = 0.203~0.305 mm, 90° 꺾임 피함, 길이 12 cm 미만)")
    win = rect_grow(rect, 6.0)
    for pin in sig_pins:
        roots = R.pin_roots(ref, pin)
        ds_all = [d for d in R.draws if R.draw_roots(d) & set(roots)]
        near = R.draws_in(win, roots)
        touching = R.draws_touching(ref, pin)
        length = sum(draw_length(d) for d in ds_all)
        c = corner_counts(ds_all)
        w_off = sorted({round(d["width"], 4) for d in ds_all if not (MIL8 - 1e-3 <= d["width"] <= MIL12 + 1e-3)})
        sub(f"{ref}.{pin} 네트 {R.label(roots)}: 닿는 선 폭 {width_text(touching)}; 네트 전체 선 {len(ds_all)}개, 폭 {width_text(ds_all)}, "
            f"중심선 길이 합 {length:.2f} mm, 비아 {len([v for v in R.vias if v['root'] in set(roots)])}개")
        sub(f"  8~12 mil({MIL8:.3f}~{MIL12:.3f} mm) 밖 폭: {', '.join(f'{w:.3f}' for w in w_off) or '없음'}; 꺾임 90° {c['90']}, 45° {c['45']}, 그 밖 {c['기타']}")
        for x, y, kind in corner_list(ds_all):
            if kind != "45":
                sub(f"  꺾임 {kind}{'°' if kind == '90' else ''} 위치 {V.fmt(x, y)}")
        thin = [d for d in ds_all if d["width"] < MIL8 - 1e-3]
        for d in thin[:6]:
            sub(f"  폭 {d['width']:.3f} mm 선: {V.fmt(*d['pts'][0])} → {V.fmt(*d['pts'][-1])} {LAYERS[d['layer']]}")
        sub("  " + R.trace_line(ref, pin))

    add(f"{pre}-03", "신호선 아래 끊김 없는 GND 면 (신호 배선이 놓인 층 기준, 내층 G1·G2 각각의 GND 동박 / 아무 동박 위 비율)")
    gnd_roots = set(R.pin_roots(ref, "3"))
    for pin in sig_pins:
        roots = set(R.pin_roots(ref, pin))
        for n in sorted({d["layer"] for d in R.draws if R.draw_roots(d) & roots}):
            if n not in (0, 3):
                continue
            total = 0
            under = {1: [0, 0], 2: [0, 0]}  # 내층 -> [GND 위, 아무 동박 위]
            for d in R.draws:
                if d["layer"] != n or not (R.draw_roots(d) & roots):
                    continue
                spans = {}
                V.span_object(spans, d["obj"], R.g)
                total += V.cell_count(spans)
                for adj in (1, 2):
                    for j, ss in spans.items():
                        for a_, b_ in ss:
                            for c, e, i in R.cu.index[adj].get(j, ([], []))[1]:
                                lo, hi = max(a_, c), min(b_, e)
                                if lo < hi:
                                    under[adj][1] += hi - lo
                                    if R.cu.uf.find(i) in gnd_roots:
                                        under[adj][0] += hi - lo
            if total and n == 3:
                gg = V.mm(R.g)
                for c in R.breaks_under(n, 2, roots, gnd_roots):
                    bb = [v * gg for v in c["bbox"]]
                    others = sorted({R.label([r]) for r in R.area_by_root(2, (bb[0], bb[1], bb[2], bb[3]))} - {"GND"})
                    sub(f"  {ref}.{pin} Bottom 배선 아래 G2가 GND 아님: {c['cells'] * R.cell_mm2:.3f} mm², X {bb[0]:.3f}~{bb[2]:.3f}, Y {bb[1]:.3f}~{bb[3]:.3f}, 범위 안 다른 G2 네트: {', '.join(others) or '없음(빈 곳)'}")
            if total:
                sub(f"{ref}.{pin}({R.label(list(roots))}) {LAYERS[n]} 배선 {total * R.cell_mm2:.2f} mm²: "
                    + "; ".join(f"{LAYERS[adj]}{'(바로 옆)' if adj == (1 if n == 0 else 2) else ''} GND 위 {100 * under[adj][0] / total:.1f} %, 아무 동박 위 {100 * under[adj][1] / total:.1f} %" for adj in (1, 2)))
    for t in R.coverage_lines(rect, layers=(1, 2)):
        sub(t)

    add(f"{pre}-03", f"신호선 둘레 같은 층(Bottom) GND 동박 (TI: 신호선 둘레를 GND로 채움). 패드 묶음 + {MARGIN_NEAR:g} mm 창")
    for t in R.coverage_lines(rect_grow(rect, MARGIN_NEAR), layers=(3,)):
        sub(t)

    add(f"{pre}-04", "신호선 평행 간격 (TI: 유전체 두께의 3배 이상 — 적층 정보 없음, 간격만 측정)")
    nets = [R.pin_roots(ref, pin) for pin in sig_pins]
    for i in range(len(sig_pins)):
        for j in range(i + 1, len(sig_pins)):
            sub(f"{ref}.{sig_pins[i]}({R.net_of(ref, sig_pins[i])}) ↔ {ref}.{sig_pins[j]}({R.net_of(ref, sig_pins[j])}): " + R.net_distance(nets[i], nets[j], win))
    return L


# --------------------------------------------------------------------------
# 사람이 눈으로 볼 항목
# --------------------------------------------------------------------------
def human_items(R):
    items = []

    def add(rid, title, refs, why, extra=()):
        rects = [R.part_rect(r) for r in refs] + list(extra)
        items.append((rid, title, rect_grow(rect_union(rects), 1.5), why))

    add("H-01", "U3 입력 전류 고리 (BAT_IN → C12·C13 → GND → U3 PGND)", ("U3", "C12", "C13"),
        "VIN 핀–입력 커패시터–PGND 핀의 고리 면적, 고리가 지나는 층·비아")
    add("H-02", "U3 SW 노드 → L1 → 출력 커패시터 → PGND 복귀", ("U3", "L1", "C16", "C17", "C8"),
        "SW 동박의 모양, 인덕터에서 C16·C17 GND 패드를 지나 U3.4 PGND로 돌아오는 경로")
    add("H-03", "U3 FB 분압(R8·R9·C10)과 SS(C15) 배선", ("U3", "R8", "R9", "C10", "C15"),
        "FB 선이 SW·BST 동박 근처를 지나는지, 층 사이에서 겹치는지, SS·FB 복귀가 PGND에 한 점으로 이어지는지")
    add("H-04", "U3 방열: 패드 아래·둘레의 GND 동박과 열 비아", ("U3",),
        "열 비아 배치, 패드 아래 내층 GND의 끊김", extra=[rect_grow(R.part_rect("U3"), 4.0)])
    add("H-05", "U2·Q1 전원 경로 (CN1 → Q1 → BAT_SAFE) 와 GATE 배선", ("U2", "Q1", "R5", "C1", "C2"),
        "전류가 지나는 동박 폭·병목, GATE 선이 전류 경로와 나란히 가는지, 소스 감지(SRC) 연결 위치")
    add("H-06", "U2 VCAP 커패시터 C3 위치와 Q1의 열", ("U2", "C3", "Q1"),
        "C3와 Q1 사이 열 경로, C3 아래 구리")
    add("H-07", "U1 주변 내층 GND 면과 I2C 복귀 경로", ("U1", "R2", "R3"),
        "U1 아래 GND 면 끊김, SDA·SCL 선이 지나는 면 아래의 GND, 열원(U3·L1)과의 간격")
    add("H-08", "Q3 방열 구리와 탭 아래 비아", ("Q3",),
        "탭 구리의 실제 모양, 열이 내층·반대면으로 빠지는 경로", extra=[rect_grow(R.part_rect("Q3"), 4.0)])
    add("H-09", "SN1 신호선(TXEN·TX0·SIGNAL)과 바이패스 C9", ("SN1", "C9"),
        "신호선 아래 GND 면 끊김, 바이패스 커패시터 GND 복귀 경로")
    add("H-10", "SN2 신호선(TXEN·SIGNAL·RX0)과 바이패스 C11", ("SN2", "C11"),
        "신호선 아래 GND 면 끊김, 바이패스 커패시터 GND 복귀 경로")
    return items


def section_human(R):
    L = ["파일만으로 판정하기 어려워 사람이 거버 뷰어나 아래 명령으로 눈으로 확인할 항목 (좌표는 거버 원점 mm).", ""]
    for rid, title, r, why in human_items(R):
        L.append(f"[{rid}] {title}")
        L.append(f"  볼 것: {why}")
        L.append(f"  영역: X {r[0]:.2f}~{r[2]:.2f}, Y {r[1]:.2f}~{r[3]:.2f} mm")
        L.append(f"  명령: python3 -I PCBA/order/V1.1/verify_v1_1.py --region {r[0]:.2f} {r[1]:.2f} {r[2]:.2f} {r[3]:.2f}")
    return L


# --------------------------------------------------------------------------
# 보고서
# --------------------------------------------------------------------------
def input_paths():
    return V.input_files() + [VERIFY]


def build_report():
    R = Review()
    out = [
        "확장보드 V1.1 레이아웃 데이터시트 준수 검토 측정 보고서 (layout_review_v1_1.py가 만든 파일, 직접 고치지 않음)",
        "좌표 단위 mm, 거버 원점. 이 파일은 측정값만 담고 합격·불합격 판정은 docs/LAYOUT_REVIEW_V1.1.md에 있음.",
        "패드 사각형 = 솔더마스크 개구. 선 폭 = 거버의 선(draw) 객체 폭, '닿는 배선' = 선 중심선이 두께만큼 부푼 모양이 개구에 닿고 같은 동박 섬인 선.",
        "'동박 영역(면)' = 거버의 영역(G36/G37) 객체. 동박 면적 = 0.01 mm 격자에서 센 값(소수 둘째 자리). 비아 = 지름 0.3 mm 구멍.",
        f"보고 선택값(판정 기준 아님): 비아 반경 {', '.join(f'{r:g}' for r in VIA_RADII)} mm, 둘레 창 {MARGIN_NEAR:g}·{MARGIN_FAR:g} mm, 빈 곳 개별 표시 {VOID_REPORT_MIN:g} mm² 이상.",
        "",
        "== 0. 입력 파일 SHA-256",
    ]
    out += [f"  {V.sha256(p)}  {p.relative_to(ROOT).as_posix()}" for p in input_paths()]
    out += ["", "== 1. U3 TPS566238 (벅 레귤레이터)"] + section_u3(R)
    out += ["", "== 2. U2 LM74502 + Q1 AOSP36326C (역접속 보호)"] + section_u2(R)
    out += ["", "== 3. U1 QMI8658A (IMU)"] + section_u1(R)
    out += ["", "== 4. Q3 AMS1117-3.3 (LDO)"] + section_q3(R)
    out += ["", "== 5. SN1 SN74LVC1G126"] + section_sn(R, "SN1", ["1", "2", "4"])
    out += ["", "== 6. SN2 SN74LVC1G125"] + section_sn(R, "SN2", ["1", "2", "4"])
    out += ["", "== 7. 사람이 눈으로 볼 항목"] + section_human(R)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# 자체 시험
# --------------------------------------------------------------------------
def self_test():
    failures = []

    def check(name, ok):
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            failures.append(name)

    near = lambda a, b, t=1e-9: abs(a - b) <= t

    check("rect gap: side by side", near(rect_gap((0, 0, 1, 1), (3, 0, 4, 1)), 2.0))
    check("rect gap: diagonal", near(rect_gap((0, 0, 1, 1), (4, 5, 6, 7)), 5.0))
    check("rect gap: overlap is 0", rect_gap((0, 0, 2, 2), (1, 1, 3, 3)) == 0.0)
    check("rect centre", rect_centre((0, 2, 4, 6)) == (2.0, 4.0))
    check("segment hits rect", segment_hits_rect((-1, 0.5), (2, 0.5), (0, 0, 1, 1)) and not segment_hits_rect((-1, 2), (2, 2), (0, 0, 1, 1)))
    check("segment-rect distance", near(seg_rect_distance((-2, 3), (2, 3), (0, 0, 1, 1)), 2.0))
    check("segment-rect distance diagonal", near(seg_rect_distance((2, 2), (3, 3), (0, 0, 1, 1)), math.sqrt(2)))

    pad = (0.0, 0.0, 1.0, 1.0)
    wide = {"width": 0.5, "pts": [(-3.0, 0.5), (0.5, 0.5)]}
    thin = {"width": 0.2, "pts": [(2.0, -1.0), (2.0, 3.0)]}
    side = {"width": 0.4, "pts": [(-3.0, 1.15), (3.0, 1.15)]}   # 중심선이 패드에서 0.15, 반폭 0.2 → 닿음
    miss = {"width": 0.2, "pts": [(-3.0, 1.15), (3.0, 1.15)]}   # 반폭 0.1 < 0.15 → 안 닿음
    check("trace pickup: ends on pad", draw_touches(wide, pad))
    check("trace pickup: passes far away", not draw_touches(thin, pad))
    check("trace pickup: width reaches pad", draw_touches(side, pad) and not draw_touches(miss, pad))
    check("width text", width_text([wide, side, wide]) == "0.400×1, 0.500×2")
    check("draw length", near(draw_length(thin), 4.0))

    vias = [{"x": 0.5, "y": 2.0}, {"x": 5.0, "y": 0.5}, {"x": -1.0, "y": 0.5}]
    check("via radius: 1.0 mm", [round(d, 3) for d, _ in vias_within(vias, pad, 1.0)] == [1.0, 1.0])
    check("via radius: 0.5 mm", vias_within(vias, pad, 0.5) == [])
    check("via radius: 5 mm sorted", [v["x"] for _, v in vias_within(vias, pad, 5.0)] == [-1.0, 0.5, 5.0])

    sq = {"width": 0.2, "pts": [(0, 0), (1, 0), (1, 1)]}
    diag = {"width": 0.2, "pts": [(0, 0), (1, 0), (2, 1)]}
    check("corner: 90 degrees", corner_counts([sq]) == {"90": 1, "45": 0, "기타": 0})
    check("corner: 45 degree bend", corner_counts([diag]) == {"90": 0, "45": 1, "기타": 0})
    check("corner: straight is no corner", corner_counts([{"width": 0.2, "pts": [(0, 0), (1, 0), (2, 0)]}]) == {"90": 0, "45": 0, "기타": 0})

    comps = span_components({0: [(0, 3)], 1: [(1, 2)], 2: [(10, 12)], 5: [(0, 1)]})
    check("span components", [c["cells"] for c in comps] == [4, 2, 1] and comps[0]["bbox"] == [0, 0, 3, 2])
    check("row distance", rows_distance({0: [(0, 2)]}, {0: [(5, 6)]}, 100) == 300.0)
    check("row distance across rows", near(rows_distance({0: [(0, 2)]}, {3: [(0, 2)]}, 100), 200.0))
    check("row distance: touching cells", rows_distance({0: [(0, 2)]}, {1: [(1, 3)]}, 100) == 0.0)

    # 동박 조각 자르기: 합성 층
    synth = {0: [(0, 10)], 1: [(0, 10)], 2: [(4, 6)]}
    win = {}
    V.span_rect(win, 2 * 100, 0 * 100, 8 * 100, 2 * 100, 100)  # cells 2..8(열), 행 0..1
    clipped = V.clip_cells(synth, win)
    check("area clip: window cells", V.cell_count(clipped) == 12)
    check("cap value parse", cap_uf("100nf/25V") == 0.1 and cap_uf("22uF") == 22.0 and cap_uf("rvt1e221m0607") is None)

    # 공개된 파일의 고정 사실
    R = Review()
    check("files: U3 on Bottom, 9 pads with openings", R.side("U3") == "Bottom" and all(R.pads("U3", str(i)) for i in range(1, 10)))
    check("files: U3.5 and U3.6 on BAT_IN", R.net_of("U3", "5") == "BAT_IN" and R.net_of("U3", "6") == "BAT_IN")
    check("files: U3.5 and U3.6 same copper island", R.pin_roots("U3", "5") == R.pin_roots("U3", "6"))
    check("files: U3.4 on GND", R.net_of("U3", "4") == "GND" and R.label(R.pin_roots("U3", "4")) == "GND")
    check("files: SW node is U3.8, C8.2, L1.1", R.net_of("U3", "8") == R.net_of("C8", "2") == R.net_of("L1", "1"))
    check("files: 241 vias of 0.3 mm", len(R.vias) == 241)
    check("files: pad rect of U3.1", abs(rect_centre(R.pad("U3", "1"))[0] - 32.868) < 0.05 and abs(rect_centre(R.pad("U3", "1"))[1] - 30.396) < 0.05)
    check("files: C12 pin 2 is the BAT_IN pad", R.net_of("C12", "2") == "BAT_IN" and rect_centre(R.pad("C12", "2"))[1] < 30.175)
    check("files: all-copper layer count is 4", len(R.cu.index) == 4)
    return failures


# --------------------------------------------------------------------------
def main(argv):
    if argv == ["--self-test"]:
        failures = self_test()
        print("self-test:", "OK" if not failures else f"{len(failures)} failed")
        return 1 if failures else 0
    if argv == ["--check"]:
        fresh = build_report().encode("utf-8")
        if REPORT.exists() and REPORT.read_bytes() == fresh:
            print(f"OK: {REPORT.name} matches a fresh run.")
            return 0
        print(f"DIFFERENT: {REPORT.name} does not match a fresh run.", file=sys.stderr)
        return 1
    if not argv:
        data = build_report().encode("utf-8")
        REPORT.write_bytes(data)
        print(f"wrote {REPORT.relative_to(ROOT).as_posix()} ({len(data)} bytes)")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

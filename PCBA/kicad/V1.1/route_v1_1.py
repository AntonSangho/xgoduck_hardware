"""확장보드 V1.1 KiCad PCB 배선 옮기기 (이슈 #36). `make_pcb_v1_1.py`가 불러 쓰는 모듈이며 혼자 실행하지 않는다.

원본 거버 4개 동박층(`.GTL` 윗면, `.G1` 내층1 Power, `.G2` 내층2 GND, `.GBL` 아랫면)과 드릴 파일에서
- 선(D01)을 트랙(`segment`)으로,
- Ø0.3 드릴 구멍 241개를 비아(`via`)로,
- 채움 영역(G36, 극성 LPD/LPC를 파일 순서대로 겹친 것)을 존(`zone`)으로 옮긴다.
존의 `filled_polygon`에는 원본 채움 모양을 그대로 넣는다(KiCad가 다시 채우면 모양이 바뀐다: docs/KICAD_ROUTING_V1.1.md).

네트는 동박이 보드 패드와 이어진 관계로만 정한다. 패드에 이어지지 않은 동박, 서로 다른 네트가 붙은 동박 섬(단락),
한 네트가 여러 섬으로 갈라진 곳(끊김)은 고치거나 감추지 않고 보고서(routing_check_report.txt)에 나열한다.

표준 라이브러리만 쓰고 같은 입력이면 출력이 바이트 단위로 같다. 좌표는 거버 1e-4 mm 정수(Y 위쪽)를 쓰고,
KiCad 좌표(Y 아래쪽)는 `make_pcb_v1_1.py`의 원점 (100, 150)으로 옮긴다.
"""
import sys

sys.dont_write_bytecode = True

import bisect
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent

# `make_pcb_v1_1.py`가 `bind()`로 넣어 준다(같은 Q 클래스·원점·uuid 규칙을 쓰기 위해).
V = FP = Q = num = uid = None
ORIGIN = (100.0, 150.0)


def bind(fp, q, num_fn, uid_fn, origin):
    global V, FP, Q, num, uid, ORIGIN
    FP, V, Q, num, uid, ORIGIN = fp, fp.V, q, num_fn, uid_fn, origin


# --------------------------------------------------------------------------
# 상수와 조사 결과 (T1). 값마다 출처를 적는다.
# --------------------------------------------------------------------------
UNIT = 10000  # 1e-4 mm (거버 4.4 정수, verify_v1_1.UNIT)
# 동박층: (거버 확장자, KiCad 층 이름). G1 = Layer_Physical_Order 2(Power), G2 = 3(GND): 헤더 주석 [원본]
COPPER = (("GTL", "F.Cu"), ("G1", "In1.Cu"), ("G2", "In2.Cu"), ("GBL", "B.Cu"))
LAYER_NAME = {e: k for e, k in COPPER}
LAYER_INDEX = {e: i for i, (e, _) in enumerate(COPPER)}
MASK_EXT = {"GTL": "GTS", "GBL": "GBS"}  # 바깥층의 솔더마스크 거버 [원본]
VIA_DIAMETER, VIA_DRILL = 0.5, 0.3  # 드릴 Ø0.3(드릴 파일 241개), 모든 층의 D74 플래시 Ø0.5(.GTL/.G1/.G2/.GBL) [원본]
VIA_DRILL_UNITS = 3000  # 드릴 파일의 Ø0.3 (1e-4 mm)
VIA_POS_TOL = 0.01  # mm, 비아 중심(동박 플래시) ↔ 드릴 좌표 허용차. 드릴 파일은 0.01 mm 단위 [원본]
VIA_OPEN_MIN = 0.5  # 비아 패드 면적 중 마스크 개구가 덮는 비율이 이 이상이면 '열림'. 그 미만이면 덮임(일부만 겹치면 따로 센다)
GRIDS = (100, 80)  # 네트 판정에 쓰는 격자(1e-4 mm). 첫 번째가 기준. verify_v1_1은 (100, 80, 125)
FILL_GRID = 50  # 0.005 mm: 정확한 벡터 모양을 못 쓰는 채움의 윤곽을 따는 격자
SIMPLIFY_TOL = 0.005  # mm, 따낸 윤곽을 줄일 때 허용하는 벗어남
EXACT_XOR_MAX = 0  # 벡터 모양과 원본 채움의 래스터(0.01 mm) 차이 셀 수가 이 값을 넘으면 래스터 경로로 돌린다
DIFF_GRID = 100  # 0.01 mm: 동박 차이 측정 격자
DIFF_CLUSTER_AREA = 0.01  # mm², 이 이상인 차이 덩어리를 나열한다
DIFF_CLUSTER_WIDTH = 0.05  # mm, 덩어리의 경계 상자 짧은 변이 이 이상이면 면적이 작아도 나열한다
DIFF_TOLERANCE_PCT = 0.5  # %, 층별 XOR 면적이 원본 동박 면적의 이 값을 넘으면 점검 실패
DIFF_LIST_MAX = 12  # 층마다 나열할 덩어리 수의 상한(나머지는 개수와 면적만)

# 존 설정. 원본(Altium)의 규칙은 거버에서 추정한 가정이다(docs/KICAD_ROUTING_V1.1.md 확인 필요):
ZONE_PRIORITY = {"GTL": 0, "G1": 0, "G2": 0, "GBL": 0}
ZONE_MIN_THICKNESS = 0.1524  # mm, 채움 선 굵기 D10 (.GTL 가장 가는 선) [추정]
ZONE_HATCH = 0.5  # 윤곽 해치 표시용(채움에는 영향 없음)
ZONE_THERMAL_GAP = 0.254  # mm, 간격 분포의 두 번째 값. 패드 연결이 직접(yes)이라 쓰이지 않는다 [추정]
ZONE_THERMAL_BRIDGE = 0.254  # mm [추정]
ZONE_CLEARANCE = 0.1524  # mm, 컷아웃 − 패드 간격의 최빈값(0.152: 95개, 0.254: 78개) [추정, 보고서 2절]


def mm(v):
    return v / UNIT


# --------------------------------------------------------------------------
# 거버 읽기와 분류
# --------------------------------------------------------------------------
def load_layers():
    """동박 4층의 객체(파일 순서)와 드릴: ({확장자: [객체]}, holes)."""
    return {e: V.load_gerber(e) for e, _ in COPPER}, V.load_drills()


def split_objects(objects):
    """객체를 파일 순서 번호와 함께 채움 영역(region), 선(draw), 플래시(flash)로 나눈다."""
    regions, draws, flashes = [], [], []
    for i, o in enumerate(objects):
        if o[0] == "region":
            regions.append((i, o))
        elif o[0] == "draw":
            draws.append((i, o))
        else:
            flashes.append((i, o))
    return regions, draws, flashes


def ring_clean(pts):
    """닫는 끝점 반복과 이웃한 같은 점을 없앤 고리(정수 좌표)."""
    out = []
    for p in pts:
        p = (round(p[0]), round(p[1])) if all(abs(c - round(c)) < 1e-9 for c in p) else p
        if not out or p != out[-1]:
            out.append(p)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def ring_bbox(r):
    xs, ys = [p[0] for p in r], [p[1] for p in r]
    return (min(xs), min(ys), max(xs), max(ys))


def bbox_overlap(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def signed_area(r):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1])) / 2


def _orient(a, b, c):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > 0) - (v < 0)


def _on_seg(a, b, p):
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def segments_touch(a, b, c, d):
    """닫힌 선분 ab와 cd가 만나는가(끝점만 닿아도 참). 정수 좌표면 정확하다."""
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    return (o1 == 0 and _on_seg(a, b, c)) or (o2 == 0 and _on_seg(a, b, d)) or (o3 == 0 and _on_seg(c, d, a)) or (o4 == 0 and _on_seg(c, d, b))


def point_in_ring(p, r):
    """(1 안, 0 경계, -1 밖). 정수 좌표면 정확하다."""
    inside = False
    px, py = p
    for a, b in zip(r, r[1:] + r[:1]):
        if _orient(a, b, p) == 0 and _on_seg(a, b, p):
            return 0
        if (a[1] > py) != (b[1] > py):
            x = a[0] + (py - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if px < x:
                inside = not inside
    return 1 if inside else -1


def ring_relation(a, b, bba=None, bbb=None):
    """두 고리의 관계: "disjoint", "a_in_b", "b_in_a", "touch"(선분이 만나거나 겹침)."""
    bba, bbb = bba or ring_bbox(a), bbb or ring_bbox(b)
    if not bbox_overlap(bba, bbb):
        return "disjoint"
    ea, eb = list(zip(a, a[1:] + a[:1])), list(zip(b, b[1:] + b[:1]))
    for p, q in ea:
        if max(p[0], q[0]) < bbb[0] or min(p[0], q[0]) > bbb[2] or max(p[1], q[1]) < bbb[1] or min(p[1], q[1]) > bbb[3]:
            continue
        for r_, s in eb:
            if max(r_[0], s[0]) < min(p[0], q[0]) or min(r_[0], s[0]) > max(p[0], q[0]):
                continue
            if max(r_[1], s[1]) < min(p[1], q[1]) or min(r_[1], s[1]) > max(p[1], q[1]):
                continue
            if segments_touch(p, q, r_, s):
                return "touch"
    if point_in_ring(a[0], b) == 1:
        return "a_in_b"
    if point_in_ring(b[0], a) == 1:
        return "b_in_a"
    return "disjoint"


def contour_items(regions):
    """region 객체들의 윤곽을 하나씩 (파일 순서, 극성, 고리, 경계 상자)로 펼친다. 한 region의 윤곽들은 서로 합집합이다."""
    items = []
    for i, o in regions:
        for c in o[2]:
            r = ring_clean(c)
            if len(r) >= 3 and signed_area(r) != 0:
                items.append({"order": i, "dark": o[1], "ring": r, "bbox": ring_bbox(r)})
    return items


def classify_pour(regions):
    """채움을 '정확한 벡터 모양'과 '래스터로 따야 하는 나머지'로 나눈다.

    정확한 모양: 한 LPD 윤곽 C, 그 뒤(파일 순서)에 오는 LPC 윤곽 중 C 안쪽에 완전히 들어 있고 서로 닿지 않는 것들이 구멍.
    C와 겹치는 다른 LPD 윤곽(구멍 안에 들어 있는 것은 제외), 경계를 가로지르는 LPC, 서로 닿는 구멍이 하나라도 있으면
    C는 정확한 모양으로 쓰지 않는다. 반환: (exact 목록, 나머지 윤곽 목록, 통계).
    """
    items = contour_items(regions)
    darks = [c for c in items if c["dark"]]
    clears = [c for c in items if not c["dark"]]
    taint = set()
    holes = {}
    for ci, c in enumerate(darks):
        hs = []
        for k in clears:
            if k["order"] <= c["order"] or not bbox_overlap(c["bbox"], k["bbox"]):
                continue
            rel = ring_relation(k["ring"], c["ring"], k["bbox"], c["bbox"])
            if rel == "a_in_b":
                hs.append(k)
            elif rel != "disjoint":
                taint.add(ci)
        holes[ci] = hs
        # 구멍끼리 닿거나 겹치거나 포함하면 정확한 모양이 아니다
        for x in range(len(hs)):
            for y in range(x + 1, len(hs)):
                if ring_relation(hs[x]["ring"], hs[y]["ring"], hs[x]["bbox"], hs[y]["bbox"]) != "disjoint":
                    taint.add(ci)
    for ci in range(len(darks)):
        for cj in range(ci + 1, len(darks)):
            a, b = darks[ci], darks[cj]
            if not bbox_overlap(a["bbox"], b["bbox"]):
                continue
            rel = ring_relation(a["ring"], b["ring"], a["bbox"], b["bbox"])
            if rel == "disjoint":
                continue
            if rel == "a_in_b":  # 구멍 안에 들어 있는 LPD는 C의 동박과 겹치지 않는다
                inner_ok = any(ring_relation(a["ring"], h["ring"], a["bbox"], h["bbox"]) == "a_in_b" for h in holes[cj])
            elif rel == "b_in_a":
                inner_ok = any(ring_relation(b["ring"], h["ring"], b["bbox"], h["bbox"]) == "a_in_b" for h in holes[ci])
            else:
                inner_ok = False
            if not inner_ok:
                taint.update((ci, cj))
    exact, used = [], set()
    for ci, c in enumerate(darks):
        if ci in taint:
            continue
        exact.append({"order": c["order"], "outer": c["ring"], "holes": [h["ring"] for h in holes[ci]]})
        used.add(id(c))
        used.update(id(h) for h in holes[ci])
    rest = [c for c in items if id(c) not in used]
    stats = {"dark": len(darks), "clear": len(clears), "exact": len(exact), "tainted": len(taint), "holes": sum(len(e["holes"]) for e in exact)}
    return exact, rest, stats


# --------------------------------------------------------------------------
# 구멍이 있는 다각형 → KiCad `filled_polygon` 한 고리(구멍마다 '다리'로 바깥 고리에 이어 붙인다)
# --------------------------------------------------------------------------
def orient_ring(r, ccw):
    return r if (signed_area(r) > 0) == ccw else r[::-1]


def _bridge_ok(o, h, edges, outer, holes):
    """선분 o-h가 어느 변과도 끝점 밖에서 만나지 않고 다각형 안쪽(구멍 밖)에 놓이는가."""
    for p, q in edges:
        if p in (o, h) or q in (o, h):
            continue
        if segments_touch(o, h, p, q):
            return False
    mid = ((o[0] + h[0]) / 2, (o[1] + h[1]) / 2)
    if point_in_ring(mid, outer) != 1:
        return False
    return all(point_in_ring(mid, hole) == -1 for hole in holes)


def fracture(outer, holes):
    """바깥 고리와 구멍 고리들을 다리로 이어 붙인 하나의 고리(시작점 반복 없음). 넓이는 바깥 − 구멍들과 같다."""
    outer = orient_ring(list(outer), True)
    holes = [orient_ring(list(h), False) for h in holes]
    merged = list(outer)
    pending = sorted(holes, key=lambda h: (min(p[0] for p in h), min(p[1] for p in h)))
    while pending:
        hole = pending.pop(0)
        edges = list(zip(merged, merged[1:] + merged[:1])) + list(zip(hole, hole[1:] + hole[:1]))
        for other in pending:
            edges += list(zip(other, other[1:] + other[:1]))
        cand = sorted(
            ((hx - mx) ** 2 + (hy - my) ** 2, i, j)
            for i, (hx, hy) in enumerate(hole)
            for j, (mx, my) in enumerate(merged)
        )
        for _, i, j in cand:
            if _bridge_ok(merged[j], hole[i], edges, outer, holes):
                merged = merged[: j + 1] + hole[i:] + hole[: i + 1] + [merged[j]] + merged[j + 1 :]
                break
        else:
            raise ValueError("구멍을 바깥 고리에 이을 다리를 찾지 못함")
    return merged


def area_with_holes(outer, holes):
    return abs(signed_area(outer)) - sum(abs(signed_area(h)) for h in holes)


# --------------------------------------------------------------------------
# 래스터 ↔ 윤곽 (정확한 벡터 모양을 쓸 수 없는 채움용)
# --------------------------------------------------------------------------
def raster_components(raster, g):
    """래스터({행: [(a, b)]})를 4방향으로 이어진 덩어리로 나눈다: [{행: [(a, b)]}], 넓이 큰 순이 아니라 (행, 열) 순서."""
    cu = V.Copper([raster], [], g)
    comps = {}
    for j in sorted(cu.index[0]):
        for a, b, i in cu.index[0][j][1]:
            comps.setdefault(cu.uf.find(i), {}).setdefault(j, []).append((a, b))
    return [comps[k] for k in sorted(comps, key=lambda k: min((j, s[0][0]) for j, s in comps[k].items()))]


def trace_raster(comp, g):
    """덩어리의 경계를 닫힌 고리들로 딴다: (바깥 고리들 반시계, 구멍 고리들 시계). 좌표는 1e-4 mm(실수)."""
    edges = {}  # 시작점 -> [끝점], 안쪽이 왼쪽

    def add(p, q):
        edges.setdefault(p, []).append(q)

    for j, spans in comp.items():
        below, above = comp.get(j - 1, []), comp.get(j + 1, [])
        for a, b in spans:
            add((a, j + 1), (a, j))  # 왼쪽 변: 아래로
            add((b, j), (b, j + 1))  # 오른쪽 변: 위로
            for x0, x1 in V.subtract_spans([(a, b)], below):
                add((x0, j), (x1, j))  # 아래 변: +x
            for x0, x1 in V.subtract_spans([(a, b)], above):
                add((x1, j + 1), (x0, j + 1))  # 위 변: -x
    loops = []
    while edges:
        start = min(edges)
        pts = [start]
        cur, prev = edges[start].pop(), start
        if not edges[start]:
            del edges[start]
        while cur != start:
            pts.append(cur)
            outs = edges[cur]
            if len(outs) > 1:  # 대각으로 맞닿은 꼭짓점: 왼쪽으로 꺾어 4방향 연결을 유지한다
                din = (cur[0] - prev[0], cur[1] - prev[1])

                def turn(q):
                    dout = (q[0] - cur[0], q[1] - cur[1])
                    cr = din[0] * dout[1] - din[1] * dout[0]
                    return -1 if cr > 0 else (1 if cr < 0 else 0)  # 왼쪽 꺾임이 가장 앞

                outs.sort(key=turn)
            nxt = outs.pop(0)
            if not outs:
                del edges[cur]
            prev, cur = cur, nxt
        loops.append(pts)
    outer, hole = [], []
    for pts in loops:
        pts = drop_collinear(pts)
        real = [(x * g, y * g) for x, y in pts]
        (outer if signed_area(real) > 0 else hole).append(real)
    return outer, hole


def drop_collinear(pts):
    out = []
    n = len(pts)
    for i in range(n):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) != 0:
            out.append(b)
    return out


def simplify(ring, tol_units):
    """DP로 윤곽에서 tol(1e-4 mm) 넘게 벗어나지 않게 줄이고 1e-4 mm 정수로 맞춘다."""
    tol = tol_units / UNIT
    mmr = [(x / UNIT, y / UNIT) for x, y in ring]
    s = FP.simplify_ring(mmr, tol)
    out = []
    for x, y in s:
        p = (round(x * UNIT), round(y * UNIT))
        if not out or p != out[-1]:
            out.append(p)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


# --------------------------------------------------------------------------
# 채움 섬 만들기 (T3): 정확한 벡터 모양 + 래스터로 딴 나머지
# --------------------------------------------------------------------------
def island_objects(isl):
    return [("region", True, [isl["outer"]])] + [("region", False, [h]) for h in isl["holes"]]


def island_raster(isl, g):
    """채움 섬(바깥 고리 + 구멍들)의 래스터."""
    return V.rasterise(island_objects(isl), g)


def raster_cells(r):
    return sum(b - a for spans in r.values() for a, b in spans)


def raster_union(rasters):
    out = {}
    for r in rasters:
        for j, s in r.items():
            out[j] = V.merge_spans(out[j] + s) if j in out else list(s)
    return out


def xor_raster(a, b):
    """두 래스터의 대칭차({행: [(a, b)]})."""
    out = {}
    for j in set(a) | set(b):
        sa, sb = a.get(j, []), b.get(j, [])
        d = (V.subtract_spans(sa, sb) + V.subtract_spans(sb, sa)) if sa and sb else list(sa or sb)
        if d:
            out[j] = V.merge_spans(d)
    return out


def _finish(isl):
    isl["area"] = area_with_holes(isl["outer"], isl["holes"]) / UNIT / UNIT
    isl["fracture"] = fracture(isl["outer"], isl["holes"]) if isl["holes"] else orient_ring(list(isl["outer"]), True)
    isl["bbox"] = ring_bbox(isl["outer"])
    return isl


def raster_islands(ext, rest):
    """남은 윤곽을 파일 순서대로 겹쳐 0.005 mm 격자에서 경계를 따고 줄인 섬들."""
    objs = [("region", c["dark"], [c["ring"]]) for c in sorted(rest, key=lambda c: c["order"])]
    out = []
    if not objs:
        return out
    fine = V.rasterise(objs, FILL_GRID)
    for comp in raster_components(fine, FILL_GRID):
        outer, holes = trace_raster(comp, FILL_GRID)
        if len(outer) != 1:
            raise ValueError(f"{ext}: 래스터 덩어리의 바깥 윤곽이 {len(outer)}개")
        o = simplify(outer[0], SIMPLIFY_TOL * UNIT)
        hs = [r for r in (simplify(h, SIMPLIFY_TOL * UNIT) for h in holes) if len(r) >= 3]
        out.append({"layer": ext, "outer": o, "holes": hs, "order": -1, "path": "raster"})
    return out


def build_islands(ext, regions):
    """한 층의 채움 섬들(위에서 아래, 왼쪽에서 오른쪽 순서). 원본 채움의 래스터와 어긋나면 모두 래스터 경로로 돌린다.

    섬: layer, outer, holes, fracture(한 고리), area(mm²), bbox, path("vector"|"raster"), order(파일 순서), raster_xor(셀).
    """
    full = V.rasterise([o for _, o in regions], DIFF_GRID)  # 원본 채움: G36 LPD/LPC를 파일 순서대로 겹친 것
    exact, rest, stats = classify_pour(regions)
    islands = [{"layer": ext, "outer": e["outer"], "holes": e["holes"], "order": e["order"], "path": "vector"} for e in exact]

    def total(isls, rest_):
        rs = [island_raster(i, DIFF_GRID) for i in isls]
        rs += [V.rasterise([("region", c["dark"], [c["ring"]]) for c in sorted(rest_, key=lambda c: c["order"])], DIFF_GRID)] if rest_ else []
        return raster_union(rs)

    diff = raster_cells(xor_raster(full, total(islands, rest)))
    multi = sum(1 for i in islands if len(raster_components(island_raster(i, DIFF_GRID), DIFF_GRID)) != 1)
    stats["vector_xor_cells"], stats["vector_multi"] = diff, multi
    if diff > EXACT_XOR_MAX or multi:
        # 정확한 모양이 원본 래스터와 다르다: 이 층은 전부 래스터 경로로 돌린다
        islands, rest = [], contour_items(regions)
    islands += raster_islands(ext, rest)
    for isl in islands:
        _finish(isl)
    islands.sort(key=lambda i: (i["bbox"][1], i["bbox"][0], i["order"]))
    stats["islands"] = len(islands)
    stats["raster_islands"] = sum(1 for i in islands if i["path"] == "raster")
    return islands, stats


# --------------------------------------------------------------------------
# 트랙·비아 (T1, T2)
# --------------------------------------------------------------------------
def build_tracks(ext, draws):
    """D01 선(폴리라인)을 선분 하나씩: {layer, path(파일 순서 번호), k, p, q, width}. 길이 0인 선분은 zero에 따로 모은다."""
    segs, zero = [], []
    for pi, (order, o) in enumerate(draws):
        if not o[1]:
            raise ValueError(f"{ext}: 극성이 LPC인 선은 지원하지 않음")
        for k, (p, q) in enumerate(zip(o[3], o[3][1:])):
            rec = {"layer": ext, "path": pi, "order": order, "k": k, "p": (round(p[0]), round(p[1])), "q": (round(q[0]), round(q[1])), "width": o[2]}
            (zero if rec["p"] == rec["q"] else segs).append(rec)
    return segs, zero


def build_vias(layers, holes, mask_rasters):
    """Ø0.3 드릴 구멍마다 비아 하나. 위치는 동박 D74 플래시 중심(층마다 구멍에 가장 가까운 것), 마스크는 .GTS/.GBS 개구에서 정한다.

    반환: (비아 목록, 문제 목록). 비아: x, y(1e-4 mm), hole(드릴 번호), dist(mm), spread(층 사이 위치 차이 mm), mask{"Top","Bottom"}(개구 비율).
    """
    flashes = {}
    for ext, _ in COPPER:
        flashes[ext] = [(o[3], o[4]) for o in layers[ext] if o[0] == "flash" and o[2] == "C" and o[5] == (round(VIA_DIAMETER * UNIT),)]
    problems, vias = [], []
    for hi, (d, p0, p1) in enumerate(holes):
        if d != VIA_DRILL_UNITS:
            continue
        per = {}
        for ext, _ in COPPER:
            best = min(flashes[ext], key=lambda f: math.hypot(f[0] - p0[0], f[1] - p0[1]), default=None)
            if best is None or math.hypot(best[0] - p0[0], best[1] - p0[1]) / UNIT > VIA_POS_TOL:
                problems.append(f"비아 ({mm(p0[0]):.2f}, {mm(p0[1]):.2f}): {ext}에 Ø{VIA_DIAMETER:g} 플래시가 0.01 mm 안에 없음")
            else:
                per[ext] = best
        if not per:
            continue
        x, y = per.get("GTL") or next(iter(per.values()))
        spread = max(math.hypot(f[0] - x, f[1] - y) for f in per.values()) / UNIT
        cover = {}
        for side, ext in (("Top", "GTS"), ("Bottom", "GBS")):
            cover[side] = disk_coverage(mask_rasters[ext], x, y, round(VIA_DIAMETER * UNIT / 2))
        vias.append({"x": x, "y": y, "hole": hi, "dist": math.hypot(x - p0[0], y - p0[1]) / UNIT, "spread": spread, "mask": cover, "layers": sorted(per)})
    vias.sort(key=lambda v: (v["y"], v["x"]))
    return vias, problems


def disk_coverage(raster, x, y, r, g=DIFF_GRID):
    """반지름 r(1e-4 mm) 원판 안의 격자 셀 중 래스터로 덮인 비율."""
    spans = {}
    V.span_capsule(spans, (x, y), (x, y), r, g)
    tot = cov = 0
    for j, ss in spans.items():
        row = raster.get(j, ())
        for a, b in ss:
            tot += b - a
            for p, q in row:
                lo, hi = max(a, p), min(b, q)
                if hi > lo:
                    cov += hi - lo
    return cov / tot if tot else 0.0


# --------------------------------------------------------------------------
# 네트: 동박이 보드 패드에 이어진 관계로만 정한다 (T2)
# --------------------------------------------------------------------------
def pad_spans(p, g):
    """보드 패드(read_pcb의 거버 좌표 mm)의 래스터 줄(1e-4 mm 격자 g)."""
    sp = {}
    x, y = p["x"] * UNIT, p["y"] * UNIT
    if p["poly"]:
        V.span_polygon(sp, [(a * UNIT, b * UNIT) for a, b in p["poly"]], g)
    elif p["shape"] == "rect":
        V.span_rect(sp, x - p["w"] * UNIT / 2, y - p["h"] * UNIT / 2, x + p["w"] * UNIT / 2, y + p["h"] * UNIT / 2, g)
    elif p["shape"] == "circle":
        V.span_capsule(sp, (x, y), (x, y), p["w"] * UNIT / 2, g)
    else:  # oval
        w, h = p["w"] * UNIT, p["h"] * UNIT
        r = min(w, h) / 2
        ex, ey = max(w / 2 - r, 0), max(h / 2 - r, 0)
        V.span_capsule(sp, (x - ex, y - ey), (x + ex, y + ey), r, g)
    return sp


def pad_layers(p):
    """패드의 구리가 있는 원본 층 확장자."""
    ls = p["layers"]
    out = []
    for ext, name in COPPER:
        if name in ls or "*.Cu" in ls:
            out.append(ext)
    return out


class Netting:
    """한 격자에서의 동박 연결과 패드↔섬 대응."""

    def __init__(self, layers, holes, model, nets_of_pin, nonpolar, g):
        self.g = g
        self.holes = holes
        rasters = [V.rasterise(layers[e], g) for e, _ in COPPER]
        self.cu = V.Copper(rasters, holes, g)
        self.nonpolar = nonpolar
        pin_islands = {}
        self.pad_roots = {}
        for f in model["footprints"]:
            if f["board_only"]:
                continue
            for p in f["pads"]:
                if p["pin"] == "":
                    continue
                roots = set()
                sp = pad_spans(p, g)
                for ext in pad_layers(p):
                    roots |= {self.cu.uf.find(r) for r in self.cu.roots(LAYER_INDEX[ext], sp)}
                if p["drill"]:
                    for n_, h in enumerate(holes):
                        hx, hy = mm(h[1][0] + h[2][0]) / 2, mm(h[1][1] + h[2][1]) / 2
                        if math.hypot(hx - p["x"], hy - p["y"]) < 0.1:
                            roots.add(self.cu.uf.find(self.cu.hole_nodes[n_]))
                pin_islands.setdefault((f["ref"], p["pin"]), set()).update(roots)
                self.pad_roots[(f["ref"], p["pin"], round(p["x"], 4), round(p["y"], 4))] = roots
        nets = {}
        for pin, name in nets_of_pin.items():
            nets.setdefault(name, []).append(pin)
        self.nets = nets
        self.raw = {k: set(v) for k, v in pin_islands.items()}
        # 무극성 2핀 부품은 1·2번 순서에 의미가 없다. verify_v1_1과 같은 규칙으로 동박이 정하는 쪽을 따른다(바뀐 부품은 보고)
        oriented = {k: set(v) for k, v in pin_islands.items()}
        V.orient_nonpolar(oriented, nets, nonpolar)
        self.swapped = sorted((r for r in nonpolar if oriented.get((r, "1")) != self.raw.get((r, "1"))), key=V.natural_key)
        self.pin_islands = oriented
        self.classes, self.opens, self.shorts = V.compare_nets(nets, oriented)
        net_of = nets_of_pin
        self.island_nets = {}
        for pin, roots in oriented.items():
            for r in roots:
                self.island_nets.setdefault(self.cu.uf.find(r), set()).add(net_of[pin])

    def nets_of_roots(self, roots):
        out = set()
        for r in roots:
            out |= self.island_nets.get(self.cu.uf.find(r), set())
        return out

    def roots(self, ext, spans):
        return {self.cu.uf.find(r) for r in self.cu.roots(LAYER_INDEX[ext], spans)}

    def item_nets(self, tracks, vias, zones):
        """항목마다 붙은 네트 집합: ({"t": [...], "v": [...], "z": [...]}), 항목의 섬 뿌리."""
        g = self.g
        res = {"t": [], "v": [], "z": []}
        for s in tracks:
            sp = {}
            V.span_capsule(sp, s["p"], s["q"], s["width"] / 2, g)
            roots = self.roots(s["layer"], sp)
            # 드릴 구멍 안에 들어간 트랙 조각(비아 중심에서 시작·끝나는 짧은 선)은 동박 래스터에서 구멍이 파낸 자리라 셀이 없다.
            # 트랙이 닿는 구멍의 섬을 함께 본다.
            for n_, h in enumerate(self.holes):
                hx, hy = (h[1][0] + h[2][0]) / 2, (h[1][1] + h[2][1]) / 2
                if V.segment_distance(hx, hy, s["p"], s["q"]) <= s["width"] / 2 + h[0] / 2:
                    roots.add(self.cu.uf.find(self.cu.hole_nodes[n_]))
            res["t"].append((self.nets_of_roots(roots), roots))
        for v in vias:
            roots = {self.cu.uf.find(self.cu.hole_nodes[v["hole"]])}
            res["v"].append((self.nets_of_roots(roots), roots))
        for z in zones:
            roots = self.roots(z["layer"], island_raster(z, g))
            res["z"].append((self.nets_of_roots(roots), roots))
        return res

    def no_pin_islands(self):
        """부품 핀이 없는 동박 섬: [{"root", "layers", "bbox"(mm), "cells", "holes"}]."""
        used = {self.cu.uf.find(r) for roots in self.pin_islands.values() for r in roots}
        out = []
        for root, d in self.cu.islands().items():
            if root in used:
                continue
            x0, y0, x1, y1 = (mm(v * self.g) for v in d["bbox"])
            holes = [
                (mm(h[1][0] + h[2][0]) / 2, mm(h[1][1] + h[2][1]) / 2, mm(h[0]))
                for n_, h in enumerate(self.holes)
                if self.cu.uf.find(self.cu.hole_nodes[n_]) == root
            ]
            out.append({"root": root, "layers": sorted(d["layers"]), "bbox": (x0, y0, x1, y1), "area": d["cells"] * mm(self.g) ** 2, "holes": holes})
        out.sort(key=lambda d: (d["bbox"][1], d["bbox"][0]))
        return out


# --------------------------------------------------------------------------
# 전체 만들기: 섬·트랙·비아·네트 (T2~T4)
# --------------------------------------------------------------------------
def build(model, snap, cpl):
    """모델: 배선 없이 읽은 보드(read_pcb). 반환: 배선 자료 dict."""
    layers, holes = load_layers()
    mask_rasters = {e: V.rasterise(V.load_gerber(e), DIFF_GRID) for e in ("GTS", "GBS")}
    rt = {"layers": layers, "holes": holes, "islands": [], "island_stats": {}, "tracks": [], "zero": [], "problems": []}
    counts = {}
    for ext, _ in COPPER:
        regions, draws, flashes = split_objects(layers[ext])
        isl, st = build_islands(ext, regions)
        rt["islands"] += isl
        rt["island_stats"][ext] = st
        segs, zero = build_tracks(ext, draws)
        rt["tracks"] += segs
        rt["zero"] += zero
        counts[ext] = {"regions": len(regions), "draws": len(draws), "flashes": len(flashes)}
    rt["counts"] = counts
    rt["vias"], vp = build_vias(layers, holes, mask_rasters)
    rt["problems"] += vp
    nets_of_pin = {(r, pin): e["name"] for e in snap["nets"].values() for r, pin, *_ in e["nodes"]}
    nonpolar = sorted((r for r in cpl if cpl[r]["footprint"] in V.NONPOLAR), key=V.natural_key)
    rt["nonpolar"] = nonpolar
    nets = []
    for g in GRIDS:
        nt = Netting(layers, holes, model, nets_of_pin, nonpolar, g)
        nets.append((nt, nt.item_nets(rt["tracks"], rt["vias"], rt["islands"])))
    rt["netting"], items = nets[0]
    # 격자를 바꿔도 같은지: 항목별 네트 집합과 핀이 묶이는 모양
    diffs = []
    for nt, it in nets[1:]:
        for kind, label in (("t", "트랙"), ("v", "비아"), ("z", "존")):
            bad = sum(1 for a, b in zip(items[kind], it[kind]) if a[0] != b[0])
            if bad:
                diffs.append(f"격자 {mm(nt.g):.4f} mm: {label} {bad}개의 네트가 기준 격자와 다름")
        base_part = _partition(rt["netting"].pin_islands)
        if _partition(nt.pin_islands) != base_part:
            diffs.append(f"격자 {mm(nt.g):.4f} mm: 핀이 묶이는 모양이 다름")
        if nt.swapped != rt["netting"].swapped:
            diffs.append(f"격자 {mm(nt.g):.4f} mm: 1·2번이 바뀐 무극성 부품 목록이 다름")
    rt["grid_diffs"] = diffs
    for kind, lst in (("t", rt["tracks"]), ("v", rt["vias"]), ("z", rt["islands"])):
        for rec, (nset, roots) in zip(lst, items[kind]):
            rec["nets"] = sorted(nset)
            rec["net"] = next(iter(nset)) if len(nset) == 1 else None
            rec["status"] = "net" if len(nset) == 1 else ("none" if not nset else "short")
            rec["roots"] = sorted(roots)
    return rt


def _partition(pin_islands):
    group = V.pin_groups(pin_islands)
    sets = {}
    for pin, k in group.items():
        sets.setdefault(k, []).append(pin)
    return {tuple(sorted(v, key=V.pin_key)) for v in sets.values()}


# --------------------------------------------------------------------------
# KiCad 노드 (T4)
# --------------------------------------------------------------------------
def n(*items):
    return list(items)


def kxy(x, y):
    """거버 1e-4 mm 정수 → KiCad (x, y) 문자열."""
    return num(ORIGIN[0] + x / UNIT), num(ORIGIN[1] - y / UNIT)


def net_node(net):
    return n("net", Q(net or ""))


def segment_nodes(rt):
    out = []
    for s in rt["tracks"]:
        out.append(
            n("segment", n("start", *kxy(*s["p"])), n("end", *kxy(*s["q"])), n("width", num(mm(s["width"]))), n("layer", Q(LAYER_NAME[s["layer"]])),
              net_node(s["net"]), n("uuid", Q(uid("seg", s["layer"], s["path"], s["k"]))))
        )
    return out


def via_nodes(rt):
    out = []
    for i, v in enumerate(rt["vias"]):
        front_open, back_open = v["mask"]["Top"] >= VIA_OPEN_MIN, v["mask"]["Bottom"] >= VIA_OPEN_MIN
        items = [n("at", *kxy(v["x"], v["y"])), n("size", num(VIA_DIAMETER)), n("drill", num(VIA_DRILL)), n("layers", Q("F.Cu"), Q("B.Cu"))]
        if front_open or back_open:  # 보드 기본값은 양면 덮음(tenting yes). 열린 면만 no로 덮어쓴다
            items.append(n("tenting", n("front", "no" if front_open else "yes"), n("back", "no" if back_open else "yes")))
        items += [net_node(v["net"]), n("uuid", Q(uid("via", v["hole"])))]
        out.append(n("via", *items))
    return out


def _pts(ring):
    return n("pts", *[n("xy", *kxy(x, y)) for x, y in ring])


def zone_nodes(rt):
    out = []
    for i, z in enumerate(rt["islands"]):
        name = LAYER_NAME[z["layer"]]
        items = []
        if z["net"]:
            items.append(n("net", Q(z["net"])))
        items += [
            n("layer", Q(name)),
            n("uuid", Q(uid("zone", z["layer"], i))),
            n("hatch", "edge", num(ZONE_HATCH)),
        ]
        if ZONE_PRIORITY[z["layer"]]:
            items.append(n("priority", str(ZONE_PRIORITY[z["layer"]])))
        items += [
            n("connect_pads", "yes", n("clearance", num(ZONE_CLEARANCE))),
            n("min_thickness", num(ZONE_MIN_THICKNESS)),
            n("fill", "yes", n("thermal_gap", num(ZONE_THERMAL_GAP)), n("thermal_bridge_width", num(ZONE_THERMAL_BRIDGE)), n("island_removal_mode", "1")),
            n("polygon", _pts(z["outer"])),
            n("filled_polygon", n("layer", Q(name)), _pts(z["fracture"])),
        ]
        out.append(n("zone", *items))
    return out


def routing_nodes(rt):
    """KiCad가 쓰는 순서: 선분, 비아, 존."""
    return segment_nodes(rt) + via_nodes(rt) + zone_nodes(rt)


# --------------------------------------------------------------------------
# 파일을 다시 읽기 (T4): 내부 목록이 아니라 쓴 파일의 내용으로 점검한다
# --------------------------------------------------------------------------
def read_routing(text):
    """`.kicad_pcb`의 segment·via·zone을 거버 좌표(Y 위쪽, mm)로 읽는다."""
    CS = FP.CS
    root = CS.parse_sexp(text)
    k, kk = CS.kid, CS.kids

    def g_(x, y):
        return float(x) - ORIGIN[0], ORIGIN[1] - float(y)

    def net_of(node):
        nn = k(node, "net")
        return (nn[1] or None) if nn else None

    rb = {"segments": [], "vias": [], "zones": []}
    for s in kk(root, "segment"):
        rb["segments"].append({"p": g_(*k(s, "start")[1:3]), "q": g_(*k(s, "end")[1:3]), "width": float(k(s, "width")[1]), "layer": k(s, "layer")[1], "net": net_of(s)})
    for v in kk(root, "via"):
        t = k(v, "tenting")
        rb["vias"].append(
            {"at": g_(*k(v, "at")[1:3]), "size": float(k(v, "size")[1]), "drill": float(k(v, "drill")[1]), "layers": tuple(k(v, "layers")[1:]),
             "tenting": (k(t, "front")[1], k(t, "back")[1]) if t else None, "net": net_of(v)}
        )
    for z in kk(root, "zone"):
        rb["zones"].append(
            {"net": net_of(z), "layer": k(z, "layer")[1], "priority": int(k(z, "priority")[1]) if k(z, "priority") else 0,
             "outline": [g_(*xy[1:3]) for xy in kk(k(k(z, "polygon"), "pts"), "xy")],
             "filled": [(k(fp, "layer")[1], [g_(*xy[1:3]) for xy in kk(k(fp, "pts"), "xy")]) for fp in kk(z, "filled_polygon")],
             "fill": k(z, "fill")[1] if k(z, "fill") else None, "island_removal": k(k(z, "fill"), "island_removal_mode")[1] if k(z, "fill") and k(k(z, "fill"), "island_removal_mode") else None}
        )
    return rb


def compare_readback(rt, rb, tol=6e-5):
    """쓴 파일에서 읽은 배선이 만들 때의 자료와 같은가: 차이 목록."""
    out = []
    if len(rb["segments"]) != len(rt["tracks"]):
        out.append(f"트랙 수 {len(rb['segments'])} ≠ {len(rt['tracks'])}")
    if len(rb["vias"]) != len(rt["vias"]):
        out.append(f"비아 수 {len(rb['vias'])} ≠ {len(rt['vias'])}")
    if len(rb["zones"]) != len(rt["islands"]):
        out.append(f"존 수 {len(rb['zones'])} ≠ {len(rt['islands'])}")
    bad = 0
    for s, t in zip(rb["segments"], rt["tracks"]):
        ok = (
            s["layer"] == LAYER_NAME[t["layer"]] and abs(s["width"] - mm(t["width"])) <= tol and s["net"] == t["net"]
            and max(abs(s["p"][0] - mm(t["p"][0])), abs(s["p"][1] - mm(t["p"][1])), abs(s["q"][0] - mm(t["q"][0])), abs(s["q"][1] - mm(t["q"][1]))) <= tol
        )
        bad += not ok
    if bad:
        out.append(f"트랙 {bad}개가 만들 때의 값과 다름(위치·폭·층·네트)")
    bad = 0
    for v, t in zip(rb["vias"], rt["vias"]):
        front_open, back_open = t["mask"]["Top"] >= VIA_OPEN_MIN, t["mask"]["Bottom"] >= VIA_OPEN_MIN
        want = ("no" if front_open else "yes", "no" if back_open else "yes") if (front_open or back_open) else None
        ok = (
            max(abs(v["at"][0] - mm(t["x"])), abs(v["at"][1] - mm(t["y"]))) <= tol and abs(v["size"] - VIA_DIAMETER) <= tol and abs(v["drill"] - VIA_DRILL) <= tol
            and v["net"] == t["net"] and v["tenting"] == want and v["layers"] == ("F.Cu", "B.Cu")
        )
        bad += not ok
    if bad:
        out.append(f"비아 {bad}개가 만들 때의 값과 다름(위치·크기·드릴·마스크 덮임·네트)")
    bad = 0
    for z, t in zip(rb["zones"], rt["islands"]):
        ring = [(mm(x), mm(y)) for x, y in t["fracture"]]
        ok = z["net"] == t["net"] and z["layer"] == LAYER_NAME[t["layer"]] and len(z["filled"]) == 1 and len(z["filled"][0][1]) == len(ring)
        if ok:
            ok = all(abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol for a, b in zip(z["filled"][0][1], ring)) and len(z["outline"]) == len(t["outer"])
        bad += not ok
    if bad:
        out.append(f"존 {bad}개가 만들 때의 값과 다름(층·네트·윤곽·채움)")
    return out


# --------------------------------------------------------------------------
# 동박 차이 측정 (T6): 보드의 동박(패드+트랙+비아+존 채움) ↔ 원본 거버 래스터
# --------------------------------------------------------------------------
def pad_objects(model, ext):
    """보드 패드의 구리를 verify 객체로(그 층에 구리가 있는 패드만, 비도금 구멍 제외)."""
    out = []
    for f in model["footprints"]:
        for p in f["pads"]:
            if p["type"] == "np_thru_hole" or ext not in pad_layers(p):
                continue
            x, y = p["x"] * UNIT, p["y"] * UNIT
            if p["poly"]:
                out.append(("region", True, [[(a * UNIT, b * UNIT) for a, b in p["poly"]]]))
            elif p["shape"] == "rect":
                out.append(("flash", True, "R", x, y, (p["w"] * UNIT, p["h"] * UNIT)))
            elif p["shape"] == "circle":
                out.append(("flash", True, "C", x, y, (p["w"] * UNIT,)))
            else:
                out.append(("flash", True, "O", x, y, (p["w"] * UNIT, p["h"] * UNIT)))
    return out


def _u(v):
    """mm → 1e-4 mm 정수(파일의 좌표는 모두 이 격자 위에 있다. 실수 오차가 셀 중심 경계에서 흔들리지 않게 한다)."""
    return round(v * UNIT)


def board_objects(model, rb, ext):
    name = LAYER_NAME[ext]
    objs = pad_objects(model, ext)
    for s in rb["segments"]:
        if s["layer"] == name:
            objs.append(("draw", True, _u(s["width"]), [(_u(s["p"][0]), _u(s["p"][1])), (_u(s["q"][0]), _u(s["q"][1]))]))
    for v in rb["vias"]:
        if name in v["layers"] or (v["layers"][0] == "F.Cu" and v["layers"][-1] == "B.Cu"):
            objs.append(("flash", True, "C", _u(v["at"][0]), _u(v["at"][1]), (_u(v["size"]),)))
    for z in rb["zones"]:
        for layer, ring in z["filled"]:
            if layer == name:
                objs.append(("region", True, [[(_u(x), _u(y)) for x, y in ring]]))
    return objs


def diff_clusters(xr, model, g=DIFF_GRID):
    """차이 래스터 → 덩어리: {"bbox"(mm), "area"(mm²), "near"}. 넓이 기준 내림차순."""
    pads = [(p["x"], p["y"], f"{f['ref']}.{p['pin']}" if p["pin"] else f["ref"]) for f in model["footprints"] for p in f["pads"]]
    out = []
    for comp in raster_components(xr, g):
        cells = raster_cells(comp)
        x0 = min(s[0][0] for s in comp.values())
        x1 = max(s[-1][1] for s in comp.values())
        y0, y1 = min(comp), max(comp) + 1
        bb = tuple(mm(v * g) for v in (x0, y0, x1, y1))
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        near = min(pads, key=lambda p: math.hypot(p[0] - cx, p[1] - cy), default=None)
        out.append({"bbox": bb, "area": cells * mm(g) ** 2, "near": (near[2], math.hypot(near[0] - cx, near[1] - cy)) if near else None})
    return sorted(out, key=lambda c: (-c["area"], c["bbox"]))


def diff_layer(orig_objects, board_objs, model, g=DIFF_GRID):
    """한 층의 동박 차이: orig·board·xor 넓이(mm²), 퍼센트, 덩어리 전체와 나열 대상."""
    a, b = V.rasterise(orig_objects, g), V.rasterise(board_objs, g)
    xr = xor_raster(a, b)
    cell = mm(g) ** 2
    oa, ba, xa = raster_cells(a) * cell, raster_cells(b) * cell, raster_cells(xr) * cell
    cl = diff_clusters(xr, model, g)
    listed = [c for c in cl if c["area"] >= DIFF_CLUSTER_AREA or min(c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]) >= DIFF_CLUSTER_WIDTH]
    return {"orig": oa, "board": ba, "xor": xa, "pct": 100 * xa / oa if oa else 0.0, "clusters": len(cl), "listed": listed, "small": len(cl) - len(listed)}


def copper_diff(rt, model, rb):
    return {ext: diff_layer(rt["layers"][ext], board_objects(model, rb, ext), model) for ext, _ in COPPER}


# --------------------------------------------------------------------------
# 조사 (T1): 보고서 1절에 쓰는 숫자
# --------------------------------------------------------------------------
def survey(rt):
    """층별 객체 수, 조리개별 선·플래시, 컷아웃-패드 간격 분포를 센다(읽기만)."""
    from collections import Counter

    res = {"layers": {}, "gaps": Counter()}
    for ext, _ in COPPER:
        objs = rt["layers"][ext]
        draws, flashes, lpd, lpc = Counter(), Counter(), 0, 0
        for o in objs:
            if o[0] == "region":
                lpd += o[1]
                lpc += not o[1]
            elif o[0] == "draw":
                draws[mm(o[2])] += 1
            else:
                flashes[(o[2],) + tuple(mm(d) for d in o[5])] += 1
        res["layers"][ext] = {"lpd": lpd, "lpc": lpc, "draws": dict(sorted(draws.items())), "flashes": sum(flashes.values()),
                              "via_flashes": flashes.get(("C", VIA_DIAMETER), 0), "kinds": len(flashes)}
        fl = [o for o in objs if o[0] == "flash"]
        for isl in (i for i in rt["islands"] if i["layer"] == ext):
            for h in isl["holes"]:
                bb = ring_bbox(h)
                inside = [o for o in fl if bb[0] <= o[3] <= bb[2] and bb[1] <= o[4] <= bb[3] and point_in_ring((o[3], o[4]), h) == 1]
                if not inside:
                    continue
                o = inside[0]
                if o[2] == "C":
                    d = min(V.segment_distance(o[3], o[4], a, b) for a, b in zip(h, h[1:] + h[:1])) - o[5][0] / 2
                else:
                    w, hh = o[5]

                    def dr(p, o=o, w=w, hh=hh):
                        return math.hypot(max(abs(p[0] - o[3]) - w / 2, 0), max(abs(p[1] - o[4]) - hh / 2, 0))

                    d = min(dr(p) for p in h)
                res["gaps"][round(mm(d), 3)] += 1
    return res


def fmt_bb(bb):
    return f"X {bb[0]:.2f}~{bb[2]:.2f}, Y {bb[1]:.2f}~{bb[3]:.2f}"


def hole_match(rt, model):
    """원본 드릴 296개 ↔ 보드 구멍(부품·고정 구멍 패드 + 비아). 반환: (줄 목록, 문제 목록, 통계)."""
    board = []  # (x, y, 지름, 종류)
    for f in model["footprints"]:
        for p in f["pads"]:
            if p["drill"] and p["type"] != "np_thru_hole":
                d = p["drill"]
                board.append((p["x"], p["y"], d[1], d[1] if d[0] == "round" else d[2], "패드"))
    for v in rt["vias"]:
        board.append((mm(v["x"]), mm(v["y"]), VIA_DRILL, VIA_DRILL, "비아"))
    used, pairs, problems = set(), [], []
    for hi, (d, p0, p1) in enumerate(rt["holes"]):
        hx, hy = mm(p0[0] + p1[0]) / 2, mm(p0[1] + p1[1]) / 2
        tol = VIA_POS_TOL if d == VIA_DRILL_UNITS else V.TOL_POS
        best = None
        for bi, b in enumerate(board):
            if bi in used:
                continue
            dist = math.hypot(b[0] - hx, b[1] - hy)
            ow, oh = mm(d + abs(p1[0] - p0[0])), mm(d + abs(p1[1] - p0[1]))  # 슬롯이면 지름 + 길이
            if dist <= tol and abs(b[2] - ow) <= FP.DRILL_TOL and abs(b[3] - oh) <= FP.DRILL_TOL and (best is None or dist < best[0]):
                best = (dist, bi)
        if best:
            used.add(best[1])
            pairs.append((hi, best[0], d == VIA_DRILL_UNITS))
        else:
            problems.append(f"원본 드릴 #{hi} Ø{mm(d):g} ({hx:.3f}, {hy:.3f})에 맞는 보드 구멍이 없음")
    for bi, b in enumerate(board):
        if bi not in used:
            problems.append(f"보드 구멍 {b[2]:g}×{b[3]:g} ({b[0]:.3f}, {b[1]:.3f}) ({b[4]})에 맞는 원본 드릴이 없음")
    via_d = [d for _, d, is_via in pairs if is_via]
    oth_d = [d for _, d, is_via in pairs if not is_via]
    stats = {"total": len(rt["holes"]), "matched": len(pairs), "via": len(via_d), "other": len(oth_d), "board": len(board),
             "via_max": max(via_d, default=0.0), "other_max": max(oth_d, default=0.0)}
    return problems, stats


# --------------------------------------------------------------------------
# 보고서 (T1, T2, T6)
# --------------------------------------------------------------------------
def build_report(rt, model, rb, diff, inputs, snap, cpl, grid_note=""):
    """routing_check_report.txt 본문과 문제 목록."""
    L, problems = [], []
    w = L.append
    nt = rt["netting"]
    w("ArduinoUnoQV1.1.kicad_pcb 배선 점검 보고서 (이슈 #36, make_pcb_v1_1.py가 route_v1_1.py로 만듦)")
    w("")
    w("이 보고서는 생성한 .kicad_pcb를 다시 읽어 원본 거버 4개 동박층·드릴과 맞대 본 결과다. KiCad 도구는 쓰지 않았다.")
    w("kicad-cli의 거버 내보내기·드릴·DRC 결과는 `make_pcb_v1_1.py --kicad-cli`로 따로 본다(docs/KICAD_ROUTING_V1.1.md).")
    w("")
    w("1. 입력 SHA-256")
    for h, p in inputs:
        w(f"  {h}  {p}")
    w("")
    sv = survey(rt)
    w("2. 원본 거버 조사")
    for ext, name in COPPER:
        s, c = sv["layers"][ext], rt["counts"][ext]
        dr = ", ".join(f"Ø{k:g}×{v}" for k, v in s["draws"].items()) or "없음"
        w(f"  .{ext} ({name}): 채움 영역 {c['regions']}개(LPD {s['lpd']}, LPC {s['lpc']}), 선 {c['draws']}개({dr}), 플래시 {s['flashes']}개 중 Ø0.5(D74) {s['via_flashes']}개")
    hole_d = {}
    for d, _, _ in rt["holes"]:
        hole_d[mm(d)] = hole_d.get(mm(d), 0) + 1
    w("  드릴 구멍 " + f"{len(rt['holes'])}개: " + ", ".join(f"Ø{k:g}×{v}" for k, v in sorted(hole_d.items())))
    vs = rt["vias"]
    w(f"  비아용 Ø{VIA_DRILL:g} 구멍 {len(vs)}개: 구멍마다 4개 층에 Ø{VIA_DIAMETER:g} 플래시 1개씩, 드릴 좌표와의 거리 최대 {max((v['dist'] for v in vs), default=0):.4f} mm, 층 사이 위치 차이 최대 {max((v['spread'] for v in vs), default=0):.4f} mm")
    for side, ext in (("Top", "GTS"), ("Bottom", "GBS")):
        op = sum(1 for v in vs if v["mask"][side] >= VIA_OPEN_MIN)
        part = [v for v in vs if 0 < v["mask"][side] < VIA_OPEN_MIN]
        w(f"  마스크 .{ext}({side}): 비아 패드가 열림(개구가 {VIA_OPEN_MIN:.0%} 이상 덮음) {op}개, 덮임 {len(vs) - op}개 (그중 이웃 패드 개구에 일부만 겹친 것 {len(part)}개)")
    for side, ext in (("Top", "GTS"), ("Bottom", "GBS")):
        for v in vs:
            if v["mask"][side] > 0:
                w(f"    {side} ({mm(v['x']):.3f}, {mm(v['y']):.3f}) 개구 비율 {v['mask'][side]:.2f}")
    w("  채움: LPC 윤곽을 LPD 윤곽 안쪽 구멍으로 쓸 수 있는지(정확한 벡터 모양):")
    for ext, _ in COPPER:
        st = rt["island_stats"][ext]
        w(f"    .{ext}: LPD {st['dark']}, LPC {st['clear']} → 벡터 경로 섬 {st['exact']}개(구멍 {st['holes']}개), 제외 {st['tainted']}개; 벡터 모양과 원본 채움의 0.01 mm 래스터 차이 {st['vector_xor_cells']}셀; 래스터 경로 섬 {st['raster_islands']}개")
    gaps = sorted(sv["gaps"].items(), key=lambda kv: (-kv[1], kv[0]))
    w("  컷아웃 − 패드 간격(mm, 개수), 존 여유·열 간격 추정에 쓴 값: " + ", ".join(f"{k:g}×{v}" for k, v in gaps[:8]))
    w(f"  존 설정은 거버에서 추정한 가정이다: 여유 {ZONE_CLEARANCE:g}, 열 간격 {ZONE_THERMAL_GAP:g}, 열 다리 {ZONE_THERMAL_BRIDGE:g}, 최소 폭 {ZONE_MIN_THICKNESS:g} mm, 패드 연결 직접(yes), 섬 유지(island_removal_mode 1)")
    w("")
    w("3. 옮긴 배선")
    w(f"  트랙 {len(rt['tracks'])}개(선 D01 경로 {sum(c['draws'] for c in rt['counts'].values())}개를 폴리라인 변마다 하나씩), 길이 0인 선분 {len(rt['zero'])}개, 비아 {len(vs)}개, 존 {len(rt['islands'])}개")
    for ext, name in COPPER:
        ts = [t for t in rt["tracks"] if t["layer"] == ext]
        zs = [z for z in rt["islands"] if z["layer"] == ext]
        w(f"  {name}: 트랙 {len(ts)}개, 존 {len(zs)}개(벡터 {sum(z['path'] == 'vector' for z in zs)}, 래스터 {sum(z['path'] == 'raster' for z in zs)}), 넓이 합 {sum(z['area'] for z in zs):.2f} mm², 구멍 {sum(len(z['holes']) for z in zs)}개")
    inside = {}
    for ext, _ in COPPER:
        pour = raster_union([island_raster(z, DIFF_GRID) for z in rt["islands"] if z["layer"] == ext])
        n_in = 0
        for t in (t for t in rt["tracks"] if t["layer"] == ext):
            sp = {}
            V.span_capsule(sp, t["p"], t["q"], t["width"] / 2, DIFF_GRID)
            if all(not V.subtract_spans(V.merge_spans(ss), pour.get(j, [])) for j, ss in sp.items()):
                n_in += 1
        inside[ext] = n_in
    w("  채움(G36 동박) 안에 완전히 들어가 보이는 선분(채움을 채우려고 그은 선 등): " + ", ".join(f"{COPPER[i][1]} {inside[e]}개" for i, (e, _) in enumerate(COPPER))
      + " — 원본의 동박이므로 모두 트랙으로 옮겼다")
    for z in rt["zero"]:
        w(f"    길이 0 선분(트랙으로 쓰지 않음): {z['layer']} ({mm(z['p'][0]):.3f}, {mm(z['p'][1]):.3f}) 폭 {mm(z['width']):g}")
    tenting = sum(1 for v in vs if any(x >= VIA_OPEN_MIN for x in v["mask"].values()))
    w(f"  비아 마스크: 보드 기본은 양면 덮음(tenting yes), 원본과 달라 열어 둔 비아 {tenting}개")
    w("")
    w("4. 네트 (패드에 이어진 동박으로만 정함)")
    w(f"  격자 {mm(nt.g):.4f} mm. 회로도 핀 {len(nt.classes)}개 분류: " + ", ".join(f"{k} {sum(1 for c in nt.classes.values() if c == k)}" for k in sorted(set(nt.classes.values()))))
    w(f"  단선(한 네트가 둘 이상의 동박 섬) {len(nt.opens)}건, 단락(한 동박 섬에 둘 이상의 네트) {len(nt.shorts)}건")
    for net in sorted(nt.opens):
        w(f"    끊김 {net}: " + " / ".join(" ".join(f"{r}.{p}" for r, p in grp) for grp in nt.opens[net]))
        problems.append(f"끊김: 네트 {net}")
    for key in sorted(nt.shorts):
        w("    단락: " + " | ".join(f"{n_}: " + " ".join(f"{r}.{p}" for r, p in pins) for n_, pins in nt.shorts[key].items()))
        problems.append("단락: " + ",".join(nt.shorts[key]))
    w(f"  동박이 정한 1·2번 순서가 보드 패드의 네트와 반대인 무극성 2핀 부품 {len(nt.swapped)}개(무극성 {len(rt['nonpolar'])}개 중): " + (" ".join(nt.swapped) or "없음"))
    w("    (무극성 부품은 1·2번에 전기적 의미가 없어 verify_v1_1과 같은 규칙으로 동박이 정하는 쪽을 따라 네트를 정한다.")
    w("     이슈 #41에서 이 부품들을 CPL 규칙 방향보다 180° 더 돌려 놓아 패드의 1·2번이 동박 순서와 같아졌다. 이 목록과 아래 패드 목록은 0이어야 한다.)")
    if nt.swapped:
        problems.append("1·2번 순서가 동박과 반대인 무극성 2핀 부품이 있음: " + " ".join(nt.swapped))
    conflicts = []
    for (ref, pin, x, y), roots in sorted(nt.pad_roots.items(), key=lambda kv: (V.natural_key(kv[0][0]), kv[0][1], kv[0][2], kv[0][3])):
        pad_net = next((p["net"] for f in model["footprints"] if f["ref"] == ref for p in f["pads"] if p["pin"] == pin and round(p["x"], 4) == x and round(p["y"], 4) == y), None)
        nets_ = nt.nets_of_roots(roots)
        if pad_net not in nets_:
            conflicts.append((ref, pin, pad_net, sorted(nets_)))
    w(f"  보드 패드의 네트와 이어진 동박의 네트가 다른 패드 {len(conflicts)}개:")
    for ref, pin, pn, cn in conflicts:
        w(f"    {ref}.{pin}: 패드 {pn}, 동박 {','.join(cn) or '-'}")
    if conflicts:
        problems.append("보드 패드의 네트와 이어진 동박의 네트가 다른 패드가 있음: " + ", ".join(f"{c[0]}.{c[1]}" for c in conflicts))
    stat = {}
    for kind, lst, label in (("t", rt["tracks"], "트랙"), ("v", rt["vias"], "비아"), ("z", rt["islands"], "존")):
        c = {"net": 0, "none": 0, "short": 0}
        for r in lst:
            c[r["status"]] += 1
        stat[kind] = c
        w(f"  {label} {len(lst)}개: 네트 붙음 {c['net']}, 네트 없음 {c['none']}, 서로 다른 네트가 붙음(단락) {c['short']}")
    nonet = [("트랙", r) for r in rt["tracks"] if r["status"] == "none"] + [("비아", r) for r in rt["vias"] if r["status"] == "none"] + [("존", r) for r in rt["islands"] if r["status"] == "none"]
    shorts_items = [("트랙", r) for r in rt["tracks"] if r["status"] == "short"] + [("비아", r) for r in rt["vias"] if r["status"] == "short"] + [("존", r) for r in rt["islands"] if r["status"] == "short"]
    w(f"  네트가 정해지지 않은 항목 {len(nonet)}개(네트 없이 씀): " + ("없음" if not nonet else ""))
    for label, r in nonet:
        w("    " + _item_text(label, r))
    w(f"  둘 이상의 네트가 붙은 항목 {len(shorts_items)}개(네트 없이 씀): " + ("없음" if not shorts_items else ""))
    for label, r in shorts_items:
        w("    " + _item_text(label, r) + " 네트 " + ",".join(r["nets"]))
    noc = nt.no_pin_islands()
    w(f"  부품 핀이 없는 동박 섬(0.01 mm 격자) {len(noc)}개:")
    for d in noc:
        hs = " ".join(f"({x:.3f}, {y:.3f}) Ø{dia:g}" for x, y, dia in d["holes"]) or "구멍 없음"
        w(f"    {fmt_bb(d['bbox'])} | {','.join(COPPER[i][1] for i in d['layers'])} | 면적 합 {d['area']:.2f} mm² | {hs}")
    w("    (원본의 도금 고정 구멍 Ø3.0 세 곳의 고리이며 부품 핀이 없다. 예상된 항목이다)")
    for d in noc:
        if not d["holes"] or d["holes"][0][2] != 3.0:
            problems.append(f"고정 구멍이 아닌 핀 없는 동박 섬: {fmt_bb(d['bbox'])}")
    w("  격자를 바꿔도 같은지: " + ("같음 (" + ", ".join(f"{mm(g_):.4f}" for g_ in GRIDS) + " mm)" if not rt["grid_diffs"] else ""))
    for d in rt["grid_diffs"]:
        w("    - " + d)
        problems.append(d)
    w("")
    w("5. 구멍 (드릴 파일 ↔ 보드)")
    hp, hs_ = hole_match(rt, model)
    w(f"  원본 드릴 {hs_['total']}개 중 보드 구멍과 위치·지름이 맞는 것 {hs_['matched']}개 (비아 {hs_['via']}/{len(vs)}, 위치차 최대 {hs_['via_max']:.4f} mm, 허용 {VIA_POS_TOL} mm; "
      f"부품·고정 구멍 {hs_['other']}개, 위치차 최대 {hs_['other_max']:.4f} mm, 허용 {V.TOL_POS} mm), 보드 도금 구멍 {hs_['board']}개")
    for p in hp:
        w("    - " + p)
    problems += hp
    if hs_["total"] != 296 or hs_["matched"] != 296:
        problems.append(f"드릴 구멍 296개가 모두 맞아야 함({hs_['matched']}/{hs_['total']})")
    problems += rt["problems"]
    w("")
    w(f"6. 동박 차이 (보드 동박 = 패드 + 트랙 + 비아 + 존 채움, 원본 거버와 {mm(DIFF_GRID):.2f} mm 격자 래스터 비교)")
    w("  (관통 패드 가장자리의 작은 초승달 모양 차이는 #34에서 본 패드-드릴 중심 어긋남에서 온다: 보드 패드는 드릴 중심, 원본 구리 플래시는 최대 0.025 mm 어긋나 있다)")
    for ext, name in COPPER:
        d = diff[ext]
        w(f"  .{ext} ({name}): 원본 {d['orig']:.2f} mm², 보드 {d['board']:.2f} mm², 차이(XOR) {d['xor']:.3f} mm² = {d['pct']:.4f} %, 덩어리 {d['clusters']}개(나열 {len(d['listed'])}개, 작은 것 {d['small']}개)")
        for c in d["listed"][:DIFF_LIST_MAX]:
            nr = f", 가장 가까운 패드 {c['near'][0]} ({c['near'][1]:.2f} mm)" if c["near"] else ""
            w(f"    {fmt_bb(c['bbox'])} | {c['area']:.3f} mm²{nr}")
        if len(d["listed"]) > DIFF_LIST_MAX:
            w(f"    … 외 {len(d['listed']) - DIFF_LIST_MAX}개")
        if d["pct"] > DIFF_TOLERANCE_PCT:
            problems.append(f".{ext}: 동박 차이 {d['pct']:.3f} % > {DIFF_TOLERANCE_PCT} %")
    w("")
    w("7. 요약")
    w(f"  불일치 {len(problems)}건" + (":" if problems else ""))
    for p in problems:
        w("    - " + p)
    w("")
    w("8. 확인 필요")
    w("  - 존의 여유·열 간격·최소 폭은 거버에서 추정한 값이다. 원본 Altium 규칙 파일(.RUL)은 없다.")
    w("  - 무극성 2핀 부품 30개의 1·2번: 이슈 #41에서 CPL 규칙 방향에 180°를 더해 풋프린트를 돌려 놓았다. 패드 위치·동박·마스크·페이스트와 회로도 핀 번호·패드 네트는 그대로이고 패드 번호만 동박 순서와 같아졌다(docs/KICAD_ROUTING_V1.1.md 7절). 위 4절의 바뀐 부품·패드 불일치가 0이어야 한다.")
    w("  - KiCad가 존을 다시 채우면 모양이 바뀐다(docs/KICAD_ROUTING_V1.1.md). 이 파일은 원본 채움을 그대로 저장한다.")
    w("  - 실제 제작·업로드·주문은 하지 않았다. 보드는 측정한 적이 없는 원본 파일에서 만든 파생 데이터다.")
    return "\n".join(L) + "\n", problems


def _item_text(label, r):
    if label == "트랙":
        return f"트랙 {r['layer']} ({mm(r['p'][0]):.3f}, {mm(r['p'][1]):.3f})→({mm(r['q'][0]):.3f}, {mm(r['q'][1]):.3f}) 폭 {mm(r['width']):g}"
    if label == "비아":
        return f"비아 ({mm(r['x']):.3f}, {mm(r['y']):.3f})"
    return f"존 {r['layer']} {fmt_bb(tuple(mm(v) for v in r['bbox']))} {r['area']:.2f} mm²"



# --------------------------------------------------------------------------
# KiCad가 내보낸 거버(4.6 형식) 읽기 (T7): verify_v1_1.parse_gerber와 같은 객체 목록(1e-4 mm)을 돌려준다
# --------------------------------------------------------------------------
def parse_kicad_gerber(text):
    """KiCad 거버(`FSLAX46Y46`, 밀리미터)를 읽는다. 조리개 C/R/O, G01/G02/G03(G75), 영역(G36), LPD/LPC, 섬 D03 플래시.

    객체: ("flash", dark, shape, x, y, dims) / ("draw", dark, width, [점]) / ("region", dark, [윤곽]); 단위 1e-4 mm.
    모르는 명령은 건너뛰지 않고 ValueError를 낸다(매크로·P 조리개는 --disable-aperture-macros로 피한다).
    """
    import re

    objects, apertures = [], {}
    cur, x, y, interp, multi, dark = None, 0, 0, 1, False, True
    region = contour = path = None
    scale = UNIT / 1e6  # 4.6 정수 → 1e-4 mm

    def end_path():
        nonlocal path
        if path is not None:
            objects.append(path)
            path = None

    def end_contour():
        nonlocal contour
        if contour is not None and len(contour) > 2:
            region.append(contour)
        contour = None

    for token in re.finditer(r"%([^%]*)%|([^%*]*)\*", text):
        ext, word = token.group(1), token.group(2)
        if ext is not None:
            for cmd in filter(None, (c.strip() for c in ext.split("*"))):
                end_path()
                if cmd == "FSLAX46Y46":
                    continue
                if cmd in ("MOMM", "LPD", "LPC") or cmd.startswith(("TF", "TA", "TD", "TO")):
                    if cmd == "LPD":
                        dark = True
                    elif cmd == "LPC":
                        dark = False
                    continue
                m = re.fullmatch(r"ADD(\d+)([CRO]),([\d.]+)(?:X([\d.]+))?", cmd)
                if not m:
                    raise ValueError(f"알 수 없는 확장 명령 %{cmd}%")
                code, shape, a, b = m.groups()
                dims = (round(float(a) * UNIT),) if shape == "C" else (round(float(a) * UNIT), round(float(b) * UNIT))
                apertures[int(code)] = (shape, dims)
            continue
        word = (word or "").strip()
        if not word or word.startswith("G04"):
            continue
        if word == "M02":
            end_path()
            continue
        m = re.fullmatch(r"(?:G(\d+))?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?(?:I([+-]?\d+))?(?:J([+-]?\d+))?(?:D(\d+))?", word)
        if not m:
            raise ValueError(f"알 수 없는 명령 {word}*")
        g, sx, sy, si, sj, d = m.groups()
        if g is not None:
            g = int(g)
            if g in (1, 2, 3):
                interp = g
            elif g == 36:
                end_path()
                region, contour = [], None
            elif g == 37:
                end_contour()
                objects.append(("region", dark, region))
                region = None
            elif g == 75:
                multi = True
            else:
                raise ValueError(f"알 수 없는 G 코드 G{g}")
        if d is None:
            continue
        d = int(d)
        if d >= 10:
            end_path()
            cur = d
            continue
        nx = x if sx is None else round(int(sx) * scale)
        ny = y if sy is None else round(int(sy) * scale)
        if d == 2:
            if region is not None:
                end_contour()
            end_path()
        elif d == 1:
            if interp == 1:
                pts = [(nx, ny)]
            else:
                if not multi:
                    raise ValueError("G75 없는 호")
                pts = V.arc_points(x, y, nx, ny, x + int(si or 0) * scale, y + int(sj or 0) * scale, interp == 2)
            if region is not None:
                if contour is None:
                    contour = [(x, y)]
                contour.extend(pts)
            else:
                shape, dims = apertures[cur]
                if shape != "C":
                    raise ValueError("원형이 아닌 조리개로 그린 선")
                if path is None:
                    path = ("draw", dark, dims[0], [(x, y)])
                path[3].extend(pts)
        elif d == 3:
            end_path()
            shape, dims = apertures[cur]
            objects.append(("flash", dark, shape, nx, ny, dims))
        else:
            raise ValueError(f"알 수 없는 D{d:02d}")
        x, y = nx, ny
    return objects


# --------------------------------------------------------------------------
# 자체 시험 (T2~T7). make_pcb_v1_1.py --self-test가 emit 함수를 넘겨 부른다
# --------------------------------------------------------------------------
def _pad(pin, x, y, layers=("F.Cu", "F.Mask"), net=None, drill=None, w=1.0, h=1.0):
    return {"pin": pin, "type": "thru_hole" if drill else "smd", "shape": "rect", "x": x, "y": y, "w": w, "h": h, "drill": drill, "layers": list(layers), "poly": None, "net": net}


def _syn_layers(flashes=(), draws=(), bottom_flashes=(), bottom_draws=()):
    def fl(x, y, w=10000, h=10000):
        return ("flash", True, "R", x, y, (w, h))

    top = [fl(*f) for f in flashes] + [("draw", True, 2540, list(d)) for d in draws]
    bot = [fl(*f) for f in bottom_flashes] + [("draw", True, 2540, list(d)) for d in bottom_draws]
    return {"GTL": top, "G1": [], "G2": [], "GBL": bot}


def _syn_netting(layers, pads, nets_of_pin, holes=(), nonpolar=()):
    """pads: {(ref): [패드...]}. 반환: (Netting, 트랙 목록)."""
    model = {"footprints": [{"ref": ref, "board_only": False, "pads": ps} for ref, ps in pads.items()]}
    nt = Netting(layers, list(holes), model, nets_of_pin, list(nonpolar), 100)
    tracks = []
    for ext in ("GTL", "GBL"):
        _, draws, _ = split_objects(layers[ext])
        segs, _ = build_tracks(ext, draws)
        tracks += segs
    return nt, tracks


def self_test(emit=None):
    failures = []

    def expect(cond, msg):
        if not cond:
            failures.append(msg)

    def close(a, b, t=1e-6):
        return abs(a - b) <= t

    # 1. 네트 (T2): 트랙으로 이어진 두 패드 = 한 네트
    pads = {"R1": [_pad("1", 10.0, 10.0)], "R2": [_pad("1", 30.0, 10.0)]}
    lay = _syn_layers(flashes=[(100000, 100000), (300000, 100000)], draws=[[(100000, 100000), (300000, 100000)], [(600000, 600000), (700000, 600000)]])
    nt, tracks = _syn_netting(lay, pads, {("R1", "1"): "A", ("R2", "1"): "A"})
    it = nt.item_nets(tracks, [], [])
    expect(not nt.opens and not nt.shorts, f"이어진 같은 네트 두 패드는 끊김·단락이 없어야 함: {nt.opens} {nt.shorts}")
    expect(it["t"][0][0] == {"A"}, f"트랙의 네트 {it['t'][0][0]}")
    expect(it["t"][1][0] == set(), "떠 있는 트랙은 네트 없음이어야 함")
    # 서로 다른 네트의 패드를 잇는 트랙 = 단락, 네트를 쓰지 않는다
    nt, tracks = _syn_netting(lay, pads, {("R1", "1"): "A", ("R2", "1"): "B"})
    it = nt.item_nets(tracks, [], [])
    expect(len(nt.shorts) == 1, f"단락 1건이어야 함: {nt.shorts}")
    expect(it["t"][0][0] == {"A", "B"}, f"단락 트랙의 네트 집합 {it['t'][0][0]}")
    # 같은 네트의 두 패드가 떨어져 있으면 끊김
    lay2 = _syn_layers(flashes=[(100000, 100000), (300000, 100000)])
    nt, _ = _syn_netting(lay2, pads, {("R1", "1"): "A", ("R2", "1"): "A"})
    expect(list(nt.opens) == ["A"], f"끊김 1건이어야 함: {nt.opens}")
    # 구멍으로 윗면 패드와 아랫면 패드가 이어지면 한 네트
    pads3 = {"R1": [_pad("1", 10.0, 10.0)], "R2": [_pad("1", 30.0, 10.0, layers=("B.Cu", "B.Mask"))]}
    lay3 = _syn_layers(
        flashes=[(100000, 100000), (200000, 100000, 5000, 5000)], draws=[[(100000, 100000), (200000, 100000)]],
        bottom_flashes=[(300000, 100000), (200000, 100000, 5000, 5000)], bottom_draws=[[(200000, 100000), (300000, 100000)]],
    )
    nt, tracks = _syn_netting(lay3, pads3, {("R1", "1"): "A", ("R2", "1"): "A"}, holes=[(3000, (200000, 100000), (200000, 100000))])
    expect(not nt.opens and not nt.shorts, f"구멍으로 이어진 두 면의 패드는 한 네트여야 함: {nt.opens} {nt.shorts}")
    # 구멍 한가운데서 끝나는 짧은 트랙도 구멍의 섬으로 네트를 받는다
    stub = _syn_layers(flashes=[(100000, 100000), (200000, 100000, 5000, 5000)], draws=[[(100000, 100000), (200000, 100000)], [(200000, 100000), (200010, 100010)]])
    nt, tracks = _syn_netting(stub, {"R1": [_pad("1", 10.0, 10.0)]}, {("R1", "1"): "A"}, holes=[(3000, (200000, 100000), (200000, 100000))])
    expect(nt.item_nets(tracks, [], [])["t"][-1][0] == {"A"}, "구멍 안의 짧은 트랙도 네트를 받아야 함")
    # 무극성 부품: 보드 패드의 1·2번 네트가 동박과 반대면 바뀐 것으로 분류(보드 패드는 그대로)
    padsn = {"R1": [_pad("1", 10.0, 10.0), _pad("2", 20.0, 10.0)], "R2": [_pad("1", 30.0, 10.0), _pad("2", 40.0, 10.0)]}
    layn = _syn_layers(flashes=[(100000, 100000), (200000, 100000), (300000, 100000), (400000, 100000)], draws=[[(200000, 100000), (300000, 100000)]])
    nt, _ = _syn_netting(layn, padsn, {("R1", "1"): "A", ("R1", "2"): "B", ("R2", "1"): "A", ("R2", "2"): "C"}, nonpolar=["R1"])
    expect(nt.swapped == ["R1"] and not nt.shorts and not nt.opens, f"무극성 1·2번 바뀜 {nt.swapped} {nt.shorts} {nt.opens}")

    # 2. 채움 (T3): 정확한 벡터 모양과 래스터 경로
    sq = [(0, 0), (100000, 0), (100000, 100000), (0, 100000)]
    hole = [(20000, 20000), (40000, 20000), (40000, 40000), (20000, 40000)]
    regs = [(0, ("region", True, [sq])), (1, ("region", False, [hole]))]
    exact, rest, st = classify_pour(regs)
    expect(len(exact) == 1 and not rest and len(exact[0]["holes"]) == 1, f"안쪽 구멍은 벡터 경로여야 함: {st}")
    fr = fracture(exact[0]["outer"], exact[0]["holes"])
    expect(close(abs(signed_area(fr)), 1e10 - 4e8, 1e-6), f"다리로 이은 고리의 넓이 {signed_area(fr)}")
    isl, _ = build_islands("GTL", regs)
    expect(len(isl) == 1 and isl[0]["path"] == "vector" and close(isl[0]["area"], 96.0, 1e-6), f"벡터 섬 {[(i['path'], i['area']) for i in isl]}")
    ref = V.rasterise([o for _, o in regs], 100)
    expect(raster_cells(xor_raster(ref, V.rasterise([("region", True, [fr])], 100))) <= 0.001 * raster_cells(ref), "다리로 이은 고리의 래스터가 원본과 같아야 함(XOR < 0.1 %)")
    expect(raster_cells(xor_raster(ref, island_raster(isl[0], 100))) == 0, "섬 래스터가 원본 채움과 같아야 함")
    # 경계를 가로지르는 LPC, 서로 겹치는 두 LPC는 래스터 경로
    cut = [(90000, 40000), (120000, 40000), (120000, 60000), (90000, 60000)]
    ov1, ov2 = [(50000, 60000), (70000, 60000), (70000, 80000), (50000, 80000)], [(60000, 70000), (80000, 70000), (80000, 90000), (60000, 90000)]
    for name, extra in (("경계를 가로지르는 LPC", [(1, ("region", False, [cut]))]), ("겹치는 두 LPC", [(1, ("region", False, [ov1])), (2, ("region", False, [ov2]))])):
        rg = [(0, ("region", True, [sq]))] + extra
        ex2, rest2, st2 = classify_pour(rg)
        expect(not ex2 and rest2, f"{name}는 벡터 경로가 아니어야 함: {st2}")
        isl2, _ = build_islands("GTL", rg)
        ref2 = V.rasterise([o for _, o in rg], 100)
        a_ref = raster_cells(ref2) * mm(100) ** 2
        expect(len(isl2) == 1 and isl2[0]["path"] == "raster" and abs(isl2[0]["area"] - a_ref) <= 0.005 * a_ref, f"{name}: 래스터 섬 넓이 {[i['area'] for i in isl2]} ≈ {a_ref}")
        expect(raster_cells(xor_raster(ref2, island_raster(isl2[0], 100))) <= 0.005 * raster_cells(ref2), f"{name}: 래스터 섬의 모양이 원본과 0.5 % 안으로 같아야 함")
        isl2b, _ = build_islands("GTL", rg)
        expect([(i["outer"], i["holes"], i["fracture"]) for i in isl2] == [(i["outer"], i["holes"], i["fracture"]) for i in isl2b], f"{name}: 같은 입력이면 같은 출력")
    # 대각으로만 맞닿은 셀은 서로 다른 덩어리
    diag = {0: [(0, 1)], 1: [(1, 2)]}
    expect(len(raster_components(diag, 100)) == 2, "대각으로만 닿은 셀은 두 덩어리여야 함")
    o_, h_ = trace_raster({0: [(0, 3)], 1: [(0, 1), (2, 3)], 2: [(0, 3)]}, 1)
    expect(len(o_) == 1 and len(h_) == 1 and close(abs(signed_area(h_[0])), 1.0), f"구멍 있는 덩어리의 경계: 바깥 {len(o_)}, 구멍 {len(h_)}")
    # 구멍 둘 이상의 정확한 고리, 구멍이 서로 닿으면 벡터 경로 아님
    h2 = [(60000, 60000), (80000, 60000), (80000, 80000), (60000, 80000)]
    fr2 = fracture(sq, [hole, h2])
    expect(close(abs(signed_area(fr2)), 1e10 - 8e8, 1e-6), "구멍 둘의 다리 고리 넓이")
    h3 = [(40000, 25000), (50000, 25000), (50000, 35000), (40000, 35000)]
    expect(not classify_pour([(0, ("region", True, [sq])), (1, ("region", False, [hole])), (2, ("region", False, [h3]))])[0], "서로 닿는 구멍은 벡터 경로가 아니어야 함")

    # 3. KiCad 거버 읽기 (T7)
    kg = (
        "G04 #@! TF.FileFunction,Copper,L1,Top*\n%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\nG01*\n%ADD10C,0.500000*%\n%ADD11R,1.000000X2.000000*%\n"
        "G04 #@! TD*\nD11*\nX10000000Y20000000D03*\nD10*\nX0Y0D02*\nX1000000Y0D01*\nG36*\nX0Y1000000D02*\nG01*\nX2000000Y1000000D01*\nX2000000Y3000000D01*\nX0Y3000000D01*\nX0Y1000000D01*\nG37*\n"
        "G75*\nG03*\nX5000000Y0I2500000J0D01*\nM02*\n"
    )
    objs = parse_kicad_gerber(kg)
    kinds = [o[0] for o in objs]
    expect(kinds == ["flash", "draw", "region", "draw"], f"KiCad 거버 객체 {kinds}")
    expect(objs[0][2] == "R" and objs[0][3:] == (100000, 200000, (10000, 20000)), f"직사각형 플래시 {objs[0]}")
    expect(objs[1][3] == [(0, 0), (10000, 0)] and objs[1][2] == 5000, f"선 {objs[1]}")
    expect(len(objs[2][2]) == 1 and len(objs[2][2][0]) == 5, f"영역 윤곽 {objs[2][2]}")
    expect(len(objs[3][3]) > 3 and close(objs[3][3][-1][0], 50000, 1e-6), "호는 점열로 펴서 읽어야 함")
    try:
        parse_kicad_gerber("%FSLAX46Y46*%\n%AMFoo*1,1,1,0,0*%\nM02*\n")
        expect(False, "매크로 조리개는 거부해야 함")
    except ValueError:
        pass

    # 4. 동박 차이 (T6): 같으면 0, 트랙이 0.2 mm 옮겨지면 그 자리에 덩어리
    base = [("draw", True, 2540, [(100000, 100000), (300000, 100000)]), ("flash", True, "R", 100000, 100000, (10000, 10000))]
    d0 = diff_layer(base, list(base), {"footprints": []})
    expect(d0["xor"] == 0 and d0["clusters"] == 0, f"같은 동박은 차이 0이어야 함: {d0['xor']}")
    moved = [("draw", True, 2540, [(100000, 102000), (300000, 102000)]), base[1]]
    d1 = diff_layer(base, moved, {"footprints": []})
    expect(d1["xor"] > 0 and d1["listed"] and d1["listed"][0]["bbox"][0] < 11 and d1["listed"][0]["bbox"][2] > 29, f"옮겨진 트랙은 덩어리로 잡혀야 함: {d1['listed'][:1]}")
    expect(close(disk_coverage(V.rasterise([("flash", True, "C", 0, 0, (10000,))], 100), 0, 0, 2500), 1.0, 1e-9), "원판 전체가 덮이면 비율 1")
    expect(disk_coverage({}, 0, 0, 2500) == 0.0, "덮이지 않으면 비율 0")

    # 5. 노드를 쓰고 다시 읽기 (T4)
    if emit is not None:
        rt = {
            "tracks": [{"layer": "GTL", "path": 0, "order": 5, "k": 0, "p": (100000, 100000), "q": (300000, 100000), "width": 2540, "net": "GND"}],
            "vias": [{"x": 200000, "y": 100000, "hole": 0, "mask": {"Top": 0.0, "Bottom": 1.0}, "net": "GND"}],
            "islands": [{"layer": "G2", "outer": sq, "holes": [hole], "fracture": fracture(sq, [hole]), "net": "GND"}],
        }
        nodes = routing_nodes(rt)
        text = "(kicad_pcb\n" + "".join(emit(x, 1) for x in nodes) + ")\n"
        rb = read_routing(text)
        expect(compare_readback(rt, rb) == [], f"쓰고 다시 읽으면 같아야 함: {compare_readback(rt, rb)}")
        expect(rb["vias"][0]["tenting"] == ("yes", "no") and rb["segments"][0]["layer"] == "F.Cu" and rb["zones"][0]["layer"] == "In2.Cu", "읽은 값: 마스크 덮임·층")
        expect(text == "(kicad_pcb\n" + "".join(emit(x, 1) for x in routing_nodes(rt)) + ")\n", "같은 입력이면 같은 출력")
        for label, edit in (
            ("0.05 mm 옮겨진 비아", lambda r: r["vias"][0].update(x=200500)),
            ("틀린 층의 트랙", lambda r: r["tracks"][0].update(layer="GBL")),
            ("바뀐 네트", lambda r: r["tracks"][0].update(net="VCC")),
            ("바뀐 마스크 덮임", lambda r: r["vias"][0].update(mask={"Top": 1.0, "Bottom": 1.0})),
        ):
            import copy

            bad = copy.deepcopy(rt)
            edit(bad)
            expect(bool(compare_readback(bad, rb)), f"{label}를 잡아야 함")
        nonet = copy.deepcopy(rt)
        nonet["tracks"][0]["net"] = None
        nonet["islands"][0]["net"] = None
        txt2 = "(kicad_pcb\n" + "".join(emit(x, 1) for x in routing_nodes(nonet)) + ")\n"
        rb2 = read_routing(txt2)
        expect(rb2["segments"][0]["net"] is None and rb2["zones"][0]["net"] is None and not compare_readback(nonet, rb2), "네트 없는 항목을 쓰고 읽기")
    return failures

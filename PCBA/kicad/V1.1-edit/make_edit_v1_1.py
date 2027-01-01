"""확장보드 V1.1 KiCad 편집용 보드 만들기 (이슈 #44). **한 번 실행하는 스크립트**이며, 이후 보드는 사람이 손으로 고친다.

`PCBA/kicad/V1.1/ArduinoUnoQV1.1.kicad_pcb`(기준본: 원본과 똑같이 옮긴 것, 수정하지 않는다)에서
`PCBA/kicad/V1.1-edit/ArduinoUnoQV1.1.kicad_pcb`(편집용)를 만든다.
- 풋프린트·설정·층·네트·외곽선(Edge.Cuts)·비아는 기준본 노드를 그대로 쓴다. 부품 위치·패드·네트는 같다.
- 트랙: 0.1 mm 미만 조각을 이웃에 접어 넣고, 일직선으로 나뉜 것을 합치고, 같은 네트 존 채움 안에 묻힌 트랙을 뺀다.
  뺀 트랙이 다시 채운 결과에서 미연결이나 동박 결손을 만들면 되돌린다.
- 존: 네트·층마다 기준본 채움의 합집합을 닫기(morphological close)로 합치고 바깥 경계만 따서 단순한 윤곽 하나로 만든다.
  구멍은 없고(KiCad가 다른 네트 항목 둘레를 알아서 비운다), 윤곽은 원본 채움보다 줄어들지 않는다.
  패드·비아에 가려 동박이 더 주지 않는 섬은 존으로 만들지 않고, 합칠 수 없는 섬은 이유와 함께 따로 둔다.
- kicad-cli(>= 10)가 있으면 존을 다시 채워 그 채움을 보드에 저장한다. 없으면 윤곽만 쓰고 KiCad에서 B 키로 채워야 한다(설치하지 않는다).

실행 (저장소 루트에서; 표준 라이브러리만 쓴다):
    python3 -I PCBA/kicad/V1.1-edit/make_edit_v1_1.py            # 보드가 이미 있으면 덮어쓰지 않고 종료 코드 1
    python3 -I PCBA/kicad/V1.1-edit/make_edit_v1_1.py --force    # 다시 만든다(손으로 고친 내용은 사라진다)
    python3 -I PCBA/kicad/V1.1-edit/make_edit_v1_1.py --self-test

사람이 고친 뒤의 점검은 check_edit_v1_1.py를 쓴다(보드 파일을 바이트 단위로 비교하지 않는다).
"""
import sys

sys.dont_write_bytecode = True

import argparse
import collections
import concurrent.futures
import contextlib
import io
import math
import shutil
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_module(name, path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CK = load_module("check_edit_v1_1", HERE / "check_edit_v1_1.py")
MK = CK.mk()
REF_DIR = CK.REF_DIR
BOARD = HERE / CK.BOARD_NAME
REPORT = HERE / "edit_build_report.txt"
UNIT = CK.UNIT
GRID = CK.GRID

# ---- 설정 ----------------------------------------------------------------
SHORT_UNITS = round(CK.SHORT_MM * UNIT)
CLOSE_MM = 0.4  # 닫기 반지름: 이보다 좁은 틈·홈은 메운다
SIMPLIFY_MM = 0.05  # 윤곽을 줄일 때 벗어나도 되는 거리(안쪽으로는 줄지 않게 바깥으로 그만큼 키운 뒤 줄인다)
REDUNDANT_MM2 = 0.02  # 같은 네트의 패드·비아·트랙을 빼고 남는 넓이가 이보다 작은 채움 섬은 존으로 만들지 않는다
BURIED_BODY_MM2 = 0.01  # 중심선은 채움 안이지만 폭이 채움 밖으로 이만큼 넘는 트랙은 묻힌 것으로 치지 않고 둔다
GAP_KEEP_MM2 = 0.05  # 트랙을 빼서 다시 채운 동박이 이만큼 이상 줄면 되돌린다
# 존 설정. 기준본과 같은 값(clearance, min_thickness, thermal)을 명시한다. 패드는 직접(solid) 연결이라 thermal 값은 쓰이지 않는다.
ZONE_CLEARANCE = 0.1524
ZONE_MIN_THICKNESS = 0.1524
ZONE_THERMAL_GAP = 0.254
ZONE_THERMAL_BRIDGE = 0.254
ZONE_HATCH = 0.5
ISLAND_REMOVAL_MODE = 1  # 0 = 항상 고립 동박 제거, 1 = 제거하지 않음(기준본과 같음), 2 = 작은 것만
# 우선순위(높을수록 먼저 채운다). GND 홍수는 가장 낮고, 작은 전원·신호 네트가 그 위에 온다.
PRIORITY_ORDER = ("GND", "VDD3V3", "VCC5V", "Net-(D1-K)", "Net-(D2-K)", "Net-(D5-K)", "Net-(U3-SW)", "Power", "Power_IN", "BAT_IN")


def uid(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ArduinoUnoQV1.1-edit/pcb/" + "/".join(str(p) for p in parts)))


def priority_of(net, extra):
    """기본 순서(PRIORITY_ORDER, 그 밖의 네트는 이름순)에서의 우선순위. 0은 KiCad가 저장할 때 생략하므로 1부터."""
    order = list(PRIORITY_ORDER) + sorted(n for n in extra if n not in PRIORITY_ORDER)
    return order.index(net) + 1


ENCLOSE_FRACTION = 0.5  # 한 존의 윤곽이 다른 네트 채움의 이 비율 이상을 덮으면 덮은 쪽이 더 낮은 우선순위(덮인 쪽이 먼저 채워진다)


def assign_priorities(zones, ref_objs):
    """네트별 우선순위 ({네트: 번호}, 메모). 기본 순서(GND가 가장 낮음)를 따르되, 윤곽이 다른 네트의 기준본 채움 대부분을 덮는 존의 네트는
    덮인 네트보다 낮게 한다(안 그러면 덮인 쪽이 잘려 나간다). 같은 네트는 층이 달라도 같은 번호."""
    V = CK.V()
    nets = {z["net"] for z in zones}
    base = {n: priority_of(n, nets) for n in nets}
    full = {key: V.rasterise(objs, GRID) for key, objs in ref_objs.items()}
    below, notes = set(), []
    for z in zones:
        P = polygon_raster(z["outline"])
        for (net, layer), U in full.items():
            if layer != z["layer"] or net == z["net"] or net not in nets:
                continue
            total = CK.area_mm2(U)
            ov = CK.area_mm2(intersect_raster(P, U))
            if total and ov >= ENCLOSE_FRACTION * total:
                if (z["net"], net) not in below:
                    notes.append(f"{z['net']} {layer} 윤곽이 {net} 채움의 {100 * ov / total:.0f} %를 덮음 → {z['net']}가 {net}보다 낮은 우선순위")
                below.add((z["net"], net))
    order, remaining = [], set(nets)
    while remaining:
        ready = [n for n in remaining if not any(b == n and a in remaining and a != n for a, b in below)]
        if not ready:
            ready = list(remaining)
            notes.append("우선순위 제약이 순환함: 기본 순서로 둔다 " + ", ".join(sorted(remaining)))
        n = min(ready, key=lambda x: (base[x], x))
        order.append(n)
        remaining.discard(n)
    return {n: i + 1 for i, n in enumerate(order)}, notes


# --------------------------------------------------------------------------
# 트랙 정리
# --------------------------------------------------------------------------
def near(p, q, tol=CK.JOINT_TOL):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def seg_info(s):
    return f"{s['net']} {s['layer']} 폭 {s['w'] / UNIT:g} 길이 {CK.seg_len(s):.4f} [{s['uuid'][:8]}]"


def fold_shorts(segs, vias, pads, log):
    """0.1 mm 미만 조각을 없앤다. 반복해서 더 줄일 수 없을 때까지. 남는 것은 (조각, 이유) 목록."""
    left = []
    while True:
        cand = sorted((s for s in segs if CK.seg_len(s) * UNIT < SHORT_UNITS and not any(s is x[0] for x in left)), key=lambda s: (CK.seg_len(s), s["uuid"]))
        if not cand:
            return left
        s = cand[0]
        A, B, layer = s["a"], s["b"], s["layer"]
        anc_a = anchors_key(A, layer, vias, pads)
        anc_b = anchors_key(B, layer, vias, pads)
        if anc_a & anc_b:  # 같은 비아·패드 안에 두 끝이 다 있다: 그 구리가 두 끝을 이미 잇는다
            segs.remove(s)
            log.append({"action": "delete_in_hole", "net": s["net"], "layer": layer, "detail": f"{seg_info(s)}: 두 끝이 같은 비아·패드 {sorted(anc_a & anc_b)[0]} 안"})
            continue
        moves = []  # (옮길 끝점, 옮겨 갈 곳)
        if not anc_b or anc_b <= anc_a:
            moves.append((B, A))
        if not anc_a or anc_a <= anc_b:
            moves.append((A, B))
        if not moves:
            left.append((s, f"두 끝이 서로 다른 비아·패드에 걸려 있음({sorted(anc_a)} / {sorted(anc_b)})"))
            continue

        def deviation(mv):
            src, dst = mv
            worst = 0.0
            for t in segs:
                if t is s or t["layer"] != layer or t["net"] != s["net"]:
                    continue
                for k in ("a", "b"):
                    if near(t[k], src):
                        other = t["b" if k == "a" else "a"]
                        v0, v1 = (other[0] - src[0], other[1] - src[1]), (other[0] - dst[0], other[1] - dst[1])
                        if math.hypot(*v1) == 0:
                            worst = max(worst, math.pi)
                            continue
                        ang = abs(math.atan2(v0[0] * v1[1] - v0[1] * v1[0], v0[0] * v1[0] + v0[1] * v1[1]))
                        worst = max(worst, ang)
            return worst

        src, dst = min(moves, key=lambda mv: (deviation(mv), mv != moves[0]))
        segs.remove(s)
        moved, dropped = 0, 0
        for t in list(segs):
            if t["layer"] != layer or t["net"] != s["net"]:
                continue
            for k in ("a", "b"):
                if near(t[k], src):
                    t[k] = dst
                    moved += 1
            if t["a"] == t["b"]:
                segs.remove(t)
                dropped += 1
        log.append({"action": "fold_short", "net": s["net"], "layer": layer,
                    "detail": f"{seg_info(s)}: 끝점 {tuple(v / UNIT for v in src)} → {tuple(v / UNIT for v in dst)}로 접음, 이웃 끝점 {moved}개 이동, 길이 0이 된 것 {dropped}개 삭제"})


def anchors_key(pt, layer, vias, pads):
    """그 점에 닿는 비아·패드 식별자 집합."""
    out = {f"via@({v_['x'] / UNIT:g},{v_['y'] / UNIT:g})" for v_ in vias if CK.point_in_via(pt, v_)}
    out |= {f"{p['ref']}.{p['pin']}" for p in pads if layer in p["layers"] and CK.point_in_pad(pt, p)}
    return out


def merge_collinear(segs, vias, pads, log):
    """같은 네트·층·폭의 두 트랙이 일직선으로 이어지고 그 끝점에 다른 트랙·비아가 없으면 하나로 합친다. 폭은 바꾸지 않는다."""
    merged = 0
    while True:
        ends = collections.defaultdict(list)
        for s in segs:
            for k in ("a", "b"):
                ends[(s["layer"], s[k])].append((s, k))
        # 끝점이 JOINT_TOL 안에서 같은 점인데 좌표가 다른 경우도 한 점으로 본다
        hit = None
        for (layer, pt), lst in sorted(ends.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            group = list(lst)
            for (l2, p2), lst2 in ends.items():
                if l2 == layer and p2 != pt and near(p2, pt):
                    group += lst2
            if len(group) != 2:
                continue
            (s1, k1), (s2, k2) = group
            if s1 is s2 or s1["net"] != s2["net"] or s1["w"] != s2["w"]:
                continue
            if any(CK.point_in_via(pt, v_) for v_ in vias):
                continue
            far1, far2 = s1["b" if k1 == "a" else "a"], s2["b" if k2 == "a" else "a"]
            if CK.collinear(far1, pt, far2):
                hit = (s1, s2, far1, far2, pt)
                break
        if hit is None:
            return merged
        s1, s2, far1, far2, pt = hit
        log.append({"action": "merge_collinear", "net": s1["net"], "layer": s1["layer"],
                    "detail": f"{seg_info(s1)} + {seg_info(s2)} → 하나({tuple(v / UNIT for v in far1)} → {tuple(v / UNIT for v in far2)}), 합친 점 {tuple(v / UNIT for v in pt)}"})
        s1["a"], s1["b"] = far1, far2
        segs.remove(s2)
        merged += 1


def clean_tracks(segs, vias, pads):
    """(정리된 트랙, 로그, 접지 못한 짧은 조각)."""
    segs = [dict(s) for s in segs]
    log = []
    left = []
    for _ in range(20):
        before = len(segs), sum(1 for _ in log)
        left = fold_shorts(segs, vias, pads, log)
        merge_collinear(segs, vias, pads, log)
        if (len(segs), len(log)) == (before[0], before[1]):
            break
    return segs, log, left


def buried_candidates(segs, ref_fill):
    """같은 네트·층 기준본 채움 안에 중심선이 들어가고 폭도 거의 들어가는 트랙."""
    out = []
    for s in segs:
        f = ref_fill.get((s["net"], s["layer"]))
        if not f or not CK.raster_covered(CK.track_raster(s, GRID, center=True), f):
            continue
        over = CK.area_mm2(CK.subtract_raster(CK.track_raster(s, GRID), f))
        out.append((s, over))
    return out


# --------------------------------------------------------------------------
# 래스터 모양 도구: 닫기, 윤곽 따기 (거친 격자 GM에서 한다. 거친 칸은 세밀한 칸이 하나라도 있으면 켜므로 결과는 원래 모양을 포함한다)
# --------------------------------------------------------------------------
GM = 200  # 0.02 mm: 닫기·윤곽 격자
FACTOR = GM // GRID


def coarsen(ras):
    out = {}
    for j, sp in ras.items():
        out.setdefault(j // FACTOR, []).extend((a // FACTOR, -(-b // FACTOR)) for a, b in sp)
    return {j: CK.V().merge_spans(s) for j, s in out.items()}


def refine(ras):
    out = {}
    for j, sp in ras.items():
        fine = [(a * FACTOR, b * FACTOR) for a, b in sp]
        for k in range(FACTOR):
            out[j * FACTOR + k] = fine
    return out


dilate, complement, raster_bbox = CK.dilate, CK.complement, CK.raster_bbox


def close(ras, r):
    """닫기(부풀렸다 줄이기): 반지름 r칸보다 좁은 틈·홈을 메운다. 결과는 원래 모양을 포함한다."""
    if r <= 0 or not ras:
        return ras
    x0, y0, x1, y1 = raster_bbox(ras)
    bb = (x0 - 2 * r - 2, y0 - 2 * r - 2, x1 + 2 * r + 2, y1 + 2 * r + 2)
    return complement(dilate(complement(dilate(ras, r), bb), r), bb)


def outer_outline(comp, fine, tol_units, excl=None):
    """거친 격자의 한 덩어리(comp)의 바깥 경계만 따서(구멍 무시) 줄인 윤곽(정수 좌표).
    줄이면 안쪽으로 파고들 수 있어서 줄이기 전에 tol만큼 키운다. fine(세밀한 격자)의 원래 섬을 윤곽이 포함하는지 확인한다."""
    r = CK.R()
    tol_cells = math.ceil(tol_units / GM)
    grown = dilate(comp, tol_cells + 1)
    if excl:  # 다른 네트의 기준본 채움은 침범하지 않는다(원래 모양 comp는 항상 포함)
        grown = CK.union_rasters([CK.subtract_raster(grown, excl), comp])
    outers, _ = r.trace_raster(grown, GM)
    ring = max(outers, key=r.signed_area)
    ring = [(round(x), round(y)) for x, y in ring]
    for tol in (tol_units, tol_units // 2, tol_units // 4, 0):
        simp = r.simplify(ring, tol) if tol > 0 else ring
        if len(simp) >= 3 and CK.raster_covered(fine, polygon_raster(simp)):
            return simp
    return ring


def polygon_raster(ring):
    return CK.V().rasterise([("region", True, [list(ring)])], GRID)


def ring_distance(ra, rb):
    """두 윤곽 사이 가장 가까운 거리(1e-4 mm): 꼭짓점↔변."""
    def pt_seg(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
        return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
    best = math.inf
    for p in ra:
        for a, b in zip(rb, rb[1:] + rb[:1]):
            best = min(best, pt_seg(p, a, b))
    for p in rb:
        for a, b in zip(ra, ra[1:] + ra[:1]):
            best = min(best, pt_seg(p, a, b))
    return best


# --------------------------------------------------------------------------
# 존 다시 만들기
# --------------------------------------------------------------------------
def intersect_raster(a, b):
    out = {}
    for j, s in a.items():
        if j in b:
            x = CK.V().subtract_spans(s, CK.V().subtract_spans(s, b[j]))
            if x:
                out[j] = x
    return out


def plan_zones(ref_fill_objs, copper_objs, nets_on_layer_raster):
    """기준본 채움에서 존 계획을 만든다.

    ref_fill_objs: {(네트, 층): [region 객체]} 기준본 채움.
    copper_objs: {(네트, 층): [객체]} 같은 네트의 패드·비아·트랙(존 채움 제외)
    nets_on_layer_raster: {층: {네트: 래스터}} 다른 네트 동박(이유를 적을 때 쓴다)
    반환: (zones, dropped, kept) — kept: {(네트, 층): 존이 덮어야 하는 기준본 채움 래스터}
    zones: [{"net","layer","outline","area","siblings","reason"(따로 둔 경우)}], dropped: 패드에 가려 만들지 않은 섬.
    """
    V = CK.V()
    close_r = round(CLOSE_MM * UNIT / GM)
    zones, dropped, kept = [], [], {}
    coarse_layer = {}  # 층: {네트: 거친 래스터} (이유 계산용, 필요할 때만 만든다)
    keys = sorted(ref_fill_objs, key=lambda k: (str(k[0]), k[1]))
    full = {key: V.rasterise(ref_fill_objs[key], GRID) for key in keys}  # 기준본 채움(섬 제거 전)
    excl_layer = collections.defaultdict(dict)  # 층: {네트: 거친 래스터}
    for (net_, layer_), U_ in full.items():
        excl_layer[layer_][net_] = coarsen(U_)
    for key in keys:
        net, layer = key
        U = full[key]
        own = V.rasterise(copper_objs[key], GRID) if copper_objs.get(key) else {}
        keep = {}
        for comp in CK.R().raster_components(U, GRID):
            resid = CK.area_mm2(CK.subtract_raster(comp, own))
            if resid < REDUNDANT_MM2:
                dropped.append({"net": net, "layer": layer, "area": CK.area_mm2(comp), "resid": resid, "bbox": CK.clusters(comp)[0]["bbox"]})
                continue
            keep = CK.union_rasters([keep, comp])
        if not keep:
            continue
        kept[key] = keep
        excl = CK.union_rasters([r_ for n2, r_ in excl_layer[layer].items() if n2 != net])
        keep_c = coarsen(keep)
        closed = CK.union_rasters([CK.subtract_raster(close(keep_c, close_r), excl), keep_c])
        outs = []
        for comp in CK.R().raster_components(closed, GM):
            fine = intersect_raster(keep, refine(comp))
            outline = outer_outline(comp, fine, round(SIMPLIFY_MM * UNIT), excl)
            outs.append({"net": net, "layer": layer, "outline": outline, "area": CK.area_mm2(polygon_raster(outline)), "comp": comp})
        outs.sort(key=lambda z: (z["outline"][0][1], z["outline"][0][0]))
        for z in outs:
            z["siblings"] = len(outs)
        zones += outs
        if len(outs) > 1:
            if layer not in coarse_layer:
                coarse_layer[layer] = {n2: coarsen(r2) for n2, r2 in nets_on_layer_raster.get(layer, {}).items()}
            for i, z in enumerate(outs):
                others = [o for j, o in enumerate(outs) if j != i]
                near_o = min(others, key=lambda o: ring_distance(z["outline"], o["outline"]))
                d = ring_distance(z["outline"], near_o["outline"]) / UNIT
                reach = math.ceil(max(d, 0.4) * UNIT / GM) + 1
                corridor = intersect_raster(dilate(z["comp"], reach), dilate(near_o["comp"], reach))
                other_nets = {}
                for n2, r2 in coarse_layer[layer].items():
                    if n2 != net:
                        hit = intersect_raster(r2, corridor)
                        if hit:
                            other_nets[str(n2) if n2 else "(네트 없음)"] = CK.area_mm2(hit, GM)
                if other_nets:
                    z["reason"] = "가장 가까운 같은 네트 존과의 사이(거리 %.2f mm)에 다른 네트 동박이 있다: %s. 윤곽을 이으면 그 위를 덮는다" % (d, ", ".join(sorted(other_nets)))
                else:
                    z["reason"] = "가장 가까운 같은 네트 존과의 거리가 %.2f mm로 닫기 지름(%.2f mm)보다 멀다. 이으면 기준본에 없는 동박 다리가 생긴다" % (d, 2 * CLOSE_MM)
    return zones, dropped, kept


# --------------------------------------------------------------------------
# 보드 노드 만들기
# --------------------------------------------------------------------------
def kxy(pt):
    return MK.num(pt[0] / UNIT, 4), MK.num(pt[1] / UNIT, 4)


def segment_node(s):
    return MK.n("segment", MK.n("start", *kxy(s["a"])), MK.n("end", *kxy(s["b"])), MK.n("width", MK.num(s["w"] / UNIT, 4)), MK.n("layer", MK.Q(s["layer"])),
                MK.n("net", MK.Q(s["net"] or "")), MK.n("uuid", MK.Q(s["uuid"])))


def zone_node(z, prio, index):
    name = f"{z['net']}_{z['layer']}" + (f"_{index + 1}" if z.get("siblings", 1) > 1 else "")
    return MK.n("zone", MK.n("net", MK.Q(z["net"])), MK.n("layer", MK.Q(z["layer"])), MK.n("uuid", MK.Q(uid("zone", z["net"], z["layer"], index))),
                MK.n("name", MK.Q(name)), MK.n("hatch", "edge", MK.num(ZONE_HATCH)), MK.n("priority", str(prio)),
                MK.n("connect_pads", "yes", MK.n("clearance", MK.num(ZONE_CLEARANCE))), MK.n("min_thickness", MK.num(ZONE_MIN_THICKNESS)),
                MK.n("fill", "yes", MK.n("thermal_gap", MK.num(ZONE_THERMAL_GAP)), MK.n("thermal_bridge_width", MK.num(ZONE_THERMAL_BRIDGE)),
                     MK.n("island_removal_mode", str(ISLAND_REMOVAL_MODE))),
                MK.n("polygon", MK.n("pts", *[MK.n("xy", *kxy(p)) for p in z["outline"]])))


def assemble(ref_root, segs, zones, prio, fills=None):
    """기준본 노드에서 트랙·존만 바꾼 보드 텍스트. fills: {존 uuid: [노드]}."""
    root = []
    done = False
    for c in ref_root:
        if isinstance(c, list) and c and c[0] in ("segment", "zone"):
            if not done:
                root += [segment_node(s) for s in segs]
                done = True
            continue
        if isinstance(c, list) and c and c[0] == "via":
            root.append(c)
            continue
        root.append(c)
    # 존은 비아 뒤, embedded_fonts 앞에 둔다
    out, zcount = [], collections.Counter()
    zn = []
    for z in zones:
        idx = zcount[(z["net"], z["layer"])]
        zcount[(z["net"], z["layer"])] += 1
        node = zone_node(z, prio[z["net"]], idx)
        uuid_ = CK.kid(node, "uuid")[1]
        if fills and uuid_ in fills:
            node += fills[uuid_]
        zn.append(node)
    for c in root:
        if isinstance(c, list) and c and c[0] == "embedded_fonts":
            out += zn
        out.append(c)
    return MK.emit(out)


# --------------------------------------------------------------------------
# kicad-cli로 다시 채우기
# --------------------------------------------------------------------------
class Refiller:
    def __init__(self, exe):
        self.exe = exe

    def run(self, text):
        """보드 텍스트를 임시 프로젝트에 넣고 다시 채워 DRC까지 돌린다: (DRC JSON, 채운 보드 텍스트)."""
        with tempfile.TemporaryDirectory(prefix="editgen_") as tmp:
            tmp = Path(tmp)
            self._copy(tmp, text)
            data, err = CK.run_drc(self.exe, tmp, refill=True, save=True)
            if data is None:
                raise RuntimeError(f"DRC 실패: {err}")
            return data, (tmp / CK.BOARD_NAME).read_text(encoding="utf-8")

    @staticmethod
    def _copy(tmp, text):
        for p in HERE.iterdir():
            if p.suffix in (".kicad_pro", ".kicad_sch") or p.name == "fp-lib-table":
                shutil.copy(p, tmp / p.name)
        shutil.copytree(HERE / "ArduinoUnoQV1.1-import-fps.pretty", tmp / "ArduinoUnoQV1.1-import-fps.pretty")
        (tmp / CK.BOARD_NAME).write_text(text, encoding="utf-8", newline="\n")


def extract_fills(saved_text):
    """KiCad가 저장한 보드에서 존별 채움 노드({uuid: [노드]})."""
    root = MK.parse_q(saved_text)
    out = {}
    for z in CK.kids(root, "zone"):
        nodes = [c for c in z if isinstance(c, list) and c and c[0] in ("filled_areas_thickness", "filled_polygon")]
        out[CK.kid(z, "uuid")[1]] = nodes
    return out


# --------------------------------------------------------------------------
# 자체 시험
# --------------------------------------------------------------------------
def _s(a, b, w=1524, net="N", layer="F.Cu", name="x"):
    return {"a": a, "b": b, "w": w, "net": net, "layer": layer, "uuid": uid("t", name, a, b)}


def self_test():
    fails = []

    def ok(cond, msg):
        if not cond:
            fails.append(msg)

    # 1) 짧은 조각을 접어도 양 끝의 연결이 유지된다
    chain = [_s((0, 0), (50000, 0), name="1"), _s((50000, 0), (50000, 600), name="2"), _s((50000, 600), (100000, 600), name="3")]
    log = []
    segs = [dict(s) for s in chain]
    left = fold_shorts(segs, [], [], log)
    ok(not left and len(segs) == 2 and all(CK.seg_len(s) >= 0.1 for s in segs), "짧은 조각을 접음")
    pts = {segs[0]["a"], segs[1]["b"]}
    ok(pts == {(0, 0), (100000, 600)}, "양 끝이 그대로")
    ok(near(segs[0]["b"], segs[1]["a"]), "접은 뒤에도 이어져 있음")
    # 2) 같은 비아 안의 조각만 지운다
    via = {"x": 0, "y": 0, "d": 5000, "net": "N", "layers": ("F.Cu", "B.Cu")}
    segs = [_s((0, 0), (0, 300), name="h"), _s((0, 0), (30000, 0), name="l")]
    log = []
    fold_shorts(segs, [via], [], log)
    ok(len(segs) == 1 and log[0]["action"] == "delete_in_hole", "비아 안 조각 삭제")
    via2 = {"x": 0, "y": 0, "d": 400, "net": "N", "layers": ("F.Cu", "B.Cu")}  # 한 끝만 덮는 비아
    segs = [_s((0, 0), (0, 600), name="h2"), _s((0, 600), (30000, 600), name="l2")]
    log = []
    fold_shorts(segs, [via2], [], log)
    ok(all(l_["action"] != "delete_in_hole" for l_ in log), "한 끝만 비아에 걸리면 삭제하지 않고 접음")
    ok(any(s["a"] == (0, 0) or s["b"] == (0, 0) for s in segs), "비아 쪽 끝점은 그대로")
    # 3) 일직선 합치기: 비아·세 번째 트랙이 닿으면 거부, 폭이 다르면 거부, 합쳐도 폭은 같다
    line = [_s((0, 0), (10000, 0), name="a"), _s((10000, 0), (20000, 0), name="b")]
    segs = [dict(s) for s in line]
    ok(merge_collinear(segs, [], [], []) == 1 and len(segs) == 1 and segs[0]["w"] == 1524, "일직선 합침")
    segs = [dict(s) for s in line]
    ok(merge_collinear(segs, [{"x": 10000, "y": 0, "d": 5000, "net": "N", "layers": ()}], [], []) == 0, "비아가 있으면 합치지 않음")
    segs = [dict(s) for s in line] + [_s((10000, 0), (10000, 9000), name="c")]
    ok(merge_collinear(segs, [], [], []) == 0, "세 번째 트랙이 닿으면 합치지 않음")
    segs = [dict(line[0]), dict(line[1], w=2540)]
    ok(merge_collinear(segs, [], [], []) == 0 and {s["w"] for s in segs} == {1524, 2540}, "폭이 다르면 합치지 않음")
    segs = [_s((0, 0), (10000, 0), name="p"), _s((10000, 0), (20000, 5000), name="q")]
    ok(merge_collinear(segs, [], [], []) == 0, "꺾이면 합치지 않음")
    # 4) 존: 맞닿은 두 섬 → 윤곽 하나, 구멍 없음, 원래 섬을 포함, 꼭짓점이 줄어듦
    def sq(x0, y0, x1, y1, n=0):
        pts = [(x0, y0), (x1, y0)] + [(x1, y0 + (y1 - y0) * k // (n + 1)) for k in range(1, n + 1)] + [(x1, y1), (x0, y1)]
        return ("region", True, [pts])
    a, b = sq(0, 0, 30000, 30000, 20), sq(30000, 0, 60000, 30000, 20)
    zs, dropped, _k = plan_zones({("N", "F.Cu"): [a, b]}, {}, {})
    ok(len(zs) == 1 and not dropped, "맞닿은 섬 하나로")
    ok(polygon_raster(zs[0]["outline"]) and CK.raster_covered(CK.V().rasterise([a, b], GRID), polygon_raster(zs[0]["outline"])), "윤곽이 섬을 포함")
    ok(len(zs[0]["outline"]) < 2 * (len(a[2][0]) + len(b[2][0])) and len(zs[0]["outline"]) <= 8, "꼭짓점이 줄어듦")
    # 구멍이 있는 섬도 윤곽은 하나(구멍 없음)
    ring = sq(0, 0, 60000, 60000)
    hole = ("region", False, [[(20000, 20000), (40000, 20000), (40000, 40000), (20000, 40000)]])
    zs, _, _k = plan_zones({("N", "F.Cu"): [ring, hole]}, {}, {})
    ok(len(zs) == 1 and CK.raster_covered(CK.V().rasterise([ring], GRID), polygon_raster(zs[0]["outline"])), "구멍은 윤곽에 넣지 않음")
    # 다른 네트가 사이에 있어 떨어진 두 섬 → 존 둘 + 이유
    left_, right_ = sq(0, 0, 30000, 30000), sq(60000, 0, 90000, 30000)
    other = {"F.Cu": {"M": CK.V().rasterise([sq(35000, 0, 55000, 30000)], GRID)}}
    zs, _, _k = plan_zones({("N", "F.Cu"): [left_, right_]}, {}, other)
    ok(len(zs) == 2 and all("M" in z.get("reason", "") for z in zs), "떨어진 섬은 이유와 함께 둘로")
    # 패드에 가려진 섬은 존으로 만들지 않는다
    pad = ("flash", True, "R", 15000, 15000, (30000, 30000))
    zs, dropped, _k = plan_zones({("N", "F.Cu"): [sq(0, 0, 30000, 30000)]}, {("N", "F.Cu"): [pad]}, {})
    ok(not zs and len(dropped) == 1, "같은 네트 패드에 가려진 섬은 만들지 않음")
    # 5) 존 노드에는 우선순위·connect_pads·clearance·두께·thermal·island 설정이 모두 있다
    node = zone_node({"net": "GND", "layer": "F.Cu", "outline": [(0, 0), (10000, 0), (10000, 10000)]}, priority_of("GND", {"GND"}), 0)
    for key in ("priority", "connect_pads", "min_thickness", "fill", "polygon", "name"):
        ok(CK.kid(node, key) is not None, f"존 노드에 {key}")
    ok(CK.kid(CK.kid(node, "connect_pads"), "clearance") and CK.kid(CK.kid(node, "fill"), "island_removal_mode") and CK.kid(CK.kid(node, "fill"), "thermal_gap"), "존 세부 설정")
    ok(priority_of("GND", {"GND", "X"}) < priority_of("VCC5V", {"GND", "X"}) < priority_of("X", {"GND", "X"}), "GND가 가장 낮은 우선순위")
    # 큰 존이 작은 존을 감싸면 큰 쪽이 더 낮은 우선순위: 기본 순서가 반대여도 뒤집힌다
    big = {"net": "BAT_IN", "layer": "F.Cu", "outline": [(0, 0), (90000, 0), (90000, 90000), (0, 90000)]}
    small = {"net": "GND", "layer": "F.Cu", "outline": [(30000, 30000), (50000, 30000), (50000, 50000), (30000, 50000)]}
    objs = {("BAT_IN", "F.Cu"): [sq(0, 0, 90000, 90000)], ("GND", "F.Cu"): [sq(30000, 30000, 50000, 50000)]}
    pr, notes = assign_priorities([big, small], objs)
    ok(pr["BAT_IN"] < pr["GND"] and notes, "덮은 네트가 덮인 네트보다 낮은 우선순위")
    pr, notes = assign_priorities([dict(big, net="X"), dict(small, net="GND")], {("X", "F.Cu"): objs[("BAT_IN", "F.Cu")], ("GND", "F.Cu"): objs[("GND", "F.Cu")]})
    ok(pr["X"] < pr["GND"], "기본 순서와 상관없이 덮은 쪽이 아래")
    # 이웃 네트의 기준본 채움은 침범하지 않는다: 두 섬 사이 빈틈이 닫기 반지름보다 좁아도 사이에 다른 네트 채움이 있으면 잇지 않는다
    nb = {"F.Cu": {}}
    zs, _, _k = plan_zones({("N", "F.Cu"): [sq(0, 0, 30000, 30000), sq(40000, 0, 70000, 30000)], ("M", "F.Cu"): [sq(32000, 0, 38000, 30000)]}, {}, nb)
    ok(sum(1 for z in zs if z["net"] == "N") == 2, "이웃 채움이 사이에 있으면 잇지 않음")
    if fails:
        print("자체 시험 실패:\n  " + "\n  ".join(fails))
        return 1
    print("make_edit_v1_1.py 자체 시험 통과")
    return 0


# --------------------------------------------------------------------------
# 전체 흐름
# --------------------------------------------------------------------------
def zone_table(zones, prio):
    """보고서용 존 표: 네트, 층, 우선순위, 꼭짓점, 윤곽 넓이."""
    rows = []
    for z in zones:
        rows.append(f"   {z['net']:<14} {z['layer']:<7} 우선순위 {prio[z['net']]:>2}  꼭짓점 {len(z['outline']):>3}  윤곽 넓이 {z['area']:>8.2f} mm²"
                    + ("  (따로 둠)" if z.get("reason") else ""))
    return rows


def containment_gaps(kept, zones):
    """존이 덮어야 하는 기준본 채움이 같은 네트·층 존 윤곽의 합집합 안에 모두 들어 있는가: 어긋난 것 [(네트, 층, 넓이)]."""
    by_key = collections.defaultdict(list)
    for z in zones:
        by_key[(z["net"], z["layer"])].append(polygon_raster(z["outline"]))
    out = []
    for key, U in kept.items():
        missing = CK.subtract_raster(U, CK.union_rasters(by_key.get(key, [])))
        if missing:
            out.append((key[0], key[1], CK.area_mm2(missing)))
    return out


def build():
    ref_text, ref_root = CK.load_board(REF_DIR / CK.BOARD_NAME)
    ref_segs, vias, ref_zones = CK.read_items(ref_root)
    _, pads = CK.board_pads(ref_text)
    exe, ver = CK.find_cli()
    lines = []

    def say(s=""):
        lines.append(s)
        print(s, flush=True)

    before = CK.structure_metrics(ref_text, ref_root)
    say("확장보드 V1.1 편집용 보드 만들기 보고서")
    say("(make_edit_v1_1.py가 보드를 만들 때 한 번 쓴 스냅샷이다. 보드를 손으로 고친 뒤의 점검은 check_edit_v1_1.py로 한다. 이 파일은 점검에서 비교하지 않는다.)")
    say(f"도구: kicad-cli {ver if exe else '확인 필요 (' + ver + ')'}")
    say(f"설정: 닫기 반지름 {CLOSE_MM} mm, 윤곽 줄이기 허용 {SIMPLIFY_MM} mm, 섬 제거 모드 {ISLAND_REMOVAL_MODE}, clearance {ZONE_CLEARANCE}, min_thickness {ZONE_MIN_THICKNESS}, 패드 연결 yes(solid)")
    say()
    # ---- 1. 트랙 ----
    segs, tlog, left = clean_tracks(ref_segs, vias, pads)
    say(f"1. 트랙 정리: 짧은 조각 처리·일직선 합치기 {len(tlog)}건 (로그)")
    for e in tlog:
        say(f"   - [{e['action']}] {e['detail']}")
    for s, why in left:
        say(f"   - [남김] {seg_info(s)}: {why}")
    ref_fill = CK.fill_rasters(ref_zones)
    found = buried_candidates(segs, ref_fill)
    cands = [s for s, over in found if over <= BURIED_BODY_MM2]
    body_keep = [(s, over) for s, over in found if over > BURIED_BODY_MM2]
    # ---- 2. 존 ----
    ref_objs = collections.defaultdict(list)
    for z in ref_zones:
        for layer, ring in z["fills"]:
            ref_objs[(z["net"], layer)].append(("region", True, [list(ring)]))
    own = collections.defaultdict(list)
    for p in pads:
        for layer in p["layers"]:
            own[(p["net"], layer)].append(CK.pad_object(p))
    for s in segs:
        own[(s["net"], s["layer"])].append(("draw", True, s["w"], [s["a"], s["b"]]))
    for v_ in vias:
        for layer in CK.COPPER_LAYERS:
            own[(v_["net"], layer)].append(("flash", True, "C", v_["x"], v_["y"], (v_["d"],)))
    by_layer = collections.defaultdict(dict)
    for (net, layer), objs in CK.net_layer_objects(segs, vias, ref_zones, pads).items():
        by_layer[layer][net] = CK.V().rasterise(objs, GRID)
    zones, dropped, kept = plan_zones(dict(ref_objs), dict(own), by_layer)
    say()
    say(f"2. 존 다시 만들기: 기준본 {len(ref_zones)}개 → {len(zones)}개 (네트·층 조합 {len({(z['net'], z['layer']) for z in zones})}개)")
    prio, pnotes = assign_priorities(zones, ref_objs)
    for row in zone_table(zones, prio):
        say(row)
    for n_ in pnotes:
        say(f"   - [우선순위] {n_}")
    for d in dropped:
        say(f"   - [만들지 않음] {d['net']} {d['layer']} 섬 {d['bbox']}: 넓이 {d['area']:.3f} mm², 같은 네트의 패드·비아·트랙에 가리고 남는 넓이 {d['resid']:.4f} mm²")
    if not dropped:
        say("   - 패드·비아에 가려 존으로 만들지 않은 섬: 없음")
    for z in zones:
        if z.get("reason"):
            say(f"   - [따로 둠] {z['net']} {z['layer']} 윤곽 첫 꼭짓점 {tuple(v / UNIT for v in z['outline'][0])}: {z['reason']}")
    miss = containment_gaps(kept, zones)
    say("   윤곽이 기준본 채움을 모두 포함하는가(줄어들지 않음): " + ("예" if not miss else "아니오 " + str(miss)))
    if exe is None:
        say()
        say(f"{ver} → 확인 필요: kicad-cli가 없어 묻힌 트랙을 빼지 않았고 존을 다시 채우지 않았고 DRC를 돌리지 않았다. 윤곽만 썼다(설치하지 않았다). KiCad에서 B 키로 채우세요.")
        return finish(assemble(ref_root, segs, zones, prio), lines, before, None, ref_text, ref_root, None)
    # ---- 3. 묻힌 트랙 ----
    rf = Refiller(exe)
    base_data, base_saved = rf.run(assemble(ref_root, segs, zones, prio))
    bs = CK.drc_summary(base_data)
    say()
    say(f"3. 묻힌 트랙을 모두 둔 보드의 DRC: unconnected {bs['unconnected']}, shorting {bs['shorting']}, parity {bs['parity']}")
    if bs["unconnected"] or bs["shorting"]:
        say("   ! 이 보드에 이미 미연결·단락이 있다. 묻힌 트랙 판정은 이 수를 넘지 않는지만 본다. 항목은 6절 참조")
    base_root = MK.parse_q(base_saved)
    base_segs, _, base_zones = CK.read_items(base_root)
    base_rasters = {k: CK.V().rasterise(v, GRID) for k, v in CK.net_layer_objects(base_segs, vias, base_zones, pads).items()}

    def eval_removal(uuids):
        trial = [s for s in segs if s["uuid"] not in uuids]
        data, saved = rf.run(assemble(ref_root, trial, zones, prio))
        sm = CK.drc_summary(data)
        s2, _, z2 = CK.read_items(MK.parse_q(saved))
        objs = CK.net_layer_objects(s2, vias, z2, pads)
        gap, where = 0.0, None
        for key in {(s["net"], s["layer"]) for s in segs if s["uuid"] in uuids}:
            after = CK.V().rasterise(objs[key], GRID) if objs.get(key) else {}
            lost = CK.clusters(CK.subtract_raster(base_rasters.get(key, {}), after))
            if lost and lost[0]["area"] > gap:
                gap, where = lost[0]["area"], (key, lost[0]["bbox"])
        good = sm["unconnected"] <= bs["unconnected"] and sm["shorting"] <= bs["shorting"] and sm["parity"] == 0 and gap < GAP_KEEP_MM2
        return good, f"미연결 {sm['unconnected']}(빼기 전 {bs['unconnected']}), 단락 {sm['shorting']}, 다시 채운 동박 결손 {gap:.3f} mm²" + (f" {where}" if where else "")

    say(f"4. 같은 네트 존 채움에 묻힌 트랙(정리 뒤 {len(cands) + len(body_keep)}개): 하나씩 빼고 다시 채워 DRC를 돌려 본다. 결손 기준 {GAP_KEEP_MM2} mm²")
    for s, over in body_keep:
        say(f"   - [둠] {seg_info(s)}: 폭이 채움 밖으로 {over:.3f} mm² 나옴")
    removable, restored = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda s: (s, eval_removal({s["uuid"]})), cands))
    for s, (good, why) in results:
        (removable if good else restored).append((s, why))
    while removable:  # 한꺼번에 빼도 되는지 확인하고, 안 되면 하나씩 되돌린다
        good, why = eval_removal({s["uuid"] for s, _ in removable})
        if good:
            break
        s, _ = removable.pop()
        restored.append((s, f"한꺼번에 뺄 때 {why}"))
    for s, _ in removable:
        say(f"   - [뺌] {seg_info(s)}")
    for s, why in restored:
        say(f"   - [되돌림] {seg_info(s)}: {why}")
    if not restored:
        say("   - 되돌린 트랙 없음")
    drop = {s["uuid"] for s, _ in removable}
    final_segs = [s for s in segs if s["uuid"] not in drop]
    data, saved = rf.run(assemble(ref_root, final_segs, zones, prio))
    text = assemble(ref_root, final_segs, zones, prio, extract_fills(saved))
    return finish(text, lines, before, data, ref_text, ref_root, exe)


def finish(text, lines, before, data, ref_text, ref_root, exe):
    def say(s=""):
        lines.append(s)
        print(s, flush=True)

    root = MK.parse_q(text)
    after = CK.structure_metrics(text, root)
    say()
    say("5. 전후 수치 (기준본 → 편집본)")
    for label, key in (("트랙", "tracks"), ("0.1 mm 미만 트랙", "short"), ("묻힌 트랙(중심선이 같은 네트 채움 안)", "buried"), ("일직선으로 나뉜 곳", "collinear"), ("존", "zones"),
                       ("존의 네트·층 조합", "combos"), ("한 조합의 최대 존 수", "max_per_combo"), ("윤곽 꼭짓점(사람이 고치는 존 모양)", "outline_vertices"),
                       ("저장된 채움 꼭짓점(KiCad가 채운 결과, 손으로 고치지 않음)", "fill_vertices"), ("구멍이 있는 윤곽을 가진 존", "holes"), ("비아", "vias")):
        b_, a_ = before[key], after[key]
        say(f"   {label}: {'판정 못 함' if b_ is None else b_} → {'판정 못 함 (저장된 채움 없음)' if a_ is None else a_}")
    say(f"   (기준본은 윤곽 {before['outline_vertices']} + 채움 {before['fill_vertices']} = {before['outline_vertices'] + before['fill_vertices']}개; 이슈의 13,705개는 이 합)")
    if data is not None:
        s = CK.drc_summary(data)
        say()
        say(f"6. DRC (존 다시 채움, kicad-cli pcb drc --schematic-parity --severity-all --refill-zones): unconnected {s['unconnected']}, shorting {s['shorting']}, parity {s['parity']}")
        say("   끈 검사(.kicad_pro ignored_checks, 기준본과 같은 파일): " + (", ".join(s["ignored"]) or "없음"))
        for ln in CK.drc_item_lines(data, limit=200):
            say(ln)
    if BOARD.exists() and not FORCE:
        raise SystemExit(f"이미 있음: {BOARD} (덮어쓰려면 --force)")
    BOARD.write_text(text, encoding="utf-8", newline="\n")
    print(f"썼음: {BOARD}")
    if exe:
        with tempfile.TemporaryDirectory(prefix="editgen_") as tmp:  # 저장된 채움을 다시 채우지 않고 읽어도 연결이 맞는지
            Refiller._copy(Path(tmp), text)
            stored, err = CK.run_drc(exe, tmp, refill=False)
        if stored is not None:
            st = CK.drc_summary(stored)
            say()
            say(f"   저장된 채움 그대로(다시 채우지 않음) DRC: unconnected {st['unconnected']}, shorting {st['shorting']}, parity {st['parity']}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            CK.print_copper_compare(exe, HERE, BOARD, ref_text, ref_root, text, root)
        say()
        say("7. " + buf.getvalue().rstrip())
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"썼음: {REPORT}")
    return 0


FORCE = False


def main(argv):
    global FORCE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="이미 있는 보드를 덮어쓴다(손으로 고친 내용이 사라진다)")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if BOARD.exists() and not args.force:
        print(f"이미 있음: {BOARD}\n이 보드는 사람이 손으로 고치는 파일이라 덮어쓰지 않는다. 다시 만들려면 --force (손으로 고친 내용이 사라진다).")
        return 1
    FORCE = args.force
    return build()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

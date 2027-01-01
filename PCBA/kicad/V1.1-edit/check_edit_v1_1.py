"""확장보드 V1.1 편집용 보드 점검 (이슈 #44). 사람이 손으로 고친 보드에도 쓸 수 있다.

`PCBA/kicad/V1.1-edit/ArduinoUnoQV1.1.kicad_pcb`는 사람이 KiCad에서 고치는 파일이다. 그래서 이 점검은
- 보드 파일을 바이트 단위로 비교하지 않는다(생성 스크립트의 출력과 같아야 한다는 조건이 없다).
- 기본 점검(연결·DRC)은 보드가 어떻게 바뀌었든 '연결이 끊기거나 합선이 나거나 회로도와 어긋나면' 실패한다.
- 트랙·존 통계(짧은 선, 묻힌 트랙, 나뉜 직선, 존·꼭짓점 수)는 참고용 정보로만 출력한다.

실행 (저장소 루트에서; 표준 라이브러리만 쓴다):
    python3 -I PCBA/kicad/V1.1-edit/check_edit_v1_1.py [프로젝트 폴더 또는 .kicad_pcb]   # 구조 정보 + 다시 채운 DRC
    python3 -I PCBA/kicad/V1.1-edit/check_edit_v1_1.py --reference [경로]                # + 기준본(V1.1)과 부품·패드·네트 비교
    python3 -I PCBA/kicad/V1.1-edit/check_edit_v1_1.py --compare-copper [경로]           # + 층별·네트별 동박 차이
    python3 -I PCBA/kicad/V1.1-edit/check_edit_v1_1.py --self-test

종료 코드: 0 통과, 1 실패, 2 kicad-cli 없음(DRC·동박 비교는 '확인 필요'이고 다른 점검 결과만 유효하다).
KiCad가 없으면 설치하지 않는다. 기준본 폴더(PCBA/kicad/V1.1)의 파일은 읽기만 한다.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import collections
import importlib.util
import json
import math
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF_DIR = HERE.parent / "V1.1"
BOARD_NAME = "ArduinoUnoQV1.1.kicad_pcb"
UNIT = 10000  # 1e-4 mm: 파일의 모든 좌표는 이 격자 위에 있다
ORIGIN = (100.0, 150.0)  # 거버 원점이 놓인 KiCad 좌표(mm), make_pcb_v1_1.py와 같다
GRID = 100  # 0.01 mm: 동박 래스터 격자(1e-4 mm 단위)
SHORT_MM = 0.1  # 이보다 짧은 트랙 조각은 정리 대상
COLLINEAR_TOL = 10  # 1e-4 mm: 일직선으로 보는 벗어남(0.001 mm)
JOINT_TOL = 2  # 1e-4 mm: 끝점이 같은 점으로 보는 거리
POWER_NET_HINT = ("BAT_IN", "Power_IN", "Power", "VCC5V", "VDD3V3")  # 이름으로 정한 전원 네트(배터리 입력, 전원 입력, U3 출력 5 V, 3.3 V)
POWER_REFS = ("U3", "L1", "F1", "F2", "F3")  # 이 부품의 패드 네트도 전원부로 본다
COPPER_LAYERS = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
LAYER_EXT = {"F.Cu": "GTL", "In1.Cu": "G1", "In2.Cu": "G2", "B.Cu": "GBL"}
GAP_MIN_AREA = 0.05  # mm²: 이보다 큰 '원본엔 동박이 있고 편집본엔 없는' 덩어리는 나열한다
EXIT_NO_CLI = 2


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_MK = None


def mk():
    """기준본의 make_pcb_v1_1.py(S-표현식 읽기·쓰기, 패드 읽기, kicad-cli 도우미). 읽기만 한다."""
    global _MK
    if _MK is None:
        _MK = load_module("make_pcb_v1_1", REF_DIR / "make_pcb_v1_1.py")
    return _MK


def V():
    return mk().FP.V


def R():
    return mk().R


# --------------------------------------------------------------------------
# 보드 읽기
# --------------------------------------------------------------------------
def u(v):
    """mm → 1e-4 mm 정수."""
    return round(float(v) * UNIT)


def kid(node, key):
    for c in node:
        if isinstance(c, list) and c and c[0] == key:
            return c
    return None


def kids(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def resolve_board(arg):
    """프로젝트 폴더 또는 .kicad_pcb 경로 → (프로젝트 폴더, 보드 경로)."""
    p = Path(arg) if arg else HERE
    if p.is_dir():
        return p, p / BOARD_NAME
    return p.parent, p


def load_board(path):
    text = Path(path).read_text(encoding="utf-8")
    root = mk().parse_q(text)
    if root[0] != "kicad_pcb":
        raise ValueError("kicad_pcb 파일이 아님")
    return text, root


def net_name(node):
    n = kid(node, "net")
    return (n[1] or None) if n else None


def read_items(root):
    """트랙·비아·존을 정수 좌표(1e-4 mm, KiCad 좌표)로 읽는다."""
    segs, vias, zones = [], [], []
    for i, s in enumerate(kids(root, "segment")):
        st, en = kid(s, "start"), kid(s, "end")
        segs.append({"i": i, "a": (u(st[1]), u(st[2])), "b": (u(en[1]), u(en[2])), "w": u(kid(s, "width")[1]), "layer": kid(s, "layer")[1],
                     "net": net_name(s), "uuid": kid(s, "uuid")[1]})
    for v_ in kids(root, "via"):
        at = kid(v_, "at")
        vias.append({"x": u(at[1]), "y": u(at[2]), "d": u(kid(v_, "size")[1]), "net": net_name(v_), "layers": tuple(kid(v_, "layers")[1:]), "uuid": kid(v_, "uuid")[1]})
    for z in kids(root, "zone"):
        poly = kid(z, "polygon")
        outlines = [[(u(xy[1]), u(xy[2])) for xy in kids(kid(p, "pts"), "xy")] for p in kids(z, "polygon")]
        fills = [(kid(f, "layer")[1], [(u(xy[1]), u(xy[2])) for xy in kids(kid(f, "pts"), "xy")]) for f in kids(z, "filled_polygon")]
        fill = kid(z, "fill")
        cp = kid(z, "connect_pads")
        zones.append({
            "net": net_name(z), "layer": kid(z, "layer")[1], "uuid": kid(z, "uuid")[1], "outlines": outlines, "outline": outlines[0] if outlines else [],
            "fills": fills, "priority": int(kid(z, "priority")[1]) if kid(z, "priority") else 0,
            "connect": (cp[1] if len(cp) > 1 and not isinstance(cp[1], list) else "thermal") if cp else None,
            "clearance": float(kid(cp, "clearance")[1]) if cp and kid(cp, "clearance") else None,
            "min_thickness": float(kid(z, "min_thickness")[1]) if kid(z, "min_thickness") else None,
            "thermal_gap": float(kid(fill, "thermal_gap")[1]) if fill and kid(fill, "thermal_gap") else None,
            "thermal_bridge": float(kid(fill, "thermal_bridge_width")[1]) if fill and kid(fill, "thermal_bridge_width") else None,
            "island_removal": kid(fill, "island_removal_mode")[1] if fill and kid(fill, "island_removal_mode") else None,
            "name": kid(z, "name")[1] if kid(z, "name") else None, "has_poly": poly is not None,
        })
    return segs, vias, zones


def board_pads(text):
    """보드 패드를 KiCad 좌표(1e-4 mm 정수)로: x, y, w, h, shape, layers(구리층 이름), net, ref, pin, poly."""
    m = mk()
    model = m.read_pcb(text)
    r = R()
    out = []
    for f in model["footprints"]:
        for p in f["pads"]:
            if p["type"] == "np_thru_hole":
                continue
            names = [name for ext, name in r.COPPER if ext in r.pad_layers(p)]
            if not names:
                continue
            kx, ky = ORIGIN[0] + p["x"], ORIGIN[1] - p["y"]
            poly = [(u(ORIGIN[0] + a), u(ORIGIN[1] - b)) for a, b in p["poly"]] if p["poly"] else None
            out.append({"x": u(kx), "y": u(ky), "w": u(p["w"]), "h": u(p["h"]), "shape": p["shape"], "layers": set(names), "net": p["net"],
                        "ref": f["ref"], "pin": p["pin"], "poly": poly})
    return model, out


# --------------------------------------------------------------------------
# 기하 도우미
# --------------------------------------------------------------------------
def seg_len(s):
    return math.dist(s["a"], s["b"]) / UNIT


def point_in_pad(pt, pad, margin=0):
    if pad["poly"]:
        xs, ys = [p[0] for p in pad["poly"]], [p[1] for p in pad["poly"]]
        return min(xs) - margin <= pt[0] <= max(xs) + margin and min(ys) - margin <= pt[1] <= max(ys) + margin
    if pad["shape"] == "circle":
        return math.dist(pt, (pad["x"], pad["y"])) <= pad["w"] / 2 + margin
    return abs(pt[0] - pad["x"]) <= pad["w"] / 2 + margin and abs(pt[1] - pad["y"]) <= pad["h"] / 2 + margin


def point_in_via(pt, via, margin=0):
    return math.dist(pt, (via["x"], via["y"])) <= via["d"] / 2 + margin


def anchors_at(pt, layer, vias, pads, margin=0):
    """그 점에 닿는 비아·패드(층에 구리가 있는 것만): [("via"|"pad", 객체)]."""
    out = [("via", v_) for v_ in vias if point_in_via(pt, v_, margin)]
    out += [("pad", p) for p in pads if layer in p["layers"] and point_in_pad(pt, p, margin)]
    return out


def collinear(a, b, c, tol=COLLINEAR_TOL):
    """a-b, b-c가 한 직선 위에서 같은 방향으로 이어지는가(b가 a와 c 사이)."""
    abx, aby, bcx, bcy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
    la, lb = math.hypot(abx, aby), math.hypot(bcx, bcy)
    if la == 0 or lb == 0:
        return False
    cross = abs(abx * bcy - aby * bcx)
    if cross / max(la, lb) > tol or cross / min(la, lb) > tol * 4:
        return False
    return abx * bcx + aby * bcy > 0


# --------------------------------------------------------------------------
# 래스터: 네트·층별 동박
# --------------------------------------------------------------------------
def pad_object(p):
    if p["poly"]:
        return ("region", True, [list(p["poly"])])
    if p["shape"] == "rect":
        return ("flash", True, "R", p["x"], p["y"], (p["w"], p["h"]))
    if p["shape"] == "circle":
        return ("flash", True, "C", p["x"], p["y"], (p["w"],))
    return ("flash", True, "O", p["x"], p["y"], (p["w"], p["h"]))


def net_layer_objects(segs, vias, zones, pads, with_zones=True):
    """{(네트, 층): 객체 목록}. 저장된 존 채움(filled_polygon)을 쓴다."""
    out = collections.defaultdict(list)
    for p in pads:
        for layer in p["layers"]:
            out[(p["net"], layer)].append(pad_object(p))
    for s in segs:
        out[(s["net"], s["layer"])].append(("draw", True, s["w"], [s["a"], s["b"]]))
    for v_ in vias:
        for layer in COPPER_LAYERS:
            out[(v_["net"], layer)].append(("flash", True, "C", v_["x"], v_["y"], (v_["d"],)))
    if with_zones:
        for z in zones:
            for layer, ring in z["fills"]:
                out[(z["net"], layer)].append(("region", True, [list(ring)]))
    return out


def rasters_by_net(objs, g=GRID):
    return {k: V().rasterise(v, g) for k, v in objs.items() if v}


def cells(r):
    return sum(b - a for spans in r.values() for a, b in spans)


def area_mm2(r, g=GRID):
    return cells(r) * (g / UNIT) ** 2


def union_rasters(rs):
    out = {}
    for r in rs:
        for j, s in r.items():
            out[j] = V().merge_spans(out[j] + s) if j in out else list(s)
    return out


def subtract_raster(a, b):
    out = {}
    for j, s in a.items():
        left = V().subtract_spans(s, b.get(j, [])) if j in b else list(s)
        if left:
            out[j] = left
    return out


def raster_covered(inner, outer):
    """inner가 outer 안에 모두 들어 있는가."""
    return not subtract_raster(inner, outer)


def clusters(r, g=GRID):
    """래스터 → 덩어리 [{"area", "bbox"(mm, KiCad 좌표)}], 넓이 큰 순."""
    out = []
    for comp in R().raster_components(r, g):
        x0 = min(s[0][0] for s in comp.values())
        x1 = max(s[-1][1] for s in comp.values())
        y0, y1 = min(comp), max(comp) + 1
        out.append({"area": area_mm2(comp, g), "bbox": tuple(round(v * g / UNIT, 3) for v in (x0, y0, x1, y1))})
    return sorted(out, key=lambda c: (-c["area"], c["bbox"]))


def disc_offsets(r):
    return [(dy, math.isqrt(r * r - dy * dy)) for dy in range(-r, r + 1)]


def dilate(ras, r):
    """래스터를 반지름 r칸의 원으로 부풀린다."""
    if r <= 0:
        return ras
    out = {}
    offs = disc_offsets(r)
    for j, sp in ras.items():
        for dy, hw in offs:
            out.setdefault(j + dy, []).extend((a - hw, b + hw) for a, b in sp)
    return {j: V().merge_spans(s) for j, s in out.items()}


def raster_bbox(ras):
    return (min(s[0][0] for s in ras.values()), min(ras), max(s[-1][1] for s in ras.values()), max(ras) + 1)


def complement(ras, bb):
    x0, y0, x1, y1 = bb
    out = {}
    for j in range(y0, y1):
        c = V().subtract_spans([(x0, x1)], ras.get(j, []))
        if c:
            out[j] = c
    return out


def erode(ras, r, bb):
    return complement(dilate(complement(ras, bb), r), bb)


def bulky_part(ras, min_width_mm=0.2, g=GRID):
    """폭이 min_width_mm 이상인 부분(침식 뒤 다시 부풀림 = 열기). 나머지는 그보다 가는 띠."""
    if not ras:
        return {}
    r = round(min_width_mm / 2 * UNIT / g)
    x0, y0, x1, y1 = raster_bbox(ras)
    return dilate(erode(ras, r, (x0 - r - 2, y0 - r - 2, x1 + r + 2, y1 + r + 2)), r)


# --------------------------------------------------------------------------
# 통계(참고용 정보)
# --------------------------------------------------------------------------
def short_segments(segs):
    return [s for s in segs if seg_len(s) < SHORT_MM]


def fill_rasters(zones, g=GRID):
    """{(네트, 층): 저장된 존 채움 래스터}."""
    fill = {}
    for z in zones:
        for layer, ring in z["fills"]:
            fill.setdefault((z["net"], layer), []).append(("region", True, [list(ring)]))
    return {k: V().rasterise(v, g) for k, v in fill.items()}


def track_raster(s, g=GRID, center=False):
    return V().rasterise([("draw", True, 100 if center else s["w"], [s["a"], s["b"]])], g)


def buried_tracks(segs, zones, g=GRID, fill=None):
    """같은 네트·층 존 채움 안에 중심선이 모두 들어 있는 트랙(이슈 #44의 '묻힌 트랙' 정의: 46개).
    저장된 존 채움이 없으면 판정하지 못하므로 None."""
    if fill is None:
        if not any(z["fills"] for z in zones):
            return None
        fill = fill_rasters(zones, g)
    out = []
    for s in segs:
        f = fill.get((s["net"], s["layer"]))
        if f and raster_covered(track_raster(s, g, center=True), f):
            out.append(s)
    return out


def collinear_splits(segs, vias, pads=None):
    """끝점 하나를 같은 네트·층·폭의 두 트랙만 나누어 갖고, 일직선이며, 그 점에 비아가 없는 곳: [(트랙 a, 트랙 b)].
    패드가 그 점에 있어도 합친 트랙이 패드 위를 지나 같은 패드에 계속 겹쳐 연결이 유지되므로 세지만, 비아는 세지 않는다."""
    ends = collections.defaultdict(list)
    for s in segs:
        for k, pt in (("a", s["a"]), ("b", s["b"])):
            ends[(s["layer"], pt)].append((s, k))
    out = []
    for (layer, pt), lst in ends.items():
        if len(lst) != 2:
            continue
        (s1, k1), (s2, k2) = lst
        if s1 is s2 or s1["net"] != s2["net"] or s1["w"] != s2["w"]:
            continue
        if any(point_in_via(pt, v_) for v_ in vias):
            continue
        far1, far2 = s1["b" if k1 == "a" else "a"], s2["b" if k2 == "a" else "a"]
        if collinear(far1, pt, far2):
            out.append((s1, s2))
    return out


def zone_metrics(zones):
    groups = collections.Counter((z["net"], z["layer"]) for z in zones)
    outline_vertices = sum(len(o) for z in zones for o in z["outlines"])
    fill_vertices = sum(len(r) for z in zones for _, r in z["fills"])
    return {"zones": len(zones), "combos": len(groups), "max_per_combo": max(groups.values()) if groups else 0,
            "outline_vertices": outline_vertices, "fill_vertices": fill_vertices,
            "holes": sum(1 for z in zones if len(z["outlines"]) != 1), "groups": groups}


def structure_metrics(text, root):
    segs, vias, zones = read_items(root)
    _, pads = board_pads(text)
    buried = buried_tracks(segs, zones)
    zm = zone_metrics(zones)
    return {"tracks": len(segs), "vias": len(vias), "short": len(short_segments(segs)), "buried": None if buried is None else len(buried),
            "collinear": len(collinear_splits(segs, vias, pads)), **zm}


def print_structure(label, m):
    buried = "판정 못 함(저장된 존 채움 없음)" if m["buried"] is None else m["buried"]
    print(f"  [{label}] 트랙 {m['tracks']}개, 0.1 mm 미만 {m['short']}개, 묻힌 트랙 {buried}개, 일직선으로 나뉜 곳 {m['collinear']}곳, 비아 {m['vias']}개")
    print(f"  [{label}] 존 {m['zones']}개(네트·층 조합 {m['combos']}개, 한 조합 최대 {m['max_per_combo']}개), 윤곽 꼭짓점 {m['outline_vertices']}개, "
          f"저장된 채움 꼭짓점 {m['fill_vertices']}개, 구멍이 있는 윤곽을 가진 존 {m['holes']}개")


# --------------------------------------------------------------------------
# 기준본과 비교: 부품 위치·패드·네트
# --------------------------------------------------------------------------
def footprint_signature(text):
    m = mk()
    model = m.read_pcb(text)
    sig = {}
    for f in model["footprints"]:
        pads = {}
        for p in f["pads"]:
            key = (p["pin"], p["x"].__round__(4), p["y"].__round__(4))
            pads[key] = (p["type"], p["shape"], round(p["w"], 4), round(p["h"], 4), tuple(sorted(p["layers"])), p["net"],
                         round(p["mask_margin"], 4), round(p["paste_margin"], 4), str(p["drill"]))
        sig[f["ref"] or f["lib"]] = {"lib": f["lib"], "layer": f["layer"], "x": round(f["x"], 4), "y": round(f["y"], 4), "a": round(f["a"] % 360, 4), "pads": pads}
    return sig


def reference_differences(text):
    ref_text = (REF_DIR / BOARD_NAME).read_text(encoding="utf-8")
    a, b = footprint_signature(ref_text), footprint_signature(text)
    diffs = []
    for ref in sorted(set(a) | set(b)):
        if ref not in a or ref not in b:
            diffs.append(f"{ref}: {'기준본에만 있음' if ref not in b else '편집본에만 있음'}")
            continue
        fa, fb = a[ref], b[ref]
        for k in ("lib", "layer", "x", "y", "a"):
            if fa[k] != fb[k]:
                diffs.append(f"{ref}: {k} 기준본 {fa[k]} ≠ 편집본 {fb[k]}")
        for key in sorted(set(fa["pads"]) | set(fb["pads"]), key=str):
            if key not in fa["pads"] or key not in fb["pads"]:
                diffs.append(f"{ref}.{key[0]}: 패드 위치 {key[1:]}가 한쪽에만 있음")
            elif fa["pads"][key] != fb["pads"][key]:
                diffs.append(f"{ref}.{key[0]}: 패드 모양·층·네트·드릴 기준본 {fa['pads'][key]} ≠ 편집본 {fb['pads'][key]}")
    return diffs, len(a)


# --------------------------------------------------------------------------
# kicad-cli
# --------------------------------------------------------------------------
def find_cli():
    return mk().find_kicad_cli()


def copy_project_dir(src, dst, board_path):
    """kicad-cli는 입력 옆에 파일을 쓰므로 프로젝트 파일만 임시 폴더로 복사한다(원본 폴더는 건드리지 않는다)."""
    for p in Path(src).iterdir():
        if p.suffix in (".kicad_pro", ".kicad_sch") or p.name == "fp-lib-table":
            shutil.copy(p, dst / p.name)
    lib = Path(src) / "ArduinoUnoQV1.1-import-fps.pretty"
    if lib.is_dir():
        shutil.copytree(lib, dst / lib.name)
    shutil.copy(board_path, dst / BOARD_NAME)


def run_drc(exe, proj, refill=True, save=False):
    """임시 프로젝트 폴더 proj에서 DRC(--schematic-parity --severity-all). (결과 JSON 또는 None, 오류 문자열)."""
    out = Path(proj) / "drc.json"
    cmd = [exe, "pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json", "-o", str(out)]
    if refill:
        cmd.append("--refill-zones")
    if save:
        cmd.append("--save-board")
    r = mk().FP.run_cli(cmd + [str(Path(proj) / BOARD_NAME)], str(proj))
    if not out.is_file():
        return None, (r.stderr or r.stdout).strip()[:300]
    return json.loads(out.read_text(encoding="utf-8")), ""


def drc_summary(data):
    counts = collections.Counter()
    for section in ("violations", "unconnected_items", "schematic_parity"):
        for it in data.get(section, []):
            counts[(section, it["type"], it["severity"])] += 1
    return {
        "unconnected": len(data.get("unconnected_items", [])),
        "shorting": sum(1 for it in data.get("violations", []) if it["type"] == "shorting_items"),
        "parity": len(data.get("schematic_parity", [])),
        "counts": counts,
        "ignored": [c["key"] for c in data.get("ignored_checks", [])],
    }


def drc_item_lines(data, limit=40):
    """연결·단락·회로도 불일치 외의 모든 항목을 종류별로 위치와 함께."""
    lines = []
    for section in ("violations", "unconnected_items", "schematic_parity"):
        groups = collections.defaultdict(list)
        for it in data.get(section, []):
            groups[(it["type"], it["severity"])].append(it)
        for (typ, sev), items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            lines.append(f"    [{sev}] {typ} {len(items)}건")
            for it in items[:limit]:
                where = "; ".join(f"{i['description']} ({i['pos']['x']:.3f}, {i['pos']['y']:.3f})" for i in it["items"][:2]) or it["description"]
                lines.append(f"        {where}")
            if len(items) > limit:
                lines.append(f"        … 외 {len(items) - limit}건")
    return lines


def check_drc(exe, proj_dir, board_path, verbose=True):
    """다시 채운 DRC. 미연결·단락·회로도 불일치가 0이어야 통과. (통과 여부, 결과 JSON)."""
    with tempfile.TemporaryDirectory(prefix="editdrc_") as tmp:
        tmp = Path(tmp)
        copy_project_dir(proj_dir, tmp, board_path)
        data, err = run_drc(exe, tmp, refill=True)
    if data is None:
        print(f"DRC 실행 실패: {err}")
        return False, None
    s = drc_summary(data)
    ok = s["unconnected"] == 0 and s["shorting"] == 0 and s["parity"] == 0
    if verbose:
        print(f"kicad-cli pcb drc --schematic-parity --severity-all --refill-zones (KiCad {data.get('kicad_version', '?')}):")
        print(f"  unconnected_items {s['unconnected']}, shorting_items {s['shorting']}, schematic_parity {s['parity']} — {'통과' if ok else '실패'}")
        print("  끈 검사(.kicad_pro ignored_checks): " + (", ".join(s["ignored"]) or "없음"))
        rest = drc_item_lines(data)
        print("  그 밖의 모든 항목:" if rest else "  그 밖의 항목 없음")
        for ln in rest:
            print(ln)
    return ok, data


# --------------------------------------------------------------------------
# 동박 비교: 층별 XOR(거버), 네트·층별 넓이, 전원부 감소
# --------------------------------------------------------------------------
def power_nets(pads):
    nets = set(POWER_NET_HINT)
    for p in pads:
        if p["ref"] in POWER_REFS and p["net"] and not p["net"].startswith("unconnected"):
            nets.add(p["net"])
    nets.discard("GND")
    return nets


def export_layer_gerbers(exe, proj, layers=",".join(COPPER_LAYERS)):
    gdir = Path(proj) / "gerber"
    gdir.mkdir(exist_ok=True)
    mk().FP.run_cli([exe, "pcb", "export", "gerbers", "--layers", layers, "--no-x2", "--no-protel-ext", "--use-drill-file-origin", "--disable-aperture-macros",
                     "--check-zones", "-o", str(gdir), str(Path(proj) / BOARD_NAME)], str(proj))
    return {name: next(iter(gdir.glob(f"*-{name.replace('.', '_')}.gbr")), None) for name in COPPER_LAYERS}


def gerber_layer_xor(exe, ref_proj, edit_proj):
    """두 프로젝트(임시 폴더)의 동박 거버를 0.01 mm 래스터로 비교: {층: (기준, 편집, xor, 기준에만, 편집에만)} mm²."""
    a, b = export_layer_gerbers(exe, ref_proj), export_layer_gerbers(exe, edit_proj)
    r, v = R(), V()
    out = {}
    for name in COPPER_LAYERS:
        if not a[name] or not b[name]:
            out[name] = None
            continue
        ra = v.rasterise(r.parse_kicad_gerber(a[name].read_text(encoding="utf-8", errors="replace")), GRID)
        rb = v.rasterise(r.parse_kicad_gerber(b[name].read_text(encoding="utf-8", errors="replace")), GRID)
        only_a, only_b = subtract_raster(ra, rb), subtract_raster(rb, ra)
        bulky_a, bulky_b = bulky_part(only_a), bulky_part(only_b)
        out[name] = (area_mm2(ra), area_mm2(rb), area_mm2(only_a) + area_mm2(only_b), area_mm2(only_a), area_mm2(only_b), area_mm2(bulky_a), area_mm2(bulky_b),
                     [c for c in clusters(bulky_a) if c["area"] >= 0.1], [c for c in clusters(bulky_b) if c["area"] >= 0.3])
    return out


def board_net_rasters(text, root):
    segs, vias, zones = read_items(root)
    model, pads = board_pads(text)
    return rasters_by_net(net_layer_objects(segs, vias, zones, pads)), pads, (segs, vias, zones)


def net_area_report(ref_text, ref_root, edit_text, edit_root):
    """네트·층별 동박 넓이(패드+트랙+비아+존 채움, 래스터) 비교. 전원부 감소를 따로 뽑는다."""
    ra, pads, _ = board_net_rasters(ref_text, ref_root)
    rb, _, _ = board_net_rasters(edit_text, edit_root)
    power = power_nets(pads)
    rows, power_rows = [], []
    for key in sorted(set(ra) | set(rb), key=lambda k: (str(k[0]), k[1])):
        a, b = ra.get(key, {}), rb.get(key, {})
        aa, ab = area_mm2(a), area_mm2(b)
        lost = subtract_raster(a, b)
        gaps = [c for c in clusters(lost) if c["area"] >= GAP_MIN_AREA]
        row = {"net": key[0], "layer": key[1], "ref": aa, "edit": ab, "delta": ab - aa, "lost": area_mm2(lost), "gaps": gaps}
        if key[0] in power:
            bulky = bulky_part(lost)
            row["bulky"] = area_mm2(bulky)
            row["bulky_clusters"] = [c for c in clusters(bulky) if c["area"] >= 0.01]
        rows.append(row)
        if key[0] in power:
            power_rows.append(row)
    return rows, power_rows, power


def narrower_power_tracks(ref_segs, edit_segs, power):
    """전원 네트에서 기준본의 어느 트랙 구간이 편집본에서 더 좁은 트랙으로만 이어지는가를 폭 분포로 본다: {(네트, 층): (기준 최소폭, 편집 최소폭)}."""
    def minw(segs):
        d = {}
        for s in segs:
            if s["net"] in power:
                d[(s["net"], s["layer"])] = min(d.get((s["net"], s["layer"]), 10**9), s["w"])
        return d
    a, b = minw(ref_segs), minw(edit_segs)
    return {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b), key=str) if a.get(k) != b.get(k) and (b.get(k) is None or a.get(k) is None or b[k] < a[k])}


def print_copper_compare(exe, proj_dir, board_path, ref_text, ref_root, edit_text, edit_root):
    print("동박 비교 (기준본 V1.1 저장된 채움 ↔ 편집본 다시 채움):")
    with tempfile.TemporaryDirectory(prefix="editcu_") as tmp:
        tmp = Path(tmp)
        ra, rbd = tmp / "ref", tmp / "edit"
        ra.mkdir()
        rbd.mkdir()
        copy_project_dir(REF_DIR, ra, REF_DIR / BOARD_NAME)
        copy_project_dir(proj_dir, rbd, board_path)
        data, err = run_drc(exe, rbd, refill=True, save=True)  # 다시 채워 저장한 보드로 비교한다
        if data is None:
            print(f"  편집본 다시 채움 실패: {err}")
            return
        d = gerber_layer_xor(exe, ra, rbd)
        print("  (a) 층별 동박(KiCad 거버 → 0.01 mm 래스터), 기준본은 저장된 채움, 편집본은 다시 채움. 단위 mm²")
        for name in COPPER_LAYERS:
            if d[name] is None:
                print(f"      {name}: 거버 내보내기 실패")
                continue
            oa, ob, xr, only_a, only_b, bulky_a, bulky_b, big_a, big_b = d[name]
            print(f"      {name}: 기준 {oa:.2f}, 편집 {ob:.2f}, 차이(편집−기준) {ob - oa:+.2f}, XOR {xr:.3f} = {100 * xr / oa:.3f} % "
                  f"(기준에만 {only_a:.3f}, 편집에만 {only_b:.3f})")
            print(f"          폭 0.2 mm 이상인 덩어리만: 기준에만 {bulky_a:.3f}, 편집에만 {bulky_b:.3f} (나머지는 폭 0.2 mm 미만의 띠: 간격 규칙·최소 두께 차이)")
            for c in big_a[:6]:
                print(f"          기준에만 있는 폭 0.2 mm 이상 덩어리 {c['area']:.3f} mm² (거버 좌표 {c['bbox']})")
            for c in big_b[:8]:
                print(f"          편집에만 있는 폭 0.2 mm 이상 덩어리 {c['area']:.3f} mm² (거버 좌표 {c['bbox']})")
        saved_text, saved_root = load_board(rbd / BOARD_NAME)
        rows, power_rows, power = net_area_report(ref_text, ref_root, saved_text, saved_root)
        print("  (b) 네트·층별 동박 넓이(패드+트랙+비아+존 채움 래스터), 감소한 곳(−0.05 mm² 이하이거나 원본에만 있는 덩어리 ≥ 0.05 mm²):")
        shown = 0
        for r_ in rows:
            if r_["delta"] <= -GAP_MIN_AREA or r_["gaps"]:
                shown += 1
                print(f"      {r_['net'] or '(네트 없음)'} {r_['layer']}: 기준 {r_['ref']:.3f} → 편집 {r_['edit']:.3f} ({r_['delta']:+.3f}), 원본에만 있는 넓이 {r_['lost']:.3f}"
                      + (" | 덩어리 " + ", ".join(f"{c['area']:.3f} mm² {c['bbox']}" for c in r_["gaps"][:4]) if r_["gaps"] else ""))
        if not shown:
            print("      없음")
        print(f"  (c) 전원부 네트({', '.join(sorted(power))})에서 기준본에만 있는 동박(0.01 mm² 이상)이 있는 곳:")
        cut = [r_ for r_ in power_rows if r_["lost"] >= 0.01]
        for r_ in cut:
            print(f"      {r_['net']} {r_['layer']}: 기준 {r_['ref']:.3f} → 편집 {r_['edit']:.3f} ({r_['delta']:+.3f} mm²), 기준에만 있는 동박 {r_['lost']:.3f} mm² 중 폭 0.2 mm 이상 {r_['bulky']:.3f} mm²"
                  + (" | 폭 0.2 mm 이상 덩어리 " + ", ".join(f"{c['area']:.3f} mm² {c['bbox']}" for c in r_["bulky_clusters"][:4]) if r_["bulky_clusters"] else ""))
        if not cut:
            print("      없음")
        _, _, (ref_segs, _, _) = board_net_rasters(ref_text, ref_root)
        _, _, (edit_segs, _, _) = board_net_rasters(saved_text, saved_root)
        nar = narrower_power_tracks(ref_segs, edit_segs, power)
        print("  (d) 전원 네트 트랙의 최소 폭이 기준본보다 좁아진 곳(네트·층, 기준 → 편집, mm): " + ("없음" if not nar else ""))
        for (net, layer), (x, y) in nar.items():
            print(f"      {net} {layer}: {x / UNIT if x else '트랙 없음'} → {y / UNIT if y else '트랙 없음'}")


# --------------------------------------------------------------------------
# 자체 시험
# --------------------------------------------------------------------------
def self_test():
    fails = []

    def ok(cond, msg):
        if not cond:
            fails.append(msg)

    s = lambda a, b, w=1524, net="N", layer="F.Cu": {"a": a, "b": b, "w": w, "net": net, "layer": layer}
    ok(collinear((0, 0), (1000, 0), (2000, 0)), "직선")
    ok(not collinear((0, 0), (1000, 0), (1000, 1000)), "꺾임")
    ok(not collinear((0, 0), (1000, 0), (0, 0)), "되돌아옴")
    segs = [s((0, 0), (10000, 0)), s((10000, 0), (20000, 0)), s((20000, 0), (20000, 5000)), s((20000, 0), (30000, 0))]
    ok(len(collinear_splits(segs, [], [])) == 1, "20000,0에 세 트랙이 닿으면 나뉜 직선이 아님(10000,0만)")
    via = {"x": 10000, "y": 0, "d": 5000, "net": "N", "layers": ("F.Cu", "B.Cu")}
    ok(len(collinear_splits(segs, [via], [])) == 0, "비아가 있는 끝점은 제외")
    ok(len(short_segments([s((0, 0), (500, 0)), s((0, 0), (5000, 0))])) == 1, "짧은 트랙")
    pad = {"x": 0, "y": 0, "w": 2000, "h": 2000, "shape": "rect", "layers": {"F.Cu"}, "poly": None}
    ok(point_in_pad((900, 900), pad) and not point_in_pad((1100, 0), pad), "패드 안")
    ok(anchors_at((0, 0), "B.Cu", [], [pad]) == [] and anchors_at((0, 0), "F.Cu", [], [pad]) != [], "패드 층")
    r1 = V().rasterise([("region", True, [[(0, 0), (1000, 0), (1000, 1000), (0, 1000)]])], GRID)
    r2 = V().rasterise([("region", True, [[(0, 0), (500, 0), (500, 500), (0, 500)]])], GRID)
    ok(raster_covered(r2, r1) and not raster_covered(r1, r2), "래스터 포함")
    ok(abs(area_mm2(r1) - 0.01) < 1e-9, "래스터 넓이")
    ok(len(clusters(r1)) == 1, "덩어리")
    if fails:
        print("자체 시험 실패:\n  " + "\n  ".join(fails))
        return 1
    print("check_edit_v1_1.py 자체 시험 통과")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", help="프로젝트 폴더 또는 .kicad_pcb (기본: 이 폴더)")
    ap.add_argument("--reference", action="store_true", help="기준본(V1.1)과 부품 위치·패드·네트 비교")
    ap.add_argument("--compare-copper", action="store_true", help="층별·네트별 동박 차이(기준본 대비)")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    proj, board = resolve_board(args.path)
    if not board.is_file():
        print(f"보드 파일이 없음: {board}")
        return 1
    try:
        text, root = load_board(board)
    except Exception as e:  # 손으로 고치다 괄호가 어긋난 경우 등
        print(f"보드 파일을 읽지 못함({type(e).__name__}): {board} — 괄호·따옴표가 맞는지 KiCad에서 열어 다시 저장해 보세요.")
        return 1
    print(f"보드: {board}")
    print("구조(참고용 정보, 실패 조건 아님):")
    print_structure("편집본", structure_metrics(text, root))
    failures = 0
    if args.reference:
        diffs, count = reference_differences(text)
        print(f"기준본(V1.1)과 비교: 풋프린트 {count}개의 위치·회전·면, 패드 모양·층·네트 — 차이 {len(diffs)}건")
        for d in diffs[:50]:
            print("  " + d)
        failures += bool(diffs)
    exe, ver = find_cli()
    if exe is None:
        print(f"{ver} → 확인 필요: 다시 채운 DRC와 동박 비교를 하지 않았다 (kicad-cli를 설치하지 않았다).")
        return 1 if failures else EXIT_NO_CLI
    ok, _ = check_drc(exe, proj, board)
    failures += not ok
    if args.compare_copper:
        ref_text, ref_root = load_board(REF_DIR / BOARD_NAME)
        print_copper_compare(exe, proj, board, ref_text, ref_root, text, root)
    print("결과: " + ("통과" if not failures else f"실패 {failures}건"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

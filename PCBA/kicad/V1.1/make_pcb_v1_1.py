#!/usr/bin/env python3
"""확장보드 V1.1 KiCad PCB `ArduinoUnoQV1.1.kicad_pcb` 생성 (이슈 #34 배치, #36 배선).

원본 V1.1과 같은 외곽선·관통 창·구멍·부품 위치·배선을 가진 4층 1.6 mm 보드 파일을 만든다.
배선(트랙·비아·존)은 `route_v1_1.py`가 원본 거버 4개 동박층과 드릴 파일에서 옮기고, 이 스크립트가 보드 파일에 넣는다(`docs/KICAD_ROUTING_V1.1.md`).
- 외곽선: `.GM1`의 바깥 윤곽(D109 선·호). Ø3.2 원, Ø1.8 원, 부품 표시 사각형 2개는 가공 대상이 아니라 넣지 않는다.
- 관통 창: `.GM`의 사각 영역(X 30.601~58.541, Y 3.937~20.701 mm)을 Edge.Cuts 사각형으로.
- 구멍: 도금 Ø3.0 고정 구멍 3개(드릴 파일 위치), DC1 위치 결정용 비도금 Ø1.8 (19.050, 2.914). 모두 보드 전용 풋프린트.
- 부품 78개: `ArduinoUnoQV1.1-import-fps` 풋프린트를 CPL의 위치·면·회전대로 (`docs/KICAD_FOOTPRINTS_V1.1.md` 3절).
- 배선: 거버의 선(D01) → `segment`, Ø0.3 드릴 구멍 241개 → `via`, 채움(G36 LPD/LPC) → `zone`(원본 채움 모양을 `filled_polygon`에 저장).
  네트는 동박이 패드에 이어진 관계로만 정하고, 네트 없는 동박·단락·끊김은 고치지 않고 `routing_check_report.txt`에 나열한다.
- 네트: 회로도에서 `kicad-cli sch export netlist`가 내보낸 이름을 그대로 패드에 붙인다.
  이름은 `sch_netlist_v1_1.txt` 스냅샷에서 읽는다(`--update-netlist`로 새로 만든다). 일반 빌드는 KiCad 없이 돌고,
  스냅샷이 `.kicad_sch`를 순수 파이썬으로 읽은 결과(부품·값·풋프린트·심볼 UUID·네트 핀 집합)와 같은지 확인한다.

원점: 거버 원점을 KiCad 좌표 (100, 150) mm에 둔다. CPL (X, Y)의 부품은 KiCad (100 + X, 150 − Y).
`aux_axis_origin`·`grid_origin`이 같은 점이라 `--use-drill-file-origin`으로 거버·드릴·배치 파일을 내면
원본 거버·CPL 좌표가 그대로 나온다.

    python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py                  # .kicad_pcb와 점검 보고서 2개 쓰기
    python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py --check          # 파일과 바이트 비교
    python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py --self-test      # 자체 시험
    python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py --update-netlist # kicad-cli(10 이상)로 sch_netlist_v1_1.txt 갱신
    python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py --kicad-cli      # kicad-cli 확인(선택, 화면 출력만)

표준 라이브러리만 쓰고 같은 입력이면 출력이 바이트 단위로 같다. `--kicad-cli`와 `--update-netlist`는
임시 폴더에서만 작업하고 아무것도 설치하지 않는다.
"""
import sys

sys.dont_write_bytecode = True

import csv
import hashlib
import importlib.util
import json
import math
import re
import shutil
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PCB = HERE / "ArduinoUnoQV1.1.kicad_pcb"
REPORT = HERE / "pcb_check_report.txt"
ROUTING_REPORT = HERE / "routing_check_report.txt"
ROUTE_PY = HERE / "route_v1_1.py"
SNAPSHOT = HERE / "sch_netlist_v1_1.txt"
KICAD_SCH = HERE / "ArduinoUnoQV1.1.kicad_sch"
KICAD_PRO = HERE / "ArduinoUnoQV1.1.kicad_pro"
FP_TABLE = HERE / "fp-lib-table"
NICK = "ArduinoUnoQV1.1-import-fps"
LIB_DIR = HERE / f"{NICK}.pretty"
FOOTPRINTS_PY = HERE / "make_footprints_v1_1.py"
GERBER_DIR = ROOT / "PCBA/ProductionDocuments/GeberFile"
PROD_DOC = ROOT / "PCBA/ProductionDocuments/生产工艺.txt"
PREFIX = "ArduinoUnoQV1.1"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FP = load_module("make_footprints_v1_1", FOOTPRINTS_PY)
V, CS = FP.V, FP.CS
UNIT = V.UNIT  # 1e-4 mm

# --------------------------------------------------------------------------
# 상수와 조사 결과 (T1)
# --------------------------------------------------------------------------
# 거버 원점이 놓이는 KiCad 좌표(mm). A4 용지 안에 보드(약 68.6 × 53.3)가 들어가도록 고른 값이다.
ORIGIN = (100.0, 150.0)

# 파일 형식 버전: /usr/share/kicad/demos 의 KiCad 10.0.9 보드(video, pic_programmer 등)와 풋프린트 파일에서 가져온 값.
KICAD_PCB_VERSION = "20260206"

# 적층: 생산공정 문서(生产工艺.txt)는 4층, 1.6 mm, 외층 1 oz, 내층 0.5 oz만 정한다.
THICKNESS = 1.6
CU_OUTER, CU_INNER = 0.035, 0.0175  # 1 oz ≈ 35 µm, 0.5 oz ≈ 17.5 µm
MASK_T = 0.01  # KiCad 기본값. KiCad는 솔더마스크 두께도 보드 두께 합에 넣는다.
# 유전체 분할은 가정이다(확인 필요). 합 = 1.6 − 구리 0.105 − 마스크 0.02 = 1.475 mm.
DIELECTRICS = (("prepreg", 0.2), ("core", 1.075), ("prepreg", 0.2))

EDGE_WIDTH = 0.05  # mm, Edge.Cuts 선 굵기(KiCad 기본)

# 고정 구멍: 도금 Ø3.0 (드릴 파일), 구리 고리 Ø4.0, 마스크 개구 Ø4.2032 → 마스크 여유 0.1016.
MOUNT_HOLES = ((15.240, 50.770), (66.010, 7.590), (66.040, 35.560))
MOUNT_DRILL, MOUNT_PAD, MOUNT_MASK_MARGIN = 3.0, 4.0, 0.1016
# DC1 위치 결정 구멍: 비도금 Ø1.8. 원본 드릴 파일에 없고 `.GM1`의 Ø1.8 원(D110)에만 있다.
NPTH = (19.050, 2.914)
NPTH_DIAMETER = 1.8
OUTLINE_APERTURE = 109  # `.GM1`의 외곽선 조리개 D109 (C,0.1270)
NPTH_APERTURE = 110  # D110 (C,0.0025): Ø1.8 원
WINDOW_BBOX = (30.601, 3.937, 58.541, 20.701)  # PCBA_VERIFY_V1.1.md 4절

TOL_BBOX = 0.01  # mm, 외곽선·창 경계 상자 비교
TOL_XY = 0.002  # mm, 보드 좌표 ↔ CPL 비교
TOL_VIA = 0.31  # mm, 이 이하 지름의 드릴은 원본 배선용 비아(route_v1_1.py가 비아로 옮김)

VIA_DIAMETER = 0.30

# 이슈 #41: 원본 동박이 정한 1·2번 순서가 회로도 핀 번호와 반대인 무극성 2핀 부품 30개(routing_check_report.txt 4절).
# 이 부품들은 CPL 규칙 방향에 180°를 더해 놓는다. 패드는 풋프린트가 180° 대칭이라 같은 자리에 그대로 놓이고 1·2번만 바뀌므로,
# 회로도 핀 번호와 패드 네트는 그대로인 채 패드 네트가 원본 동박과 맞는다. 배선·배치 좌표·동박·마스크·페이스트는 변하지 않는다.
ROT180_REFS = (
    "C1", "C2", "C3", "C8", "C9", "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C17", "C18", "C19",
    "F1", "F2", "F3", "L1", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R15", "R16", "R17",
)


def uid(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{NICK}/pcb/" + "/".join(str(p) for p in parts)))


# --------------------------------------------------------------------------
# S-표현식: 따옴표 문자열을 구분해 읽고 KiCad 서식으로 쓴다
# --------------------------------------------------------------------------
class Q(str):
    """따옴표로 쓰는 문자열."""


def parse_q(text):
    stack = [[]]
    pos, end = 0, len(text.rstrip())
    while pos < end:
        m = CS._TOKEN.match(text, pos)
        if not m:
            raise CS.SexpError(f"bad token at {pos}")
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            node = stack.pop()
            stack[-1].append(node)
        elif m.group(3) is not None:
            stack[-1].append(Q(CS._unescape(m.group(3))))
        else:
            stack[-1].append(m.group(4))
    if len(stack) != 1 or len(stack[0]) != 1:
        raise CS.SexpError("unbalanced")
    return stack[0][0]


def atom(a):
    if isinstance(a, Q):
        return '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return str(a)


def emit(node, depth=0):
    """하위 목록이 없으면 한 줄, 있으면 머리 원자 뒤에 줄을 바꿔 쓴다(KiCad 서식)."""
    head, kids, seen_list = [], [], False
    for c in node:
        if isinstance(c, list):
            seen_list = True
            kids.append(c)
        else:
            if seen_list:
                raise ValueError(f"원자가 목록 뒤에 있음: {node[:3]}")
            head.append(atom(c))
    ind = "\t" * depth
    if not kids:
        return f"{ind}({' '.join(head)})\n"
    return f"{ind}({' '.join(head)}\n" + "".join(emit(k, depth + 1) for k in kids) + f"{ind})\n"


def n(*items):
    return list(items)


fnum = FP.fnum


def num(x, nd=6):
    return fnum(x, nd)


# 배선(트랙·비아·존)은 route_v1_1.py가 만든다. 같은 Q 클래스·원점·uuid 규칙을 쓰도록 묶는다.
R = load_module("route_v1_1", ROUTE_PY)
R.bind(FP, Q, num, uid, ORIGIN)


# --------------------------------------------------------------------------
# 좌표: 거버(Y 위쪽, 1e-4 mm 정수) ↔ KiCad(Y 아래쪽, mm)
# --------------------------------------------------------------------------
def to_kicad(gx_mm, gy_mm):
    return ORIGIN[0] + gx_mm, ORIGIN[1] - gy_mm


def to_gerber(kx, ky):
    return kx - ORIGIN[0], ORIGIN[1] - ky


def gmm(v):
    return v / UNIT


def rot_local(px, py, a):
    """KiCad 규칙(Y 아래쪽, 각도는 화면에서 반시계)으로 로컬 점을 a도 돌린다. a는 임의의 각도."""
    r = math.radians(a)
    c, s = math.cos(r), math.sin(r)
    if a % 90 == 0:
        c, s = (round(c), round(s))
    return px * c + py * s, -px * s + py * c


# --------------------------------------------------------------------------
# kicad-cli 보조
# --------------------------------------------------------------------------
def find_kicad_cli():
    """(경로, 버전 문자열) 또는 (None, 이유). KiCad 10 미만이면 None."""
    exe = shutil.which("kicad-cli")
    if not exe:
        return None, "kicad-cli 없음"
    ver = FP.run_cli([exe, "version"], None).stdout.strip()
    try:
        major = int(ver.split(".")[0])
    except ValueError:
        major = 0
    if major < 10:
        return None, f"kicad-cli {ver or '?'}: KiCad 10 미만"
    return exe, ver


def copy_project(dst, with_pcb=None):
    """kicad-cli는 입력 옆에 .kicad_prl 등을 쓰므로 프로젝트 폴더를 임시 폴더로 복사한다."""
    for p in (KICAD_SCH, KICAD_PRO, FP_TABLE):
        shutil.copy(p, dst / p.name)
    shutil.copytree(LIB_DIR, dst / LIB_DIR.name)
    if with_pcb is not None:
        (dst / PCB.name).write_text(with_pcb, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------
# 회로도 네트리스트 스냅샷 (T2)
# --------------------------------------------------------------------------
SNAPSHOT_HEADER = (
    "# ArduinoUnoQV1.1.kicad_sch 의 KiCad 네트리스트 스냅샷 (이슈 #34).\n"
    "# `kicad-cli sch export netlist --format kicadsexpr` 결과를 정규화했다(날짜·도구 버전·절대 경로 제외, 정렬).\n"
    "# 다시 만들기: python3 -I PCBA/kicad/V1.1/make_pcb_v1_1.py --update-netlist\n"
    "# 한 줄에 한 레코드: `component<TAB>{json}` 또는 `net<TAB>{json}`. 네트 이름은 KiCad가 낸 그대로다.\n"
)


def _field_value(node):
    return node[2] if len(node) > 2 else ""


def normalize_netlist(text):
    """kicad-cli가 낸 .net 텍스트 → 정규화한 스냅샷 텍스트. 날짜·도구·경로는 버린다."""
    root = CS.parse_sexp(text)
    if root[0] != "export":
        raise CS.SexpError("not a netlist export")
    comps = []
    for comp in CS.kids(CS.kid(root, "components"), "comp"):
        fields = {}
        for f in CS.kids(CS.kid(comp, "fields") or [], "field"):
            fields[CS.kid(f, "name")[1]] = _field_value(f)
        props = {}
        for p in CS.kids(comp, "property"):
            props[CS.kid(p, "name")[1]] = CS.kid(p, "value")[1] if CS.kid(p, "value") else ""
        sp = CS.kid(comp, "sheetpath")
        comps.append(
            {
                "ref": CS.kid(comp, "ref")[1],
                "value": CS.kid(comp, "value")[1] if CS.kid(comp, "value") else "",
                "footprint": CS.kid(comp, "footprint")[1] if CS.kid(comp, "footprint") else "",
                "description": CS.kid(comp, "description")[1] if CS.kid(comp, "description") else "",
                "path": CS.kid(comp, "tstamps")[1],
                "sheetname": CS.kid(sp, "names")[1],
                "sheetfile": props.get("Sheetfile", ""),
                "fields": dict(sorted(fields.items())),
            }
        )
    comps.sort(key=lambda c: V.natural_key(c["ref"]))
    nets = []
    for net in CS.kids(CS.kid(root, "nets"), "net"):
        nodes = []
        for nd in CS.kids(net, "node"):
            pf, pt = CS.kid(nd, "pinfunction"), CS.kid(nd, "pintype")
            nodes.append([CS.kid(nd, "ref")[1], CS.kid(nd, "pin")[1], pf[1] if pf else "", pt[1] if pt else ""])
        nodes.sort(key=lambda r: (V.natural_key(r[0]), FP.natural(r[1])))
        nets.append({"name": CS.kid(net, "name")[1], "nodes": nodes})
    nets.sort(key=lambda e: e["name"])
    out = [SNAPSHOT_HEADER]
    for c in comps:
        out.append("component\t" + json.dumps(c, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    for e in nets:
        out.append("net\t" + json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    return "".join(out)


def load_snapshot(text=None):
    text = SNAPSHOT.read_text(encoding="utf-8") if text is None else text
    comps, nets = {}, {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        kind, payload = line.split("\t", 1)
        rec = json.loads(payload)
        if kind == "component":
            comps[rec["ref"]] = rec
        elif kind == "net":
            nets[rec["name"]] = rec
        else:
            raise ValueError(f"스냅샷의 알 수 없는 레코드: {kind}")
    return {"components": comps, "nets": nets}


def sch_symbol_uuids(sch_text):
    root = CS.parse_sexp(sch_text)
    out = {}
    for sym in CS.kids(root, "symbol"):
        ref = CS.prop(sym, "Reference") or ""
        if ref.startswith("#"):
            continue
        out[ref] = CS.kid(sym, "uuid")[1]
    return out


def crosscheck_snapshot(snap, sch_text):
    """스냅샷 ↔ `.kicad_sch`를 순수 파이썬으로 읽은 결과. 차이 목록(비어 있으면 일치)을 돌려준다."""
    model = CS.read_kicad(sch_text)
    uuids = sch_symbol_uuids(sch_text)
    nets, _flagged = CS.kicad_nets(model, V)
    diffs = []
    comps = snap["components"]
    if set(comps) != set(model["parts"]):
        diffs.append(f"부품 번호 집합이 다름: 스냅샷만 {sorted(set(comps) - set(model['parts']))}, 회로도만 {sorted(set(model['parts']) - set(comps))}")
    for ref in sorted(set(comps) & set(model["parts"]), key=V.natural_key):
        c, p = comps[ref], model["parts"][ref]
        if c["value"] != p["value"]:
            diffs.append(f"{ref}: 값 {c['value']!r} ≠ {p['value']!r}")
        if c["footprint"] != p["footprint"]:
            diffs.append(f"{ref}: Footprint {c['footprint']!r} ≠ {p['footprint']!r}")
        if c["path"] != uuids.get(ref):
            diffs.append(f"{ref}: 심볼 UUID {c['path']} ≠ {uuids.get(ref)}")
    snap_sets = {frozenset((r, p) for r, p, *_ in e["nodes"]) for e in snap["nets"].values()}
    py_sets = {frozenset(n_["pins"]) for n_ in nets.values() if n_["pins"]}
    for s in sorted(snap_sets - py_sets, key=lambda s: sorted(s)):
        diffs.append(f"스냅샷에만 있는 네트 핀 집합: {sorted(s, key=lambda r: (V.natural_key(r[0]), r[1]))}")
    for s in sorted(py_sets - snap_sets, key=lambda s: sorted(s)):
        diffs.append(f"회로도 읽기에만 있는 네트 핀 집합: {sorted(s, key=lambda r: (V.natural_key(r[0]), r[1]))}")
    return diffs, len(snap_sets & py_sets)


def update_netlist():
    exe, ver = find_kicad_cli()
    if exe is None:
        print(f"{ver} → 확인 필요: 스냅샷을 갱신하지 않았다(설치하지 않았다).")
        return 1
    with tempfile.TemporaryDirectory(prefix="pcbnet_") as tmp:
        tmp = Path(tmp)
        copy_project(tmp)
        out = tmp / "out.net"
        r = FP.run_cli([exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(tmp / KICAD_SCH.name)], tmp)
        if not out.is_file():
            print("네트리스트 내보내기 실패:", (r.stderr or r.stdout).strip()[:300])
            return 1
        text = normalize_netlist(out.read_text(encoding="utf-8"))
    SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
    snap = load_snapshot(text)
    diffs, _ = crosscheck_snapshot(snap, KICAD_SCH.read_text(encoding="utf-8"))
    print(f"kicad-cli {ver}: 스냅샷 {len(snap['components'])}개 부품, {len(snap['nets'])}개 네트를 씀 (회로도 읽기와 차이 {len(diffs)}건)")
    for d in diffs:
        print("  -", d)
    return 1 if diffs else 0


# --------------------------------------------------------------------------
# 외곽선: .GM1 원시 선·호 읽기 (T1, T3)
# --------------------------------------------------------------------------
def gerber_segments(text, aperture):
    """지정한 조리개로 그린 선·호를 파일 순서대로 읽는다. 단위 1e-4 mm 정수.

    선: ("line", (x0, y0), (x1, y1)); 호: ("arc", (x0, y0), (x1, y1), (cx, cy), 시계방향 여부).
    G75 다중 사분면 호의 중심은 시작점 + (I, J)다. 근사한 점열이 아니라 원래 선·호를 읽는다.
    """
    cur, x, y, interp, segs = None, 0, 0, 1, []
    for token in re.finditer(r"%([^%]*)%|([^%*]*)\*", text):
        if token.group(1) is not None:
            continue
        word = token.group(2).strip()
        if not word or word.startswith("G04") or word == "M02":
            continue
        m = re.fullmatch(r"(?:G(\d+))?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?(?:I([+-]?\d+))?(?:J([+-]?\d+))?(?:D(\d+))?", word)
        if not m:
            raise ValueError(f"알 수 없는 거버 명령 {word}")
        g, sx, sy, si, sj, d = m.groups()
        if g is not None and int(g) in (1, 2, 3):
            interp = int(g)
        if d is None:
            continue
        d = int(d)
        if d >= 10:
            cur = d
            continue
        nx = x if sx is None else int(sx)
        ny = y if sy is None else int(sy)
        if d == 1 and cur == aperture:
            if interp == 1:
                segs.append(("line", (x, y), (nx, ny)))
            else:
                segs.append(("arc", (x, y), (nx, ny), (x + int(si or 0), y + int(sj or 0)), interp == 2))
        x, y = nx, ny
    return segs


def arc_mid(p0, p1, c, clockwise):
    """호의 중간점(1e-4 mm 실수). 반지름은 양 끝 반지름의 평균(원본 호의 중심이 끝점과 1e-4 단위로 어긋나 있다)."""
    r0, r1 = math.hypot(p0[0] - c[0], p0[1] - c[1]), math.hypot(p1[0] - c[0], p1[1] - c[1])
    a0, a1 = math.atan2(p0[1] - c[1], p0[0] - c[0]), math.atan2(p1[1] - c[1], p1[0] - c[0])
    sweep = ((a0 - a1) if clockwise else (a1 - a0)) % (2 * math.pi)
    if p0 == p1:
        raise ValueError("전체 원 호는 지원하지 않음")
    am = a0 + (-1 if clockwise else 1) * sweep / 2
    rm = (r0 + r1) / 2
    return (c[0] + rm * math.cos(am), c[1] + rm * math.sin(am))


def order_loop(segs, snap=3):
    """선·호가 이어져 하나의 닫힌 고리가 되는지 확인하고 이어진 순서·방향으로 돌려준다.

    끝점은 snap(1e-4 mm) 안이면 같은 점으로 본다. 고리가 아니면 ValueError.
    """
    nodes = []

    def key(p):
        for i, q in enumerate(nodes):
            if abs(p[0] - q[0]) <= snap and abs(p[1] - q[1]) <= snap:
                return i
        nodes.append(p)
        return len(nodes) - 1

    ends = [(key(s[1]), key(s[2])) for s in segs]
    degree = {}
    for a, b in ends:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    bad = [nodes[k] for k, d in degree.items() if d != 2]
    if bad:
        raise ValueError(f"외곽선이 닫힌 고리가 아님: 끝점 차수 ≠ 2 {bad[:3]}")
    used, out = [False] * len(segs), []
    cur_start, cur = ends[0][0], ends[0][1]
    used[0] = True
    out.append(segs[0])
    while True:
        nxt = next((i for i, (a, b) in enumerate(ends) if not used[i] and cur in (a, b)), None)
        if nxt is None:
            break
        used[nxt] = True
        a, b = ends[nxt]
        s = segs[nxt]
        if a == cur:
            out.append(s)
            cur = b
        else:  # 반대 방향으로 이어짐: 뒤집는다
            if s[0] == "line":
                out.append(("line", s[2], s[1]))
            else:
                out.append(("arc", s[2], s[1], s[3], not s[4]))
            cur = a
    if not all(used) or cur != cur_start:
        raise ValueError("외곽선이 하나의 닫힌 고리가 아님")
    # 이어진 순서대로 끝점을 앞 선의 끝점에 맞춘다(1e-4 mm 이내의 틈 제거)
    fixed = []
    for i, s in enumerate(out):
        prev_end = out[i - 1][2]
        fixed.append((s[0], prev_end) + s[2:])
    return fixed


def window_rect(gm_text):
    """`.GM`의 직선만으로 된 사각형 영역(4개 꼭짓점, 축 정렬): (x0, y0, x1, y1) 1e-4 mm 정수."""
    objs = V.parse_gerber(gm_text)
    found = []
    for o in objs:
        if o[0] != "region":
            continue
        for c in o[2]:
            pts = c if c[0] != c[-1] else c[:-1]
            if len(pts) == 4 and len({p[0] for p in pts}) == 2 and len({p[1] for p in pts}) == 2:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                found.append((min(xs), min(ys), max(xs), max(ys)))
    if len(found) != 1:
        raise ValueError(f".GM에서 사각형 영역 1개를 기대했으나 {len(found)}개")
    return found[0]


def gerber_circle(text, aperture):
    """조리개로 그린 완전한 원(시작점=끝점인 호)의 중심(1e-4 mm 정수)과 반지름."""
    cur, x, y, interp, out = None, 0, 0, 1, []
    for token in re.finditer(r"%([^%]*)%|([^%*]*)\*", text):
        if token.group(1) is not None:
            continue
        word = token.group(2).strip()
        m = re.fullmatch(r"(?:G(\d+))?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?(?:I([+-]?\d+))?(?:J([+-]?\d+))?(?:D(\d+))?", word or "")
        if not m or not word or word.startswith("G04"):
            continue
        g, sx, sy, si, sj, d = m.groups()
        if g is not None and int(g) in (1, 2, 3):
            interp = int(g)
        if d is None:
            continue
        d = int(d)
        if d >= 10:
            cur = d
            continue
        nx = x if sx is None else int(sx)
        ny = y if sy is None else int(sy)
        if d == 1 and cur == aperture and interp in (2, 3) and (nx, ny) == (x, y):
            cx, cy = x + int(si or 0), y + int(sj or 0)
            out.append((cx, cy, math.hypot(x - cx, y - cy)))
        x, y = nx, ny
    return out


# --------------------------------------------------------------------------
# 보드 파일 쓰기 (T3)
# --------------------------------------------------------------------------
LAYER_LIST = (
    (0, "F.Cu", "signal", None),
    (4, "In1.Cu", "signal", None),
    (6, "In2.Cu", "signal", None),
    (2, "B.Cu", "signal", None),
    (9, "F.Adhes", "user", "F.Adhesive"),
    (11, "B.Adhes", "user", "B.Adhesive"),
    (13, "F.Paste", "user", None),
    (15, "B.Paste", "user", None),
    (5, "F.SilkS", "user", "F.Silkscreen"),
    (7, "B.SilkS", "user", "B.Silkscreen"),
    (1, "F.Mask", "user", None),
    (3, "B.Mask", "user", None),
    (17, "Dwgs.User", "user", "User.Drawings"),
    (19, "Cmts.User", "user", "User.Comments"),
    (21, "Eco1.User", "user", "User.Eco1"),
    (23, "Eco2.User", "user", "User.Eco2"),
    (25, "Edge.Cuts", "user", None),
    (27, "Margin", "user", None),
    (31, "F.CrtYd", "user", "F.Courtyard"),
    (29, "B.CrtYd", "user", "B.Courtyard"),
    (35, "F.Fab", "user", None),
    (33, "B.Fab", "user", None),
)
FLIP = {
    "F.Cu": "B.Cu", "B.Cu": "F.Cu", "F.Mask": "B.Mask", "B.Mask": "F.Mask", "F.Paste": "B.Paste", "B.Paste": "F.Paste",
    "F.SilkS": "B.SilkS", "B.SilkS": "F.SilkS", "F.Fab": "B.Fab", "B.Fab": "F.Fab", "F.CrtYd": "B.CrtYd", "B.CrtYd": "F.CrtYd",
}


def header_text():
    s = f"(kicad_pcb\n\t(version {KICAD_PCB_VERSION})\n\t(generator {atom(Q('pcbnew'))})\n\t(generator_version {atom(Q('10.0'))})\n"
    s += f"\t(general\n\t\t(thickness {num(THICKNESS)})\n\t\t(legacy_teardrops no)\n\t)\n\t(paper {atom(Q('A4'))})\n"
    s += "\t(layers\n"
    for no, name, kind, alias in LAYER_LIST:
        s += f"\t\t({no} {atom(Q(name))} {kind}" + (f" {atom(Q(alias))}" if alias else "") + ")\n"
    s += "\t)\n"
    return s


def setup_text():
    st = [
        n("layer", Q("F.SilkS"), n("type", Q("Top Silk Screen")), n("color", Q("White"))),
        n("layer", Q("F.Paste"), n("type", Q("Top Solder Paste"))),
        n("layer", Q("F.Mask"), n("type", Q("Top Solder Mask")), n("color", Q("Green")), n("thickness", num(MASK_T))),
        n("layer", Q("F.Cu"), n("type", Q("copper")), n("thickness", num(CU_OUTER))),
    ]
    inner = ("In1.Cu", "In2.Cu")
    for i, (kind, t) in enumerate(DIELECTRICS):
        st.append(
            n("layer", Q(f"dielectric {i + 1}"), n("type", Q(kind)), n("thickness", num(t)), n("material", Q("FR4")),
              n("epsilon_r", "4.5"), n("loss_tangent", "0.02"))
        )
        if i < len(inner):
            st.append(n("layer", Q(inner[i]), n("type", Q("copper")), n("thickness", num(CU_INNER))))
    st += [
        n("layer", Q("B.Cu"), n("type", Q("copper")), n("thickness", num(CU_OUTER))),
        n("layer", Q("B.Mask"), n("type", Q("Bottom Solder Mask")), n("color", Q("Green")), n("thickness", num(MASK_T))),
        n("layer", Q("B.Paste"), n("type", Q("Bottom Solder Paste"))),
        n("layer", Q("B.SilkS"), n("type", Q("Bottom Silk Screen")), n("color", Q("White"))),
        n("copper_finish", Q("HAL lead-free")),
        n("dielectric_constraints", "no"),
    ]
    setup = n(
        "setup",
        n("stackup", *st),
        n("pad_to_mask_clearance", "0"),
        n("allow_soldermask_bridges_in_footprints", "no"),
        n("tenting", n("front", "yes"), n("back", "yes")),
        n("covering", n("front", "no"), n("back", "no")),
        n("plugging", n("front", "no"), n("back", "no")),
        n("capping", "no"),
        n("filling", "no"),
        n("aux_axis_origin", num(ORIGIN[0]), num(ORIGIN[1])),
        n("grid_origin", num(ORIGIN[0]), num(ORIGIN[1])),
        n(
            "pcbplotparams",
            n("layerselection", "0x00000000_00000000_55555555_5755f5ff"),
            n("plot_on_all_layers_selection", "0x00000000_00000000_00000000_00000000"),
            n("disableapertmacros", "no"),
            n("usegerberextensions", "no"),
            n("usegerberattributes", "yes"),
            n("usegerberadvancedattributes", "yes"),
            n("creategerberjobfile", "yes"),
            n("dashed_line_dash_ratio", "12"),
            n("dashed_line_gap_ratio", "3"),
            n("svgprecision", "6"),
            n("plotframeref", "no"),
            n("mode", "1"),
            n("useauxorigin", "yes"),
            n("pdf_front_fp_property_popups", "yes"),
            n("pdf_back_fp_property_popups", "yes"),
            n("pdf_metadata", "yes"),
            n("pdf_single_document", "no"),
            n("dxfpolygonmode", "yes"),
            n("dxfimperialunits", "yes"),
            n("dxfusepcbnewfont", "yes"),
            n("psnegative", "no"),
            n("psa4output", "no"),
            n("plot_black_and_white", "yes"),
            n("sketchpadsonfab", "no"),
            n("plotpadnumbers", "no"),
            n("hidednponfab", "no"),
            n("sketchdnponfab", "yes"),
            n("crossoutdnponfab", "yes"),
            n("subtractmaskfromsilk", "no"),
            n("outputformat", "1"),
            n("mirror", "no"),
            n("drillshape", "0"),
            n("scaleselection", "1"),
            n("outputdirectory", Q("")),
        ),
    )
    return emit(setup, 1)


def edge_nodes(loop, window):
    """Edge.Cuts 도형: 바깥 윤곽(선·호)과 창 사각형. loop는 order_loop 결과(1e-4 mm 거버 좌표)."""
    out = []

    def pt(p):
        kx, ky = to_kicad(gmm(p[0]), gmm(p[1]))
        return num(kx), num(ky)

    def stroke():
        return n("stroke", n("width", num(EDGE_WIDTH)), n("type", "default"))

    for i, s in enumerate(loop):
        if s[0] == "line":
            out.append(n("gr_line", n("start", *pt(s[1])), n("end", *pt(s[2])), stroke(), n("layer", Q("Edge.Cuts")), n("uuid", Q(uid("edge", i)))))
        else:
            mid = arc_mid(s[1], s[2], s[3], s[4])
            out.append(
                n("gr_arc", n("start", *pt(s[1])), n("mid", *pt(mid)), n("end", *pt(s[2])), stroke(), n("layer", Q("Edge.Cuts")), n("uuid", Q(uid("edge", i))))
            )
    x0, y0, x1, y1 = window
    out.append(
        n("gr_rect", n("start", *pt((x0, y1))), n("end", *pt((x1, y0))), stroke(), n("fill", "no"), n("layer", Q("Edge.Cuts")), n("uuid", Q(uid("window"))))
    )
    return out


def text_prop(name, value, at, layer, bottom, a, key, hide=False, size=1.0, thick=0.15):
    x, y = at
    eff = [n("font", n("size", num(size), num(size)), *([n("thickness", num(thick))] if thick else []))]
    if bottom:
        eff.append(n("justify", "mirror"))
    items = [n("at", num(x), num(-y if bottom else y), str(a % 360)), n("layer", Q(FLIP[layer] if bottom else layer))]
    if hide:
        items.append(n("hide", "yes"))
    items += [n("uuid", Q(uid(*key))), n("effects", *eff)]
    return n("property", Q(name), Q(value), *items)


def pad_node(pad, bottom, a, net, ref_key, idx):
    """라이브러리 패드 노드(.kicad_mod) → 보드 패드 노드. 아래면이면 y 뒤집기·층 교환, 각도는 풋프린트 각도 a."""
    head = pad[:4]
    ch = {}
    for c in pad[4:]:
        if c[0] in ch:
            raise ValueError(f"패드의 중복 속성 {c[0]}")
        ch[c[0]] = c
    unknown = set(ch) - {"at", "size", "drill", "layers", "remove_unused_layers", "solder_mask_margin", "solder_paste_margin", "options", "primitives"}
    if unknown:
        raise ValueError(f"처리하지 못하는 패드 속성: {sorted(unknown)}")
    at = ch["at"]
    px, py = float(at[1]), float(at[2])
    out = [n("at", num(px), num(-py if bottom else py), *([str(a % 360)] if a else []))]  # 패드 각도는 [0, 360)
    out.append(ch["size"])
    if "drill" in ch:
        out.append(ch["drill"])
    lay = ch["layers"]
    out.append(n("layers", *[Q(FLIP.get(l, l)) if bottom else Q(l) for l in lay[1:]]))
    if "remove_unused_layers" in ch:
        out.append(ch["remove_unused_layers"])
    if net is not None:
        out.append(n("net", Q(net[0])))
        if net[1]:
            out.append(n("pinfunction", Q(net[1])))
        if net[2]:
            out.append(n("pintype", Q(net[2])))
    for k in ("solder_mask_margin", "solder_paste_margin"):
        if k in ch:
            out.append(ch[k])
    if "options" in ch:
        out.append(ch["options"])
    if "primitives" in ch:
        prim = []
        for g in ch["primitives"][1:]:
            if g[0] != "gr_poly":
                raise ValueError(f"처리하지 못하는 패드 도형 {g[0]}")
            new = []
            for c in g[1:]:
                if c[0] == "pts" and bottom:
                    new.append(n("pts", *[n("xy", xy[1], num(-float(xy[2]))) for xy in c[1:]]))
                else:
                    new.append(c)
            prim.append(n("gr_poly", *new))
        out.append(n("primitives", *prim))
    out.append(n("uuid", Q(uid(*ref_key, "pad", idx))))
    return n(*head, *out)


def board_angle(ref, cpl_row, rot180=None):
    """풋프린트 방향(도, [0, 360)): CPL 규칙 방향, ROT180_REFS는 거기에 180°를 더한 값(이슈 #41)."""
    a = FP.placed_angle(cpl_row)
    return (a + 180) % 360 if ref in (ROT180_REFS if rot180 is None else rot180) else a


def _pad_signature(pad):
    """패드의 1·2번 번호를 뺀 모양 정보: 종류·모양·크기·드릴·층·마스크/페이스트 여유·옵션. 위치는 따로 본다."""
    ch = {c[0]: c for c in pad[4:]}
    if "primitives" in ch:
        raise ValueError("custom 패드는 180° 대칭으로 다루지 않음")
    sig = [pad[2], pad[3]]
    for k in ("size", "drill", "layers", "remove_unused_layers", "solder_mask_margin", "solder_paste_margin", "options"):
        sig.append(tuple(ch[k][1:]) if k in ch else None)
    return tuple(sig)


def symmetry_problems(lib):
    """라이브러리 풋프린트(.kicad_mod 노드)가 원점 기준 180° 대칭인가: 문제 목록.

    모든 패드 (x, y)에 같은 모양의 패드가 (−x, −y)에 있어야 하고, 번호 있는 패드는 정확히 1·2번 둘이며 서로 짝이어야 한다.
    패드 각도가 있으면(회전 패드) 거부한다. 코트야드(fp_rect)도 원점 대칭이어야 위치가 변하지 않는다.
    """
    problems = []
    pads = CS.kids(lib, "pad")
    numbered = [p for p in pads if p[1] != ""]
    if sorted(p[1] for p in numbered) != ["1", "2"]:
        problems.append(f"번호 있는 패드가 1·2번 둘이 아님: {sorted(p[1] for p in numbered)}")
    geo = []
    for p in pads:
        at = CS.kid(p, "at")
        if len(at) > 3 and float(at[3]) % 360 != 0:
            problems.append(f"패드 {p[1]!r}: 각도가 있는 패드")
        try:
            geo.append((round(float(at[1]), 6), round(float(at[2]), 6), _pad_signature(p), p[1]))
        except ValueError as e:
            problems.append(f"패드 {p[1]!r}: {e}")
            geo.append((round(float(at[1]), 6), round(float(at[2]), 6), None, p[1]))
    for i, (x, y, sig, num_) in enumerate(geo):
        mates = [j for j, (x2, y2, sig2, _n2) in enumerate(geo) if (round(-x, 6) + 0.0, round(-y, 6) + 0.0) == (x2 + 0.0, y2 + 0.0) and sig2 == sig and sig is not None]
        if not mates:
            problems.append(f"패드 {num_!r} ({x:g}, {y:g})의 180° 짝(−x, −y, 같은 모양·층·여유)이 없음")
        elif numbered and num_ != "" and not any(geo[j][3] != num_ and geo[j][3] != "" for j in mates):
            problems.append(f"패드 {num_!r}의 짝이 같은 번호임")
    for r in CS.kids(lib, "fp_rect"):
        d = {c[0]: c for c in r[1:]}
        s, e = d["start"], d["end"]
        xs = sorted((round(float(s[1]), 6), round(float(e[1]), 6)))
        ys = sorted((round(float(s[2]), 6), round(float(e[2]), 6)))
        if abs(xs[0] + xs[1]) > 1e-6 or abs(ys[0] + ys[1]) > 1e-6:
            problems.append(f"fp_rect ({xs[0]:g}, {ys[0]:g})~({xs[1]:g}, {ys[1]:g})가 원점 대칭이 아님")
    return problems


def part_footprint(ref, cpl_row, comp, nets_by_pin, lib, rot180=None):
    """CPL 행대로 놓은 부품 풋프린트 노드. ROT180_REFS는 방향에 180°를 더한다(이슈 #41)."""
    bottom = cpl_row["side"] == "Bottom"
    rot180 = ROT180_REFS if rot180 is None else rot180
    a = board_angle(ref, cpl_row, rot180)
    a = a - 360 if a > 180 else a  # KiCad는 각도를 (−180, 180]로 쓴다
    a_txt = FP.placed_angle(cpl_row)  # 글자는 180° 돌리지 않는다: 글자 방향은 CPL 규칙 방향 그대로
    a_txt = a_txt - 360 if a_txt > 180 else a_txt
    kx, ky = to_kicad(gmm(cpl_row["x"]), gmm(cpl_row["y"]))
    layer = "B.Cu" if bottom else "F.Cu"
    props = {p[1]: p for p in CS.kids(lib, "property")}
    ref_at = (float(CS.kid(props["Reference"], "at")[1]), float(CS.kid(props["Reference"], "at")[2]))
    val_at = (float(CS.kid(props["Value"], "at")[1]), float(CS.kid(props["Value"], "at")[2]))
    if ref in rot180:
        # 풋프린트를 180° 돌리면 글자의 로컬 위치도 돌아간다. 실크 글자가 제자리에 있도록 로컬 위치의 부호를 바꾼다.
        ref_at, val_at = (-ref_at[0], -ref_at[1]), (-val_at[0], -val_at[1])
    node = [
        "footprint", Q(comp["footprint"]),
        n("layer", Q(layer)),
        n("uuid", Q(uid(ref, "fp"))),
        n("at", num(kx), num(ky), *([str(a)] if a else [])),
        n("descr", Q(CS.kid(lib, "descr")[1])),
        n("tags", Q(CS.kid(lib, "tags")[1])),
        text_prop("Reference", ref, ref_at, "F.SilkS", bottom, a_txt, (ref, "ref")),
        text_prop("Value", comp["value"], val_at, "F.Fab", bottom, a_txt, (ref, "value")),
        text_prop("Datasheet", comp["fields"].get("Datasheet", ""), (0, 0), "F.Fab", bottom, a_txt, (ref, "datasheet"), hide=True, size=1.27, thick=0),
        text_prop("Description", comp["description"], (0, 0), "F.Fab", bottom, a_txt, (ref, "description"), hide=True, size=1.27, thick=0),
        # 회로도의 그 밖의 필드(Altium에서 가져온 PUBLISHED 등)도 KiCad가 "회로도에서 업데이트"할 때처럼 숨은 속성으로 둔다.
        # DRC 회로도 일치 검사(footprint_symbol_field_mismatch)가 이 필드의 유무를 본다.
        *[text_prop(k_, v_, (0, 0), "F.Fab", bottom, a_txt, (ref, "field", k_), hide=True, size=1.27, thick=0)
          for k_, v_ in sorted(comp["fields"].items()) if k_ not in ("Footprint", "Datasheet", "Description", "Reference", "Value")],
        n("path", Q("/" + comp["path"])),
        n("sheetname", Q(comp["sheetname"])),
        n("sheetfile", Q(comp["sheetfile"])),
        CS.kid(lib, "attr"),
        CS.kid(lib, "duplicate_pad_numbers_are_jumpers"),
    ]
    for r in CS.kids(lib, "fp_rect"):
        d = {c[0]: c for c in r[1:]}
        s, e = d["start"], d["end"]
        layer_r = d["layer"][1]
        node.append(
            n("fp_rect",
              n("start", s[1], num(-float(s[2])) if bottom else s[2]),
              n("end", e[1], num(-float(e[2])) if bottom else e[2]),
              d["stroke"], d["fill"], n("layer", Q(FLIP[layer_r] if bottom else layer_r)), n("uuid", Q(uid(ref, "crtyd"))))
        )
    for i, pad in enumerate(CS.kids(lib, "pad")):
        num_ = pad[1]
        net = nets_by_pin.get(num_) if num_ != "" else None
        node.append(pad_node(pad, bottom, a, net, (ref,), i))
    node.append(CS.kid(lib, "embedded_fonts"))
    return node


def board_only_footprint(ref, value, descr, gx, gy, pad):
    kx, ky = to_kicad(gx, gy)
    return [
        "footprint", Q(value),
        n("layer", Q("F.Cu")),
        n("uuid", Q(uid(ref, "fp"))),
        n("at", num(kx), num(ky)),
        n("descr", Q(descr)),
        text_prop("Reference", ref, (0, -2.75), "F.SilkS", False, 0, (ref, "ref")),
        text_prop("Value", value, (0, 2.75), "F.Fab", False, 0, (ref, "value")),
        text_prop("Datasheet", "", (0, 0), "F.Fab", False, 0, (ref, "datasheet"), hide=True, size=1.27, thick=0),
        text_prop("Description", "", (0, 0), "F.Fab", False, 0, (ref, "description"), hide=True, size=1.27, thick=0),
        n("attr", "board_only", "exclude_from_pos_files", "exclude_from_bom"),
        n("duplicate_pad_numbers_are_jumpers", "no"),
        pad,
        n("embedded_fonts", "no"),
    ]


def mounting_footprints():
    out = []
    for i, (gx, gy) in enumerate(MOUNT_HOLES, 1):
        ref = f"MH{i}"
        pad = n(
            "pad", Q(""), "thru_hole", "circle",
            n("at", "0", "0"), n("size", num(MOUNT_PAD), num(MOUNT_PAD)), n("drill", num(MOUNT_DRILL)),
            n("layers", Q("*.Cu"), Q("*.Mask")), n("remove_unused_layers", "no"),
            n("solder_mask_margin", num(MOUNT_MASK_MARGIN)), n("uuid", Q(uid(ref, "pad"))),
        )
        out.append(board_only_footprint(ref, "MountingHole_3.0mm_Plated", "고정 구멍 Ø3.0 도금(드릴 파일), 구리 고리 Ø4.0, 마스크 개구 Ø4.2032 (원본 거버)", gx, gy, pad))
    pad = n(
        "pad", Q(""), "np_thru_hole", "circle",
        n("at", "0", "0"), n("size", num(NPTH_DIAMETER), num(NPTH_DIAMETER)), n("drill", num(NPTH_DIAMETER)),
        n("layers", Q("*.Cu"), Q("*.Mask")), n("uuid", Q(uid("MH4", "pad"))),
    )
    out.append(board_only_footprint("MH4", "LocatingHole_1.8mm_NPTH", "DC1 위치 결정용 비도금 구멍 Ø1.8 (PCBA_VERIFY_V1.1.md 4절). 원본 드릴 파일에는 없다.", NPTH[0], NPTH[1], pad))
    return out


def build_board(snap, cpl, libs, loop, window, routing=(), rot180=None):
    parts = []
    for ref in sorted(cpl, key=V.natural_key):
        comp = snap["components"][ref]
        nets_by_pin = {}
        for e in snap["nets"].values():
            for r, pin, pf, pt in e["nodes"]:
                if r == ref:
                    nets_by_pin[pin] = (e["name"], pf, pt)
        name = comp["footprint"].split(":", 1)[1]
        parts.append(part_footprint(ref, cpl[ref], comp, nets_by_pin, libs[name], rot180))
    # KiCad가 쓰는 순서: 설정, 풋프린트, 그래픽(Edge.Cuts), 보드 수준 embedded_fonts
    body = [header_text(), setup_text()]
    body += [emit(e, 1) for e in mounting_footprints()]
    body += [emit(e, 1) for e in parts]
    body += [emit(e, 1) for e in edge_nodes(loop, window)]
    body += [emit(e, 1) for e in routing]
    return "".join(body) + "\t(embedded_fonts no)\n)\n"


def load_libs():
    return {p.stem: parse_q(p.read_text(encoding="utf-8")) for p in sorted(LIB_DIR.glob("*.kicad_mod"))}


# --------------------------------------------------------------------------
# 보드 파일을 다시 읽어 모델로 (T4)
# --------------------------------------------------------------------------
def read_pcb(text):
    """생성한 .kicad_pcb를 읽는다. 패드의 절대 위치는 거버 좌표(Y 위쪽, mm)로 돌려준다."""
    root = CS.parse_sexp(text)
    if root[0] != "kicad_pcb":
        raise CS.SexpError("not a kicad_pcb")
    k, kk = CS.kid, CS.kids
    setup = k(root, "setup")
    model = {
        "version": k(root, "version")[1],
        "thickness": float(k(k(root, "general"), "thickness")[1]),
        "copper_layers": [c[1] for c in k(root, "layers")[1:] if c[2] == "signal"],
        "aux_origin": tuple(float(v) for v in k(setup, "aux_axis_origin")[1:3]),
        "grid_origin": tuple(float(v) for v in k(setup, "grid_origin")[1:3]),
        "use_aux": k(k(setup, "pcbplotparams"), "useauxorigin")[1],
        "stackup": [(l[1], float(k(l, "thickness")[1]) if k(l, "thickness") else 0.0) for l in kk(k(setup, "stackup"), "layer")],
        "tracks": len(kk(root, "segment")) + len(kk(root, "arc")),
        "vias": len(kk(root, "via")),
        "zones": len(kk(root, "zone")),
        "edge": {"lines": [], "arcs": [], "rects": [], "circles": [], "other": 0},
        "footprints": [],
    }
    for kind in ("gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly", "gr_curve"):
        for g in kk(root, kind):
            if k(g, "layer")[1] != "Edge.Cuts":
                continue
            if kind == "gr_line":
                model["edge"]["lines"].append((tuple(float(v) for v in k(g, "start")[1:3]), tuple(float(v) for v in k(g, "end")[1:3])))
            elif kind == "gr_arc":
                model["edge"]["arcs"].append(tuple(tuple(float(v) for v in k(g, nm)[1:3]) for nm in ("start", "mid", "end")))
            elif kind == "gr_rect":
                model["edge"]["rects"].append((tuple(float(v) for v in k(g, "start")[1:3]), tuple(float(v) for v in k(g, "end")[1:3])))
            elif kind == "gr_circle":
                model["edge"]["circles"].append(g)
            else:
                model["edge"]["other"] += 1
    for fp in kk(root, "footprint"):
        at = k(fp, "at")
        a = float(at[3]) if len(at) > 3 else 0.0
        fx, fy = float(at[1]), float(at[2])
        props = {p[1]: p[2] for p in kk(fp, "property")}
        attr = k(fp, "attr")
        rec = {
            "lib": fp[1], "ref": props.get("Reference"), "value": props.get("Value"), "layer": k(fp, "layer")[1],
            "x": fx, "y": fy, "a": a, "path": k(fp, "path")[1] if k(fp, "path") else None,
            "board_only": "board_only" in (attr or []), "pads": [],
        }
        for pad in kk(fp, "pad"):
            pat = k(pad, "at")
            px, py = float(pat[1]), float(pat[2])
            pa = float(pat[3]) if len(pat) > 3 else 0.0
            ox, oy = rot_local(px, py, a)
            gx, gy = to_gerber(fx + ox, fy + oy)
            size = k(pad, "size")
            w, h = float(size[1]), float(size[2])
            if round(pa) % 180 == 90:
                w, h = h, w
            drill = k(pad, "drill")
            d = None
            if drill:
                d = ("oval", float(drill[2]), float(drill[3])) if drill[1] == "oval" else ("round", float(drill[1]))
                if d[0] == "oval" and round(pa) % 180 == 90:
                    d = ("oval", d[2], d[1])
            poly = None
            if pad[3] == "custom":
                gp = k(k(pad, "primitives"), "gr_poly")
                poly = []
                for xy in kk(k(gp, "pts"), "xy"):
                    qx, qy = rot_local(float(xy[1]), float(xy[2]), pa)
                    poly.append(to_gerber(fx + ox + qx, fy + oy + qy))
                bx0, by0, bx1, by1 = FP.ring_bbox(poly)
                w, h = bx1 - bx0, by1 - by0
            layers = list(k(pad, "layers")[1:])
            smm, spm = k(pad, "solder_mask_margin"), k(pad, "solder_paste_margin")
            net = k(pad, "net")
            rec["pads"].append(
                {
                    "pin": pad[1], "type": pad[2], "shape": pad[3], "x": gx, "y": gy, "w": w, "h": h, "drill": d, "layers": layers,
                    "mask_margin": float(smm[1]) if smm else 0.0, "paste_margin": float(spm[1]) if spm else 0.0,
                    "net": net[1] if net else None, "poly": poly,
                }
            )
        model["footprints"].append(rec)
    return model


def pad_sides(p):
    ls = p["layers"]
    sides = []
    if "*.Cu" in ls:
        return ["Top", "Bottom"]
    if "F.Cu" in ls:
        sides.append("Top")
    if "B.Cu" in ls:
        sides.append("Bottom")
    return sides


def check_pads(rec, layers):
    """한 풋프린트의 패드를 원본 거버와 대조한다(보드 파일의 절대 위치만 쓴다). FP.check_part와 같은 기준."""
    res = {"ref": rec["ref"], "n": 0, "cu": 0, "mask": 0, "paste": 0, "paste_only": 0, "drill": 0, "th": 0, "other": 0, "pos": 0.0, "size": 0.0,
           "problems": [], "poly": 0}
    used = {(kind, side): set() for kind in ("cu", "mask", "paste") for side in ("Top", "Bottom")}
    side_part = "Bottom" if rec["layer"] == "B.Cu" else "Top"
    boxes = {"Top": [], "Bottom": []}
    for p in rec["pads"]:
        if p["pin"] == "":  # 번호 없는 페이스트 전용 패드
            sd = "Top" if "F.Paste" in p["layers"] else "Bottom"
            po = FP.nearest(layers.get("paste", sd), p["x"], p["y"], V.TOL_POS, (p["w"], p["h"]), used=used[("paste", sd)])
            if po:
                res["paste_only"] += 1
            else:
                res["problems"].append(f"페이스트 전용 패드: {Layers_EXT('paste', sd)}에 개구 {fnum(p['w'])}×{fnum(p['h'])}가 ({p['x']:.3f}, {p['y']:.3f}) 근처에 없음")
            continue
        res["n"] += 1
        tag = f"패드 {p['pin']}"
        th = p["drill"] is not None
        x, y, w, h = p["x"], p["y"], p["w"], p["h"]
        sides = pad_sides(p)
        for sd in sides:
            boxes[sd].append({"x": x, "y": y, "w": w, "h": h})
        sd0 = sides[0]
        # 구리
        for sd in sides:
            cu = None
            if p["poly"]:
                cov = FP.poly_coverage(layers.raster(sd), p["poly"])
                if cov >= FP.COVERAGE_MIN:
                    cu = True
                    if sd == sd0:
                        res["cu"] += 1
                else:
                    res["problems"].append(f"{tag}: {Layers_EXT('cu', sd)} 구리 영역이 custom 윤곽의 {cov:.0%}만 덮음")
                continue
            for o in layers.get("cu", sd):
                if o["shape"] == "G" or FP.SHAPES.get(o["shape"]) != p["shape"] or id(o) in used[("cu", sd)]:
                    continue
                if math.hypot(o["x"] - x, o["y"] - y) <= V.TOL_POS and abs(o["w"] - w) <= V.TOL_SIZE and abs(o["h"] - h) <= V.TOL_SIZE:
                    if cu is None or math.hypot(o["x"] - x, o["y"] - y) < math.hypot(cu["x"] - x, cu["y"] - y):
                        cu = o
            if cu:
                used[("cu", sd)].add(id(cu))
                if sd == sd0:
                    res["cu"] += 1
                else:
                    res["other"] += 1
                res["pos"] = max(res["pos"], math.hypot(cu["x"] - x, cu["y"] - y))
                res["size"] = max(res["size"], abs(cu["w"] - w), abs(cu["h"] - h))
            else:
                res["problems"].append(f"{tag}: {Layers_EXT('cu', sd)}에 구리 {p['shape']} {fnum(w)}×{fnum(h)}가 ({x:.3f}, {y:.3f}) 근처에 없음")
        # 마스크
        m = p["mask_margin"]
        for sd in sides:
            if ("F.Mask" if sd == "Top" else "B.Mask") not in p["layers"] and "*.Mask" not in p["layers"]:
                continue
            if p["poly"]:
                best = None
                for o in layers.get("mask", sd):
                    if id(o) in used[("mask", sd)] or math.hypot(o["x"] - x, o["y"] - y) > V.TOL_POS:
                        continue
                    mr = FP.mask_region_ring(o)
                    if mr is None:
                        continue
                    dev = FP.poly_shape_deviation(p["poly"], mr[0], m)
                    if best is None or dev < best[0]:
                        best = (dev, o)
                if best is None or best[0] > FP.SHAPE_TOL:
                    res["problems"].append(f"{tag}: {Layers_EXT('mask', sd)}의 마스크 영역 윤곽이 custom 윤곽과 맞지 않음")
                else:
                    used[("mask", sd)].add(id(best[1]))
                    res["mask"] += 1 if sd == sd0 else 0
                    res["poly"] += 1 if sd == sd0 else 0
                continue
            mo = FP.nearest(layers.get("mask", sd), x, y, V.TOL_POS, (w + 2 * m, h + 2 * m), used=used[("mask", sd)])
            if mo:
                res["mask"] += 1 if sd == sd0 else 0
            else:
                res["problems"].append(f"{tag}: {Layers_EXT('mask', sd)}에 마스크 개구 {fnum(w + 2 * m)}×{fnum(h + 2 * m)}가 없음")
        # 페이스트
        for sd in sides:
            if ("F.Paste" if sd == "Top" else "B.Paste") not in p["layers"]:
                continue
            pm = p["paste_margin"]
            po = FP.nearest(layers.get("paste", sd), x, y, V.TOL_POS, used=used[("paste", sd)])
            if po and abs(po["w"] - (w + 2 * pm)) <= V.TOL_SIZE and abs(po["h"] - (h + 2 * pm)) <= V.TOL_SIZE:
                res["paste"] += 1
            else:
                res["problems"].append(f"{tag}: {Layers_EXT('paste', sd)}에 페이스트 개구 {fnum(w + 2 * pm)}×{fnum(h + 2 * pm)}가 없음")
        # 관통홀
        if th:
            res["th"] += 1
            hole = FP.find_hole(layers.holes, x, y)
            d = p["drill"]
            ew, eh = (d[1], d[1]) if d[0] == "round" else (d[1], d[2])
            if hole and abs(hole[0] + hole[1] - ew) <= FP.DRILL_TOL and abs(hole[0] + hole[2] - eh) <= FP.DRILL_TOL:
                res["drill"] += 1
            else:
                res["problems"].append(f"{tag}: 도금 드릴 {fnum(ew)}×{fnum(eh)}가 없음")
    # 어떤 패드로도 대응되지 않았는데 패드와 겹치는 페이스트 개구
    for sd in ("Top", "Bottom"):
        for o in layers.get("paste", sd):
            if id(o) in used[("paste", sd)]:
                continue
            if any(V.overlaps(b, o) for b in boxes[sd]):
                res["problems"].append(
                    f"{Layers_EXT('paste', sd)}의 개구 {o['shape']} {fnum(o['w'])}×{fnum(o['h'])} ({o['x']:.3f}, {o['y']:.3f})가 패드와 겹치는데 대응하는 페이스트 개구가 없음"
                )
    return res


def Layers_EXT(kind, side):
    return FP.Layers.EXT[kind][side]


def check_placement(rec, cpl_row):
    """보드의 풋프린트 위치·면·방향이 CPL의 행과 같은가: 차이 목록."""
    problems = []
    gx, gy = to_gerber(rec["x"], rec["y"])
    if abs(gx - gmm(cpl_row["x"])) > TOL_XY or abs(gy - gmm(cpl_row["y"])) > TOL_XY:
        problems.append(f"위치 ({gx:.4f}, {gy:.4f}) ≠ CPL ({gmm(cpl_row['x']):.4f}, {gmm(cpl_row['y']):.4f})")
    want_layer = "B.Cu" if cpl_row["side"] == "Bottom" else "F.Cu"
    if rec["layer"] != want_layer:
        problems.append(f"면 {rec['layer']} ≠ CPL {cpl_row['side']}")
    want_a = board_angle(rec["ref"], cpl_row)  # CPL 규칙 방향, ROT180_REFS는 +180°(이슈 #41)
    if round(rec["a"]) % 360 != want_a:
        extra = " +180° (#41)" if rec["ref"] in ROT180_REFS else ""
        problems.append(f"방향 {rec['a']:g} ≠ 규칙{extra} {want_a} (CPL {cpl_row['rot']}, {cpl_row['side']})")
    return problems


def check_nets(rec, snap):
    """패드의 네트가 스냅샷의 (부품, 핀) 네트 이름과 같은가: (맞은 패드 수, 차이 목록)."""
    comp = snap["components"].get(rec["ref"])
    want = {}
    for e in snap["nets"].values():
        for r, pin, _pf, _pt in e["nodes"]:
            if r == rec["ref"]:
                want[pin] = e["name"]
    problems, ok = [], 0
    if comp is None:
        return 0, [f"스냅샷에 {rec['ref']}가 없음"]
    if comp["footprint"] != rec["lib"]:
        problems.append(f"풋프린트 {rec['lib']} ≠ 스냅샷 {comp['footprint']}")
    if comp["value"] != rec["value"]:
        problems.append(f"값 {rec['value']!r} ≠ 스냅샷 {comp['value']!r}")
    if rec["path"] != "/" + comp["path"]:
        problems.append(f"path {rec['path']} ≠ /{comp['path']}")
    for p in rec["pads"]:
        if p["pin"] == "":
            if p["net"] is not None:
                problems.append("번호 없는 패드에 네트가 있음")
            continue
        if p["net"] == want.get(p["pin"]) and p["net"] is not None:
            ok += 1
        else:
            problems.append(f"패드 {p['pin']}: 네트 {p['net']!r} ≠ 스냅샷 {want.get(p['pin'])!r}")
    if {p["pin"] for p in rec["pads"] if p["pin"] != ""} != set(want):
        problems.append("패드 번호 집합이 스냅샷의 핀 집합과 다름")
    return ok, problems


def outline_check(model, gm1_text, gm_text):
    """보드의 Edge.Cuts를 원본 `.GM1`·`.GM`과 대조한다. (줄 목록, 문제 목록)."""
    lines, problems = [], []
    e = model["edge"]
    if e["circles"] or e["other"]:
        problems.append(f"Edge.Cuts에 선·호·사각형이 아닌 도형이 있음(원 {len(e['circles'])}개, 기타 {e['other']}개)")
    pts = []
    for s, t in e["lines"]:
        pts += [s, t]
    for s, m, t in e["arcs"]:
        pts += [s, m, t]
    gpts = [to_gerber(*p) for p in pts]
    ob = (min(p[0] for p in gpts), min(p[1] for p in gpts), max(p[0] for p in gpts), max(p[1] for p in gpts))
    # 원본: .GM1의 D109 윤곽(호는 점열로 근사한 경계 상자)
    shapes = V.outline_shapes(V.parse_gerber(gm1_text))
    outer = max((s for s in shapes if s["closed"]), key=lambda s: (s["bbox"][2] - s["bbox"][0]) * (s["bbox"][3] - s["bbox"][1]))
    lines.append(f"바깥 윤곽: 선 {len(e['lines'])}개 + 호 {len(e['arcs'])}개, 경계 상자 X {ob[0]:.4f}~{ob[2]:.4f}, Y {ob[1]:.4f}~{ob[3]:.4f}")
    lines.append(f"  원본 .GM1 바깥 윤곽 경계 상자 X {outer['bbox'][0]:.4f}~{outer['bbox'][2]:.4f}, Y {outer['bbox'][1]:.4f}~{outer['bbox'][3]:.4f}")
    if any(abs(a - b) > TOL_BBOX for a, b in zip(ob, outer["bbox"])):
        problems.append("바깥 윤곽의 경계 상자가 .GM1과 다름")
    loop_ok = True
    try:
        order_loop([("line", to_gerber(*s), to_gerber(*t)) for s, t in e["lines"]] + [("arc", to_gerber(*s), to_gerber(*t), to_gerber(*m), False) for s, m, t in e["arcs"]], snap=0.0005)
    except ValueError as ex:
        loop_ok = False
        problems.append(f"Edge.Cuts 외곽선이 닫힌 고리가 아님: {ex}")
    lines.append(f"  닫힌 하나의 고리: {'예' if loop_ok else '아니오'}")
    if len(e["rects"]) != 1:
        problems.append(f"창 사각형이 {len(e['rects'])}개 (1개여야 함)")
    else:
        (sx, sy), (ex_, ey) = e["rects"][0]
        a, b = to_gerber(sx, sy), to_gerber(ex_, ey)
        wb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        gm = window_rect(gm_text)
        gmb = tuple(gmm(v) for v in gm)
        lines.append(f"관통 창: X {wb[0]:.4f}~{wb[2]:.4f}, Y {wb[1]:.4f}~{wb[3]:.4f} ({wb[2] - wb[0]:.3f} × {wb[3] - wb[1]:.3f} mm)")
        lines.append(f"  원본 .GM 사각 영역 X {gmb[0]:.4f}~{gmb[2]:.4f}, Y {gmb[1]:.4f}~{gmb[3]:.4f}; PCBA_VERIFY 4절 X {WINDOW_BBOX[0]}~{WINDOW_BBOX[2]}, Y {WINDOW_BBOX[1]}~{WINDOW_BBOX[3]}")
        if any(abs(a_ - b_) > 0.0001 for a_, b_ in zip(wb, gmb)):
            problems.append("창이 .GM의 사각 영역과 다름")
        if any(abs(a_ - b_) > 0.0006 for a_, b_ in zip(wb, WINDOW_BBOX)):
            problems.append("창이 PCBA_VERIFY 4절의 값과 다름")
    return lines, problems


# --------------------------------------------------------------------------
# 점검 보고서
# --------------------------------------------------------------------------
def pad_geometry_set(rec):
    """풋프린트의 패드 절대 형상 집합(핀 번호 제외): 위치·크기·모양·종류·드릴·층·마스크/페이스트 여유."""
    return sorted(
        (round(p["x"], 4) + 0.0, round(p["y"], 4) + 0.0, round(p["w"], 4), round(p["h"], 4), p["shape"], p["type"], str(p["drill"]), tuple(p["layers"]),
         round(p["mask_margin"], 4), round(p["paste_margin"], 4))
        for p in rec["pads"]
    )


def rot180_check(cpl, snap, libs, model, model_plain, rot180=None):
    """ROT180_REFS 보호 검사: (문제 목록, 보고용 자료).

    1) 목록의 부품은 모두 무극성(V.NONPOLAR) 풋프린트, 2) 쓰이는 풋프린트는 180° 대칭,
    3) 다시 읽은 패드 절대 형상이 돌리지 않은 배치(model_plain)와 같다(핀 번호만 바뀜).
    """
    problems = []
    rot180 = ROT180_REFS if rot180 is None else rot180
    missing = sorted(set(rot180) - set(cpl))
    if missing or len(set(rot180)) != len(rot180):
        problems.append(f"ROT180_REFS에 CPL에 없거나 겹치는 부품이 있음: {missing}")
    refs = [r_ for r_ in rot180 if r_ in cpl]
    polar = [f"{r_}({cpl[r_]['footprint']})" for r_ in refs if cpl[r_]["footprint"] not in V.NONPOLAR]
    if polar:
        problems.append(f"극성 부품은 돌리지 않음: {', '.join(polar)}")
    fps = sorted({cpl[r_]["footprint"] for r_ in refs})
    asym = []
    for name in fps:
        if name not in libs:
            problems.append(f"{name}: 라이브러리에 없음")
            continue
        for pr_ in symmetry_problems(libs[name]):
            asym.append(name)
            problems.append(f"{name}: 180° 대칭 아님: {pr_}")
    cur = {f["ref"]: f for f in model["footprints"] if not f["board_only"]}
    plain = {f["ref"]: f for f in model_plain["footprints"] if not f["board_only"]}
    same = 0
    for ref in sorted(cur, key=V.natural_key):
        if ref not in plain or pad_geometry_set(cur[ref]) != pad_geometry_set(plain[ref]):
            problems.append(f"{ref}: 패드 절대 형상이 돌리지 않은 배치와 다름")
        elif ref in refs:
            same += 1
    swapped_pins = sum(1 for r_ in refs if r_ in cur and r_ in plain and
                       {(p["x"], p["y"]): p["pin"] for p in cur[r_]["pads"]} != {(p["x"], p["y"]): p["pin"] for p in plain[r_]["pads"]})
    info = {"refs": refs, "fps": fps, "asym": sorted(set(asym)), "same": same, "pins_swapped": swapped_pins}
    return problems, info


def input_files():
    gerbers = [GERBER_DIR / f"{PREFIX}.{e}" for e in ("GTL", "G1", "G2", "GBL", "GTS", "GBS", "GTP", "GBP", "GM", "GM1")]
    gerbers += [GERBER_DIR / f"{PREFIX}-RoundHoles-Plated.TXT", GERBER_DIR / f"{PREFIX}-SlotHoles-Plated.TXT"]
    others = [V.SRC_CPL, PROD_DOC, KICAD_SCH, KICAD_PRO, SNAPSHOT, FP_TABLE, V.__file__, FOOTPRINTS_PY, HERE / "check_sch_v1_1.py", ROUTE_PY]
    others += sorted(LIB_DIR.glob("*.kicad_mod"))
    return [Path(p) for p in gerbers + others]


def rel(p):
    return str(Path(p).resolve().relative_to(ROOT))


def fmt_row(r):
    return f"  {r['ref']:<5} 패드 {r['n']:>2}  구리 {r['cu']:>2}/{r['n']:<2} 마스크 {r['mask']:>2}  관통 {r['th']:>2} 드릴 {r['drill']:>2} 반대면 {r['other']:>2}  최대 위치차 {r['pos']:.4f} 크기차 {r['size']:.4f}"


def build_report(model, snap, cpl, layers, gm1_text, gm_text, rot_info=None):
    L = []
    w = L.append
    w("ArduinoUnoQV1.1.kicad_pcb 점검 보고서 (이슈 #34 배치·#36 배선, make_pcb_v1_1.py가 만듦)")
    w("")
    w("이 보고서는 생성한 .kicad_pcb를 다시 읽어 원본 거버·드릴·CPL, 회로도 네트리스트 스냅샷과 맞대 본 결과다. KiCad 도구는 쓰지 않았다.")
    w("kicad-cli의 거버·드릴·배치·DRC 결과는 `make_pcb_v1_1.py --kicad-cli`로 따로 본다(docs/KICAD_PCB_V1.1.md).")
    w("")
    w("1. 입력 SHA-256")
    for p in input_files():
        w(f"  {hashlib.sha256(p.read_bytes()).hexdigest()}  {rel(p)}")
    w("")
    w("2. 보드 설정")
    w(f"  파일 형식 버전 {model['version']}, 보드 두께 {model['thickness']:g} mm, 구리층 {len(model['copper_layers'])}개 ({', '.join(model['copper_layers'])})")
    st = ", ".join(f"{n_} {t:g}" for n_, t in model["stackup"] if t)
    w(f"  적층(mm): {st}; 합 {sum(t for _, t in model['stackup']):.4f}")
    w(f"  원점: 거버 (0, 0) = KiCad ({ORIGIN[0]:g}, {ORIGIN[1]:g}) mm, aux_axis_origin {model['aux_origin']}, grid_origin {model['grid_origin']}, 플롯 useauxorigin {model['use_aux']}")
    w(f"  배선 {model['tracks']}개, 비아 {model['vias']}개, 존 {model['zones']}개")
    w("")
    problems = []
    if model["thickness"] != THICKNESS or len(model["copper_layers"]) != 4:
        problems.append("적층: 4층 1.6 mm가 아님")
    if abs(sum(t for _, t in model["stackup"]) - THICKNESS) > 1e-9:
        problems.append("적층 두께 합이 1.6 mm가 아님")
    if model["aux_origin"] != ORIGIN or model["grid_origin"] != ORIGIN or model["use_aux"] != "yes":
        problems.append("원점 설정이 문서와 다름")
    w("3. 외곽선과 창 (Edge.Cuts)")
    lines, pr = outline_check(model, gm1_text, gm_text)
    for l in lines:
        w("  " + l)
    problems += pr
    w("  제외한 도형(.GM1/.GM): Ø3.2 원 3개, Ø1.8 원 1개(구멍으로 따로 둠), 부품 표시 사각형 2개")
    w("")
    # 부품
    parts = [f for f in model["footprints"] if not f["board_only"]]
    board_only = [f for f in model["footprints"] if f["board_only"]]
    w(f"4. 부품 배치와 패드 대조 (부품 {len(parts)}개, 원본 거버 기준 위치 {V.TOL_POS} mm, 크기 {V.TOL_SIZE} mm)")
    by_ref = {f["ref"]: f for f in parts}
    if set(by_ref) != set(cpl) or len(parts) != len(cpl):
        problems.append(f"부품 번호 집합이 CPL과 다름: {sorted(set(by_ref) ^ set(cpl))}")
    place_bad, pad_bad, rows, tot = [], [], [], {"pads": 0, "cu": 0, "mask": 0, "paste": 0, "th": 0, "drill": 0, "other": 0, "paste_only": 0, "poly": 0}
    pos_max = size_max = 0.0
    for ref in sorted(by_ref, key=V.natural_key):
        rec = by_ref[ref]
        if ref in cpl:
            for pr_ in check_placement(rec, cpl[ref]):
                place_bad.append(f"{ref}: {pr_}")
        r = check_pads(rec, layers)
        rows.append(r)
        for k_ in ("cu", "mask", "paste", "th", "drill", "other", "paste_only", "poly"):
            tot[k_] += r[k_]
        tot["pads"] += r["n"]
        pos_max, size_max = max(pos_max, r["pos"]), max(size_max, r["size"])
        pad_bad += [f"{ref}: {p}" for p in r["problems"]]
    w(f"  CPL 위치·면·방향이 다른 부품: {len(place_bad)}개 (방향은 규칙 방향, 아래 180° 더한 부품만 +180°를 허용)")
    for p in place_bad:
        w("    - " + p)
    if rot_info is not None:
        w(f"  CPL 규칙 방향에 180°를 더해 놓은 무극성 2핀 부품 {len(rot_info['refs'])}개 (이슈 #41, 동박이 정한 1·2번 순서에 맞춤; 극성 부품은 돌리지 않음):")
        w("    참조   면      CPL 회전  KiCad 방향  풋프린트")
        for ref in rot_info["refs"]:
            if ref in by_ref:
                rc = cpl[ref]
                w(f"    {ref:<6} {rc['side']:<7} {rc['rot']:>8g}  {by_ref[ref]['a']:>10g}  {rc['footprint']}")
        w(f"  180° 대칭 검사(풋프린트 {len(rot_info['fps'])}종: {', '.join(rot_info['fps'])}; 패드 모양·크기·층·마스크/페이스트 여유가 원점 대칭, 코트야드 대칭): "
          + ("180° 대칭 아님: " + ", ".join(rot_info["asym"]) if rot_info["asym"] else "180° 대칭 아님: 없음"))
        w(f"  돌린 부품 {rot_info['same']}/{len(rot_info['refs'])}개의 패드 절대 위치·크기·모양·층·마스크/페이스트 여유가 돌리지 않은 배치와 같음(1·2번 번호만 서로 바뀐 부품 {rot_info['pins_swapped']}개)")
        if rot_info["asym"] or rot_info["same"] != len(rot_info["refs"]):
            problems.append("180° 더한 부품의 대칭·패드 형상 검사가 통과하지 않음")
    w(f"  패드 {tot['pads']}개: 구리 일치 {tot['cu']}, 마스크 일치 {tot['mask']}, 페이스트 일치 {tot['paste']} (층이 있는 패드), "
      f"관통홀 {tot['th']}개 중 드릴 일치 {tot['drill']}, 반대면 구리 일치 {tot['other']}, 페이스트 전용 패드 일치 {tot['paste_only']}, custom 윤곽 마스크 일치 {tot['poly']}")
    w(f"  구리 플래시와의 최대 위치차 {pos_max:.4f} mm, 최대 크기차 {size_max:.4f} mm")
    w(f"  불일치 {len(pad_bad)}건" + (":" if pad_bad else ""))
    for p in pad_bad:
        w("    - " + p)
    problems += place_bad + pad_bad
    w("")
    w("  부품별 (참조 / 패드 / 구리 / 마스크 / 관통 / 드릴 / 반대면 / 최대 오차):")
    for r in rows:
        w(fmt_row(r))
    w("")
    # 구멍
    w("5. 구멍")
    holes = []
    for f in model["footprints"]:
        for p in f["pads"]:
            if p["drill"]:
                holes.append((f, p))
    pth_comp = [(f, p) for f, p in holes if not f["board_only"]]
    mounts = [(f, p) for f, p in holes if f["board_only"] and p["type"] == "thru_hole"]
    npth = [(f, p) for f, p in holes if p["type"] == "np_thru_hole"]
    orig = layers.holes
    via = [h for h in orig if V.mm(h[0]) <= TOL_VIA]
    real = [h for h in orig if V.mm(h[0]) > TOL_VIA]
    w(f"  원본 도금 드릴 {len(orig)}개: 부품·고정 구멍 {len(real)}개, 지름 {VIA_DIAMETER:g} mm 배선용 비아 {len(via)}개(비아는 route_v1_1.py가 넣음: routing_check_report.txt 5절)")
    w(f"  보드: 부품 관통홀 {len(pth_comp)}개 + 고정 구멍 {len(mounts)}개 = {len(pth_comp) + len(mounts)}개, 비도금 {len(npth)}개")
    matched, orphan = 0, []
    for f, p in pth_comp + mounts:
        hit = FP.find_hole(real, p["x"], p["y"])
        d = p["drill"]
        ew, eh = (d[1], d[1]) if d[0] == "round" else (d[1], d[2])
        if hit and abs(hit[0] + hit[1] - ew) <= FP.DRILL_TOL and abs(hit[0] + hit[2] - eh) <= FP.DRILL_TOL:
            matched += 1
        else:
            orphan.append(f"{f['ref']} 패드 {p['pin'] or '-'}: 원본 드릴에 {fnum(ew)}×{fnum(eh)} 구멍이 ({p['x']:.3f}, {p['y']:.3f})에 없음")
    missing = []
    for h in real:
        hx, hy = V.mm(h[1][0] + h[2][0]) / 2, V.mm(h[1][1] + h[2][1]) / 2
        if not any(math.hypot(p["x"] - hx, p["y"] - hy) <= V.TOL_POS for _, p in pth_comp + mounts):
            missing.append(f"원본 드릴 Ø{V.mm(h[0]):g} ({hx:.3f}, {hy:.3f})에 대응하는 보드 구멍이 없음")
    w(f"  보드의 도금 구멍 {matched}/{len(pth_comp) + len(mounts)}개가 원본 드릴과 위치·지름이 맞음; 원본 쪽 짝 없는 구멍 {len(missing)}개")
    for p in orphan + missing:
        w("    - " + p)
    problems += orphan + missing
    exp_mount = sorted(MOUNT_HOLES)
    got_mount = sorted((round(p["x"], 3), round(p["y"], 3)) for _, p in mounts)
    w(f"  고정 구멍: {got_mount} (Ø{', Ø'.join(fnum(p['drill'][1]) for _, p in mounts)})")
    if got_mount != [tuple(round(v, 3) for v in m) for m in exp_mount] or len(pth_comp) != 52 or len(mounts) != 3:
        problems.append("관통홀 수(52 + 3) 또는 고정 구멍 위치가 기대와 다름")
    if len(npth) != 1 or abs(npth[0][1]["x"] - NPTH[0]) > 0.001 or abs(npth[0][1]["y"] - NPTH[1]) > 0.001 or npth[0][1]["drill"][1] != NPTH_DIAMETER:
        problems.append("비도금 Ø1.8 구멍이 (19.050, 2.914)에 1개 있어야 함")
    else:
        w(f"  비도금 Ø{NPTH_DIAMETER:g} ({npth[0][1]['x']:.3f}, {npth[0][1]['y']:.3f}): 원본 드릴 파일에 없는 예상된 추가 구멍 1개")
    circ = gerber_circle(gm1_text, NPTH_APERTURE)
    if len(circ) == 1:
        cx, cy, r = circ[0]
        w(f"  .GM1의 Ø1.8 원(D110): 중심 ({gmm(cx):.4f}, {gmm(cy):.4f}), 지름 {2 * gmm(r):.4f}")
        if abs(gmm(cx) - NPTH[0]) > 0.001 or abs(gmm(cy) - NPTH[1]) > 0.001 or abs(2 * gmm(r) - NPTH_DIAMETER) > 0.001:
            problems.append("NPTH가 .GM1의 Ø1.8 원과 다름")
    else:
        problems.append(f".GM1에서 Ø1.8 원을 {len(circ)}개 찾음")
    off = []
    for f, p in mounts:
        cu = FP.nearest(layers.get("cu", "Top"), p["x"], p["y"], V.TOL_POS, (MOUNT_PAD, MOUNT_PAD))
        if cu:
            off.append(math.hypot(cu["x"] - p["x"], cu["y"] - p["y"]))
        else:
            problems.append(f"{f['ref']}: 원본 .GTL에 Ø{MOUNT_PAD:g} 구리 고리가 없음")
        mk = FP.nearest(layers.get("mask", "Top"), p["x"], p["y"], V.TOL_POS, (MOUNT_PAD + 2 * MOUNT_MASK_MARGIN,) * 2)
        if not mk:
            problems.append(f"{f['ref']}: 원본 .GTS에 마스크 개구가 없음")
    if off:
        w(f"  고정 구멍의 구리 고리 중심은 드릴 중심에서 최대 {max(off):.4f} mm 어긋나 있다(원본 거버가 그렇다). 구리 고리는 드릴과 같은 중심에 둠.")
    w("")
    # 네트
    w("6. 네트 (회로도 스냅샷 sch_netlist_v1_1.txt와 대조)")
    ok_pads, net_bad = 0, []
    for ref in sorted(by_ref, key=V.natural_key):
        o, pr_ = check_nets(by_ref[ref], snap)
        ok_pads += o
        net_bad += [f"{ref}: {p}" for p in pr_]
    used_nets = {p["net"] for f in parts for p in f["pads"] if p["net"]}
    unused = sorted(set(snap["nets"]) - used_nets)
    extra = sorted(used_nets - set(snap["nets"]))
    expected_pads = len({(r_, pin) for e in snap["nets"].values() for r_, pin, *_ in e["nodes"]})
    w(f"  부품 {len(parts)}개(스냅샷 {len(snap['components'])}개), 스냅샷 네트 {len(snap['nets'])}개, 보드에서 쓰인 네트 {len(used_nets)}개")
    w(f"  스냅샷과 같은 네트 이름이 붙은 패드 {ok_pads}개 (스냅샷의 (부품, 핀) {expected_pads}개; DC1은 번호 2인 패드가 4개라 패드 수가 3개 더 많음)")
    w(f"  이름이 다른 패드 등 불일치 {len(net_bad)}건, 쓰이지 않은 스냅샷 네트 {len(unused)}개, 스냅샷에 없는 네트 {len(extra)}개")
    for p in net_bad + [f"쓰이지 않은 네트 {u}" for u in unused] + [f"스냅샷에 없는 네트 {e}" for e in extra]:
        w("    - " + p)
    problems += net_bad + [f"쓰이지 않은 네트 {u}" for u in unused] + [f"스냅샷에 없는 네트 {e}" for e in extra]
    if len(parts) != 78 or len(snap["nets"]) != 63:
        problems.append("부품 78개·네트 63개가 아님")
    named = sorted(n_ for n_ in snap["nets"] if not n_.startswith(("unconnected-", "Net-(")))
    w(f"  KiCad가 붙인 이름 그대로의 네트: 이름 있는 것 {len(named)}개 ({', '.join(named)}), Net-(…) {sum(n_.startswith('Net-(') for n_ in snap['nets'])}개, unconnected-(…) {sum(n_.startswith('unconnected-') for n_ in snap['nets'])}개")
    w("")
    w("7. 요약")
    w(f"  불일치 {len(problems)}건" + (":" if problems else ""))
    for p in problems:
        w("    - " + p)
    w("")
    w("8. 확인 필요")
    w("  - CN2(CONN-SMD_B2B-PH-SM4-TB-LF-SN)와 Q3(SOT-89-3_L4.5-W2.5-P1.50-LS4.2-BR)는 패드 위치는 거버와 맞지만 핀 번호 대응의 근거가 약하다(docs/KICAD_FOOTPRINTS_V1.1.md).")
    w("  - Q3 탭(2번)의 구리 윤곽은 마스크 개구에서 추정한 값이다(원본 구리가 구리 풀에 묻혀 있음).")
    w("  - 유전체 두께 분할(프리프레그 0.2 / 코어 1.075 / 프리프레그 0.2 mm)은 가정이다. 생산공정 문서는 4층·1.6 mm·외층 1 oz·내층 0.5 oz만 정한다. 구리 두께는 1 oz≈0.035, 0.5 oz≈0.0175 mm로 가정했다.")
    w("  - 원본 보드의 비아(Ø0.3 드릴 241개)와 배선은 이슈 #36에서 옮겼다. 배선 점검은 routing_check_report.txt.")
    w("  - 무극성 2핀 부품 30개는 KiCad 방향이 CPL 규칙 방향보다 180° 더 돌아 있다(1·2번 순서만 동박에 맞춘 것, 패드 위치·동박·마스크·페이스트는 그대로). CPL 대비 회전 관계를 쓰는 배치 파일에는 이 30개의 회전이 180° 다르다(docs/KICAD_PCB_V1.1.md).")
    w("  - 고정 구멍과 DC1 위치 결정 구멍은 라이브러리에 없는 보드 전용 풋프린트이며, DRC가 라이브러리 경고를 낼 수 있다.")
    w("  - 실제 제작·업로드·주문은 하지 않았다. 보드는 측정한 적이 없는 원본 파일에서 만든 파생 데이터다.")
    return "\n".join(L) + "\n", problems


# --------------------------------------------------------------------------
# 전체 만들기
# --------------------------------------------------------------------------
def build_all(layers=None):
    layers = layers or FP.Layers.from_files()
    cpl = V.read_source_cpl()
    sch_text = KICAD_SCH.read_text(encoding="utf-8")
    snap = load_snapshot()
    diffs, _ = crosscheck_snapshot(snap, sch_text)
    if diffs:
        raise SystemExit("스냅샷이 .kicad_sch와 다름 (--update-netlist로 다시 만들어야 함):\n  " + "\n  ".join(diffs[:20]))
    if set(snap["components"]) != set(cpl):
        raise SystemExit("스냅샷과 CPL의 부품 번호 집합이 다름")
    libs = load_libs()
    for ref, c in snap["components"].items():
        if not c["footprint"].startswith(NICK + ":") or c["footprint"].split(":", 1)[1] not in libs:
            raise SystemExit(f"{ref}: 풋프린트 {c['footprint']}가 라이브러리에 없음")
        if cpl[ref]["footprint"] != c["footprint"].split(":", 1)[1]:
            raise SystemExit(f"{ref}: CPL 풋프린트와 회로도 Footprint 필드가 다름")
    gm1_text = (GERBER_DIR / f"{PREFIX}.GM1").read_text(encoding="latin-1")
    gm_text = (GERBER_DIR / f"{PREFIX}.GM").read_text(encoding="latin-1")
    loop = order_loop(gerber_segments(gm1_text, OUTLINE_APERTURE))
    window = window_rect(gm_text)
    base = build_board(snap, cpl, libs, loop, window)
    plain = build_board(snap, cpl, libs, loop, window, rot180=())  # 180° 더하기 없이 CPL 규칙대로만 놓은 같은 보드(패드 형상 비교용)
    rot_problems, rot_info = rot180_check(cpl, snap, libs, read_pcb(base), read_pcb(plain))
    if rot_problems:
        raise SystemExit("ROT180_REFS 검사 실패 (이슈 #41):\n  " + "\n  ".join(rot_problems[:20]))
    rt = R.build(read_pcb(base), snap, cpl)  # 네트는 배선 없는 보드의 패드(#34에서 확인한 것)에 이어진 동박으로 정한다
    board = build_board(snap, cpl, libs, loop, window, R.routing_nodes(rt))
    model = read_pcb(board)
    rb = R.read_routing(board)
    report, problems = build_report(model, snap, cpl, layers, gm1_text, gm_text, rot_info)
    diff = R.copper_diff(rt, model, rb)
    inputs = [(hashlib.sha256(p.read_bytes()).hexdigest(), rel(p)) for p in input_files()]
    rreport, rproblems = R.build_report(rt, model, rb, diff, inputs, snap, cpl)
    rproblems += [f"파일에서 다시 읽은 배선이 만든 자료와 다름: {d}" for d in R.compare_readback(rt, rb)]
    files = {PCB.name: board, REPORT.name: report, ROUTING_REPORT.name: rreport}
    ctx = {"cpl": cpl, "libs": libs, "loop": loop, "window": window, "rot": rot_info}
    return files, problems + [f"[배선] {p}" for p in rproblems], model, snap, cpl, layers, rt, rb, diff, ctx


def write_all(files):
    for name, text in files.items():
        (HERE / name).write_text(text, encoding="utf-8", newline="\n")


def check_all(files):
    bad = []
    for name, text in files.items():
        path = HERE / name
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            bad.append(name)
    return bad


# --------------------------------------------------------------------------
# kicad-cli 확인 (화면 출력 전용) (T5)
# --------------------------------------------------------------------------
def read_kicad_outline(text):
    """KiCad 거버(4.6)의 선·호 끝점들: [(x, y)] mm."""
    pts, x, y = [], 0, 0
    for line in text.splitlines():
        m = re.fullmatch(r"(?:G\d+)?(?:X(-?\d+))?(?:Y(-?\d+))?(?:I-?\d+)?(?:J-?\d+)?D0[12]\*", line.strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1) is not None:
                x = int(m.group(1)) / 1e6
            if m.group(2) is not None:
                y = int(m.group(2)) / 1e6
            pts.append((x, y))
    return pts


def read_kicad_drill(text):
    """KiCad 드릴(소수점 mm 형식) → [(지름, (x0, y0), (x1, y1))] mm. 원 구멍은 두 점이 같다."""
    tools, cur, out = {}, None, []
    for line in text.splitlines():
        line = line.strip()
        m = re.fullmatch(r"T(\d+)C([\d.]+)", line)
        if m:
            tools[int(m.group(1))] = float(m.group(2))
            continue
        m = re.fullmatch(r"T(\d+)", line)
        if m:
            cur = tools.get(int(m.group(1)))
            continue
        m = re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)(?:G85X(-?[\d.]+)Y(-?[\d.]+))?", line)
        if m and cur is not None:
            x0, y0 = float(m.group(1)), float(m.group(2))
            x1, y1 = (float(m.group(3)), float(m.group(4))) if m.group(3) else (x0, y0)
            out.append((cur, (x0, y0), (x1, y1)))
    return out


def count_drc(data):
    counts = {}
    for key in ("violations", "unconnected_items", "schematic_parity"):
        for item in data.get(key, []):
            counts[item["type"]] = counts.get(item["type"], 0) + 1
    return counts


def print_drc(data, label, tag="(d)", parity=True):
    """DRC 결과(JSON)를 종류·심각도별로 모두 나열한다."""
    counts = count_drc(data)
    print(f"{tag} kicad-cli pcb drc {'--schematic-parity ' if parity else ''}--severity-all [{label}] (KiCad {data.get('kicad_version', '?')}), 합계 {sum(counts.values())}건 (목표: 미연결 0, 단락 0):")
    print(f"      unconnected_items: {counts.get('unconnected_items', 0)}")
    print(f"      shorting_items: {counts.get('shorting_items', 0)}")
    if parity:
        print(f"      schematic_parity: {len(data.get('schematic_parity', []))}")
    for section in ("violations", "unconnected_items", "schematic_parity"):
        groups = {}
        for it in data.get(section, []):
            groups.setdefault((it["type"], it["severity"]), []).append(it)
        for (typ, sev), items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            if typ in ("unconnected_items", "shorting_items"):
                continue
            shown = sorted({re.sub(r"[\d.]+", "#", it["description"]) for it in items})
            names = " / ".join(i["description"] for i in items[0]["items"])
            pairs = [tuple(float(x) for x in re.findall(r"(?<![\w.])(\d+\.?\d*) mm", it["description"])[:2]) for it in items]
            pairs = [p_ for p_ in pairs if len(p_) == 2]
            rng = ""
            if pairs:  # 간격·폭 위반: 제약값과 실제값의 범위
                rng = f" [제약 {min(p_[0] for p_ in pairs):g}~{max(p_[0] for p_ in pairs):g} mm, 실제값 {min(p_[1] for p_ in pairs):g}~{max(p_[1] for p_ in pairs):g} mm]"
            print(f"      [{sev}] {typ} {len(items)}건{rng}: {', '.join(shown)[:110]}; 예: {names[:130]}")
    print("    DRC가 끈 검사(ignored_checks): " + (", ".join(c_["key"] for c_ in data.get("ignored_checks", [])) or "없음"))
    return {"unconnected": counts.get("unconnected_items", 0), "shorting": counts.get("shorting_items", 0),
            "parity": len(data.get("schematic_parity", [])) if parity else 0}


def describe_design_rules():
    """DRC에 쓰는 설계 규칙을 .kicad_pro에서 읽어 한 줄로 적는다(값을 바꾸거나 걸러 내지 않는다)."""
    try:
        d = json.loads(KICAD_PRO.read_text(encoding="utf-8"))
        ds = d["board"]["design_settings"]
        rules = ds["rules"]
        cls = next(c for c in d["net_settings"]["classes"] if c.get("name") == "Default")
        zd = ds["defaults"]["zones"]
        off = sorted(k for k, v in ds["rule_severities"].items() if v == "ignore")
        return ("    설계 규칙(.kicad_pro): 넷클래스 Default 간격 {} mm, 트랙 폭 {} mm / 최소 트랙 폭 {} mm, 최소 모서리 간격 {} mm / "
                "새 존 기본 여유 {} mm, 최소 두께 {} mm / 끈 검사 {}개".format(
                    cls["clearance"], cls["track_width"], rules["min_track_width"], rules["min_copper_edge_clearance"],
                    zd["min_clearance"], zd["min_thickness"], len(off)))
    except (OSError, ValueError, KeyError, StopIteration) as e:
        return f"    설계 규칙(.kicad_pro)을 읽지 못함: {e}"


def kicad_cli_check(files, model, snap, cpl, layers, rt, ctx):
    exe, ver = find_kicad_cli()
    if exe is None:
        print(f"{ver} → 확인 필요: kicad-cli 교차 확인을 하지 않음 (설치하지 않았다).")
        return 0
    print(f"kicad-cli {ver}")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="pcbcheck_") as tmp:
        tmp = Path(tmp)
        copy_project(tmp, files[PCB.name])
        pcb = tmp / PCB.name
        # (a) 거버: F.Cu / B.Cu / Edge.Cuts, --use-drill-file-origin
        gdir = tmp / "gerber"
        gdir.mkdir()
        r = FP.run_cli([exe, "pcb", "export", "gerbers", "--layers", "F.Cu,B.Cu,Edge.Cuts", "--no-x2", "--no-protel-ext", "--use-drill-file-origin",
                        "-o", str(gdir), str(pcb)], tmp)
        found = {p.name: p for p in gdir.glob("*.gbr")}
        if r.returncode != 0 or len(found) < 3:
            failures += 1
            print(f"(a) 거버 내보내기 실패: {r.stderr.strip()[:300]}")
        else:
            for kl, side in (("F_Cu", "Top"), ("B_Cu", "Bottom")):
                path = next(p for n_, p in found.items() if kl in n_)
                flashes = [f_ for f_ in FP.read_kicad_flashes(path.read_text(encoding="utf-8", errors="replace"))]
                orig = [o for o in layers.get("cu", side) if o["shape"] != "G"]
                near = 0
                bad = []
                for fx, fy, shape, fw, fh, ring in flashes:
                    if ring is not None:
                        # custom 패드(Q3 탭): 원본 플래시가 없으므로 구리 영역이 덮는지로 본다
                        if FP.poly_coverage(layers.raster(side), ring) >= FP.COVERAGE_MIN:
                            near += 1
                        else:
                            bad.append((fx, fy, shape, fw, fh))
                    elif any(math.hypot(o["x"] - fx, o["y"] - fy) <= V.TOL_POS and abs(o["w"] - fw) <= V.TOL_SIZE and abs(o["h"] - fh) <= V.TOL_SIZE for o in orig):
                        near += 1
                    else:
                        bad.append((fx, fy, shape, fw, fh))
                exp = sum(1 for f in model["footprints"] for p in f["pads"] if side in pad_sides(p) and p["type"] != "np_thru_hole" and any(".Cu" in l for l in p["layers"]))
                exp += len(rt["vias"])  # 비아 패드(Ø0.5)도 플래시로 나온다
                good = not bad and len(flashes) == exp
                failures += not good
                print(f"(a) {kl}: KiCad 플래시 {len(flashes)}개(구리가 있는 보드 패드 + 비아 {len(rt['vias'])}개 기대 {exp}개; 고정 구멍 3개 포함, 비도금 구멍 제외), 원본 {Layers_EXT('cu', side)}와 위치·크기가 맞는 것 {near}/{len(flashes)}"
                      f" {'— 통과' if good else '— 실패 ' + str(bad[:3])}")
            edge = next(p for n_, p in found.items() if "Edge" in n_)
            pts = read_kicad_outline(edge.read_text(encoding="utf-8", errors="replace"))
            gm1 = V.outline_shapes(V.parse_gerber((GERBER_DIR / f"{PREFIX}.GM1").read_text(encoding="latin-1")))
            outer = max((s for s in gm1 if s["closed"]), key=lambda s: (s["bbox"][2] - s["bbox"][0]) * (s["bbox"][3] - s["bbox"][1]))
            ob = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
            inside = [p for p in pts if WINDOW_BBOX[0] - 0.05 <= p[0] <= WINDOW_BBOX[2] + 0.05 and WINDOW_BBOX[1] - 0.05 <= p[1] <= WINDOW_BBOX[3] + 0.05]
            wb = (min(p[0] for p in inside), min(p[1] for p in inside), max(p[0] for p in inside), max(p[1] for p in inside)) if inside else None
            good = all(abs(a - b) <= TOL_BBOX for a, b in zip(ob, outer["bbox"])) and wb is not None and all(abs(a - b) <= 0.001 for a, b in zip(wb, WINDOW_BBOX))
            failures += not good
            ob = tuple(round(v, 3) + 0.0 for v in ob)
            print(f"(a) Edge.Cuts: 외곽 X {ob[0]:.3f}~{ob[2]:.3f}, Y {ob[1]:.3f}~{ob[3]:.3f} (원본 .GM1 {outer['bbox']}); "
                  f"창 {tuple(round(v, 3) for v in wb) if wb else None} (원본 {WINDOW_BBOX}) {'— 통과' if good else '— 실패'}")
        # (a2) 동박 4개 층: KiCad가 내보낸 거버와 원본 거버의 차이(0.01 mm 격자 래스터 XOR). 존을 다시 채우지 않은 것과 다시 채운 것
        for refill in (False, True):
            cdir = tmp / ("gerber_refill" if refill else "gerber_stored")
            cdir.mkdir()
            cmd = [exe, "pcb", "export", "gerbers", "--layers", "F.Cu,In1.Cu,In2.Cu,B.Cu", "--no-x2", "--no-protel-ext", "--use-drill-file-origin",
                   "--disable-aperture-macros"] + (["--check-zones"] if refill else []) + ["-o", str(cdir), str(pcb)]
            r = FP.run_cli(cmd, tmp)
            label = "존 다시 채움(--check-zones)" if refill else "저장된 채움 그대로"
            print(f"(a2) 동박 차이, KiCad 거버 ↔ 원본 거버, {label}:")
            for ext, kname in (("GTL", "F_Cu"), ("G1", "In1_Cu"), ("G2", "In2_Cu"), ("GBL", "B_Cu")):
                path = next(iter(cdir.glob(f"*-{kname}.gbr")), None)
                if path is None:
                    failures += 1
                    print(f"      .{ext}: 내보내기 실패 {r.stderr.strip()[:200]}")
                    continue
                d = R.diff_layer(rt["layers"][ext], R.parse_kicad_gerber(path.read_text(encoding="utf-8", errors="replace")), model)
                good = refill or d["pct"] <= R.DIFF_TOLERANCE_PCT
                failures += not good
                print(f"      .{ext} ({R.LAYER_NAME[ext]}): 원본 {d['orig']:.2f} mm², KiCad {d['board']:.2f} mm², 차이(XOR) {d['xor']:.3f} mm² = {d['pct']:.4f} %, "
                      f"덩어리 {d['clusters']}개(나열 {len(d['listed'])}개) {'' if refill else ('— 통과' if good else '— 실패')}")
                for c in d["listed"][:R.DIFF_LIST_MAX]:
                    near = f", 가장 가까운 패드 {c['near'][0]} ({c['near'][1]:.2f} mm)" if c["near"] else ""
                    print(f"          {R.fmt_bb(c['bbox'])} | {c['area']:.3f} mm²{near}")
                if len(d["listed"]) > R.DIFF_LIST_MAX:
                    print(f"          … 외 {len(d['listed']) - R.DIFF_LIST_MAX}개")
        # (b) 드릴: --drill-origin plot(= aux 원점). 도금(PTH)은 원본 도금 드릴과, 비도금(NPTH)은 Ø1.8 하나여야 한다
        ddir = tmp / "drill"
        ddir.mkdir()
        r = FP.run_cli([exe, "pcb", "export", "drill", "--format", "excellon", "--drill-origin", "plot", "--excellon-units", "mm",
                        "--excellon-zeros-format", "decimal", "--excellon-separate-th", "-o", str(ddir) + "/", str(pcb)], tmp)
        pth = next(iter(ddir.glob("*-PTH.drl")), None)
        npth = next(iter(ddir.glob("*-NPTH.drl")), None)
        if r.returncode != 0 or not pth:
            failures += 1
            print(f"(b) 드릴 내보내기 실패: {r.stderr.strip()[:300]}")
        else:
            kh = read_kicad_drill(pth.read_text(encoding="utf-8", errors="replace"))
            real = list(layers.holes)  # 원본 도금 드릴 296개(부품·고정 구멍 + Ø0.3 비아 241개)
            used, ok, worst = set(), {"via": 0, "other": 0}, {"via": 0.0, "other": 0.0}
            for d, p0, p1 in kh:
                cx, cy, dx, dy = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2, abs(p1[0] - p0[0]), abs(p1[1] - p0[1])
                for i, h in enumerate(real):
                    if i in used:
                        continue
                    hx, hy = V.mm(h[1][0] + h[2][0]) / 2, V.mm(h[1][1] + h[2][1]) / 2
                    kind = "via" if V.mm(h[0]) <= TOL_VIA else "other"
                    tol = R.VIA_POS_TOL if kind == "via" else V.TOL_POS
                    if (math.hypot(hx - cx, hy - cy) <= tol and abs(V.mm(h[0]) - d) <= 0.02
                            and abs(V.mm(abs(h[2][0] - h[1][0])) - dx) <= 0.02 and abs(V.mm(abs(h[2][1] - h[1][1])) - dy) <= 0.02):
                        used.add(i)
                        ok[kind] += 1
                        worst[kind] = max(worst[kind], math.hypot(hx - cx, hy - cy))
                        break
            good = sum(ok.values()) == len(kh) == len(real)
            failures += not good
            print(f"(b) 도금 드릴(PTH): KiCad {len(kh)}개, 원본 {len(real)}개(비아 Ø0.3 {len(rt['vias'])}개 포함) 중 위치·지름·슬롯 길이가 맞는 것 {sum(ok.values())}개 "
                  f"(비아 {ok['via']}개 최대 위치차 {worst['via']:.4f} mm [허용 {R.VIA_POS_TOL}], 부품·고정 구멍 {ok['other']}개 최대 {worst['other']:.4f} mm [허용 {V.TOL_POS}]; "
                  f"원본 드릴은 0.01 mm 단위) {'— 통과' if good else '— 실패'}")
            nd = read_kicad_drill(npth.read_text(encoding="utf-8", errors="replace")) if npth else []
            good = len(nd) == 1 and abs(nd[0][0] - NPTH_DIAMETER) < 0.001 and abs(nd[0][1][0] - NPTH[0]) <= 0.001 and abs(nd[0][1][1] - NPTH[1]) <= 0.001
            failures += not good
            print(f"(b) 비도금 드릴(NPTH): {[(d, p0) for d, p0, _ in nd]} (기대 Ø{NPTH_DIAMETER:g} {NPTH}; 원본 드릴 파일에는 없는 예상된 추가 구멍) {'— 통과' if good else '— 실패'}")
        # (c) 배치 파일
        pos = tmp / "pos.csv"
        r = FP.run_cli([exe, "pcb", "export", "pos", "--use-drill-file-origin", "--units", "mm", "--side", "both", "--format", "csv", "-o", str(pos), str(pcb)], tmp)
        if r.returncode != 0 or not pos.is_file():
            failures += 1
            print(f"(c) 배치 파일 내보내기 실패: {r.stderr.strip()[:300]}")
        else:
            rows = list(csv.DictReader(pos.read_text(encoding="utf-8").splitlines()))
            by = {r_["Ref"]: r_ for r_ in rows}
            miss = sorted(set(cpl) - set(by))
            extra = sorted(set(by) - set(cpl))
            bad_xy, bad_side, rot_rel, odd = [], [], {}, []
            for ref, c in cpl.items():
                if ref not in by:
                    continue
                r_ = by[ref]
                if abs(float(r_["PosX"]) - gmm(c["x"])) > 0.001 or abs(float(r_["PosY"]) - gmm(c["y"])) > 0.001:
                    bad_xy.append(f"{ref}: ({r_['PosX']}, {r_['PosY']}) ≠ ({gmm(c['x'])}, {gmm(c['y'])})")
                if r_["Side"].lower() != c["side"].lower():
                    bad_side.append(ref)
                rel_ = (float(r_["Rot"]) - c["rot"]) % 360
                key = (c["side"], rel_)
                rot_rel[key] = rot_rel.get(key, 0) + 1
                if rel_ != (180 if c["side"] == "Bottom" else 0):  # 일반 규칙: Top 0°, Bottom 180°
                    odd.append(ref)
            odd_ok = sorted(odd, key=V.natural_key) == sorted(ROT180_REFS, key=V.natural_key)
            good = not (miss or extra or bad_xy or bad_side) and odd_ok
            failures += not good
            print(f"(c) 배치 파일: 부품 {len(rows)}개(CPL 78개), 없는 것 {miss}, 더 있는 것 {extra}, 좌표 불일치 {len(bad_xy)}, 면 불일치 {len(bad_side)} {'— 통과' if good else '— 실패 ' + str(bad_xy[:3])}")
            print("    회전 관계(KiCad Rot − CPL 회전, mod 360): " + ", ".join(f"{s} {d:g}°: {c_}개" for (s, d), c_ in sorted(rot_rel.items())))
            print(f"    일반 규칙(Top 0°, Bottom 180°)과 다른 부품 {len(odd)}개(이슈 #41의 180° 더한 부품 {len(ROT180_REFS)}개와 {'같음' if odd_ok else '다름 — 실패'}): "
                  + " ".join(sorted(odd, key=V.natural_key)))
        # (d) DRC (회로도 일치 검사 포함), 존 다시 채우기 없이와 있이. 모든 항목을 나열하고 남은 것은 그대로 적는다
        print(describe_design_rules())
        for refill in (False, True):
            drc = tmp / f"drc_{int(refill)}.json"
            cmd = [exe, "pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json"] + (["--refill-zones"] if refill else []) + ["-o", str(drc), str(pcb)]
            r = FP.run_cli(cmd, tmp)
            label = "존 다시 채움 있음(--refill-zones)" if refill else "저장된 채움 그대로"
            if not drc.is_file():
                failures += 1
                print(f"(d) DRC 실행 실패({label}): {(r.stderr or r.stdout).strip()[:300]}")
                continue
            cnt = print_drc(json.loads(drc.read_text(encoding="utf-8")), label)
            bad_cnt = {k_: v_ for k_, v_ in cnt.items() if v_}
            if refill:  # 다시 채운 존은 원본 채움과 모양이 달라 참고로만 나열한다(docs/KICAD_ROUTING_V1.1.md 8절)
                print(f"      (참고) 다시 채운 존의 미연결·단락·회로도 불일치: {cnt} — 저장된 보드의 판정이 아님")
            else:
                failures += bool(bad_cnt)
                print(f"      미연결·단락·회로도 불일치 {'모두 0 — 통과' if not bad_cnt else str(bad_cnt) + ' — 실패'} (그 밖의 DRC 종류는 나열만 한다: 규칙 값과 근거는 docs/KICAD_ROUTING_V1.1.md 8절, 이슈 #38)")
        # (f) KiCad가 파일을 불러올 때 패드에 이어진 트랙·비아의 네트를 패드의 네트로 바꾸는지: pcb upgrade 전후 비교(0이어야 함)
        up = tmp / "up"
        up.mkdir()
        text = files[PCB.name]
        copy_project(up, text)
        FP.run_cli([exe, "pcb", "upgrade", "--force", str(up / PCB.name)], up)
        a_, b_ = R.read_routing(text), R.read_routing((up / PCB.name).read_text(encoding="utf-8"))
        kb = {(sg["layer"], tuple(round(c, 4) for c in sg["p"] + sg["q"])): sg["net"] for sg in b_["segments"]}
        seg_ch = sum(1 for sg in a_["segments"] if kb.get((sg["layer"], tuple(round(c, 4) for c in sg["p"] + sg["q"]))) != sg["net"])
        vb = {tuple(round(c, 4) for c in v_["at"]): v_["net"] for v_ in b_["vias"]}
        via_ch = sum(1 for v_ in a_["vias"] if vb.get(tuple(round(c, 4) for c in v_["at"])) != v_["net"])
        zb_ = sorted((z_["layer"], z_["net"] or "") for z_ in b_["zones"])
        zone_ch = 0 if zb_ == sorted((z_["layer"], z_["net"] or "") for z_ in a_["zones"]) else 1
        good = not (seg_ch or via_ch or zone_ch)
        failures += not good
        print(f"(f) KiCad가 불러오며 네트를 바꾼 항목(pcb upgrade 전후): 트랙 {seg_ch}개, 비아 {via_ch}개, 존 {'있음' if zone_ch else '없음'} {'— 통과' if good else '— 실패'}")
    print("kicad-cli 확인 " + ("모두 통과" if failures == 0 else f"실패 {failures}건"))
    return 1 if failures else 0


# --------------------------------------------------------------------------
# 자체 시험 (T2~T4)
# --------------------------------------------------------------------------
SYN_MOD = """(footprint "T"
	(version 20260206)
	(generator "x")
	(layer "F.Cu")
	(descr "d")
	(tags "t")
	(property "Reference" "REF**"
		(at 0 -1 0)
		(layer "F.SilkS")
		(effects (font (size 1 1) (thickness 0.15)))
	)
	(property "Value" "T"
		(at 0 1 0)
		(layer "F.Fab")
		(effects (font (size 1 1) (thickness 0.15)))
	)
	(attr smd)
	(duplicate_pad_numbers_are_jumpers no)
	(fp_rect (start -1 -1) (end 4 3) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
	(pad "1" smd rect (at 1 2) (size 1 0.5) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1) (solder_paste_margin 0))
	(pad "2" smd rect (at 3 -1) (size 0.8 0.4) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1) (solder_paste_margin 0))
	(embedded_fonts no)
)
"""


SYM_MOD = """(footprint "SYM"
	(version 20260206)
	(generator "x")
	(layer "F.Cu")
	(descr "d")
	(tags "t")
	(property "Reference" "REF**"
		(at 0 -1.7 0)
		(layer "F.SilkS")
		(effects (font (size 1 1) (thickness 0.15)))
	)
	(property "Value" "SYM"
		(at 0 1.9 0)
		(layer "F.Fab")
		(effects (font (size 1 1) (thickness 0.15)))
	)
	(attr smd)
	(duplicate_pad_numbers_are_jumpers no)
	(fp_rect (start -2 -1) (end 2 1) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
	(pad "1" smd rect (at -1 0) (size 1 0.5) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1) (solder_paste_margin 0))
	(pad "2" smd rect (at 1 0) (size 1 0.5) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1) (solder_paste_margin 0))
	(embedded_fonts no)
)
"""


def self_test():
    failures = []

    def expect(cond, msg):
        if not cond:
            failures.append(msg)

    def close(a, b, t=1e-6):
        return abs(a - b) <= t

    # 1. 스냅샷 정규화: 날짜·도구·경로를 버리고 결정적이며, 교차 확인이 차이를 잡는다
    net = (
        '(export (version "E") (design (source "/tmp/abc/x.kicad_sch") (date "2027-01-01") (tool "Eeschema 10.0.9"))'
        ' (components (comp (ref "R2") (value "10k") (footprint "L:R") (description "d") (fields (field (name "Footprint") "L:R") (field (name "Datasheet")))'
        ' (property (name "Sheetfile") (value "x.kicad_sch")) (sheetpath (names "/") (tstamps "/")) (tstamps "u-2"))'
        ' (comp (ref "R10") (value "1k") (footprint "L:R") (description "") (sheetpath (names "/") (tstamps "/")) (tstamps "u-10")))'
        ' (nets (net (code "2") (name "Z") (node (ref "R10") (pin "1") (pinfunction "1") (pintype "passive")))'
        ' (net (code "1") (name "A") (node (ref "R2") (pin "2")) (node (ref "R2") (pin "1")))))'
    )
    s1, s2 = normalize_netlist(net), normalize_netlist(net.replace("2027-01-01", "2030-05-05").replace("10.0.9", "11.0").replace("/tmp/abc", "/home/u"))
    expect(s1 == s2, "스냅샷 정규화가 날짜·도구·경로와 무관해야 함")
    expect("tmp/abc" not in s1 and "2027" not in s1 and "Eeschema" not in s1, "스냅샷에 날짜·도구·경로가 남음")
    snap = load_snapshot(s1)
    expect(list(snap["components"]) == ["R2", "R10"], f"부품 정렬(자연 순서): {list(snap['components'])}")
    expect(list(snap["nets"]) == ["A", "Z"] and snap["nets"]["A"]["nodes"][0][:2] == ["R2", "1"], "네트·노드 정렬")
    sch = _syn_sch()
    base = load_snapshot(_syn_snapshot())
    diffs, _ = crosscheck_snapshot(base, sch)
    expect(diffs == [], f"합성 회로도와 스냅샷이 일치해야 함: {diffs}")
    ren = load_snapshot(_syn_snapshot().replace('"ref":"R1"', '"ref":"R9"', 1))
    expect(bool(crosscheck_snapshot(ren, sch)[0]), "이름이 바뀐 부품(R1→R9)을 잡아야 함")
    uu = load_snapshot(_syn_snapshot().replace("uuid-r1", "uuid-xx"))
    expect(any("UUID" in d for d in crosscheck_snapshot(uu, sch)[0]), "바뀐 심볼 UUID를 잡아야 함")
    mv = load_snapshot(_syn_snapshot().replace('["R2","1"', '["R2","2"', 1))
    expect(bool(crosscheck_snapshot(mv, sch)[0]), "옮겨진 핀(R2.1→R2.2)을 잡아야 함")

    # 2. 거버 호 → gr_arc: 시작·중간·끝, 닫힌 고리 판정
    g = (
        "%FSLAX44Y44*%\n%MOMM*%\n%ADD10C,0.1270*%\n%ADD11C,0.0127*%\nG01*\nG75*\nD10*\n"
        "X0Y0D02*\nX100000Y0D01*\nG03*\nX200000Y100000I0J100000D01*\nG01*\nX0Y100000D01*\nX0Y0D01*\n"
        "D11*\nX500000Y500000D02*\nX510000Y500000D01*\nM02*\n"
    )
    segs = gerber_segments(g, 10)
    expect(len(segs) == 4 and segs[1][0] == "arc" and segs[1][4] is False, f"호 읽기: {segs}")
    expect(len(gerber_segments(g, 11)) == 1, "조리개별로 도형이 나뉘어야 함")
    mid = arc_mid(segs[1][1], segs[1][2], segs[1][3], False)
    r = 100000
    expect(close(mid[0], 100000 + r * math.sin(math.pi / 4), 1e-6) and close(mid[1], r - r * math.cos(math.pi / 4), 1e-6), f"호의 중간점 {mid}")
    cw = arc_mid((0, 100000), (100000, 0), (0, 0), True)
    expect(close(cw[0], r * math.cos(math.pi / 4), 1e-6) and close(cw[1], r * math.sin(math.pi / 4), 1e-6), f"시계방향 호 중간점 {cw}")
    loop = order_loop(segs)
    expect(len(loop) == 4, "닫힌 고리")
    try:
        order_loop(segs[:3])
        expect(False, "열린 외곽선은 거부해야 함")
    except ValueError:
        pass
    # 순서가 섞이고 방향이 뒤집힌 선도 하나의 고리로 이어진다
    shuffled = [segs[2], ("line", segs[0][2], segs[0][1]), segs[3], segs[1]]
    expect(len(order_loop(shuffled)) == 4, "순서·방향이 섞인 고리")
    nodes = edge_nodes(loop, (306007, 39372, 585406, 207012))
    kinds = [x[0] for x in nodes]
    expect(kinds.count("gr_arc") == 1 and kinds.count("gr_line") == 3 and kinds[-1] == "gr_rect", f"Edge.Cuts 도형 종류 {kinds}")
    arc = next(x for x in nodes if x[0] == "gr_arc")
    expect(arc[1][1:] == [num(110.0), num(150.0)] and arc[3][1:] == [num(120.0), num(140.0)], f"gr_arc 시작·끝 {arc[1]} {arc[3]}")
    expect(close(float(arc[2][1]), 110 + r / 1e4 * math.sin(math.pi / 4), 1e-6) and close(float(arc[2][2]), 150 - (r - r * math.cos(math.pi / 4)) / 1e4, 1e-6), f"gr_arc 중간점 {arc[2]}")

    # 3. 배치: 비대칭 풋프린트를 Top 0/90, Bottom 180/270으로 놓았을 때 kicad_place가 예측한 패드 위치
    lib = parse_q(SYN_MOD)
    comp = {"footprint": f"{NICK}:T", "value": "v", "description": "", "path": "uu", "sheetname": "/", "sheetfile": "x.kicad_sch", "fields": {}}
    nets = {"1": ("N1", "", ""), "2": ("N2", "", "")}
    for side, rot in (("Top", 0), ("Top", 90), ("Bottom", 180), ("Bottom", 270), ("Bottom", 0), ("Top", 270)):
        row = {"x": 123400, "y": 56700, "side": side, "rot": rot}
        text = _minimal_pcb(emit(part_footprint("T1", row, comp, nets, lib), 1))
        rec = read_pcb(text)["footprints"][0]
        for pad in rec["pads"]:
            lx, ly = {"1": (1.0, 2.0), "2": (3.0, -1.0)}[pad["pin"]]
            ex, ey = FP.kicad_place(row, lx, ly)
            expect(close(pad["x"], ex, 1e-6) and close(pad["y"], ey, 1e-6), f"{side} {rot}° 패드 {pad['pin']}: ({pad['x']}, {pad['y']}) ≠ ({ex}, {ey})")
            ew, eh = (0.5, 1.0) if pad["pin"] == "1" and FP.swapped(FP.placed_angle(row)) else ((1.0, 0.5) if pad["pin"] == "1" else ((0.4, 0.8) if FP.swapped(FP.placed_angle(row)) else (0.8, 0.4)))
            expect(close(pad["w"], ew) and close(pad["h"], eh), f"{side} {rot}° 패드 {pad['pin']} 크기 {pad['w']}×{pad['h']}")
            want_layers = ["B.Cu", "B.Mask", "B.Paste"] if side == "Bottom" else ["F.Cu", "F.Mask", "F.Paste"]
            expect(pad["layers"] == want_layers, f"{side} 패드 층 {pad['layers']}")
        expect(check_placement(rec, row) == [], f"{side} {rot}° 배치가 CPL과 같아야 함: {check_placement(rec, row)}")
        for name, bad in (("면", dict(row, side="Top" if side == "Bottom" else "Bottom")), ("회전", dict(row, rot=(rot + 90) % 360))):
            expect(bool(check_placement(rec, bad)), f"{side} {rot}°에서 틀린 {name}를 잡아야 함")
        expect(check_nets(rec, {"components": {"T1": dict(comp, ref="T1", path="uu")}, "nets": {"N1": {"name": "N1", "nodes": [["T1", "1", "", ""]]}, "N2": {"name": "N2", "nodes": [["T1", "2", "", ""]]}}})[1] == [],
               "패드 네트가 스냅샷과 같아야 함")
        wrong = {"components": {"T1": dict(comp, ref="T1", path="uu")}, "nets": {"N1": {"name": "N1", "nodes": [["T1", "2", "", ""]]}, "N2": {"name": "N2", "nodes": [["T1", "1", "", ""]]}}}
        expect(bool(check_nets(rec, wrong)[1]), "바뀐 네트를 잡아야 함")
        # 4. 패드 대조: 합성 거버에 같은 패드를 놓으면 일치, 패드를 어긋나게 하면 불일치
        cu, mask, paste = [], [], []
        for pad in rec["pads"]:
            cu.append((f"R,{pad['w']}X{pad['h']}", pad["x"], pad["y"]))
            mask.append((f"R,{pad['w'] + 0.2}X{pad['h'] + 0.2}", pad["x"], pad["y"]))
            paste.append((f"R,{pad['w']}X{pad['h']}", pad["x"], pad["y"]))

        def build(items):
            return ({10 + i: s_ for i, (s_, _, _) in enumerate(items)}, [(10 + i, x, y) for i, (_, x, y) in enumerate(items)])

        L = FP._layers(cu=build(cu), mask=build(mask), paste=build(paste), side=side)
        res = check_pads(rec, L)
        expect(not res["problems"], f"{side} {rot}° 패드 대조가 일치해야 함: {res['problems']}")
        shifted = [(s_, x + (0.3 if i == 0 else 0), y) for i, (s_, x, y) in enumerate(cu)]
        L2 = FP._layers(cu=build(shifted), mask=build(mask), paste=build(paste), side=side)
        expect(bool(check_pads(rec, L2)["problems"]), f"{side} {rot}°: 0.3 mm 어긋난 패드를 불일치로 잡아야 함")

    # 5. 같은 입력이면 같은 출력
    row = {"x": 1, "y": 2, "side": "Bottom", "rot": 90}
    a = emit(part_footprint("T1", row, comp, nets, lib), 1)
    b = emit(part_footprint("T1", row, comp, nets, lib), 1)
    expect(a == b, "같은 입력의 출력이 같아야 함")
    expect(len(set(re.findall(r'\(uuid "([^"]+)"\)', a))) == len(re.findall(r'\(uuid "([^"]+)"\)', a)), "UUID가 겹치면 안 됨")

    # 6. 외곽선 검사: 정상 보드는 통과하고, 어긋난 창·열린 외곽선은 잡는다
    gm_syn = ("%FSLAX44Y44*%\n%MOMM*%\n%ADD12C,0.0254*%\nG36*\nX306007Y39372D02*\nG01*\nX585406Y39372D01*\n"
              "Y207012D01*\nX306007Y207012D01*\nY39372D01*\nG37*\nM02*\n")
    win = (306007, 39372, 585406, 207012)
    expect(window_rect(gm_syn) == win, "창 사각형 읽기")
    _, probs_ = outline_check(read_pcb(_minimal_pcb("".join(emit(e, 1) for e in edge_nodes(loop, win)))), g, gm_syn)
    expect(probs_ == [], f"정상 외곽선은 문제가 없어야 함: {probs_}")
    _, probs_ = outline_check(read_pcb(_minimal_pcb("".join(emit(e, 1) for e in edge_nodes(loop, (316007, 39372, 585406, 207012))))), g, gm_syn)
    expect(any("창" in p_ for p_ in probs_), f"어긋난 창을 잡아야 함: {probs_}")
    _, probs_ = outline_check(read_pcb(_minimal_pcb("".join(emit(e, 1) for e in edge_nodes(loop[:3], win)))), g, gm_syn)
    expect(any("닫힌" in p_ or "경계 상자" in p_ for p_ in probs_), f"열린 외곽선을 잡아야 함: {probs_}")

    # 7. 이슈 #41: 무극성 2핀 부품에 180°를 더한 배치
    sym = parse_q(SYM_MOD)
    expect(symmetry_problems(sym) == [], f"대칭 합성 풋프린트는 문제가 없어야 함: {symmetry_problems(sym)}")
    expect(bool(symmetry_problems(lib)), "비대칭 SYN_MOD는 180° 대칭 검사에서 걸려야 함")
    for name_, mod_ in (("모양이 다른 패드", SYM_MOD.replace('(size 1 0.5) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1)', '(size 1 0.6) (layers "F.Cu" "F.Mask" "F.Paste") (solder_mask_margin 0.1)', 1)),
                        ("마스크 여유가 다름", SYM_MOD.replace("(solder_mask_margin 0.1)", "(solder_mask_margin 0.2)", 1)),
                        ("패드가 어긋남", SYM_MOD.replace("(at -1 0)", "(at -1 0.1)", 1)),
                        ("코트야드 비대칭", SYM_MOD.replace("(start -2 -1)", "(start -2.5 -1)", 1))):
        expect(bool(symmetry_problems(parse_q(mod_))), f"대칭 검사가 '{name_}'를 잡아야 함")
    comp_s = dict(comp, footprint=f"{NICK}:SYM")
    nets_s = {"1": ("N1", "", ""), "2": ("N2", "", "")}
    for side, rot in (("Top", 0), ("Top", 90), ("Bottom", 0), ("Bottom", 180), ("Bottom", 270), ("Top", 270)):
        row = {"x": 123400, "y": 56700, "side": side, "rot": rot}
        plain = read_pcb(_minimal_pcb(emit(part_footprint("C1", row, comp_s, nets_s, sym, rot180=()), 1)))["footprints"][0]
        turned = read_pcb(_minimal_pcb(emit(part_footprint("C1", row, comp_s, nets_s, sym), 1)))["footprints"][0]
        expect(pad_geometry_set(plain) == pad_geometry_set(turned), f"{side} {rot}°: 180° 더해도 패드 절대 형상이 같아야 함")
        pin_at = lambda rec_: {p_["pin"]: (round(p_["x"], 4), round(p_["y"], 4)) for p_ in rec_["pads"]}
        expect(pin_at(plain)["1"] == pin_at(turned)["2"] and pin_at(plain)["2"] == pin_at(turned)["1"], f"{side} {rot}°: 1·2번 패드가 서로 자리를 바꿔야 함")
        expect(round(turned["a"]) % 360 == (FP.placed_angle(row) + 180) % 360, f"{side} {rot}°: 풋프린트 방향이 CPL 규칙 + 180°여야 함: {turned['a']}")
        expect(check_placement(turned, row) == [], f"{side} {rot}°: 목록의 부품은 CPL 규칙 + 180°를 받아들여야 함: {check_placement(turned, row)}")
        expect(bool(check_placement(plain, row)), f"{side} {rot}°: 목록의 부품이 CPL 규칙 방향 그대로면 잡아야 함")
        unlisted = dict(turned, ref="T1")
        expect(bool(check_placement(unlisted, row)), f"{side} {rot}°: 목록에 없는 부품의 +180°는 잡아야 함")
        # 글자(Reference·Value) 절대 위치는 그대로
        for rec_pair in (("Reference", "Value"),):
            for key in rec_pair:
                pos_ = []
                for rot_set in ((), None):
                    node = emit(part_footprint("C1", row, comp_s, nets_s, sym, rot180=rot_set), 1)
                    root_ = CS.parse_sexp(_minimal_pcb(node))
                    fp_ = CS.kid(root_, "footprint")
                    at_f = CS.kid(fp_, "at")
                    fa = float(at_f[3]) if len(at_f) > 3 else 0.0
                    pr_ = next(q for q in CS.kids(fp_, "property") if q[1] == key)
                    lx, ly = float(CS.kid(pr_, "at")[1]), float(CS.kid(pr_, "at")[2])
                    ox, oy = rot_local(lx, ly, fa)
                    pos_.append((round(float(at_f[1]) + ox, 4) + 0.0, round(float(at_f[2]) + oy, 4) + 0.0, str(CS.kid(pr_, "at")[3]) if len(CS.kid(pr_, "at")) > 3 else "0"))
                expect(pos_[0] == pos_[1], f"{side} {rot}°: {key} 글자의 절대 위치·방향이 그대로여야 함: {pos_}")
    # 극성 부품(목록에 넣으면 안 되는 풋프린트)은 거부
    fake_cpl = {"C1": {"x": 0, "y": 0, "side": "Top", "rot": 0, "footprint": "SYM"}}
    fake_model = read_pcb(_minimal_pcb(emit(part_footprint("C1", fake_cpl["C1"], comp_s, nets_s, sym), 1)))
    probs_, _info = rot180_check(fake_cpl, None, {"SYM": sym}, fake_model, fake_model, rot180=("C1",))
    expect(any("극성" in p_ for p_ in probs_), f"NONPOLAR가 아닌 풋프린트는 거부해야 함: {probs_}")
    nonpolar_fp = sorted(V.NONPOLAR)[0]
    fake_cpl["C1"]["footprint"] = nonpolar_fp
    probs_, _info = rot180_check(fake_cpl, None, {nonpolar_fp: sym}, fake_model, fake_model, rot180=("C1",))
    expect(probs_ == [], f"NONPOLAR 대칭 풋프린트는 통과해야 함: {probs_}")
    probs_, _info = rot180_check(fake_cpl, None, {nonpolar_fp: lib}, fake_model, fake_model, rot180=("C1",))
    expect(any("180° 대칭 아님" in p_ for p_ in probs_), f"비대칭 풋프린트는 거부해야 함: {probs_}")
    plain_m = read_pcb(_minimal_pcb(emit(part_footprint("C1", fake_cpl["C1"], comp_s, nets_s, sym, rot180=()), 1)))
    shifted_m = read_pcb(_minimal_pcb(emit(part_footprint("C1", fake_cpl["C1"], comp_s, nets_s, sym, rot180=()), 1).replace("(at -1 0", "(at -1.3 0", 1)))
    probs_, _info = rot180_check(fake_cpl, None, {nonpolar_fp: sym}, shifted_m, plain_m, rot180=("C1",))
    expect(any("절대 형상" in p_ for p_ in probs_), f"패드 형상이 달라지면 잡아야 함: {probs_}")
    expect(len(ROT180_REFS) == 30 and len(set(ROT180_REFS)) == 30, "ROT180_REFS는 30개")

    failures += [f"[route_v1_1] {f}" for f in R.self_test(emit)]

    if failures:
        print("자체 시험 실패:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


def _minimal_pcb(body):
    """자체 시험용 최소 .kicad_pcb: 본문(풋프린트·Edge.Cuts 도형)만 바꿔 끼운다."""
    return (
        "(kicad_pcb\n\t(version 20260206)\n\t(general (thickness 1.6))\n\t(layers (0 \"F.Cu\" signal) (2 \"B.Cu\" signal))\n"
        "\t(setup (stackup) (aux_axis_origin 100 150) (grid_origin 100 150) (pcbplotparams (useauxorigin yes)))\n" + body + ")\n"
    )


def _syn_sch():
    """부품 두 개(R1, R2)가 한 네트로 이어진 최소 회로도 텍스트(스냅샷 교차 확인 시험용)."""
    return FP_SYN_SCH


def _syn_snapshot():
    comps = [
        {"ref": "R1", "value": "1k", "footprint": "fp:R0603", "description": "", "path": "uuid-r1", "sheetname": "/", "sheetfile": "x.kicad_sch", "fields": {}},
        {"ref": "R2", "value": "2k", "footprint": "fp:R0603", "description": "", "path": "uuid-r2", "sheetname": "/", "sheetfile": "x.kicad_sch", "fields": {}},
    ]
    nets = [
        {"name": "Net-(R1-Pad2)", "nodes": [["R1", "2", "", ""], ["R2", "1", "", ""]]},
        {"name": "unconnected-(R1-Pad1)", "nodes": [["R1", "1", "", ""]]},
        {"name": "unconnected-(R2-Pad2)", "nodes": [["R2", "2", "", ""]]},
    ]
    out = [SNAPSHOT_HEADER]
    out += ["component\t" + json.dumps(c, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for c in comps]
    out += ["net\t" + json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for e in nets]
    return "".join(out)


FP_SYN_SCH = (
    '(kicad_sch (version 20260101) (generator "x") (uuid "root")\n'
    ' (lib_symbols (symbol "L:R" (property "Reference" "R") (symbol "R_1_1"\n'
    '  (pin passive line (at 0 2.54 270) (length 1) (name "A") (number "1"))\n'
    '  (pin passive line (at 0 -2.54 90) (length 1) (name "B") (number "2")))))\n'
    ' (symbol (lib_id "L:R") (at 50 50 0) (unit 1) (uuid "uuid-r1")\n'
    '  (property "Reference" "R1") (property "Value" "1k") (property "Footprint" "fp:R0603"))\n'
    ' (symbol (lib_id "L:R") (at 70 50 0) (unit 1) (uuid "uuid-r2")\n'
    '  (property "Reference" "R2") (property "Value" "2k") (property "Footprint" "fp:R0603"))\n'
    ' (wire (pts (xy 50 52.54) (xy 70 47.46))))\n'
)


# --------------------------------------------------------------------------
def main(argv):
    args = argv[1:]
    if args == ["--self-test"]:
        return self_test()
    if args == ["--update-netlist"]:
        return update_netlist()
    if args not in ([], ["--check"], ["--kicad-cli"]):
        print(__doc__)
        return 2
    files, problems, model, snap, cpl, layers, rt, rb, diff, ctx = build_all()
    if args == ["--check"]:
        bad = check_all(files)
        for name in bad:
            print(f"다름: {name}")
        if not bad:
            print(f"OK: {len(files)}개 파일이 생성 결과와 바이트 단위로 같음 (점검 불일치 {len(problems)}건)")
        return 1 if bad or problems else 0
    if args == ["--kicad-cli"]:
        return kicad_cli_check(files, model, snap, cpl, layers, rt, ctx)
    write_all(files)
    parts = [f for f in model["footprints"] if not f["board_only"]]
    print(f"부품 {len(parts)}개, 점검 불일치 {len(problems)}건")
    for p in problems[:20]:
        print("  -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

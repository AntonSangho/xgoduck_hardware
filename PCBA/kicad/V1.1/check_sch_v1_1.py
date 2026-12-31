#!/usr/bin/env python3
"""확장보드 V1.1 KiCad 회로도 ↔ Altium 원본 회로도 대조 (이슈 #27).

KiCad로 가져온 `ArduinoUnoQV1.1.kicad_sch`의 부품·핀·네트를 원본
`PCBA/ArduinoUnoQV1.1.SchDoc`과 비교해 일치 / 불일치 / 확인 필요로 나눈다.
Altium 쪽은 `PCBA/order/V1.1/verify_v1_1.py`의 파서를 파일 경로로 불러 쓰며
그 파일은 고치지 않는다. 표준 라이브러리만 쓰고, 같은 입력이면 결과가 같다.

    python3 -I PCBA/kicad/V1.1/check_sch_v1_1.py              # 보고서 쓰기
    python3 -I PCBA/kicad/V1.1/check_sch_v1_1.py --check      # 보고서와 바이트 비교
    python3 -I PCBA/kicad/V1.1/check_sch_v1_1.py --self-test  # 자체 시험
    python3 -I PCBA/kicad/V1.1/check_sch_v1_1.py --kicad-cli  # kicad-cli 넷리스트와 교차 확인(선택)

`--kicad-cli`는 KiCad 10 이상의 `kicad-cli`가 있을 때만 동작하며 결과를 화면에만
출력한다(보고서에는 들어가지 않는다). 아무것도 설치하지 않는다.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import importlib.util
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KICAD_SCH = HERE / "ArduinoUnoQV1.1.kicad_sch"
REPORT = HERE / "sch_check_report.txt"
VERIFY = ROOT / "PCBA/order/V1.1/verify_v1_1.py"

UNIT = 10000  # 내부 단위: 1e-4 mm (KiCad 좌표 mm를 정수로)

MATCH, MISMATCH, TODO = "일치", "불일치", "확인 필요"
CLASSES = (MATCH, MISMATCH, TODO)


def load_verify():
    spec = importlib.util.spec_from_file_location("verify_v1_1", VERIFY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_v1_1"] = mod
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------
# S-expression
# --------------------------------------------------------------------------
class SexpError(Exception):
    pass


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)


def _unescape(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def parse_sexp(text):
    """Return the single top-level list.  Strings and atoms are both str."""
    stack = [[]]
    pos = 0
    end = len(text.rstrip())
    while pos < end:
        m = _TOKEN.match(text, pos)
        if not m:
            raise SexpError(f"bad token at {pos}")
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            if len(stack) < 2:
                raise SexpError("unbalanced )")
            node = stack.pop()
            stack[-1].append(node)
        elif m.group(3) is not None:
            stack[-1].append(_unescape(m.group(3)))
        else:
            stack[-1].append(m.group(4))
    if len(stack) != 1 or len(stack[0]) != 1:
        raise SexpError("unbalanced ( or several top-level forms")
    return stack[0][0]


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    found = kids(node, name)
    return found[0] if found else None


def prop(node, name):
    for c in kids(node, "property"):
        if len(c) > 2 and c[1] == name:
            return c[2]
    return None


def resolve_text(sym, text):
    """Expand `${FIELD}` text variables from the placed symbol's own fields."""
    return re.sub(
        r"\$\{([^}]*)\}",
        lambda m: prop(sym, m.group(1)) if prop(sym, m.group(1)) is not None else m.group(0),
        text,
    )


def flag(node, name):
    """`(name yes)` or a bare `name` atom."""
    for c in node:
        if c == name:
            return True
        if isinstance(c, list) and c and c[0] == name:
            return len(c) < 2 or c[1] != "no"
    return False


def iu(v):
    return round(float(v) * UNIT)


def xy_of(node):
    at = kid(node, "at")
    return iu(at[1]), iu(at[2])


# --------------------------------------------------------------------------
# KiCad schematic model
# --------------------------------------------------------------------------
def transform(px, py, rot, mirror, ax, ay):
    """Pin position -> sheet position, integer units.

    The library has Y up and the sheet Y down.  Order: Y flip, mirror,
    rotation (counter-clockwise on screen), then translation.
    """
    x, y = px, -py
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    rot %= 360
    if rot == 90:
        x, y = y, -x
    elif rot == 180:
        x, y = -x, -y
    elif rot == 270:
        x, y = -y, x
    elif rot != 0:
        raise SexpError(f"rotation {rot} not supported")
    return ax + x, ay + y


def lib_pins(sym, unit, body):
    """Pins of a lib symbol node for the placed unit / body style."""
    out = []
    for sub in kids(sym, "symbol"):
        m = re.fullmatch(r"(.*)_(\d+)_(\d+)", sub[1])
        if not m:
            raise SexpError(f"unexpected unit name {sub[1]}")
        u, b = int(m.group(2)), int(m.group(3))
        if u not in (0, unit) or b not in (0, body):
            continue
        for p in kids(sub, "pin"):
            x, y = xy_of(p)
            out.append(
                {
                    "type": p[1],
                    "x": x,
                    "y": y,
                    "hidden": flag(p, "hide"),
                    "name": kid(p, "name")[1],
                    "number": kid(p, "number")[1],
                }
            )
    return out


def read_kicad(text):
    """Parse a .kicad_sch into parts and sheet geometry (integer units)."""
    root = parse_sexp(text)
    if root[0] != "kicad_sch":
        raise SexpError("not a kicad_sch")
    for kind in ("sheet", "global_label", "hierarchical_label", "bus", "bus_entry", "bus_alias"):
        if kids(root, kind):
            raise SexpError(f"schematic feature not supported: {kind}")
    libs = {s[1]: s for s in kids(kid(root, "lib_symbols"), "symbol")}
    parts, power, pins, hidden_power = {}, [], {}, []
    for sym in kids(root, "symbol"):
        lib_id = kid(sym, "lib_id")[1]
        lib = libs[lib_id]
        ax, ay = xy_of(sym)
        rot = int(float(kid(sym, "at")[3]))
        mir = kid(sym, "mirror")
        mirror = mir[1] if mir else None
        unit = int(kid(sym, "unit")[1]) if kid(sym, "unit") else 1
        body = int(kid(sym, "body_style")[1]) if kid(sym, "body_style") else 1
        ref = prop(sym, "Reference") or ""
        value = resolve_text(sym, prop(sym, "Value") or "")
        placed = [
            (p, transform(p["x"], p["y"], rot, mirror, ax, ay)) for p in lib_pins(lib, unit, body)
        ]
        if kid(lib, "power") is not None or ref.startswith("#"):
            power.extend((value, pt) for _, pt in placed)  # net name = Value
            continue
        if ref in parts:
            raise SexpError(f"duplicate reference {ref}")
        numbers = [p["number"] for p, _ in placed]
        if len(set(numbers)) != len(numbers):
            raise SexpError(f"duplicate pin number in {ref}")
        parts[ref] = {
            "value": value,
            "lib_id": lib_id,
            "footprint": prop(sym, "Footprint") or "",
            "pins": {p["number"]: p["name"] for p, _ in placed},
        }
        for p, pt in placed:
            pins[(ref, p["number"])] = pt
            if p["hidden"] and p["type"] in ("power_in", "power_out"):
                hidden_power.append((ref, p["number"]))
    return {
        "parts": parts,
        "power": power,
        "pins": pins,
        "wires": [
            [(iu(q[1]), iu(q[2])) for q in kids(kid(w, "pts"), "xy")] for w in kids(root, "wire")
        ],
        "junctions": [xy_of(j) for j in kids(root, "junction")],
        "labels": [(l[1], xy_of(l)) for l in kids(root, "label")],
        "no_connect": [xy_of(n) for n in kids(root, "no_connect")],
        "hidden_power": hidden_power,
    }


def interior_points(model, v):
    """Pin ends and wire ends that touch the middle of a wire with no junction
    dot there.  Labels and power symbols are not listed."""
    junctions = set(model["junctions"])
    cand = set(model["pins"].values())
    for w in model["wires"]:
        cand.update((w[0], w[-1]))
    out = []
    for pt in sorted(cand - junctions):
        if any(
            pt not in (a, b) and v._on_segment(pt, a, b)
            for w in model["wires"]
            for a, b in zip(w, w[1:])
        ):
            out.append(pt)
    return out


def kicad_nets(model, v):
    """Nets of the KiCad sheet through verify_v1_1.connect_schematic.

    Returns (nets, flagged).  flagged = {net key: [reason, ...]} lists nets whose
    connectivity depends on KiCad behaviour this script cannot confirm.
    Each risky point gets a probe pin so its net can be found afterwards.
    """
    pins = dict(model["pins"])
    for i, pt in enumerate(interior_points(model, v)):
        pins[("@probe", str(i))] = pt
    names = list(model["power"]) + list(model["labels"])
    raw = v.connect_schematic(pins, model["wires"], model["junctions"], names, model["no_connect"])
    nets, flagged = {}, {}
    for key, net in raw.items():
        real = [p for p in net["pins"] if p[0] != "@probe"]
        if not real and not net["names"]:
            continue
        reasons = []
        if len(real) != len(net["pins"]):
            reasons.append("핀·배선 끝이 다른 배선의 중간에 접점 없이 닿아 연결됨")
        if len(net["names"]) > 1:
            reasons.append("한 네트에 이름이 둘 이상: " + ", ".join(net["names"]))
        hidden = [f"{r}.{n}" for r, n in model["hidden_power"] if (r, n) in real]
        if hidden:
            reasons.append("숨은 전원 핀이 네트에 있음: " + ", ".join(hidden))
        nets[key] = {
            "pins": real,
            "names": net["names"],
            "no_erc": [p for p in net["no_erc"] if p[0] != "@probe"],
        }
        if reasons:
            flagged[key] = reasons
    return nets, flagged


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------
def net_of(nets):
    return {p: key for key, n in nets.items() for p in n["pins"]}


def fmt_pins(pins):
    v = sys.modules["verify_v1_1"]
    return ", ".join(f"{r}.{n}" for r, n in sorted(pins, key=v.pin_key)) or "-"


def compare(altium, kicad, cpl_fp, flagged):
    """Classify every Altium part and pin exactly once.

    altium: (components, nets) from verify_v1_1.read_schematic()
    kicad:  (parts, nets) of read_kicad / kicad_nets
    cpl_fp: {ref: footprint name} from the source CPL
    Returns (parts, pins, kicad_only_parts, kicad_only_pins).
    """
    v = sys.modules["verify_v1_1"]
    a_comp, a_nets = altium
    k_parts, k_nets = kicad
    a_idx, k_idx = net_of(a_nets), net_of(k_nets)
    parts, pins = {}, {}
    for ref in sorted(a_comp, key=v.natural_key):
        a, k = a_comp[ref], k_parts.get(ref)
        diffs = []
        if k is None:
            diffs.append("KiCad에 없음")
        else:
            if k["value"] != a["value"]:
                diffs.append(f"값 KiCad={k['value']!r} Altium={a['value']!r}")
            if set(k["pins"]) != set(a["pins"]):
                diffs.append(
                    f"핀 번호 집합이 다름(KiCad만 {sorted(set(k['pins']) - set(a['pins']))}, "
                    f"Altium만 {sorted(set(a['pins']) - set(k['pins']))})"
                )
            kfp = k["footprint"].split(":", 1)[-1]
            if kfp != cpl_fp.get(ref):
                diffs.append(f"풋프린트 KiCad={kfp!r} CPL={cpl_fp.get(ref)!r}")
        parts[ref] = (MISMATCH, diffs) if diffs else (MATCH, [])
        for num in sorted(a["pins"], key=v.natural_key):
            pin = (ref, num)
            status, reasons = MATCH, []
            if k is None or num not in k["pins"]:
                status, reasons = MISMATCH, ["KiCad에 이 핀이 없음"]
            else:
                an = a_nets[a_idx[pin]] if pin in a_idx else None
                kkey = k_idx.get(pin)
                kn = k_nets[kkey] if kkey else None
                a_set = set(an["pins"]) if an else {pin}
                k_set = set(kn["pins"]) if kn else {pin}
                a_names = an["names"] if an else []
                k_names = kn["names"] if kn else []
                if a_set != k_set:
                    status = MISMATCH
                    reasons.append(
                        f"같은 네트의 핀이 다름: KiCad만 {fmt_pins(k_set - a_set)} / Altium만 {fmt_pins(a_set - k_set)}"
                    )
                if sorted(a_names) != sorted(k_names):
                    status = MISMATCH
                    reasons.append(f"네트 이름 KiCad={k_names} Altium={a_names}")
                if status == MATCH and kkey in flagged:
                    status, reasons = TODO, list(flagged[kkey])
            pins[pin] = (status, reasons)
    a_pins = {(r, n) for r, c in a_comp.items() for n in c["pins"]}
    k_pin_set = {(r, n) for r, p in k_parts.items() for n in p["pins"]}
    return (
        parts,
        pins,
        sorted(set(k_parts) - set(a_comp), key=v.natural_key),
        sorted(k_pin_set - a_pins, key=v.pin_key),
    )


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def count(d):
    c = {k: 0 for k in CLASSES}
    for status, _ in d.values():
        c[status] += 1
    return c


RULES = """\
판정 규칙
  부품  일치: 부품 번호가 양쪽에 있고, 값(Altium Comment를 해석한 값)이 같고,
        핀 번호 집합이 같고, KiCad Footprint 이름(':' 앞 라이브러리 이름 제외)이
        원본 CPL의 Footprint와 같음. 하나라도 다르면 불일치.
  핀    일치: 양쪽에 있고, 같은 네트에 묶인 핀 집합이 같고, 네트 이름이 같음
        (이름이 양쪽 다 없으면 같다고 봄). 하나라도 다르면 불일치.
  확인 필요: 위 조건은 만족하지만 이 스크립트의 KiCad 연결 해석이 실제 KiCad와
        같은지 스크립트만으로는 확신할 수 없는 네트에 있는 핀. 해당 경우:
        (가) 핀·배선 끝이 다른 배선의 중간에 접점 없이 닿아 연결됨
        (나) 한 네트에 이름이 둘 이상
        (다) 숨은 전원 핀(power_in/power_out)이 네트에 있음
        kicad-cli로 교차 확인하는 방법은 docs/KICAD_SCH_V1.1.md 참고.
  연결 해석: 핀 끝이 배선 위에 있으면 연결, 배선끼리는 접점이나 배선 끝에서만 연결,
        같은 이름(전원 기호의 Value, 로컬 라벨)은 한 네트. 핀 끝 = 라이브러리 핀의
        (at) 좌표를 Y 반전·거울·회전해 기호 위치에 더한 값.
  Altium에만 없는 KiCad 부품·핀은 위 부품·핀 개수에 넣지 않고 따로 적음."""


def build_report():
    v = load_verify()
    model = read_kicad(KICAD_SCH.read_text(encoding="utf-8"))
    k_nets, flagged = kicad_nets(model, v)
    a_comp, a_nets = v.read_schematic()
    cpl_fp = {r: d["footprint"] for r, d in v.read_source_cpl().items()}
    parts, pins, extra_parts, extra_pins = compare(
        (a_comp, a_nets), (model["parts"], k_nets), cpl_fp, flagged
    )
    pc, nc = count(parts), count(pins)
    total_p, total_n = len(a_comp), sum(len(c["pins"]) for c in a_comp.values())
    assert sum(pc.values()) == total_p and sum(nc.values()) == total_n
    out = []
    w = out.append
    w("확장보드 V1.1 KiCad 회로도 ↔ Altium 회로도 대조 보고서 (이슈 #27)")
    w("만든 것: PCBA/kicad/V1.1/check_sch_v1_1.py (같은 입력이면 같은 출력)")
    w("")
    w("입력 파일 SHA-256")
    for path in (KICAD_SCH, v.SRC_SCH, v.SRC_CPL):
        w(f"  {sha256(path)}  {path.relative_to(ROOT)}")
    w("")
    w(RULES)
    w("")
    w("1. 요약")
    w(f"  Altium 부품 {total_p}개: " + ", ".join(f"{k} {pc[k]}" for k in CLASSES) + f" (합 {sum(pc.values())})")
    w(f"  Altium 핀 {total_n}개: " + ", ".join(f"{k} {nc[k]}" for k in CLASSES) + f" (합 {sum(nc.values())})")
    w(
        f"  KiCad 부품 {len(model['parts'])}개, 핀 {sum(len(p['pins']) for p in model['parts'].values())}개, "
        f"전원 기호 핀 {len(model['power'])}개, 로컬 라벨 {len(model['labels'])}개, "
        f"배선 {len(model['wires'])}개, 접점 {len(model['junctions'])}개, 미연결 표시 {len(model['no_connect'])}개"
    )
    w(f"  KiCad에만 있는 부품 {len(extra_parts)}개: " + (", ".join(extra_parts) or "없음"))
    w(f"  KiCad에만 있는 핀 {len(extra_pins)}개: " + (fmt_pins(extra_pins) if extra_pins else "없음"))
    w(f"  Altium 네트 {len(a_nets)}개, KiCad 네트 {len(k_nets)}개")
    w("")
    w("2. 부품 판정")
    for ref, (status, diffs) in parts.items():
        k = model["parts"].get(ref)
        w(
            f"  {ref:<6} {status}  값={a_comp[ref]['value']}  CPL 풋프린트={cpl_fp.get(ref)}"
            f"  KiCad Footprint={k['footprint'] if k else '-'}"
        )
        for d in diffs:
            w(f"           - {d}")
    w("")
    w("3. 핀 판정")
    idx = net_of(k_nets)
    for pin in sorted(pins, key=v.pin_key):
        status, reasons = pins[pin]
        key = idx.get(pin)
        netname = "+".join(k_nets[key]["names"]) if key and k_nets[key]["names"] else "(이름 없음)"
        w(f"  {pin[0]}.{pin[1]:<4} {status}  KiCad 네트={netname}")
        for r in reasons:
            w(f"           - {r}")
    w("")
    w("4. 불일치·확인 필요 모아보기")
    bad_parts = [r for r, (s, _) in parts.items() if s != MATCH]
    bad_pins = [p for p in sorted(pins, key=v.pin_key) if pins[p][0] != MATCH]
    w(f"  부품 {len(bad_parts)}개: " + (", ".join(bad_parts) or "없음"))
    w(f"  핀 {len(bad_pins)}개: " + (fmt_pins(bad_pins) if bad_pins else "없음"))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# kicad-cli cross-check (optional; prints to the screen only)
# --------------------------------------------------------------------------
def kicad_cli_cross_check():
    exe = shutil.which("kicad-cli")
    if not exe:
        print("kicad-cli 없음: 교차 확인을 하지 않음(설치하지 않음). 의존 항목은 확인 필요로 남음")
        return 0
    ver = subprocess.run([exe, "version"], capture_output=True, text=True).stdout.strip()
    print(f"kicad-cli {ver}")
    if not ver.split(".")[0].isdigit() or int(ver.split(".")[0]) < 10:
        print("KiCad 10 미만: 교차 확인을 하지 않음")
        return 0
    v = load_verify()
    mine, flagged = kicad_nets(read_kicad(KICAD_SCH.read_text(encoding="utf-8")), v)
    with tempfile.TemporaryDirectory() as tmp:
        net_file = Path(tmp) / "out.net"
        work = Path(tmp) / KICAD_SCH.name  # work on a copy: kicad-cli writes .kicad_prl next to the input
        shutil.copyfile(KICAD_SCH, work)
        r = subprocess.run(
            [exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_file), str(work)],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0 or not net_file.exists():
            print("kicad-cli 넷리스트 내보내기 실패:", (r.stderr or r.stdout).strip())
            return 1
        tree = parse_sexp(net_file.read_text(encoding="utf-8"))
    theirs = {}
    for net in kids(kid(tree, "nets"), "net"):
        members = frozenset((kid(n, "ref")[1], kid(n, "pin")[1]) for n in kids(net, "node"))
        if members:
            theirs[members] = kid(net, "name")[1]
    my_sets = {frozenset(n["pins"]): n for n in mine.values() if n["pins"]}
    only_mine = sorted(my_sets.keys() - theirs.keys(), key=lambda s: sorted(s))
    only_theirs = sorted(theirs.keys() - my_sets.keys(), key=lambda s: sorted(s))
    print(
        f"스크립트 네트 {len(my_sets)}개, kicad-cli 네트 {len(theirs)}개, "
        f"핀 집합이 같은 네트 {len(my_sets.keys() & theirs.keys())}개"
    )
    for s in only_mine:
        print("  스크립트에만 있음:", fmt_pins(s))
    for s in only_theirs:
        print("  kicad-cli에만 있음:", fmt_pins(s))
    flagged_pins = {p for k in flagged for p in mine[k]["pins"]}
    ok = not only_mine and not only_theirs
    print(
        f"확인 필요 대상 핀 {len(flagged_pins)}개: kicad-cli와 "
        + ("모두 같은 네트" if ok else "다른 네트가 있음(위 목록 참고)")
    )
    return 0 if ok else 1


# --------------------------------------------------------------------------
# Self test
# --------------------------------------------------------------------------
LIB = """
  (symbol "L:R" (symbol "R_1_1"
    (pin passive line (at -5.08 0 0) (length 2) (name "1") (number "1"))
    (pin passive line (at 5.08 0 180) (length 2) (name "2") (number "2"))))
  (symbol "L:GND" (power global) (symbol "GND_0_0"
    (pin power_in line (at 0 0 0) (length 0) (hide yes) (name "GND") (number ""))))"""


def _res(ref, value, x, y, rot=0, fp="fp:R0603"):
    return (
        f'(symbol (lib_id "L:R") (at {x} {y} {rot}) (unit 1) (body_style 1) '
        f'(property "Reference" "{ref}") (property "Value" "{value}") (property "Footprint" "{fp}"))'
    )


def _sheet(extra=""):
    return (
        f"(kicad_sch (version 1) (lib_symbols {LIB}) "
        + _res("R1", "1k", 10, 10)
        + _res("R2", "2k", 30, 10)
        + '(symbol (lib_id "L:GND") (at 4.92 12 0) (unit 1) (body_style 1) '
        '(property "Reference" "#PWR01") (property "Value" "GND")) '
        "(wire (pts (xy 15.08 10) (xy 24.92 10))) (wire (pts (xy 4.92 10) (xy 4.92 12))) "
        f'(label "N1" (at 20 10 0)) {extra})'
    )


def self_test():
    v = load_verify()
    t = parse_sexp('(a "b \\"c\\"" (d 1.5) e)')
    assert t == ["a", 'b "c"', ["d", "1.5"], "e"], t
    assert flag(["x", "hide", ["y", "yes"], ["z", "no"]], "hide")
    assert flag(["x", ["y", "yes"]], "y") and not flag(["x", ["z", "no"]], "z")
    for bad in ("(a", "a)", "(a) (b)"):
        try:
            parse_sexp(bad)
        except SexpError:
            continue
        raise AssertionError(bad)
    # transform of a pin at lib (2.54, 1.27)
    px, py, ax, ay = iu(2.54), iu(1.27), 1000000, 2000000
    for (rot, mir), want in {
        (0, None): (ax + px, ay - py),
        (90, None): (ax - py, ay - px),
        (180, None): (ax - px, ay + py),
        (270, None): (ax + py, ay + px),
        (0, "x"): (ax + px, ay + py),
        (0, "y"): (ax - px, ay - py),
        (90, "x"): (ax + py, ay - px),
    }.items():
        assert transform(px, py, rot, mir, ax, ay) == want, (rot, mir)
    sym = ["symbol", ["property", "Value", "${V}"], ["property", "V", "10k"]]
    assert resolve_text(sym, "${V}") == "10k" and resolve_text(sym, "${X}") == "${X}"
    # synthetic sheet: R1.1 -- GND power symbol, R1.2 -- R2.1 with label N1
    model = read_kicad(_sheet())
    assert sorted(model["parts"]) == ["R1", "R2"] and model["power"] == [("GND", (49200, 120000))]
    nets, flagged = kicad_nets(model, v)
    assert not flagged
    by_pins = {tuple(n["pins"]): n["names"] for n in nets.values()}
    assert by_pins[(("R1", "1"),)] == ["GND"], by_pins
    assert by_pins[(("R1", "2"), ("R2", "1"))] == ["N1"], by_pins
    a_comp = {
        "R1": {"value": "1k", "lib": "", "pins": {"1": "1", "2": "2"}},
        "R2": {"value": "2k", "lib": "", "pins": {"1": "1", "2": "2"}},
    }
    a_nets = {
        "GND": {"pins": [("R1", "1")], "names": ["GND"], "no_erc": []},
        "N1": {"pins": [("R1", "2"), ("R2", "1")], "names": ["N1"], "no_erc": []},
        "N$R2.2": {"pins": [("R2", "2")], "names": [], "no_erc": []},
    }
    cpl = {"R1": "R0603", "R2": "R0603"}
    parts, pins, ep, epn = compare((a_comp, a_nets), (model["parts"], nets), cpl, flagged)
    assert all(s == MATCH for s, _ in parts.values()) and all(s == MATCH for s, _ in pins.values())
    assert not ep and not epn
    # wrong net name on the Altium side
    bad = dict(a_nets, N1={"pins": [("R1", "2"), ("R2", "1")], "names": ["N2"], "no_erc": []})
    _, pins2, _, _ = compare((a_comp, bad), (model["parts"], nets), cpl, flagged)
    assert pins2[("R1", "2")][0] == MISMATCH and pins2[("R1", "1")][0] == MATCH
    # wrong pin set (R2.1 left out on the Altium side)
    short = dict(a_nets, N1={"pins": [("R1", "2")], "names": ["N1"], "no_erc": []})
    _, pins2b, _, _ = compare((a_comp, short), (model["parts"], nets), cpl, flagged)
    assert pins2b[("R2", "1")][0] == MISMATCH
    # missing pin on the KiCad side
    m2 = read_kicad(_sheet())
    del m2["parts"]["R2"]["pins"]["2"]
    p3, pins3, _, _ = compare((a_comp, a_nets), (m2["parts"], nets), cpl, flagged)
    assert pins3[("R2", "2")][0] == MISMATCH and p3["R2"][0] == MISMATCH
    # value / footprint difference and a KiCad-only part
    m3 = read_kicad(_sheet())
    m3["parts"]["R1"]["value"] = "9k"
    m3["parts"]["R2"]["footprint"] = "fp:R0805"
    m3["parts"]["R9"] = {"value": "", "lib_id": "", "footprint": "", "pins": {"1": "1"}}
    p4, _, ep4, epn4 = compare((a_comp, a_nets), (m3["parts"], nets), cpl, flagged)
    assert p4["R1"][0] == MISMATCH and p4["R2"][0] == MISMATCH
    assert ep4 == ["R9"] and epn4 == [("R9", "1")]
    # 확인 필요: R3 (rot 90) pin ends land in the middle of a vertical wire
    m5 = read_kicad(_sheet(_res("R3", "3k", 20, 30, 90) + "(wire (pts (xy 20 20) (xy 20 40)))"))
    assert m5["pins"][("R3", "1")] == (200000, 350800)
    assert m5["pins"][("R3", "2")] == (200000, 249200)
    n5, f5 = kicad_nets(m5, v)
    assert f5 and all("중간" in r for rs in f5.values() for r in rs)
    a5 = dict(a_comp, R3={"value": "3k", "lib": "", "pins": {"1": "1", "2": "2"}})
    a5n = dict(a_nets, **{"N$R3.1": {"pins": [("R3", "1"), ("R3", "2")], "names": [], "no_erc": []}})
    _, pins5, _, _ = compare((a5, a5n), (m5["parts"], n5), dict(cpl, R3="R0603"), f5)
    assert pins5[("R3", "1")][0] == TODO and pins5[("R1", "1")][0] == MATCH
    # the real files
    real = read_kicad(KICAD_SCH.read_text(encoding="utf-8"))
    assert len(real["parts"]) == 78, len(real["parts"])
    assert sum(len(p["pins"]) for p in real["parts"].values()) == 218
    a_c, _ = v.read_schematic()
    assert len(a_c) == 78 and sum(len(c["pins"]) for c in a_c.values()) == 218
    print("OK")
    return 0


def main(argv):
    for p in (KICAD_SCH, VERIFY):
        if not p.exists():
            print(f"입력 파일이 없음: {p}")
            return 2
    if argv == ["--self-test"]:
        return self_test()
    if argv == ["--kicad-cli"]:
        return kicad_cli_cross_check()
    if argv not in ([], ["--check"]):
        print(__doc__)
        return 2
    report = build_report()
    if argv == ["--check"]:
        if not REPORT.exists() or REPORT.read_text(encoding="utf-8") != report:
            print(f"{REPORT.name}이 다시 만든 결과와 다름. 인자 없이 다시 실행해 갱신하세요")
            return 1
        print("OK: 보고서가 다시 만든 결과와 같음")
        return 0
    REPORT.write_text(report, encoding="utf-8")
    print(f"wrote {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

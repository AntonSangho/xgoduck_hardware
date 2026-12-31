#!/usr/bin/env python3
"""Verify the published V1.1 expansion-board files against each other.

Usage (from the repository root):

    python3 -I PCBA/order/V1.1/verify_v1_1.py              write verify_report.txt
    python3 -I PCBA/order/V1.1/verify_v1_1.py --check      compare with the committed report
    python3 -I PCBA/order/V1.1/verify_v1_1.py --self-test  tests of the code
    python3 -I PCBA/order/V1.1/verify_v1_1.py --region X1 Y1 X2 Y2
                                                           what is inside a rectangle (mm)

Reads (never writes) the Gerber and drill files, the CPL, the SchDoc and the
STEP model under PCBA/.  The only file written is verify_report.txt next to
this script.  Standard library only; the output is deterministic.

Scope of the copper check: it follows copper in the four Gerber layers and
through plated holes.  It is not a clearance (DRC) check.
"""

import bisect
import csv
import hashlib
import math
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC_GERBER = ROOT / "PCBA/ProductionDocuments/GeberFile"
SRC_SCH = ROOT / "PCBA/ArduinoUnoQV1.1.SchDoc"
SRC_CPL = ROOT / "PCBA/CoordinatePoint/Pick Place for ArduinoUnoQV1.1.csv"
ORDER_CPL = HERE / "ArduinoUnoQV1.1_CPL.csv"
SRC_STEP = ROOT / "PCBA/Step/ArduinoUnoQV1.1.step"
REPORT = HERE / "verify_report.txt"
PREFIX = "ArduinoUnoQV1.1"

UNIT = 10000  # internal unit: 1e-4 mm (= the Gerber 4.4 integer)


class ParseError(Exception):
    pass


# --------------------------------------------------------------------------
# RS-274X
# --------------------------------------------------------------------------
def arc_points(x0, y0, x1, y1, cx, cy, clockwise, chord_error=5.0):
    """Points after (x0, y0) along a G75 multi-quadrant arc (units 1e-4 mm)."""
    r0 = math.hypot(x0 - cx, y0 - cy)
    r1 = math.hypot(x1 - cx, y1 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    sweep = (a0 - a1) if clockwise else (a1 - a0)
    sweep %= 2 * math.pi
    if x0 == x1 and y0 == y1:
        sweep = 2 * math.pi  # G75: identical end points mean a full circle
    r = max(r0, r1)
    if r <= chord_error:
        return [(x1, y1)]
    step = 2 * math.acos(1 - chord_error / r)
    n = max(1, int(math.ceil(sweep / step)))
    sign = -1 if clockwise else 1
    pts = []
    for i in range(1, n):
        t = i / n
        a = a0 + sign * sweep * t
        rr = r0 + (r1 - r0) * t
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    pts.append((x1, y1))
    return pts


def parse_gerber(text):
    """Return the image as an ordered list of objects.

    ('flash', dark, shape, x, y, dims)   shape C: (d,), R/O: (w, h)
    ('draw', dark, width, [(x, y), ...])
    ('region', dark, [contour, ...])     contour: [(x, y), ...]

    Unknown commands raise ParseError; nothing is skipped silently.
    """
    objects = []
    apertures = {}
    cur = None
    x = y = 0
    dark = True
    interp = 1
    multi = False
    fmt = mm = False
    region = None
    contour = None
    path = None
    ended = False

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
                if cmd == "FSLAX44Y44":
                    fmt = True
                elif cmd == "MOMM":
                    mm = True
                elif cmd == "LPD":
                    dark = True
                elif cmd == "LPC":
                    dark = False
                else:
                    m = re.fullmatch(r"ADD(\d+)([CRO]),([\d.]+)(?:X([\d.]+))?", cmd)
                    if not m:
                        raise ParseError(f"unknown extended command %{cmd}%")
                    code, shape, a, b = m.groups()
                    a = round(float(a) * UNIT)
                    if shape == "C":
                        if b is not None:
                            raise ParseError(f"aperture with hole: {cmd}")
                        dims = (a,)
                    else:
                        if b is None:
                            raise ParseError(f"bad aperture: {cmd}")
                        dims = (a, round(float(b) * UNIT))
                    apertures[int(code)] = (shape, dims)
            continue
        word = word.strip()
        if not word:
            continue
        if ended:
            raise ParseError("data after M02")
        if word.startswith("G04"):
            continue
        if word == "M02":
            end_path()
            ended = True
            continue
        m = re.fullmatch(
            r"(?:G(\d+))?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?"
            r"(?:I([+-]?\d+))?(?:J([+-]?\d+))?(?:D(\d+))?",
            word,
        )
        if not m:
            raise ParseError(f"unknown command {word}*")
        g, sx, sy, si, sj, d = m.groups()
        if g is not None:
            g = int(g)
            if g in (1, 2, 3):
                interp = g
            elif g == 36:
                end_path()
                region, contour = [], None
            elif g == 37:
                if region is None:
                    raise ParseError("G37 without G36")
                end_contour()
                objects.append(("region", dark, region))
                region = None
            elif g == 75:
                multi = True
            elif g == 71:
                mm = True
            else:
                raise ParseError(f"unknown G code G{g}")
        if d is None:
            if sx or sy or si or sj:
                raise ParseError(f"coordinates without operation: {word}*")
            continue
        d = int(d)
        if d >= 10:
            if sx or sy:
                raise ParseError(f"aperture select with coordinates: {word}*")
            end_path()
            cur = d
            continue
        if not (fmt and mm):
            raise ParseError("format/unit not declared before first operation")
        nx = x if sx is None else int(sx)
        ny = y if sy is None else int(sy)
        if d == 2:
            if region is not None:
                end_contour()
            end_path()
        elif d == 1:
            if interp == 1:
                pts = [(nx, ny)]
            else:
                if not multi:
                    raise ParseError("arc without G75")
                pts = arc_points(x, y, nx, ny, x + int(si or 0), y + int(sj or 0), interp == 2)
            if region is not None:
                if contour is None:
                    contour = [(x, y)]
                contour.extend(pts)
            else:
                shape, dims = apertures[cur]
                if shape != "C":
                    raise ParseError("draw with a non-circular aperture")
                if path is None:
                    path = ("draw", dark, dims[0], [(x, y)])
                path[3].extend(pts)
        elif d == 3:
            if region is not None:
                raise ParseError("flash inside region")
            end_path()
            shape, dims = apertures[cur]
            objects.append(("flash", dark, shape, nx, ny, dims))
        else:
            raise ParseError(f"unknown operation D{d:02d}")
        x, y = nx, ny
    if not ended:
        raise ParseError("missing M02")
    return objects


def load_gerber(ext):
    return parse_gerber((SRC_GERBER / f"{PREFIX}.{ext}").read_text(encoding="latin-1"))


# --------------------------------------------------------------------------
# Excellon
# --------------------------------------------------------------------------
def parse_excellon(text):
    """Return [(diameter, (x0, y0), (x1, y1))]; a round hole has equal points."""
    tools = {}
    holes = []
    header = True
    fmt_ok = metric = False
    tool = None
    x = y = 0
    route_start = None
    down = False

    def coord(s):
        sign = -1 if s.startswith("-") else 1
        digits = s.lstrip("+-")
        # METRIC,LZ with 4:2: leading zeros kept, trailing zeros may be omitted.
        return sign * int(digits.ljust(6, "0")) * (UNIT // 100)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            if line == ";FILE_FORMAT=4:2":
                fmt_ok = True
            continue
        if header:
            m = re.fullmatch(r"T(\d+)F\d+S\d+C([\d.]+)", line)
            if m:
                tools[int(m.group(1))] = round(float(m.group(2)) * UNIT)
            elif line == "METRIC,LZ":
                metric = True
            elif line == "%":
                if not (fmt_ok and metric):
                    raise ParseError("expected METRIC,LZ and FILE_FORMAT=4:2")
                header = False
            elif line != "M48":
                raise ParseError(f"unknown drill header line {line}")
            continue
        if line in ("G90", "G05"):
            continue
        if line == "M30":
            break
        if line in ("M15",):
            down = True
            continue
        if line in ("M16", "M17"):
            down = False
            continue
        m = re.fullmatch(r"T(\d+)", line)
        if m:
            tool = int(m.group(1))
            continue
        m = re.fullmatch(r"(G00|G01)?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?", line)
        if not m or not (m.group(2) or m.group(3)):
            raise ParseError(f"unknown drill line {line}")
        mode, sx, sy = m.groups()
        if sx:
            x = coord(sx)
        if sy:
            y = coord(sy)
        if mode == "G00":
            route_start = (x, y)
        elif mode == "G01":
            if not down or route_start is None:
                raise ParseError("G01 route without plunge")
            holes.append((tools[tool], route_start, (x, y)))
            route_start = (x, y)
        else:
            holes.append((tools[tool], (x, y), (x, y)))
    return holes


def load_drills():
    out = []
    for name in (f"{PREFIX}-RoundHoles-Plated.TXT", f"{PREFIX}-SlotHoles-Plated.TXT"):
        out += parse_excellon((SRC_GERBER / name).read_text(encoding="latin-1"))
    return out


def parse_drr(text):
    """Return {(diameter, 'Round'|'Slot'): count} and the stated total."""
    counts = {}
    for m in re.finditer(r"^T\d+\s+([\d.]+)mm .*?(Round|Slot)\s+(\d+)\s+PTH", text, re.M):
        key = (round(float(m.group(1)) * UNIT), m.group(2))
        counts[key] = counts.get(key, 0) + int(m.group(3))
    total = int(re.search(r"^Totals\s+(\d+)", text, re.M).group(1))
    return counts, total


# --------------------------------------------------------------------------
# Altium SchDoc (OLE compound file)
# --------------------------------------------------------------------------
def ole_stream(data, wanted):
    if data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ParseError("not an OLE compound file")
    ssize = 1 << struct.unpack_from("<H", data, 30)[0]
    nfat, dirstart = struct.unpack_from("<II", data, 44)
    cutoff, _, _, difat, ndifat = struct.unpack_from("<IIIII", data, 56)

    def sector(n):
        return data[(n + 1) * ssize : (n + 2) * ssize]

    per = ssize // 4
    fat_sectors = list(struct.unpack_from("<109I", data, 76))
    for _ in range(ndifat):
        v = struct.unpack(f"<{per}I", sector(difat))
        fat_sectors += v[:-1]
        difat = v[-1]
    fat = []
    for s in fat_sectors[:nfat]:
        fat += struct.unpack(f"<{per}I", sector(s))

    def chain(s):
        out = []
        while s < 0xFFFFFFFA:
            out.append(sector(s))
            s = fat[s]
            if len(out) > len(fat):
                raise ParseError("FAT loop")
        return b"".join(out)

    directory = chain(dirstart)
    for i in range(0, len(directory), 128):
        e = directory[i : i + 128]
        nlen = struct.unpack_from("<H", e, 64)[0]
        name = e[: max(nlen - 2, 0)].decode("utf-16le")
        if name == wanted:
            start, size = struct.unpack_from("<IQ", e, 116)
            if size < cutoff:
                raise ParseError("mini stream not supported")
            return chain(start)[:size]
    raise ParseError(f"stream {wanted} not found")


def sch_record(raw):
    fields = {}
    utf8 = {}
    for part in raw.rstrip(b"\0").split(b"|"):
        key, sep, value = part.partition(b"=")
        if not sep:
            continue
        key = key.decode("latin-1")
        if key.startswith("%UTF8%"):
            utf8[key[6:]] = value.decode("utf-8", "replace")
        else:
            fields[key] = value.decode("gbk", "replace")
    fields.update(utf8)
    return fields


def read_schdoc_records(path=SRC_SCH):
    stream = ole_stream(path.read_bytes(), "FileHeader")
    records = []
    i = 0
    while i < len(stream):
        head = struct.unpack_from("<I", stream, i)[0]
        if head >> 24:
            raise ParseError("binary schematic record not supported")
        records.append(sch_record(stream[i + 4 : i + 4 + head]))
        i += 4 + head
    weight = int(records[0]["Weight"])
    if weight != len(records) - 1:
        raise ParseError(f"record count {len(records) - 1} != Weight {weight}")
    return records[1:]


# --------------------------------------------------------------------------
# CPL
# --------------------------------------------------------------------------
def read_source_cpl():
    lines = SRC_CPL.read_bytes().decode("gbk").splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith('"Designator"'))
    out = {}
    for r in csv.DictReader(lines[start:]):
        out[r["Designator"]] = {
            "x": round(float(r["Center-X(mm)"]) * UNIT),
            "y": round(float(r["Center-Y(mm)"]) * UNIT),
            "side": "Top" if r["Layer"] == "TopLayer" else "Bottom",
            "rot": int(float(r["Rotation"])) % 360,
            "footprint": r["Footprint"],
        }
    return out


def read_order_cpl():
    out = {}
    with ORDER_CPL.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out[r["Designator"]] = {
                "x": round(float(r["Mid X"]) * UNIT),
                "y": round(float(r["Mid Y"]) * UNIT),
                "side": r["Layer"],
                "rot": int(float(r["Rotation"])) % 360,
            }
    return out


# --------------------------------------------------------------------------
# Schematic netlist
# --------------------------------------------------------------------------
def _sch_xy(p, x="Location.X", y="Location.Y"):
    """Schematic coordinate in 1/100000 of a sheet unit."""
    return tuple(
        int(p.get(k, 0)) * 100000 + int(p.get(k + "_Frac", 0)) for k in (x, y)
    )


def _on_segment(pt, a, b):
    (px, py), (ax, ay), (bx, by) = pt, a, b
    if (bx - ax) * (py - ay) != (by - ay) * (px - ax):
        return False
    return min(ax, bx) <= px <= max(ax, bx) and min(ay, by) <= py <= max(ay, by)


class UnionFind:
    def __init__(self, n=0):
        self.p = list(range(n))

    def add(self):
        self.p.append(len(self.p))
        return len(self.p) - 1

    def find(self, i):
        p = self.p
        while p[i] != i:
            p[i] = p[p[i]]
            i = p[i]
        return i

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def natural_key(s):
    return [(0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", s) if p]


def pin_key(pin):
    return natural_key(pin[0]), natural_key(pin[1])


def connect_schematic(pins, wires, junctions, names, no_erc):
    """Netlist from schematic geometry.

    pins:      {(ref, number): point}       the electrical end of each pin
    wires:     [[point, ...], ...]
    junctions: [point, ...]
    names:     [(name, point), ...]          power ports and net labels
    no_erc:    [point, ...]

    A point lying on a wire is connected to it.  Wires that only cross are not
    connected unless a junction (or a wire end) sits on the crossing.
    """
    uf = UnionFind()
    segments = []
    wire_ids = []
    for w in wires:
        wid = uf.add()
        wire_ids.append(wid)
        for a, b in zip(w, w[1:]):
            segments.append((a, b, wid))

    def touching(pt):
        return [wid for a, b, wid in segments if _on_segment(pt, a, b)]

    for i, w in enumerate(wires):  # a wire end on another wire (T joint)
        for end in (w[0], w[-1]):
            for wid in touching(end):
                uf.union(wire_ids[i], wid)
    for j in junctions:
        hits = touching(j)
        for wid in hits[1:]:
            uf.union(hits[0], wid)

    at_point = {}

    def node_at(pt):
        node = uf.add()
        if pt in at_point:
            uf.union(node, at_point[pt])
        else:
            at_point[pt] = node
        for wid in touching(pt):
            uf.union(node, wid)
        return node

    pin_nodes = {pin: node_at(pt) for pin, pt in sorted(pins.items(), key=lambda kv: pin_key(kv[0]))}
    by_name = {}
    name_nodes = []
    for name, pt in names:
        node = node_at(pt)
        name_nodes.append((name, node))
        if name in by_name:
            uf.union(node, by_name[name])
        else:
            by_name[name] = node

    groups = {}
    for pin, node in pin_nodes.items():
        groups.setdefault(uf.find(node), ([], set()))[0].append(pin)
    for name, node in name_nodes:
        groups.setdefault(uf.find(node), ([], set()))[1].add(name)
    erc_points = set(no_erc)
    nets = {}
    for members, netnames in groups.values():
        members.sort(key=pin_key)
        if netnames:
            key = "+".join(sorted(netnames))
        elif members:
            key = f"N${members[0][0]}.{members[0][1]}"
        else:
            continue
        nets[key] = {
            "pins": members,
            "names": sorted(netnames),
            "no_erc": [p for p in members if pins[p] in erc_points],
        }
    return nets


def read_schematic():
    """Return (components, nets).  components: {ref: {...}}"""
    records = read_schdoc_records()
    designators, params = {}, {}
    for p in records:
        owner = int(p.get("OwnerIndex", 0))
        if p.get("RECORD") == "34":
            designators[owner] = p["Text"]
        elif p.get("RECORD") == "41" and "Name" in p:
            params.setdefault(owner, {})[p["Name"]] = p.get("Text", "")
    components = {}
    pins, wires, junctions, names, no_erc = {}, [], [], [], []
    for index, p in enumerate(records):
        kind = p.get("RECORD")
        if kind == "1":
            ref = designators[index]
            prm = params.get(index, {})
            value = prm.get("Comment", "")
            if value.startswith("="):
                value = prm.get(value[1:], value)
            if ref in components:
                raise ParseError(f"duplicate designator {ref}")
            components[ref] = {"value": value, "lib": p.get("LibReference", ""), "pins": {}}
        elif kind == "2":
            owner = int(p["OwnerIndex"])
            ref = designators[owner]
            comp = records[owner]
            if p.get("OwnerPartDisplayMode", "0") != comp.get("DisplayMode", "0"):
                continue
            x, y = _sch_xy(p)
            length = int(p.get("PinLength", 0)) * 100000 + int(p.get("PinLength_Frac", 0))
            dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(p.get("PinConglomerate", 0)) & 3]
            key = (ref, p["Designator"])
            if key in pins:
                raise ParseError(f"duplicate pin {key}")
            pins[key] = (x + dx * length, y + dy * length)
            components[ref]["pins"][p["Designator"]] = p.get("Name", "")
        elif kind == "27":
            n = int(p["LocationCount"])
            wires.append([_sch_xy(p, f"X{i}", f"Y{i}") for i in range(1, n + 1)])
        elif kind == "29":
            junctions.append(_sch_xy(p))
        elif kind in ("17", "25"):
            names.append((p["Text"], _sch_xy(p)))
        elif kind == "22":
            no_erc.append(_sch_xy(p))
        elif kind in ("15", "16", "18", "26", "30", "32", "33", "37"):
            raise ParseError(f"schematic feature not supported: record {kind}")
    return components, connect_schematic(pins, wires, junctions, names, no_erc)


# --------------------------------------------------------------------------
# Rasterisation.  A raster is {row: [(a, b), ...]} of half-open cell ranges;
# cell i of a row covers the point ((i + 0.5) * g, (row + 0.5) * g).
# --------------------------------------------------------------------------
def _add_span(spans, j, xl, xr, g):
    a = math.ceil((xl - g / 2) / g)
    b = math.floor((xr - g / 2) / g) + 1
    if b > a:
        spans.setdefault(j, []).append((a, b))


def _rows(ylo, yhi, g):
    return range(math.ceil((ylo - g / 2) / g), math.floor((yhi - g / 2) / g) + 1)


def span_rect(spans, x0, y0, x1, y1, g):
    for j in _rows(y0, y1, g):
        _add_span(spans, j, x0, x1, g)


def span_capsule(spans, p0, p1, r, g):
    """All points within r of the segment p0-p1 (a disk if p0 == p1)."""
    (x0, y0), (x1, y1) = p0, p1
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    quad = []
    if length:
        nx, ny = -dy / length * r, dx / length * r
        quad = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    for j in _rows(min(y0, y1) - r, max(y0, y1) + r, g):
        y = j * g + g / 2
        lo, hi = math.inf, -math.inf
        for cx, cy in (p0, p1):
            h = r * r - (y - cy) ** 2
            if h >= 0:
                h = math.sqrt(h)
                lo, hi = min(lo, cx - h), max(hi, cx + h)
        for (ax, ay), (bx, by) in zip(quad, quad[1:] + quad[:1]):
            if ay != by and min(ay, by) <= y <= max(ay, by):
                x = ax + (y - ay) * (bx - ax) / (by - ay)
                lo, hi = min(lo, x), max(hi, x)
        if hi >= lo:
            _add_span(spans, j, lo, hi, g)


def span_polygon(spans, pts, g):
    """Even-odd fill of one contour."""
    crossings = {}
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if ay == by:
            continue
        if ay > by:
            ax, ay, bx, by = bx, by, ax, ay
        for j in range(math.ceil((ay - g / 2) / g), math.ceil((by - g / 2) / g)):
            y = j * g + g / 2
            crossings.setdefault(j, []).append(ax + (y - ay) * (bx - ax) / (by - ay))
    for j, xs in crossings.items():
        xs.sort()
        for xl, xr in zip(xs[::2], xs[1::2]):
            _add_span(spans, j, xl, xr, g)


def span_object(spans, obj, g):
    if obj[0] == "flash":
        _, _, shape, x, y, dims = obj
        if shape == "C":
            span_capsule(spans, (x, y), (x, y), dims[0] / 2, g)
        elif shape == "R":
            w, h = dims
            span_rect(spans, x - w / 2, y - h / 2, x + w / 2, y + h / 2, g)
        else:
            w, h = dims
            r = min(w, h) / 2
            ex, ey = max(w / 2 - r, 0), max(h / 2 - r, 0)
            span_capsule(spans, (x - ex, y - ey), (x + ex, y + ey), r, g)
    elif obj[0] == "draw":
        _, _, width, pts = obj
        for a, b in zip(pts, pts[1:]):
            span_capsule(spans, a, b, width / 2, g)
    else:
        for contour in obj[2]:
            span_polygon(spans, contour, g)


def merge_spans(spans):
    spans.sort()
    out = [spans[0]]
    for a, b in spans[1:]:
        la, lb = out[-1]
        if a <= lb:
            if b > lb:
                out[-1] = (la, b)
        else:
            out.append((a, b))
    return out


def subtract_spans(spans, cut):
    out = []
    k = 0
    for a, b in spans:
        while k < len(cut) and cut[k][1] <= a:
            k += 1
        i = k
        while i < len(cut) and cut[i][0] < b:
            ca, cb = cut[i]
            if ca > a:
                out.append((a, ca))
            a = max(a, cb)
            i += 1
        if a < b:
            out.append((a, b))
    return out


def raster_apply(raster, spans, dark):
    for j, s in spans.items():
        s = merge_spans(s)
        have = raster.get(j)
        if dark:
            raster[j] = merge_spans(have + s) if have else s
        elif have:
            left = subtract_spans(have, s)
            if left:
                raster[j] = left
            else:
                del raster[j]


def rasterise(objects, g):
    """Compose the image in file order, honouring LPD/LPC polarity."""
    raster = {}
    pending = {}
    polarity = True
    for obj in objects:
        if obj[1] != polarity:
            raster_apply(raster, pending, polarity)
            pending, polarity = {}, obj[1]
        span_object(pending, obj, g)
    raster_apply(raster, pending, polarity)
    return raster


def object_bbox(obj):
    if obj[0] == "flash":
        _, _, shape, x, y, dims = obj
        w, h = dims if shape != "C" else (dims[0], dims[0])
        return x - w / 2, y - h / 2, x + w / 2, y + h / 2
    if obj[0] == "draw":
        _, _, width, pts = obj
        r = width / 2
    else:
        pts, r = [p for c in obj[2] for p in c], 0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r


# --------------------------------------------------------------------------
# Footprints.  The V1.1 PcbDoc and footprint libraries are not published, so
# these pad tables were written down from what the Gerbers show (and, where
# said, from a datasheet).  Local frame, mm:  (pin, x, y, width, height) at
# rotation 0.  World = CPL centre + R(rotation) * p; bottom parts mirror x
# first.  Because the tables come from the same Gerbers, a single-instance
# footprint's position is only an independent check where the pad group is
# symmetric about the CPL centre.
# --------------------------------------------------------------------------
def _two(dx, w, h):
    return [("1", -dx, 0, w, h), ("2", dx, 0, w, h)]


def _row(pins, xs, y, w, h):
    return [(str(p), x, y, w, h) for p, x in zip(pins, xs)]


FOOTPRINTS = {
    "C0603": _two(0.7, 1.003, 1.103),
    "C0805": _two(1.0, 1.512, 1.452),
    "R0603": _two(0.85, 1.203, 1.303),
    "R1206": _two(1.479, 1.309, 1.803),
    "F2920": _two(3.3, 2.203, 5.503),
    "IND-SMD_L7.8-W7.0-A": _two(2.7, 3.703, 7.203),
    "CAP-SMD_BD6.3-L6.6-W6.6-LS7.4-FD": _two(2.67, 3.703, 1.403),
    "D_SOD_523": _two(0.79, 1.003, 1.163),
    "SMB_L4.3-W3.6-LS5.4-R-RD": _two(2.38, 2.163, 3.143),
    "TsetPoint": [("0", 0, 0, 1.727, 1.727)],
    "SOT_23_5": _row((1, 2, 3), (0.95, 0, -0.95), 1.2, 0.703, 1.203)
    + _row((4, 5), (-0.95, 0.95), -1.2, 0.703, 1.203),
    "SOT-23-3": [
        ("1", -1.101, 0.95, 1.139, 0.634),
        ("2", -1.101, -0.95, 1.139, 0.634),
        ("3", 1.101, 0, 1.139, 0.634),
    ],
    "SOT-89-3_L4.5-W2.5-P1.50-LS4.2-BR": [
        ("1", -1.356, 1.5, 1.778, 0.875),
        ("2", 0.545, 0, 5.477, 2.001),
        ("3", -1.356, -1.5, 1.778, 0.875),
    ],
    "SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL": _row(
        (1, 2, 3, 4), (1.905, 0.635, -0.635, -1.905), 2.6, 0.69, 1.902
    )
    + _row((5, 6, 7, 8), (-1.905, -0.635, 0.635, 1.905), -2.6, 0.69, 1.902),
    "SOT-23-8_L2.9-W1.6-P0.65-LS2.8-BL": _row(
        (1, 2, 3, 4), (0.975, 0.325, -0.325, -0.975), 1.26, 0.653, 1.103
    )
    + _row((5, 6, 7, 8), (-0.975, -0.325, 0.325, 0.975), -1.26, 0.653, 1.103),
    "LGA-14_L3.0-W2.5-P0.50-TL": [
        (str(n), -1.262, y, 0.777, 0.382) for n, y in zip((1, 2, 3, 4), (0.75, 0.25, -0.25, -0.75))
    ]
    + _row((5, 6, 7), (-0.5, 0, 0.5), -1.012, 0.382, 0.777)
    + [(str(n), 1.262, y, 0.777, 0.382) for n, y in zip((8, 9, 10, 11), (-0.75, -0.25, 0.25, 0.75))]
    + _row((12, 13, 14), (0.5, 0, -0.5), 1.012, 0.382, 0.777),
    "QFN-9_L2.0-W1.5-P0.50-TL_TPS566238PRQFR": [
        ("1", 0.925, -0.413, 0.65, 0.35),
        ("2", 0.925, 0.087, 0.65, 0.35),
        ("3", 0.925, 0.587, 0.65, 0.35),
        ("4", 0.25, 0.538, 0.35, 1.1),
        ("5", -0.925, 0.587, 0.65, 0.35),
        ("6", -0.925, 0.087, 0.65, 0.35),
        ("7", -0.925, -0.413, 0.65, 0.35),
        ("8", -0.25, -0.212, 0.35, 1.4),
        ("9", 0.25, -0.587, 0.35, 0.65),
    ],
    "CONN-TH_2P-P2.50_ZX-XH2.54-2PWZ": [("1", -1.25, 0, 1.626, 1.603), ("2", 1.25, 0, 1.603, 1.603)],
    "CONN-SMD_B2B-PH-SM4-TB-LF-SN": [
        ("1", 1.002, 1.156, 1.203, 6.203),
        ("2", -0.998, 1.156, 1.203, 6.203),
        ("3", 3.35, -1.157, 2.003, 3.603),
        ("4", -3.35, -1.157, 2.003, 3.603),
    ],
    "CONN-TH_3P-P2.00_TE_292253-3": _row((1, 2, 3), (-2.0, 0, 2.0), 0, 1.727, 1.727),
    "DC-IN-TH_KH-DC-007B-2.1G": [
        ("2", -5.065, -1.7, 1.903, 2.703),
        ("2", 5.065, -1.7, 1.903, 2.703),
        ("2", -5.065, 3.1, 1.903, 2.703),
        ("2", 5.065, 3.1, 1.903, 2.703),
        ("3", 0, 2.5, 2.703, 1.503),
        ("4", 0, -3.1, 2.803, 2.803),
    ],
    "SW-TH_3P-P4.70_L11.1-W12.7": [
        ("1", -4.7, 0, 2.703, 3.203),
        ("2", 0, 0, 3.203, 3.203),
        ("3", 4.7, 0, 3.203, 3.203),
    ],
    "HDR-TH_6P-P2.54-V-M": _row(range(1, 7), [6.35 - 2.54 * i for i in range(6)], 0, 2.003, 2.003),
    "HDR-TH_8P-P2.54-V-M": _row(range(1, 9), [8.89 - 2.54 * i for i in range(8)], 0, 1.703, 1.703),
    "HDR-TH_10P-P2.54-V-M": _row(range(1, 11), [11.43 - 2.54 * i for i in range(10)], 0, 1.903, 1.903),
}

NONPOLAR = {
    "C0603", "C0805", "R0603", "R1206", "F2920", "IND-SMD_L7.8-W7.0-A",
}

# Basis of the pin -> pad assignment.  "weak" assignments are reported apart
# and are not counted as confirmed matches.
PIN_BASIS = {
    "D_SOD_523": "실크 삼각 표시(음극 방향)",
    "SMB_L4.3-W3.6-LS5.4-R-RD": "실크 음극 막대",
    "CAP-SMD_BD6.3-L6.6-W6.6-LS7.4-FD": "실크 + 표시, 회로도 심벌의 + 가 1번 쪽",
    "TsetPoint": "패드 1개",
    "SOT_23_5": "TI SN74LVC1G125/126 DBV 핀 배치, 3+2 패드 형상으로 방향이 정해짐",
    "SOT-23-3": "onsemi BC807 STYLE 6(1 B, 2 E, 3 C), 형상 + 실크 1번 점",
    "SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL": "AOS AOSP36326C 핀 배치 + 실크 1번 점",
    "SOT-23-8_L2.9-W1.6-P0.65-LS2.8-BL": "TI LM74502 DDF 핀 배치(SNOSDE5A) + 실크 1번 점",
    "LGA-14_L3.0-W2.5-P0.50-TL": "QST QMI8658A Rev A 그림 7 + 실크 1번 점",
    "QFN-9_L2.0-W1.5-P0.50-TL_TPS566238PRQFR": "TI TPS566238 그림 4-1(SLUSDQ7B) 패드 형상 + 실크 1번 점",
    "DC-IN-TH_KH-DC-007B-2.1G": "Kinghelm KH-DC-007B-2.1G 도면(PCB LAYOUT TOP VIEW)",
    "CONN-TH_2P-P2.50_ZX-XH2.54-2PWZ": "사각 1번 패드 + 실크 +",
    "CONN-TH_3P-P2.00_TE_292253-3": "사각 1번 패드",
    "SW-TH_3P-P4.70_L11.1-W12.7": "사각 1번 패드",
    "HDR-TH_6P-P2.54-V-M": "사각 1번 패드",
    "HDR-TH_8P-P2.54-V-M": "사각 1번 패드",
    "HDR-TH_10P-P2.54-V-M": "사각 1번 패드",
    "CONN-SMD_B2B-PH-SM4-TB-LF-SN": "약함: 실크 + 표시를 회로도 1번(5 V)에 대응. 커넥터 자체의 1번 위치는 미확인",
    "SOT-89-3_L4.5-W2.5-P1.50-LS4.2-BR": "약함: AMS1117 SOT-223 핀 번호를 적용(SOT-89 도면 미확인), 탭=2번",
}
WEAK_FOOTPRINTS = {"CONN-SMD_B2B-PH-SM4-TB-LF-SN", "SOT-89-3_L4.5-W2.5-P1.50-LS4.2-BR"}

# Rectangular pad opening marks pin 1 (checked by the script).
SQUARE_PIN1 = {
    "CONN-TH_2P-P2.50_ZX-XH2.54-2PWZ",
    "CONN-TH_3P-P2.00_TE_292253-3",
    "SW-TH_3P-P4.70_L11.1-W12.7",
    "HDR-TH_6P-P2.54-V-M",
    "HDR-TH_8P-P2.54-V-M",
    "HDR-TH_10P-P2.54-V-M",
}
THROUGH_HOLE = SQUARE_PIN1 | {"DC-IN-TH_KH-DC-007B-2.1G"}

# Silkscreen marks read by eye: ref -> (x, y, pin whose pad is nearest).
# The script checks that silkscreen exists there and that the pin agrees.
SILK_MARKS = {
    "U1": (41.300, 34.874, "1"),
    "U2": (29.413, 8.788, "1"),
    "U3": (33.518, 30.396, "1"),
    "Q1": (29.236, 19.228, "1"),
    "Q2": (47.346, 41.377, "1"),
    "D1": (10.452, 29.340, "2"),
    "D2": (10.224, 37.646, "2"),
    "D5": (10.249, 45.647, "2"),
    "C21": (16.850, 29.750, "1"),
    "C23": (16.850, 36.900, "1"),
    "C25": (16.850, 44.050, "1"),
    "CN1": (12.150, 5.800, "1"),
    "CN2": (20.000, 23.500, "1"),
}
# Triangles whose apex points at the cathode: ref -> centre of the triangle.
SILK_TRIANGLES = {"D3": (44.958, 23.416), "D4": (15.494, 24.458)}

TOL_POS = 0.10   # mm, pad centre
TOL_SIZE = 0.15  # mm, opening width/height against the table
GRIDS = (100, 80, 125)  # raster pitch in 1e-4 mm; the first one is reported


def mm(v):
    return v / UNIT


def fmt(x, y):
    return f"({x:.3f}, {y:.3f})"


def place(part, px, py):
    """Local footprint point (mm) -> board coordinates (mm)."""
    if part["side"] == "Bottom":
        px = -px
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[part["rot"] % 360]
    return mm(part["x"]) + c * px - s * py, mm(part["y"]) + s * px + c * py


def openings_of(objects):
    """Dark flashes and regions of a mask/paste layer as dicts."""
    out = []
    for obj in objects:
        if obj[0] == "draw" or not obj[1]:
            continue
        x0, y0, x1, y1 = object_bbox(obj)
        out.append(
            {
                "x": mm(x0 + x1) / 2,
                "y": mm(y0 + y1) / 2,
                "w": mm(x1 - x0),
                "h": mm(y1 - y0),
                "shape": obj[2] if obj[0] == "flash" else "G",
                "obj": obj,
            }
        )
    out.sort(key=lambda o: (round(o["y"], 4), round(o["x"], 4), o["w"], o["h"]))
    return out


def match_footprint(part, table, openings):
    """For every pad of the table, the opening that matches it (or None)."""
    swap = part["rot"] % 180 == 90
    found, used = [], set()
    for pin, px, py, w, h in table:
        x, y = place(part, px, py)
        if swap:
            w, h = h, w
        best = None
        for i, o in enumerate(openings):
            if i in used:
                continue
            err = math.hypot(o["x"] - x, o["y"] - y)
            if err <= TOL_POS and abs(o["w"] - w) <= TOL_SIZE and abs(o["h"] - h) <= TOL_SIZE:
                if best is None or err < best[0]:
                    best = (err, i)
        if best:
            used.add(best[1])
            found.append((pin, x, y, openings[best[1]], best[0]))
        else:
            found.append((pin, x, y, None, None))
    return found


def check_placement(part, table, openings_by_side):
    side = part["side"]
    other = "Bottom" if side == "Top" else "Top"
    pads = match_footprint(part, table, openings_by_side[side])
    n = sum(1 for p in pads if p[3] is not None)
    if n == len(table):
        verdict = "일치"
    else:
        mirrored = dict(part, side=other)
        if all(p[3] is not None for p in match_footprint(mirrored, table, openings_by_side[other])):
            verdict = "불일치(반대 면에 패드)"
        else:
            verdict = "불일치"
    return verdict, pads


def rotation_alternatives(part, table, openings_by_side):
    out = []
    for delta in (90, 180, 270):
        alt = dict(part, rot=(part["rot"] + delta) % 360)
        if all(p[3] is not None for p in match_footprint(alt, table, openings_by_side[part["side"]])):
            out.append(delta)
    return out


# --------------------------------------------------------------------------
# Copper connectivity
# --------------------------------------------------------------------------
def hole_spans(hole, g, grow=0.0):
    d, p0, p1 = hole
    spans = {}
    span_capsule(spans, p0, p1, d / 2 + grow, g)
    return spans


class Copper:
    """Connected components of the drilled copper layers, joined by holes."""

    def __init__(self, layers, holes, g):
        self.g = g
        self.layers = [dict(layer) for layer in layers]
        drilled = {}
        for hole in holes:
            for j, s in hole_spans(hole, g).items():
                drilled.setdefault(j, []).extend(s)
        for layer in self.layers:
            raster_apply(layer, {j: list(s) for j, s in drilled.items()}, False)
        self.uf = UnionFind()
        self.index = []  # per layer: {row: ([starts], [(a, b, id)])}
        for layer in self.layers:
            rows = {}
            prev_j, prev = None, []
            for j in sorted(layer):
                cur = [(a, b, self.uf.add()) for a, b in layer[j]]
                if prev_j == j - 1:
                    i = k = 0
                    while i < len(prev) and k < len(cur):
                        pa, pb, pid = prev[i]
                        ca, cb, cid = cur[k]
                        if pa < cb and ca < pb:
                            self.uf.union(pid, cid)
                        if pb < cb:
                            i += 1
                        else:
                            k += 1
                rows[j] = ([c[0] for c in cur], cur)
                prev_j, prev = j, cur
            self.index.append(rows)
        self.hole_nodes = []
        for hole in holes:
            node = self.uf.add()
            spans = hole_spans(hole, g, grow=2 * g)
            for layer in range(len(self.layers)):
                for hit in self.hits(layer, spans):
                    self.uf.union(node, hit)
            self.hole_nodes.append(node)

    def hits(self, layer, spans):
        rows = self.index[layer]
        out = []
        for j, ss in spans.items():
            row = rows.get(j)
            if not row:
                continue
            starts, cur = row
            for a, b in ss:
                i = bisect.bisect_left(starts, b) - 1
                while i >= 0 and cur[i][1] > a:
                    out.append(cur[i][2])
                    i -= 1
        return out

    def roots(self, layer, spans):
        return sorted({self.uf.find(h) for h in self.hits(layer, spans)})

    def islands(self):
        """{root: {"layers": set, "cells": int, "bbox": [x0, y0, x1, y1] in cells}}"""
        out = {}
        for n, rows in enumerate(self.index):
            for j, (_, cur) in rows.items():
                for a, b, i in cur:
                    r = self.uf.find(i)
                    d = out.get(r)
                    if d is None:
                        d = out[r] = {"layers": set(), "cells": 0, "bbox": [a, j, b, j + 1]}
                    d["layers"].add(n)
                    d["cells"] += b - a
                    bb = d["bbox"]
                    bb[0], bb[1] = min(bb[0], a), min(bb[1], j)
                    bb[2], bb[3] = max(bb[2], b), max(bb[3], j + 1)
        return out


def pin_groups(pin_islands):
    """Pins that are electrically one, given the islands each pin touches."""
    pins = sorted(pin_islands, key=pin_key)
    uf = UnionFind(len(pins))
    first = {}
    for n, pin in enumerate(pins):
        for island in pin_islands[pin]:
            if island in first:
                uf.union(n, first[island])
            else:
                first[island] = n
    return {pin: uf.find(n) for n, pin in enumerate(pins)}


def compare_nets(nets, pin_islands):
    """Classify every schematic pin against the copper.

    nets: {name: [pin, ...]}   pin_islands: {pin: iterable of island ids}
    Returns (classes, opens, shorts).
    """
    group = pin_groups(pin_islands)
    net_of = {p: n for n, pins in nets.items() for p in pins}
    nets_in_group, pins_in = {}, {}
    for pin, net in net_of.items():
        if pin_islands.get(pin):
            nets_in_group.setdefault(group[pin], set()).add(net)
            pins_in.setdefault((group[pin], net), []).append(pin)
    classes, opens, shorts = {}, {}, {}
    for net, pins in nets.items():
        parts = sorted({group[p] for p in pins if pin_islands.get(p)})
        if len(parts) > 1:
            opens[net] = [sorted(pins_in[(g, net)], key=pin_key) for g in parts]
    for g, names in nets_in_group.items():
        if len(names) > 1:
            shorts[g] = {n: sorted(pins_in[(g, n)], key=pin_key) for n in sorted(names)}
    for pin, net in net_of.items():
        if not pin_islands.get(pin):
            classes[pin] = "확인 필요"
            continue
        g = group[pin]
        is_short = len(nets_in_group[g]) > 1
        is_open = net in opens
        alone = len(pins_in[(g, net)]) == 1
        if is_open and is_short and alone:
            classes[pin] = "불일치"
        elif is_open and is_short:
            classes[pin] = "단선+단락"
        elif is_short:
            classes[pin] = "단락"
        elif is_open:
            classes[pin] = "단선"
        else:
            classes[pin] = "일치"
    return classes, opens, shorts


def orient_nonpolar(pin_islands, nets, refs):
    """Swap pins 1/2 of non-polar parts where that removes conflicts.

    A non-polar part has no electrical pin 1, so only the unordered pair of
    nets is meaningful; a real open or short still shows afterwards.
    """
    net_of = {p: n for n, pins in nets.items() for p in pins}
    labels = {}
    for pin, islands in pin_islands.items():
        if pin[0] not in refs:  # anchored by a part whose pins are determined
            for i in islands:
                labels.setdefault(i, set()).add(net_of[pin])

    def score(islands, net):
        known = set()
        for i in islands:
            known |= labels.get(i, set())
        return 0 if not known else (1 if net in known else -1)

    waiting = sorted(refs, key=natural_key)
    while waiting:
        def gain(ref):
            a, b = (ref, "1"), (ref, "2")
            keep = score(pin_islands[a], net_of[a]) + score(pin_islands[b], net_of[b])
            swap = score(pin_islands[b], net_of[a]) + score(pin_islands[a], net_of[b])
            return swap - keep

        ref = max(waiting, key=lambda r: abs(gain(r)))  # most decisive first
        a, b = (ref, "1"), (ref, "2")
        if gain(ref) > 0:
            pin_islands[a], pin_islands[b] = pin_islands[b], pin_islands[a]
        for pin in (a, b):
            for i in pin_islands[pin]:
                labels.setdefault(i, set()).add(net_of[pin])
        waiting.remove(ref)
    return pin_islands


# --------------------------------------------------------------------------
# Outlines and STEP
# --------------------------------------------------------------------------
def outline_shapes(objects, tol=20):
    """Closed or open shapes drawn in a mechanical layer, with their bbox (mm)."""
    shapes = []
    draws = [o for o in objects if o[0] == "draw"]
    ends = []
    uf = UnionFind(len(draws))
    for i, d in enumerate(draws):
        for p in (d[3][0], d[3][-1]):
            for q, k in ends:
                if abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol:
                    uf.union(i, k)
            ends.append((p, i))
    chains = {}
    for i in range(len(draws)):
        chains.setdefault(uf.find(i), []).append(draws[i])
    for members in chains.values():
        points = [p for d in members for p in d[3]]
        tips = [p for d in members for p in (d[3][0], d[3][-1])]
        closed = all(
            sum(1 for q in tips if abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol) >= 2
            for p in tips
        )
        shapes.append((points, closed))
    for o in objects:
        if o[0] == "region":
            shapes += [(c, True) for c in o[2]]
        elif o[0] == "flash":
            x0, y0, x1, y1 = object_bbox(o)
            shapes.append(([(x0, y0), (x1, y1)], True))
    out = []
    for points, closed in shapes:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        out.append({"bbox": tuple(round(mm(v), 3) for v in (min(xs), min(ys), max(xs), max(ys))), "closed": closed})
    out.sort(key=lambda s: (s["bbox"], s["closed"]))
    return out


def same_shape(a, b, tol=0.02):
    return all(abs(p - q) <= tol for p, q in zip(a["bbox"], b["bbox"]))


def step_board_loops():
    """Horizontal face loops of the board solid: [(z, bbox)]."""
    text = SRC_STEP.read_text(encoding="latin-1")
    ents = {
        int(m.group(1)): (m.group(2), m.group(3))
        for m in re.finditer(r"#(\d+)\s*=\s*([A-Z0-9_]+)\s*\(((?:[^;']|'[^']*')*)\)\s*;", text)
    }

    def refs(s):
        return [int(x) for x in re.findall(r"#(\d+)", s)]

    def vertex(i):
        point = ents[refs(ents[i][1])[0]][1]
        return tuple(float(v) for v in re.search(r"\(([^()]*)\)", point).group(1).split(","))

    def loops(solid):
        shell = refs(ents[solid][1])[0]
        for face in refs(ents[shell][1]):
            for bound in refs(ents[face][1].split(")")[0]):
                pts = []
                for oe in refs(ents[refs(ents[bound][1])[0]][1]):
                    edge = refs(ents[refs(ents[oe][1])[-1]][1])
                    pts += [vertex(edge[0]), vertex(edge[1])]
                zs = {round(p[2], 4) for p in pts}
                if len(zs) == 1:
                    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                    yield zs.pop(), (round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3))

    for i in sorted(ents):
        if ents[i][0] == "MANIFOLD_SOLID_BREP":
            found = sorted(set(loops(i)))
            if any(b[2] - b[0] > 60 and b[3] - b[1] > 45 for _, b in found):
                return found
    raise ParseError("board solid not found in STEP")


# --------------------------------------------------------------------------
# Regions of interest and the tape area of upstream issue #19
# --------------------------------------------------------------------------
# Figure 1 of LuwuDynamics/xgoduck_hardware#19 (underside photo, 1984 x 1554 px,
# user-attachments/assets/e864e462-f8f3-4b21-b617-69f44d7e0976, read
# 2026-12-31).  Pixel positions were read by eye; the board positions come
# from the .GM outline layer.
PHOTO_REF = [
    ("고정 구멍 (15.240, 50.773)", (753.0, 1355.5), (15.240, 50.775)),
    ("고정 구멍 (66.040, 35.535)", (1858.0, 1018.0), (66.040, 35.535)),
    ("고정 구멍 (66.040, 7.595)", (1850.0, 411.0), (66.040, 7.595)),
    ("창 모서리 (30.601, 3.937)", (1074.0, 331.0), (30.601, 3.937)),
    ("창 모서리 (58.541, 20.701)", (1684.8, 691.8), (58.541, 20.701)),
]
PHOTO_TAPE = [
    (567, 768), (700, 740), (950, 715), (965, 750),
    (991, 1310), (975, 1318), (610, 1326), (594, 1305),
]


def solve3(m, v):
    a = [row[:] + [b] for row, b in zip(m, v)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(a[r][c]))
        a[c], a[p] = a[p], a[c]
        for r in range(3):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    return [a[i][3] / a[i][i] for i in range(3)]


def affine_fit(pairs):
    """Least-squares affine map pixel -> board mm."""
    rows = [(px, py, 1.0) for _, (px, py), _ in pairs]
    normal = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    coeff = []
    for axis in range(2):
        rhs = [sum(r[i] * pairs[n][2][axis] for n, r in enumerate(rows)) for i in range(3)]
        coeff.append(solve3(normal, rhs))
    return lambda px, py: tuple(c[0] * px + c[1] * py + c[2] for c in coeff)


def rect_polygon(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def clip_cells(raster, area):
    """Cells of raster that fall inside the area raster."""
    out = {}
    for j, ss in area.items():
        have = raster.get(j)
        if not have:
            continue
        for a, b in ss:
            for c, d in have:
                lo, hi = max(a, c), min(b, d)
                if lo < hi:
                    out.setdefault(j, []).append((lo, hi))
    return out


def cell_count(raster):
    return sum(b - a for ss in raster.values() for a, b in ss)


def rect_distance(raster, rect, g):
    """Smallest distance (mm) between covered cells and a rectangle."""
    x0, y0, x1, y1 = (v * UNIT for v in rect)
    best = math.inf
    for j, ss in raster.items():
        yl, yh = j * g, (j + 1) * g
        dy = max(y0 - yh, yl - y1, 0)
        if dy >= best:
            continue
        for a, b in ss:
            dx = max(x0 - b * g, a * g - x1, 0)
            d = math.hypot(dx, dy)
            if d < best:
                best = d
    return mm(best)


def segment_rect_distance(hole, rect):
    """Distance (mm) from a hole's edge to a rectangle (negative inside)."""
    d, p0, p1 = hole
    best = math.inf
    for t in range(101):
        x = mm(p0[0] + (p1[0] - p0[0]) * t / 100)
        y = mm(p0[1] + (p1[1] - p0[1]) * t / 100)
        dx = max(rect[0] - x, x - rect[2], 0)
        dy = max(rect[1] - y, y - rect[3], 0)
        best = min(best, math.hypot(dx, dy))
    return best - mm(d) / 2


def segment_distance(x, y, a, b):
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t = 0.0
    if dx or dy:
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def point_in_polygon(x, y, poly):
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


# --------------------------------------------------------------------------
# Whole-board analysis
# --------------------------------------------------------------------------
COPPER_EXT = ("GTL", "G1", "G2", "GBL")
LAYER_NAMES = ("Top(.GTL)", "내층1(.G1)", "내층2(.G2)", "Bottom(.GBL)")
OUTER = {"Top": 0, "Bottom": 3}


class Board:
    def __init__(self, grids=GRIDS):
        self.cpl = read_source_cpl()
        self.order_cpl = read_order_cpl()
        self.components, self.nets = read_schematic()
        self.holes = load_drills()
        self.mask = {"Top": openings_of(load_gerber("GTS")), "Bottom": openings_of(load_gerber("GBS"))}
        self.paste = {"Top": openings_of(load_gerber("GTP")), "Bottom": openings_of(load_gerber("GBP"))}
        self.silk_objects = {"Top": load_gerber("GTO"), "Bottom": load_gerber("GBO")}
        copper_objects = [load_gerber(e) for e in COPPER_EXT]
        self.g = grids[0]
        self.parts = self.place_parts()
        self.copper = {}
        self.pins = {}
        for g in grids:
            raster = [rasterise(o, g) for o in copper_objects]
            self.copper[g] = Copper(raster, self.holes, g)
            self.pins[g] = self.pin_islands(self.copper[g])

    def place_parts(self):
        out = {}
        for ref in sorted(self.cpl, key=natural_key):
            part = self.cpl[ref]
            table = FOOTPRINTS[part["footprint"]]
            verdict, pads = check_placement(part, table, self.mask)
            out[ref] = {
                "part": part,
                "table": table,
                "verdict": verdict,
                "pads": pads,
                "alternatives": rotation_alternatives(part, table, self.mask),
            }
        return out

    def drawn_openings(self, side, area=None):
        """Mask openings drawn with lines (lettering), which are not pads.

        Returns (cells, net label) for the part inside area, or all of them.
        """
        objects = load_gerber("GTS" if side == "Top" else "GBS")
        cells = rasterise([o for o in objects if o[0] == "draw"], self.g)
        if area is not None:
            cells = clip_cells(cells, area)
        if not cells:
            return cells, ""
        copper = self.copper[self.g]
        return cells, self.net_label(copper.roots(OUTER[side], cells))

    def holes_in(self, opening):
        x0, y0 = opening["x"] - opening["w"] / 2, opening["y"] - opening["h"] / 2
        x1, y1 = opening["x"] + opening["w"] / 2, opening["y"] + opening["h"] / 2
        out = []
        for n, (_, p0, p1) in enumerate(self.holes):
            x, y = mm(p0[0] + p1[0]) / 2, mm(p0[1] + p1[1]) / 2
            if x0 <= x <= x1 and y0 <= y <= y1:
                out.append(n)
        return out

    def opening_islands(self, copper, side, opening):
        spans = {}
        span_object(spans, opening["obj"], copper.g)
        roots = set(copper.roots(OUTER[side], spans))
        for n in self.holes_in(opening):
            roots.add(copper.uf.find(copper.hole_nodes[n]))
        return roots

    def pin_islands(self, copper):
        result = {}
        self_pads = {}
        for ref, info in self.parts.items():
            side = info["part"]["side"]
            for pin, x, y, opening, _ in info["pads"]:
                roots = self.opening_islands(copper, side, opening) if opening else set()
                result.setdefault((ref, pin), set()).update(roots)
                self_pads.setdefault((ref, pin), []).append(sorted(roots))
        nets = {n: v["pins"] for n, v in self.nets.items()}
        nonpolar = [r for r, i in self.parts.items() if i["part"]["footprint"] in NONPOLAR]
        first = {k: set(v) for k, v in result.items()}
        orient_nonpolar(result, nets, nonpolar)
        swapped = sorted(
            (r for r in nonpolar if result[(r, "1")] != first[(r, "1")]), key=natural_key
        )
        classes, opens, shorts = compare_nets(nets, result)
        return {
            "islands": result,
            "pads": self_pads,
            "swapped": swapped,
            "classes": classes,
            "opens": opens,
            "shorts": shorts,
        }

    def pin_name_of(self, ref, pad_pin):
        """Schematic pin number of a footprint-table pad (non-polar swaps)."""
        if ref in self.pins[self.g]["swapped"]:
            return {"1": "2", "2": "1"}[pad_pin]
        return pad_pin

    def pin_position(self, ref, pin):
        info = self.parts[ref]
        pos = [(x, y) for p, x, y, _, _ in info["pads"] if p == pin]
        return pos

    def island_nets(self, g=None):
        g = g or self.g
        net_of = {p: n for n, v in self.nets.items() for p in v["pins"]}
        out = {}
        for pin, roots in self.pins[g]["islands"].items():
            for r in roots:
                out.setdefault(r, set()).add(net_of[pin])
        return out

    def partition(self, g):
        group = pin_groups(self.pins[g]["islands"])
        sets = {}
        for pin, k in group.items():
            sets.setdefault(k, []).append(pin)
        return {tuple(sorted(v, key=pin_key)) for v in sets.values()}

    def net_label(self, roots):
        names = self.island_nets()
        found = sorted({n for r in roots for n in names.get(r, ())})
        return ",".join(found) if found else "(부품 핀 없음)"


def pin_text(pins):
    return " ".join(f"{r}.{p}" for r, p in pins)


def query_region(board, poly):
    """Text lines describing what lies inside a polygon (board mm)."""
    g = board.g
    copper = board.copper[g]
    spans = {}
    span_polygon(spans, [(x * UNIT, y * UNIT) for x, y in poly], g)
    lines = []
    names = board.island_nets()
    for n, layer in enumerate(copper.layers):
        inside = clip_cells(layer, spans)
        by_label = {}
        for root in copper.roots(n, inside) if inside else []:
            label = ",".join(sorted(names.get(root, ()))) or "(부품 핀 없음)"
            by_label[label] = by_label.get(label, 0) + 1
        area = cell_count(inside) * (mm(g) ** 2)
        listing = ", ".join(f"{k}×{v}" if v > 1 else k for k, v in sorted(by_label.items()))
        lines.append(f"  동박 {LAYER_NAMES[n]}: {area:.1f} mm², 네트: {listing or '없음'}")
    vias, pads = [], []
    for n, (d, p0, p1) in enumerate(board.holes):
        x, y = mm(p0[0] + p1[0]) / 2, mm(p0[1] + p1[1]) / 2
        if point_in_polygon(x, y, poly):
            (vias if d == 3000 else pads).append((round(x, 3), round(y, 3), d, n))
    exposed = {n for side in board.mask for o in board.mask[side] for n in board.holes_in(o)}
    opened = sum(1 for v in vias if v[3] in exposed)
    lines.append(
        f"  구멍: 비아(0.3 mm) {len(vias)}개(솔더마스크 개구 안 {opened}개, 덮임 {len(vias) - opened}개), "
        f"그 밖의 구멍 {len(pads)}개"
    )
    for x, y, d, n in sorted(vias):
        lines.append(f"    비아 {fmt(x, y)} 네트 {board.net_label([copper.uf.find(copper.hole_nodes[n])])}")
    owner = {}
    for ref, info in board.parts.items():
        for pin, x, y, opening, _ in info["pads"]:
            if opening is None:
                continue
            key = (info["part"]["side"], id(opening))
            owner[key] = (ref, board.pin_name_of(ref, pin))
            if info["part"]["footprint"] in THROUGH_HOLE:
                other = "Bottom" if info["part"]["side"] == "Top" else "Top"
                for o in board.mask[other]:
                    if math.hypot(o["x"] - x, o["y"] - y) <= TOL_POS:
                        owner[(other, id(o))] = (ref, board.pin_name_of(ref, pin))
    for side in ("Bottom", "Top"):
        found = []
        for o in board.mask[side]:
            if point_in_polygon(o["x"], o["y"], poly):
                ref_pin = owner.get((side, id(o)))
                label = f"{ref_pin[0]}.{ref_pin[1]}" if ref_pin else "부품 외 개구"
                net = board.net_label(board.opening_islands(copper, side, o))
                found.append(f"    {label:8s} {fmt(o['x'], o['y'])} {o['w']:.2f}×{o['h']:.2f} mm 네트 {net}")
        lines.append(f"  노출 패드(솔더마스크 개구) {side}: {len(found)}개")
        lines += sorted(found)
    for side in ("Bottom", "Top"):
        cells, label = board.drawn_openings(side, spans)
        if cells:
            area = cell_count(cells) * (mm(g) ** 2)
            lines.append(f"  선으로 그린 개구(글자 등) {side}: {area:.1f} mm², 드러난 네트: {label}")
    inside_parts = [
        f"{ref}({info['part']['side']})"
        for ref, info in board.parts.items()
        if point_in_polygon(mm(info["part"]["x"]), mm(info["part"]["y"]), poly)
    ]
    lines.append(f"  CPL 중심이 영역 안인 부품: {' '.join(inside_parts) or '없음'}")
    return lines


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
VREF = {
    # TI SLUSDQ7B (TPS566231/TPS566238, rev. B, Dec 2023), 5.5 "FB voltage",
    # https://www.ti.com/lit/ds/symlink/tps566238.pdf (read 2026-12-31)
    "typ": 0.600,
    "25C": (0.594, 0.606),
    "-40..125C": (0.591, 0.609),
}
EN_ON, EN_OFF = 1.19, 1.08  # V typ, same table; EN pull-up 2 uA not included
RESISTOR_TOL = 0.01


def ohms(value):
    m = re.match(r"([\d.]+)\s*([KMkm]?)", value)
    if not m:
        raise ParseError(f"not a resistor value: {value!r}")
    return float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(2).upper()]


def output_voltage(r_upper, r_lower, vref, tol=0.0, sign=0):
    """VOUT = VREF * (1 + RUPPER / RLOWER), TI SLUSDQ7B equation 4."""
    return vref * (1 + r_upper * (1 + sign * tol) / (r_lower * (1 - sign * tol)))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def point_distance(raster, x, y, g):
    """Distance (mm) from a point to the nearest covered cell."""
    px, py = x * UNIT, y * UNIT
    best = math.inf
    for j, ss in raster.items():
        yc = j * g + g / 2
        if abs(yc - py) >= best:
            continue
        for a, b in ss:
            dx = max(a * g - px, px - b * g, 0)
            d = math.hypot(dx, yc - py)
            if d < best:
                best = d
    return mm(best)


def silk_checks(board):
    """Lines and problems for the pin-1 / polarity marks used above."""
    lines, problems = [], []
    rasters = {side: rasterise(objs, 100) for side, objs in board.silk_objects.items()}

    def nearest_pin(ref, x, y):
        return min(board.parts[ref]["pads"], key=lambda p: math.hypot(p[1] - x, p[2] - y))[0]

    for ref in sorted(SILK_MARKS, key=natural_key):
        x, y, pin = SILK_MARKS[ref]
        side = board.parts[ref]["part"]["side"]
        spans = {}
        span_capsule(spans, (x * UNIT, y * UNIT), (x * UNIT, y * UNIT), 0.15 * UNIT, 100)
        present = bool(clip_cells(rasters[side], spans))
        got = nearest_pin(ref, x, y)
        ok = present and got == pin
        if not ok:
            problems.append(ref)
        lines.append(
            f"  {ref:4s} 표시 {fmt(x, y)} {side} 실크: {'있음' if present else '없음'}, "
            f"가장 가까운 패드 {got}번 (기대 {pin}번) -> {'확인' if ok else '실패'}"
        )
    for ref in sorted(SILK_TRIANGLES, key=natural_key):
        x, y = SILK_TRIANGLES[ref]
        side = board.parts[ref]["part"]["side"]
        apex = None
        for obj in board.silk_objects[side]:
            if obj[0] != "region":
                continue
            x0, y0, x1, y1 = object_bbox(obj)
            cx, cy = mm(x0 + x1) / 2, mm(y0 + y1) / 2
            if math.hypot(cx - x, cy - y) < 0.1:
                pts = sorted(set(obj[2][0]))
                mx = mm(sum(p[0] for p in pts)) / len(pts)
                my = mm(sum(p[1] for p in pts)) / len(pts)
                # a triangle's vertex mean leans towards its base
                apex = (cx + 3 * (cx - mx), cy + 3 * (cy - my))
        if apex is None:
            problems.append(ref)
            lines.append(f"  {ref:4s} 삼각 표시 없음 -> 실패")
            continue
        got = nearest_pin(ref, *apex)
        ok = got == "2"
        if not ok:
            problems.append(ref)
        lines.append(
            f"  {ref:4s} 삼각 표시 {fmt(x, y)} {side}: 꼭짓점 쪽 패드 {got}번 (음극 = 2번 K) -> {'확인' if ok else '실패'}"
        )
    for ref, info in board.parts.items():
        if info["part"]["footprint"] in SQUARE_PIN1:
            square = [p for p in info["pads"] if p[3] and p[3]["shape"] == "R"]
            ok = [p[0] for p in square] == ["1"]
            if not ok:
                problems.append(ref)
            lines.append(
                f"  {ref:4s} 사각 패드: {','.join(p[0] for p in square) or '없음'}번 -> {'확인' if ok else '실패'}"
            )
    return lines, problems


def pitch_from_name(footprint, table):
    m = re.search(r"-P(\d+\.\d+)", footprint)
    if not m:
        return None
    pitch = float(m.group(1))
    found = any(
        abs(abs(a[k] - b[k]) - pitch) <= 0.011
        for i, a in enumerate(table)
        for b in table[i + 1 :]
        for k in (1, 2)
    )
    return pitch, found


def overlaps(a, b):
    return (
        abs(a["x"] - b["x"]) * 2 < a["w"] + b["w"] - 0.05
        and abs(a["y"] - b["y"]) * 2 < a["h"] + b["h"] - 0.05
    )


def placement_section(board):
    out = []
    add = out.append
    order = [r for r in board.parts if r in board.order_cpl]
    tps = [r for r in board.parts if r not in board.order_cpl]
    mismatch = [
        r for r in order
        if any(board.order_cpl[r][k] != board.cpl[r][k] for k in ("x", "y", "side", "rot"))
    ]
    add(f"주문용 CPL 부품: {len(order)}개, 테스트 포인트(원본 CPL): {len(tps)}개")
    add(f"주문용 CPL과 원본 CPL의 좌표·면·회전이 다른 부품: {' '.join(mismatch) or '없음'}")
    add(f"허용 오차: 패드 중심 {TOL_POS} mm, 개구 폭·높이 {TOL_SIZE} mm")
    add("")
    add("열: 부품 | 면 | 회전 | CPL 좌표 | 패드 찾음/기대 | 최대 위치 오차 | 패드 묶음 중심-CPL | 드릴 | 페이스트 | 이름의 피치 | 다른 회전에도 맞음 | 판정")
    bad = []
    for ref in order + tps:
        info = board.parts[ref]
        part, pads = info["part"], info["pads"]
        side = part["side"]
        found = [p for p in pads if p[3]]
        err = max((p[4] for p in found), default=float("nan"))
        if found:
            xs = [v for p in found for v in (p[3]["x"] - p[3]["w"] / 2, p[3]["x"] + p[3]["w"] / 2)]
            ys = [v for p in found for v in (p[3]["y"] - p[3]["h"] / 2, p[3]["y"] + p[3]["h"] / 2)]
            delta = ((min(xs) + max(xs)) / 2 - mm(part["x"]), (min(ys) + max(ys)) / 2 - mm(part["y"]))
            delta_text = f"({delta[0]:+.3f}, {delta[1]:+.3f})"
        else:
            delta_text = "-"
        tht = part["footprint"] in THROUGH_HOLE
        holes = sum(1 for p in found if board.holes_in(p[3]))
        pasted = sum(1 for p in found if any(overlaps(p[3], q) for q in board.paste[side]))
        if tht:
            drill_ok = holes == len(pads)
            drill_text = f"구멍 {holes}/{len(pads)}"
            paste_ok = pasted == 0
        else:
            drill_ok = True
            drill_text = f"SMD(패드 안 구멍 {holes})"
            paste_ok = pasted == len(pads)
        pitch = pitch_from_name(part["footprint"], info["table"])
        pitch_text = "-" if pitch is None else f"{pitch[0]:.2f} {'일치' if pitch[1] else '불일치'}"
        alt = info["alternatives"]
        alt_text = ",".join(f"+{a}" for a in alt) or "없음"
        verdict = info["verdict"]
        if verdict == "일치" and not (drill_ok and paste_ok and (pitch is None or pitch[1])):
            verdict = "확인 필요"
        if verdict != "일치":
            bad.append(ref)
        add(
            f"  {ref:4s} | {side:6s} | {part['rot']:3d} | {fmt(mm(part['x']), mm(part['y']))} | "
            f"{len(found)}/{len(pads)} | {err:.3f} | {delta_text} | {drill_text} | "
            f"{pasted}/{len(pads)} | {pitch_text} | {alt_text} | {verdict}"
        )
    add("")
    add(f"판정: 주문용 부품 {len(order)}개 중 일치 {len([r for r in order if r not in bad])}개, "
        f"그 밖 {len([r for r in order if r in bad])}개: {' '.join(r for r in bad if r in order) or '없음'}")

    owned = {"Top": [], "Bottom": []}
    for ref, info in board.parts.items():
        side = info["part"]["side"]
        for p in info["pads"]:
            if not p[3]:
                continue
            owned[side].append(p[3])
            if info["part"]["footprint"] in THROUGH_HOLE:
                other = "Bottom" if side == "Top" else "Top"
                owned[other] += [o for o in board.mask[other] if math.hypot(o["x"] - p[1], o["y"] - p[2]) <= TOL_POS]
    add("")
    add("어느 부품의 패드 표에도 없는 솔더마스크 개구:")
    for side in ("Top", "Bottom"):
        for o in board.mask[side]:
            if any(o is q for q in owned[side]):
                continue
            inside = [
                q for q in owned[side]
                if abs(o["x"] - q["x"]) * 2 < q["w"] and abs(o["y"] - q["y"]) * 2 < q["h"]
            ]
            if inside:
                note = "부품 패드 안의 개구"
            elif any(abs(mm(p0[0]) - o["x"]) < 0.05 and abs(mm(p0[1]) - o["y"]) < 0.05 and d == 30000 for d, p0, _ in board.holes):
                note = "고정 구멍(3.0 mm) 둘레"
            else:
                note = "설명 없음"
            add(f"  {side:6s} {fmt(o['x'], o['y'])} {o['w']:.3f}×{o['h']:.3f} mm: {note}")
    add("")
    add("선(draw)으로 그린 솔더마스크 개구(위 목록에 없음):")
    for side in ("Top", "Bottom"):
        cells, label = board.drawn_openings(side)
        if not cells:
            add(f"  {side:6s} 없음")
            continue
        x0 = mm(min(a for ss in cells.values() for a, _ in ss) * board.g)
        x1 = mm(max(b for ss in cells.values() for _, b in ss) * board.g)
        y0, y1 = mm(min(cells) * board.g), mm((max(cells) + 1) * board.g)
        area = cell_count(cells) * (mm(board.g) ** 2)
        add(f"  {side:6s} X {x0:.2f}~{x1:.2f}, Y {y0:.2f}~{y1:.2f} mm, {area:.1f} mm², 드러난 네트: {label}")

    used = {}
    for ref, info in board.parts.items():
        if info["part"]["footprint"] in THROUGH_HOLE:
            for p in info["pads"]:
                for n in (board.holes_in(p[3]) if p[3] else []):
                    used[n] = ref
    add("")
    vias = [n for n, h in enumerate(board.holes) if h[0] == 3000]
    mounting = [n for n, h in enumerate(board.holes) if h[0] == 30000]
    rest = [n for n in range(len(board.holes)) if n not in used and n not in vias and n not in mounting]
    add(f"드릴 {len(board.holes)}개 = 비아(0.3 mm) {len(vias)} + 관통홀 부품 {len(used)} + 고정 구멍(3.0 mm) {len(mounting)} + 그 밖 {len(rest)}")
    pasted_tp = [r for r in tps if any(overlaps(board.parts[r]["pads"][0][3], q) for q in board.paste[board.cpl[r]["side"]])]
    add(f"페이스트 개구가 있는 테스트 포인트: {' '.join(pasted_tp) or '없음'}")
    add("")
    add("SMD 패드 개구 안에 중심이 있는 비아(솔더마스크로 덮이지 않음):")
    count = 0
    for ref, info in board.parts.items():
        if info["part"]["footprint"] in THROUGH_HOLE:
            continue
        for pin, _, _, opening, _ in info["pads"]:
            for n in (board.holes_in(opening) if opening else []):
                d, p0, _ = board.holes[n]
                add(f"  {pin_text([(ref, board.pin_name_of(ref, pin))])}: 비아 {fmt(mm(p0[0]), mm(p0[1]))} Ø{mm(d):.2f}")
                count += 1
    add(f"  합계 {count}개")

    add("")
    add("핀 1·극성 표시 확인:")
    lines, problems = silk_checks(board)
    out += lines
    add(f"표시 확인 실패: {' '.join(sorted(problems, key=natural_key)) or '없음'}")
    return out


def connectivity_section(board):
    out = []
    add = out.append
    g = board.g
    result = board.pins[g]
    copper = board.copper[g]
    net_of = {p: n for n, v in board.nets.items() for p in v["pins"]}
    weak = [p for p in net_of if board.parts[p[0]]["part"]["footprint"] in WEAK_FOOTPRINTS]
    nonpolar = [p for p in net_of if board.parts[p[0]]["part"]["footprint"] in NONPOLAR]
    firm = [p for p in net_of if p not in weak and p not in nonpolar]
    counts = {}
    for p, c in result["classes"].items():
        key = "근거 약함(일치로 세지 않음)" if c == "일치" and p in weak else c
        counts[key] = counts.get(key, 0) + 1
    add(f"격자 {mm(g):.4f} mm. 회로도 핀 {len(net_of)}개 분류: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    def tally(pins):
        ok = sum(1 for p in pins if result["classes"][p] == "일치")
        return f"{len(pins)}개 중 일치 {ok}개"

    add(f"  근거가 있는 핀-패드 대응: {tally(firm)}")
    add(f"  무극성 2핀 부품(1·2번 순서 구분 없음, 두 네트의 쌍으로 비교): {tally(nonpolar)}")
    add(f"  근거가 약한 대응(일치로 세지 않음): {len(weak)}개, 그중 네트가 맞는 것 {sum(1 for p in weak if result['classes'][p] == '일치')}개")
    add(f"무극성 부품 중 표의 1·2번을 바꿔 놓고 비교한 것: {' '.join(result['swapped']) or '없음'}")
    add("")
    add(f"단선(한 네트가 둘 이상의 동박 섬): {len(result['opens'])}건")
    for net in sorted(result["opens"]):
        add(f"  {net}: " + " / ".join(pin_text(p) for p in result["opens"][net]))
    add(f"단락(한 동박 섬에 둘 이상의 네트): {len(result['shorts'])}건")
    for key in sorted(result["shorts"]):
        add("  " + " | ".join(f"{n}: {pin_text(p)}" for n, p in result["shorts"][key].items()))
    wrong = sorted((p for p, c in result["classes"].items() if c == "불일치"), key=pin_key)
    add(f"불일치(다른 네트에 연결): {len(wrong)}건")
    for p in wrong:
        add(f"  {pin_text([p])} (회로도 {net_of[p]})")
    unknown = sorted((p for p, c in result["classes"].items() if c == "확인 필요"), key=pin_key)
    add(f"확인 필요(패드에 동박 없음): {len(unknown)}건 {pin_text(unknown)}".rstrip())

    add("")
    add("격자를 바꿔도 같은지(핀이 묶이는 모양 비교):")
    base = board.partition(g)
    for other in sorted(board.pins):
        if other == g:
            continue
        differ = sorted({p for s in board.partition(other) ^ base for p in s}, key=pin_key)
        add(f"  {mm(other):.4f} mm: {'같음' if not differ else '다름(확인 필요): ' + pin_text(differ)}")

    add("")
    add("전체 핀: 핀 | 핀 이름 | 회로도 네트 | 패드 좌표 | 면 | 대응 근거 | 판정")
    for p in sorted(net_of, key=pin_key):
        ref, num = p
        info = board.parts[ref]
        fp = info["part"]["footprint"]
        where = board.pin_position(ref, num)
        if ref in result["swapped"]:
            where = board.pin_position(ref, "2" if num == "1" else "1")
        basis = "무극성" if fp in NONPOLAR else PIN_BASIS[fp]
        if fp in WEAK_FOOTPRINTS:
            verdict = f"{result['classes'][p]}(근거 약함)"
        else:
            verdict = result["classes"][p]
        add(
            f"  {pin_text([p]):8s} | {board.components[ref]['pins'][num]} | {net_of[p]} | "
            + " ".join(fmt(x, y) for x, y in where)
            + f" | {info['part']['side']} | {basis} | {verdict}"
        )

    add("")
    add("부품 핀이 없는 동박 섬(0.01 mm 격자):")
    used = set()
    for roots in result["islands"].values():
        used |= {copper.uf.find(r) for r in roots}
    lonely = []
    for root, d in copper.islands().items():
        if root in used:
            continue
        x0, y0, x1, y1 = (mm(v * g) for v in d["bbox"])
        layers = ",".join(LAYER_NAMES[n] for n in sorted(d["layers"]))
        holes = sorted(
            fmt(mm(p0[0] + p1[0]) / 2, mm(p0[1] + p1[1]) / 2) + f" Ø{mm(dia):.2f}"
            for n, (dia, p0, p1) in enumerate(board.holes)
            if copper.uf.find(copper.hole_nodes[n]) == root
        )
        lonely.append(
            (y0, x0, f"  X {x0:.2f}~{x1:.2f}, Y {y0:.2f}~{y1:.2f} | {layers} | 면적 합 {d['cells'] * mm(g) ** 2:.2f} mm² | 구멍 {' '.join(holes) or '없음'}")
        )
    out += [t for _, _, t in sorted(lonely)]
    add(f"  합계 {len(lonely)}개")

    add("")
    add("고정 구멍(도금)의 동박 연결:")
    for n, (d, p0, _) in enumerate(board.holes):
        if d == 30000:
            add(f"  {fmt(mm(p0[0]), mm(p0[1]))}: {board.net_label([copper.uf.find(copper.hole_nodes[n])])}")
    return out


def schematic_section(board):
    out = []
    add = out.append
    nets = board.nets
    total = sum(len(v["pins"]) for v in nets.values())
    add(f"부품 {len(board.components)}개, 핀 {total}개, 네트 {len(nets)}개")
    multi = sorted(n for n, v in nets.items() if len(v["names"]) > 1)
    add("이름이 둘 이상인 네트: " + (", ".join(multi) or "없음"))
    single = sorted(n for n, v in nets.items() if len(v["pins"]) == 1)
    add(f"핀이 하나뿐인 네트 {len(single)}개 (No ERC 표시가 있는 것은 *):")
    add("  " + " ".join(f"{pin_text(nets[n]['pins'])}{'*' if nets[n]['no_erc'] else ''}" for n in single))
    add("")
    for n in sorted(nets):
        if len(nets[n]["pins"]) > 1:
            add(f"  {n}: {pin_text(nets[n]['pins'])}")
    add("")
    add("저항·커패시터 값(Comment):")
    refs = sorted((r for r in board.components if r[0] in "RC" and r != "CN1" and r != "CN2"), key=natural_key)
    add("  " + ", ".join(f"{r}={board.components[r]['value']}" for r in refs))
    return out


def outline_section(board):
    out = []
    add = out.append
    gm1 = outline_shapes(load_gerber("GM1"))
    gm = outline_shapes(load_gerber("GM"))

    def text(s):
        x0, y0, x1, y1 = s["bbox"]
        return (f"X {x0:.3f}~{x1:.3f}, Y {y0:.3f}~{y1:.3f} ({x1 - x0:.3f} × {y1 - y0:.3f} mm)"
                + ("" if s["closed"] else " 열린 선"))

    common = [a for a in gm1 if any(same_shape(a, b) for b in gm)]
    add(f".GM1 도형 {len(gm1)}개, .GM 도형 {len(gm)}개 (bbox가 0.02 mm 이내면 같은 도형)")
    add(f"양쪽에 있는 도형 {len(common)}개:")
    out += [f"  {text(a)}" for a in common]
    only1 = [a for a in gm1 if not any(same_shape(a, b) for b in gm)]
    only = [b for b in gm if not any(same_shape(a, b) for a in gm1)]
    add(f".GM1에만 있는 도형 {len(only1)}개:")
    for a in only1:
        x0, y0, x1, y1 = a["bbox"]
        inside = sum(
            1 for d, p0, p1 in board.holes
            if d != 3000 and x0 <= mm(p0[0]) <= x1 and y0 <= mm(p0[1]) <= y1
        )
        add(f"  {text(a)}; 안에 있는 부품 구멍(비아 제외) {inside}개")
    add(f".GM에만 있는 도형 {len(only)}개:")
    out += [f"  {text(b)}" for b in only]

    add("")
    add("STEP(기판 솔리드)의 수평면 윤곽과 대조:")
    loops = step_board_loops()
    zs = sorted({z for z, _ in loops})
    add(f"  기판 윤곽이 있는 Z: {', '.join(f'{z:.4f}' for z in zs)}")

    def step_has(bbox):
        return sorted(z for z, b in loops if all(abs(p - q) <= 0.02 for p, q in zip(b, bbox)))

    for s in gm:
        levels = step_has(s["bbox"])
        add(f"  .GM {text(s)}: STEP Z = {', '.join(f'{z:.4f}' for z in levels) or '없음'}")
    for s in only1:
        add(f"  .GM1 전용 {text(s)}: STEP Z = {', '.join(f'{z:.4f}' for z in step_has(s['bbox'])) or '없음'}")

    window = None
    for s in only:
        x0, y0, x1, y1 = s["bbox"]
        if x1 - x0 > 10 and y1 - y0 > 10:
            window = s["bbox"]
    if window is None:
        add("큰 사각 창을 찾지 못함: 확인 필요")
        return out

    add("")
    add("원형 구멍 도형과 드릴 대조:")
    for s in gm:
        x0, y0, x1, y1 = s["bbox"]
        if abs((x1 - x0) - (y1 - y0)) > 0.01 or x1 - x0 > 5:
            continue
        cx, cy, dia = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0
        near = sorted(
            (math.hypot(mm(p0[0]) - cx, mm(p0[1]) - cy), mm(d), mm(p0[0]), mm(p0[1]))
            for d, p0, p1 in board.holes
        )[0]
        if near[0] <= 0.05:
            note = f"드릴 Ø{near[1]:.2f} 도금 구멍 있음"
        else:
            note = f"드릴 파일에 없음 (가장 가까운 구멍 {fmt(near[2], near[3])} Ø{near[1]:.2f}, 거리 {near[0]:.3f} mm)"
        gaps = [point_distance(layer, cx, cy, board.g) - dia / 2 for layer in board.copper[board.g].layers]
        add(f"  중심 {fmt(cx, cy)} 지름 {dia:.3f} mm: {note}; 원 가장자리에서 가장 가까운 동박(층별) "
            + " / ".join(f"{d:.3f}" for d in gaps) + " mm")

    add("")
    x0, y0, x1, y1 = window
    add(f"큰 사각 창(.GM): X {x0:.4f}~{x1:.4f}, Y {y0:.4f}~{y1:.4f} mm, 크기 {x1 - x0:.4f} × {y1 - y0:.4f} mm")
    add(f"  .GM1에 같은 도형: {'있음' if any(same_shape({'bbox': window}, a) for a in gm1) else '없음'}")
    add(f"  STEP에 같은 윤곽이 있는 면의 Z: {', '.join(f'{z:.4f}' for z in step_has(window)) or '없음'}")
    spans = {}
    span_rect(spans, x0 * UNIT, y0 * UNIT, x1 * UNIT, y1 * UNIT, board.g)
    for n, layer in enumerate(board.copper[board.g].layers):
        inside = cell_count(clip_cells(layer, spans))
        add(f"  {LAYER_NAMES[n]}: 창 안 동박 {inside * mm(board.g) ** 2:.3f} mm², 창 가장자리까지 최소 거리 {rect_distance(layer, window, board.g):.3f} mm")
    dist = sorted((segment_rect_distance(h, window), h) for h in board.holes)
    inside_holes = [h for d, h in dist if d < 0]
    d, (dia, p0, _) = dist[0]
    add(f"  창 안(가장자리에 걸침 포함)의 구멍: {len(inside_holes)}개, 가장 가까운 구멍 {fmt(mm(p0[0]), mm(p0[1]))} Ø{mm(dia):.2f}: 가장자리까지 {d:.3f} mm")
    for side in ("Top", "Bottom"):
        gaps = sorted(
            (
                math.hypot(
                    max(x0 - (o["x"] + o["w"] / 2), (o["x"] - o["w"] / 2) - x1, 0),
                    max(y0 - (o["y"] + o["h"] / 2), (o["y"] - o["h"] / 2) - y1, 0),
                ),
                o["x"], o["y"],
            )
            for o in board.mask[side]
        )
        inside = sum(1 for g_ in gaps if g_[0] == 0)
        add(f"  {side} 패드 개구: 창에 걸치는 것 {inside}개, 가장 가까운 것 {fmt(gaps[0][1], gaps[0][2])} 거리 {gaps[0][0]:.3f} mm")
    return out


def tape_section(board):
    out = []
    add = out.append
    to_board = affine_fit(PHOTO_REF)
    add("업스트림 이슈 #19 그림 1(아랫면 사진)의 노란 테이프 외곽을 기준점으로 보드 좌표에 옮김.")
    add("기준점(사진 픽셀 -> 맞춘 좌표, 보드 좌표와의 차이):")
    worst = 0.0
    for name, (px, py), (bx, by) in PHOTO_REF:
        x, y = to_board(px, py)
        r = math.hypot(x - bx, y - by)
        worst = max(worst, r)
        add(f"  {name}: ({px}, {py}) -> {fmt(x, y)}, 차이 {r:.3f} mm")
    poly = [to_board(px, py) for px, py in PHOTO_TAPE]
    add(f"기준점 최대 차이 {worst:.3f} mm. 사진의 픽셀 위치는 눈으로 읽은 값이고 사진 보정 여부는 알 수 없음.")
    add("테이프 영역 다각형(mm): " + " ".join(fmt(x, y) for x, y in poly))
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    add(f"범위: X {min(xs):.1f}~{max(xs):.1f}, Y {min(ys):.1f}~{max(ys):.1f} mm")
    out += query_region(board, poly)
    add("영역 밖이지만 경계에서 1 mm 안에 걸치는 아랫면(Bottom) 노출 패드:")
    near = []
    for ref, info in board.parts.items():
        for pin, x, y, opening, _ in info["pads"]:
            if opening is None:
                continue
            if info["part"]["side"] != "Bottom" and info["part"]["footprint"] not in THROUGH_HOLE:
                continue
            if point_in_polygon(x, y, poly):
                continue
            gap = min(
                segment_distance(x, y, a, b) for a, b in zip(poly, poly[1:] + poly[:1])
            ) - max(opening["w"], opening["h"]) / 2
            if gap <= 1.0:
                name = board.pin_name_of(ref, pin)
                island = board.pins[board.g]["islands"][(ref, name)]
                near.append(f"  {ref}.{name} {fmt(x, y)} 네트 {board.net_label([board.copper[board.g].uf.find(i) for i in island])}")
    out += near or ["  없음"]
    return out


def power_section(board):
    out = []
    add = out.append
    nets = board.nets
    net_of = {p: n for n, v in nets.items() for p in v["pins"]}
    value = {r: c["value"] for r, c in board.components.items()}
    islands = board.pins[board.g]["islands"]
    copper = board.copper[board.g]

    def same_island(a, b):
        return bool({copper.uf.find(i) for i in islands[a]} & {copper.uf.find(i) for i in islands[b]})

    def chain(pins):
        ok = all(net_of[a] == net_of[b] and same_island(a, b) for a, b in pins)
        return "회로도·동박 모두 연결" if ok else "확인 필요"

    add("D3·D4:")
    for led, res in (("D3", "R13"), ("D4", "R14")):
        mid = net_of[(led, "1")]
        source = net_of[(res, "1")]
        add(f"  {source} - {res}({value[res]}) - {mid} - {led} A→K - {net_of[(led, '2')]}")
        others = [p for p in nets[mid]["pins"] if p[0] not in (led, res)]
        add(f"    {mid} 네트의 다른 핀: {pin_text(others) or '없음'}")

    add("")
    add("피드백·EN 분압:")
    r8, r9 = ohms(value["R8"]), ohms(value["R9"])
    add(f"  R8={value['R8']}: {net_of[('R8', '1')]} / {net_of[('R8', '2')]}")
    add(f"  R9={value['R9']}: {net_of[('R9', '1')]} / {net_of[('R9', '2')]}")
    add(f"  R8 양끝에 병렬인 C10={value['C10']}: {net_of[('C10', '1')]} / {net_of[('C10', '2')]}")
    add(f"  VOUT 명목값 = {VREF['typ']} × (1 + R8/R9) = {output_voltage(r8, r9, VREF['typ']):.3f} V")
    for key in ("25C", "-40..125C"):
        lo, hi = VREF[key]
        add(f"  범위(VREF {lo}~{hi} V {key}, 저항 ±{RESISTOR_TOL:.0%}): "
            f"{output_voltage(r8, r9, lo, RESISTOR_TOL, -1):.3f} ~ {output_voltage(r8, r9, hi, RESISTOR_TOL, 1):.3f} V")
    r16, r17 = ohms(value["R16"]), ohms(value["R17"])
    ratio = r17 / (r16 + r17)
    add(f"  EN: R16={value['R16']} ({net_of[('R16', '1')]}), R17={value['R17']} ({net_of[('R17', '2')]}); "
        f"켜짐 약 {EN_ON / ratio:.2f} V, 꺼짐 약 {EN_OFF / ratio:.2f} V (BAT_IN, EN 내부 풀업 전류 제외)")
    caps = [p for p in nets["VCC5V"]["pins"] if p[0].startswith("C") and p[0][1].isdigit()]
    add("  VCC5V 네트의 커패시터: " + ", ".join(f"{r}={value[r]}" for r, _ in caps))

    add("")
    add("H3 VIN 경로:")
    add(f"  H3.1 네트: {net_of[('H3', '1')]}; H3.2 {net_of[('H3', '2')]}, H3.3 {net_of[('H3', '3')]}")
    add("  H3.4~8: " + " ".join(f"{p}={net_of[('H3', p)]}" for p in "45678"))
    steps = [
        ("배터리 커넥터 CN1.1 -> Q1 소스(1~3)", [(("CN1", "1"), ("Q1", p)) for p in "123"]),
        ("Q1 드레인(5~8) -> SW1.2", [(("Q1", p), ("SW1", "2")) for p in "5678"]),
        ("DC 잭 DC1.4 -> SW1.2", [(("DC1", "4"), ("SW1", "2"))]),
        ("SW1.1 -> H3.1", [(("SW1", "1"), ("H3", "1"))]),
        ("H3.1 -> 퓨즈 입력 F1.1·F2.1·F3.1", [(("H3", "1"), (f, "1")) for f in ("F1", "F2", "F3")]),
        ("H3.1 -> U3 VIN(5·6)", [(("H3", "1"), ("U3", p)) for p in "56"]),
    ]
    for name, pins in steps:
        add(f"  {name}: {chain(pins)}")
    add(f"  Q1 게이트(4): {net_of[('Q1', '4')]} -> {pin_text(nets[net_of[('Q1', '4')]]['pins'])}")
    add(f"  R5 다른 끝: {net_of[('R5', '2')]} -> {pin_text(nets[net_of[('R5', '2')]]['pins'])}")
    add(f"  R15({value['R15']}): {net_of[('R15', '1')]} / {net_of[('R15', '2')]}")
    for net in (net_of[("CN1", "1")], net_of[("SW1", "2")], net_of[("H3", "1")]):
        add(f"  네트 {net}: {pin_text(nets[net]['pins'])}")
    return out


def input_files():
    names = [f"{PREFIX}.{e}" for e in COPPER_EXT + ("GTS", "GBS", "GTP", "GBP", "GTO", "GBO", "GM", "GM1", "DRR")]
    names += [f"{PREFIX}-RoundHoles-Plated.TXT", f"{PREFIX}-SlotHoles-Plated.TXT"]
    return [SRC_GERBER / n for n in names] + [SRC_SCH, SRC_CPL, ORDER_CPL, SRC_STEP]


def build_report():
    board = Board()
    out = [
        "확장보드 V1.1 파일 대조 보고서 (verify_v1_1.py가 만든 파일, 직접 고치지 않음)",
        "좌표 단위 mm, 거버 원점. 판정 범위: 동박 4층과 도금 구멍의 연결. 최소 간격(DRC) 검사가 아님.",
        "",
        "== 0. 입력 파일 SHA-256",
    ]
    out += [f"  {sha256(p)}  {p.relative_to(ROOT).as_posix()}" for p in input_files()]
    drr_counts, drr_total = parse_drr((SRC_GERBER / f"{PREFIX}.DRR").read_text(encoding="latin-1"))
    counts = {}
    for d, p0, p1 in board.holes:
        key = (d, "Round" if p0 == p1 else "Slot")
        counts[key] = counts.get(key, 0) + 1
    out += [
        "",
        "== 1. 드릴",
        f"구멍 {len(board.holes)}개, .DRR 합계 {drr_total}개, 도구별 지름·개수 {'일치' if counts == drr_counts and len(board.holes) == drr_total else '불일치'}",
    ]
    out += [f"  Ø{mm(d):.2f} {kind}: {n}" for (d, kind), n in sorted(counts.items())]
    out += ["", "== 2. 회로도 네트"] + schematic_section(board)
    out += ["", "== 3. CPL ↔ 거버·드릴"] + placement_section(board)
    out += ["", "== 4. 동박 연결 ↔ 회로도"] + connectivity_section(board)
    out += ["", "== 5. 외곽선·창·구멍"] + outline_section(board)
    out += ["", "== 6. 테이프 영역(업스트림 이슈 #19)"] + tape_section(board)
    out += ["", "== 7. 전원 관련"] + power_section(board)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# Self tests (synthetic inputs, then a few facts of the published files)
# --------------------------------------------------------------------------
def self_test():
    failures = []

    def check(name, ok):
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            failures.append(name)

    def raises(fn):
        try:
            fn()
        except ParseError:
            return True
        return False

    head = "%FSLAX44Y44*%\n%MOMM*%\nG75*\n%ADD10C,0.2000*%\nD10*\n"
    objs = parse_gerber(head + "X306007Y39372D02*\nY207012D01*\nM02*\n")
    check("gerber 4.4 format and modal axis", objs[0][3] == [(306007, 39372), (306007, 207012)])
    check("coordinate 30.6007 mm", mm(objs[0][3][0][0]) == 30.6007)
    arc = parse_gerber(head + "X10000Y0D02*\nG03*\nX-10000Y0I-10000J0D01*\nM02*\n")[0][3]
    check("multi-quadrant arc", max(p[1] for p in arc) > 9999 and min(p[1] for p in arc) > -1)
    full = parse_gerber(head + "X10000Y0D02*\nG03*\nX10000Y0I-10000J0D01*\nM02*\n")[0][3]
    check("full circle", min(p[0] for p in full) < -9999 and min(p[1] for p in full) < -9999)
    polarity = parse_gerber(
        head + "%ADD11R,4.0000X4.0000*%\n%ADD12C,2.0000*%\nD11*\nX0Y0D03*\n%LPC*%\nD12*\nX0Y0D03*\n"
        "%LPD*%\n%ADD13C,0.5000*%\nD13*\nX0Y0D03*\nM02*\n"
    )
    raster = rasterise(polarity, 100)
    row = raster[0]
    check("LPD over LPC", len(row) == 3 and any(a <= 0 < b for a, b in row) and not any(a <= 50 < b for a, b in row))
    check("unknown gerber command raises", raises(lambda: parse_gerber(head + "G55*\nM02*\n")))
    check("unknown extended command raises", raises(lambda: parse_gerber("%SRX2Y2I1J1*%\nM02*\n")))

    drill = "M48\n;FILE_FORMAT=4:2\nMETRIC,LZ\nT01F00S00C0.80\n%\nG90\nG05\nT01\n"
    holes = parse_excellon(drill + "X001845Y000631\nY000700\nG00X001000Y000500\nM15\nG01X001200\nM16\nM30\n")
    check("drill 18.45 mm", holes[0][1] == (184500, 63100))
    check("drill omitted axis", holes[1][1] == (184500, 70000))
    check("drill slot", holes[2] == (8000, (100000, 50000), (120000, 50000)))
    check("unknown drill line raises", raises(lambda: parse_excellon(drill + "R2X1\nM30\n")))

    pins = {("A", "1"): (0, 0), ("B", "1"): (10, 0), ("C", "1"): (5, 5), ("D", "1"): (5, -5),
            ("E", "1"): (20, 0), ("F", "1"): (30, 0)}
    nets = connect_schematic(
        {("A", "1"): (0, 0), ("B", "1"): (10, 0), ("C", "1"): (5, 5)},
        [[(0, 0), (10, 0)], [(5, 0), (5, 5)]], [], [], [])
    check("schematic T joint", len(nets) == 1)
    crossing = connect_schematic(
        {k: pins[k] for k in list(pins)[:4]}, [[(0, 0), (10, 0)], [(5, 5), (5, -5)]], [], [], [])
    check("crossing without junction stays apart", len(crossing) == 2)
    joined = connect_schematic(
        {k: pins[k] for k in list(pins)[:4]}, [[(0, 0), (10, 0)], [(5, 5), (5, -5)]], [(5, 0)], [], [])
    check("crossing with junction joins", len(joined) == 1)
    named = connect_schematic(
        {("E", "1"): (20, 0), ("F", "1"): (30, 0)}, [], [], [("V", (20, 0)), ("V", (30, 0))], [])
    check("same name merges", list(named) == ["V"] and len(named["V"]["pins"]) == 2)

    # two-layer synthetic board, millimetres
    def pad(x, y, d=1.0):
        return ("flash", True, "C", int(x * UNIT), int(y * UNIT), (int(d * UNIT),))

    def trace(a, b, width=0.3):
        return ("draw", True, int(width * UNIT), [(int(a[0] * UNIT), int(a[1] * UNIT)), (int(b[0] * UNIT), int(b[1] * UNIT))])

    def via(x, y):
        p = (int(x * UNIT), int(y * UNIT))
        return (int(0.3 * UNIT), p, p)

    def anti(x, y, d):
        return ("flash", False, "C", int(x * UNIT), int(y * UNIT), (int(d * UNIT),))

    top = [pad(1, 1), pad(5, 1), trace((1, 1), (5, 1)),            # N1 ok
           pad(1, 4), pad(5, 4),                                    # N2 open
           pad(1, 7), pad(5, 7), trace((1, 7), (5, 7)),             # N3+N4 short
           pad(1, 10), pad(5, 10),                                  # N5 via only
           pad(1, 13)]                                              # N6 anti-pad
    bottom = [trace((1, 10), (5, 10)),
              ("region", True, [[(0, 120000), (60000, 120000), (60000, 140000), (0, 140000)]]),
              anti(1, 13, 1.0), pad(1, 13, 0.6), pad(5, 13)]
    drills = [via(1, 10), via(5, 10), via(1, 13)]
    copper = Copper([rasterise(top, 100), rasterise(bottom, 100)], drills, 100)

    def islands(layer, x, y):
        spans = {}
        span_capsule(spans, (x * UNIT, y * UNIT), (x * UNIT, y * UNIT), 0.45 * UNIT, 100)
        return set(copper.roots(layer, spans))

    where = {("P", "1"): (0, 1, 1), ("P", "2"): (0, 5, 1), ("Q", "1"): (0, 1, 4), ("Q", "2"): (0, 5, 4),
             ("R", "1"): (0, 1, 7), ("S", "1"): (0, 5, 7), ("T", "1"): (0, 1, 10), ("T", "2"): (0, 5, 10),
             ("U", "1"): (0, 1, 13), ("U", "2"): (1, 5, 13)}
    test_nets = {"N1": [("P", "1"), ("P", "2")], "N2": [("Q", "1"), ("Q", "2")], "N3": [("R", "1")],
                 "N4": [("S", "1")], "N5": [("T", "1"), ("T", "2")], "N6": [("U", "1"), ("U", "2")]}
    classes, opens, shorts = compare_nets(test_nets, {p: islands(*w) for p, w in where.items()})
    check("copper: good net", classes[("P", "1")] == classes[("P", "2")] == "일치")
    check("copper: open", "N2" in opens and classes[("Q", "1")] == "단선")
    check("copper: short", classes[("R", "1")] == classes[("S", "1")] == "단락" and len(shorts) == 1)
    check("copper: connected only through vias", classes[("T", "1")] == "일치" and "N5" not in opens)
    check("copper: via isolated by anti-pad", "N6" in opens)

    part = {"x": 100000, "y": 100000, "side": "Top", "rot": 90, "footprint": "R0603"}
    table = FOOTPRINTS["R0603"]
    good = [{"x": 10.0, "y": 10.0 + d, "w": 1.303, "h": 1.203} for d in (-0.85, 0.85)]
    openings = {"Top": good, "Bottom": []}
    check("placement: good part", check_placement(part, table, openings)[0] == "일치")
    moved = dict(part, x=105000)
    check("placement: moved part", check_placement(moved, table, openings)[0] == "불일치")
    flipped = dict(part, side="Bottom")
    check("placement: wrong side", check_placement(flipped, table, openings)[0] == "불일치(반대 면에 패드)")
    check("placement: wrong rotation", check_placement(dict(part, rot=0), table, openings)[0] == "불일치")

    swapped = orient_nonpolar(
        {("U", "1"): {1}, ("U", "2"): {2}, ("R", "1"): {2}, ("R", "2"): {1}},
        {"A": [("U", "1"), ("R", "1")], "B": [("U", "2"), ("R", "2")]}, ["R"])
    check("non-polar orientation", swapped[("R", "1")] == {1})
    check("output voltage", abs(output_voltage(220e3, 30e3, 0.6) - 5.0) < 1e-9)

    # fixed facts of the published files
    components, real = read_schematic()
    check("files: 296 drill hits", len(load_drills()) == 296)
    check("files: 78 parts, 218 pins",
          len(components) == 78 and sum(len(v["pins"]) for v in real.values()) == 218)
    net_of = {p: n for n, v in real.items() for p in v["pins"]}
    check("files: R8 between VCC5V and FB",
          {net_of[("R8", "1")], net_of[("R8", "2")]} == {"VCC5V", net_of[("U3", "2")]})
    check("files: R9 between FB and GND",
          {net_of[("R9", "1")], net_of[("R9", "2")]} == {"GND", net_of[("U3", "2")]})
    check("files: H3.1 on BAT_IN", net_of[("H3", "1")] == "BAT_IN")
    return failures


# --------------------------------------------------------------------------
def main(argv):
    if argv == ["--self-test"]:
        failures = self_test()
        print("self-test:", "OK" if not failures else f"{len(failures)} failed")
        return 1 if failures else 0
    if argv[:1] == ["--region"] and len(argv) == 5:
        x0, y0, x1, y1 = (float(v) for v in argv[1:])
        board = Board(grids=GRIDS[:1])
        print(f"영역 X {min(x0, x1)}~{max(x0, x1)}, Y {min(y0, y1)}~{max(y0, y1)} mm")
        print("\n".join(query_region(board, rect_polygon(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))))
        return 0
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
    sys.dont_write_bytecode = True
    sys.exit(main(sys.argv[1:]))

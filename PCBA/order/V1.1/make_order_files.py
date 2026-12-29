#!/usr/bin/env python3
"""Build the V1.1 expansion-board order files from the published sources.

Usage (from the repository root):

    python3 -I PCBA/order/V1.1/make_order_files.py

Reads (never writes):
  PCBA/BOM/ArduinoUnoQV1.1.xlsx
  PCBA/CoordinatePoint/Pick Place for ArduinoUnoQV1.1.csv   (GBK, Altium export)
  PCBA/ProductionDocuments/GeberFile/*                      (Gerber + drill)

Writes next to this script:
  ArduinoUnoQV1.1_gerber_drill.zip   byte-for-byte copies of the chosen files
  ArduinoUnoQV1.1_BOM.csv            UTF-8, derived from the source BOM
  ArduinoUnoQV1.1_CPL.csv            UTF-8, derived from the source CPL
  SHA256SUMS.txt                     checksums of the three files above

Only the Python standard library is used. Output is deterministic: running the
script twice gives identical files. The script exits non-zero if the BOM and
the CPL disagree in a way that is not handled by RESOLVED_BOM_DESIGNATORS.
"""

import csv
import hashlib
import io
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC_BOM = ROOT / "PCBA/BOM/ArduinoUnoQV1.1.xlsx"
SRC_CPL = ROOT / "PCBA/CoordinatePoint/Pick Place for ArduinoUnoQV1.1.csv"
SRC_GERBER = ROOT / "PCBA/ProductionDocuments/GeberFile"

PREFIX = "ArduinoUnoQV1.1"
OUT_ZIP = HERE / f"{PREFIX}_gerber_drill.zip"
OUT_BOM = HERE / f"{PREFIX}_BOM.csv"
OUT_CPL = HERE / f"{PREFIX}_CPL.csv"
OUT_SUMS = HERE / "SHA256SUMS.txt"

# Files that go into the fabrication zip (copied byte for byte).
ZIP_FILES = [
    f"{PREFIX}.GTL",  # top copper
    f"{PREFIX}.G1",  # inner 1 (Power)
    f"{PREFIX}.G2",  # inner 2 (GND)
    f"{PREFIX}.GBL",  # bottom copper
    f"{PREFIX}.GTS",  # top solder mask
    f"{PREFIX}.GBS",  # bottom solder mask
    f"{PREFIX}.GTO",  # top silkscreen
    f"{PREFIX}.GBO",  # bottom silkscreen
    f"{PREFIX}.GTP",  # top paste
    f"{PREFIX}.GBP",  # bottom paste
    f"{PREFIX}.GM1",  # board outline (Mechanical 1)
    f"{PREFIX}-RoundHoles-Plated.TXT",  # drill, round, plated
    f"{PREFIX}-SlotHoles-Plated.TXT",  # drill, slots, plated
    f"{PREFIX}.DRR",  # drill report
]
ZIP_TIME = (2026, 11, 5, 0, 0, 0)  # fixed so the zip is reproducible

# The source BOM lists two different parts as R5. The CPL has R5 = 10 ohm
# R0603 and R15 = 1K R1206. The derived BOM follows the CPL.
# key: (BOM designator, BOM footprint) -> designator used in the order BOM
RESOLVED_BOM_DESIGNATORS = {("R5", "R1206"): "R15"}

TEST_POINT_FOOTPRINT = "TsetPoint"  # sic, spelling as in the source


def natural_key(s):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]


def read_xlsx_rows(path):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    q = "{%s}" % ns["m"]
    with zipfile.ZipFile(path) as z:
        shared = [
            "".join(t.text or "" for t in si.iter(q + "t"))
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)
        ]
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for r in sheet.iter(q + "row"):
        row = {}
        for c in r.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r")).group()
            v = c.find("m:v", ns)
            if v is None:
                continue
            row[col] = shared[int(v.text)] if c.get("t") == "s" else v.text
        rows.append(row)
    header = rows[0]
    return [{header[k]: v for k, v in r.items()} for r in rows[1:]]


def read_cpl(path):
    text = path.read_bytes().decode("gbk")
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith('"Designator"'))
    return list(csv.DictReader(lines[start:]))


def is_through_hole(footprint):
    return re.search(r"(^|[-_])TH[_-]", footprint) is not None


def build():
    problems = []
    bom_rows = read_xlsx_rows(SRC_BOM)
    cpl_rows = read_cpl(SRC_CPL)
    cpl = {r["Designator"]: r for r in cpl_rows}
    if len(cpl) != len(cpl_rows):
        problems.append("duplicate designators in CPL")

    # ---- BOM (test points removed, R5 duplicate resolved) -----------------
    out_bom = []
    for row in bom_rows:
        if row["Footprint"] == TEST_POINT_FOOTPRINT:
            continue
        desigs = [d.strip() for d in row["Designator"].split(",")]
        if int(row["Quantity"]) != len(desigs):
            problems.append(f"BOM quantity != designator count: {row['Designator']}")
        fixed = []
        for d in desigs:
            new = RESOLVED_BOM_DESIGNATORS.get((d, row["Footprint"]), d)
            fixed.append(new)
        fixed.sort(key=natural_key)
        sides = set()
        for d in fixed:
            c = cpl.get(d)
            if c is None:
                problems.append(f"BOM designator {d} not in CPL")
                continue
            if c["Footprint"] != row["Footprint"]:
                problems.append(
                    f"{d}: footprint BOM {row['Footprint']} != CPL {c['Footprint']}"
                )
            sides.add("Top" if c["Layer"] == "TopLayer" else "Bottom")
        side = "Both" if len(sides) > 1 else (sides.pop() if sides else "")
        out_bom.append(
            {
                "Comment": row["Comment"],
                "Designator": ", ".join(fixed),
                "Footprint": row["Footprint"],
                "Quantity": str(len(fixed)),
                "Mounting": "THT" if is_through_hole(row["Footprint"]) else "SMT",
                "Side": side,
            }
        )
    out_bom.sort(key=lambda r: natural_key(r["Designator"].split(",")[0]))

    bom_set = [d for r in out_bom for d in r["Designator"].split(", ")]
    if len(bom_set) != len(set(bom_set)):
        problems.append("duplicate designator in order BOM")
    cpl_parts = {
        d: r for d, r in cpl.items() if r["Footprint"] != TEST_POINT_FOOTPRINT
    }
    only_bom = sorted(set(bom_set) - set(cpl_parts), key=natural_key)
    only_cpl = sorted(set(cpl_parts) - set(bom_set), key=natural_key)
    if only_bom:
        problems.append(f"only in BOM: {only_bom}")
    if only_cpl:
        problems.append(f"only in CPL: {only_cpl}")

    # ---- write BOM ---------------------------------------------------------
    buf = io.StringIO()
    w = csv.DictWriter(
        buf,
        fieldnames=["Comment", "Designator", "Footprint", "Quantity", "Mounting", "Side"],
        lineterminator="\n",
    )
    w.writeheader()
    w.writerows(out_bom)
    OUT_BOM.write_bytes(buf.getvalue().encode("utf-8"))

    # ---- write CPL ---------------------------------------------------------
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for d in sorted(cpl_parts, key=natural_key):
        r = cpl_parts[d]
        w.writerow(
            [
                d,
                r["Center-X(mm)"],
                r["Center-Y(mm)"],
                "Top" if r["Layer"] == "TopLayer" else "Bottom",
                r["Rotation"],
            ]
        )
    OUT_CPL.write_bytes(buf.getvalue().encode("utf-8"))

    # ---- write zip ---------------------------------------------------------
    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(ZIP_FILES):
            data = (SRC_GERBER / name).read_bytes()
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            z.writestr(info, data)

    # ---- checksums ---------------------------------------------------------
    lines = []
    for p in (OUT_BOM, OUT_CPL, OUT_ZIP):
        lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}")
    OUT_SUMS.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))

    # ---- verify the zip against the sources --------------------------------
    with zipfile.ZipFile(OUT_ZIP) as z:
        names = sorted(z.namelist())
        if names != sorted(ZIP_FILES):
            problems.append("zip contents differ from ZIP_FILES")
        for n in names:
            if z.read(n) != (SRC_GERBER / n).read_bytes():
                problems.append(f"zip member differs from source: {n}")

    print(f"CPL rows (all): {len(cpl_rows)}  test points: {len(cpl_rows) - len(cpl_parts)}")
    print(f"order CPL parts: {len(cpl_parts)}  order BOM parts: {len(bom_set)}")
    print(f"order BOM lines: {len(out_bom)}")
    print(f"zip members: {len(ZIP_FILES)}")
    return problems


if __name__ == "__main__":
    probs = build()
    if probs:
        print("PROBLEMS:", file=sys.stderr)
        for p in probs:
            print("  -", p, file=sys.stderr)
        sys.exit(1)
    print("OK: BOM and CPL designators match; zip members identical to sources.")

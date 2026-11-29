#!/usr/bin/env python3
"""Convert one worksheet of an .xlsx workbook to a Markdown table, standard library only."""
import argparse
import hashlib
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def col_index(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


CELL_REF = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
ROW_NUMBER = re.compile(r"[1-9][0-9]{0,6}")


def is_cell_ref(ref):
    m = CELL_REF.fullmatch(ref)
    return bool(m) and col_index(ref) <= 16383 and int(m.group(2)) <= 1048576


def is_row_number(text):
    return bool(ROW_NUMBER.fullmatch(text)) and int(text) <= 1048576


def col_letters(index):
    letters = ""
    n = index + 1
    while n:
        n, r = divmod(n - 1, 26)
        letters = chr(65 + r) + letters
    return letters


class SharedStringError(ValueError):
    pass


def si_text(si):
    parts = []
    for child in si:
        if child.tag == M + "t":
            parts.append(child.text or "")
        elif child.tag == M + "r":
            t = child.find(M + "t")
            parts.append((t.text or "") if t is not None else "")
    return "".join(parts)


def shared_strings(z):
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    return [si_text(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(M + "si")]


def sheet_parts(z):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target").lstrip("/") for r in rels.findall(P + "Relationship")}
    out = []
    for s in wb.find(M + "sheets").findall(M + "sheet"):
        t = target[s.get(R + "id")]
        out.append((s.get("name"), t if t.startswith("xl/") else "xl/" + t))
    return out


def cell_value(c, strings):
    if c.get("t") == "inlineStr":
        node = c.find(M + "is")
        return si_text(node) if node is not None else ""
    v = c.find(M + "v")
    if v is None or v.text is None:
        return ""
    if c.get("t") == "b" and v.text in ("0", "1"):
        return "TRUE" if v.text == "1" else "FALSE"
    if c.get("t") != "s":
        return v.text
    try:
        index = int(v.text)
    except ValueError:
        raise SharedStringError(f"holds {v.text!r}, which is not a shared string index")
    if not 0 <= index < len(strings):
        raise SharedStringError(f"points at shared string {index}, but the workbook holds {len(strings)}")
    return strings[index]


def read_sheet(path, sheet=None):
    with zipfile.ZipFile(path) as z:
        parts = sheet_parts(z)
        match = parts[:1] if sheet is None else [p for p in parts if p[0] == sheet]
        if not match:
            raise SystemExit(f"xlsx2md: no sheet named {sheet!r}; sheets are {[p[0] for p in parts]}")
        name, part = match[0]
        strings = shared_strings(z)
        root = ET.fromstring(z.read(part))
    rows, numbers, by_number, number = [], [], {}, 0
    for row in root.iter(M + "row"):
        if row.get("r") and not is_row_number(row.get("r")):
            raise SystemExit(f"xlsx2md: sheet {name!r} row ref {row.get('r')!r} is not a row number")
        number = int(row.get("r")) if row.get("r") else number + 1
        values, col = {}, -1
        for c in row.findall(M + "c"):
            if c.get("r") and not is_cell_ref(c.get("r")):
                raise SystemExit(f"xlsx2md: sheet {name!r} cell ref {c.get('r')!r} is not a cell reference")
            col = col_index(c.get("r")) if c.get("r") else col + 1
            try:
                value = cell_value(c, strings)
            except SharedStringError as e:
                raise SystemExit(f"xlsx2md: sheet {name!r} cell {col_letters(col)}{number} {e}")
            if value != "":
                values[col] = value
        cells = [values.get(i, "") for i in range(max(values) + 1)] if values else []
        rows.append(cells)
        numbers.append(number)
        by_number[number] = cells
    for merge in root.iter(M + "mergeCell"):
        ends = merge.get("ref").split(":") if merge.get("ref") is not None else []
        if not 1 <= len(ends) <= 2 or not all(is_cell_ref(e) for e in ends):
            raise SystemExit(f"xlsx2md: sheet {name!r} merge ref {merge.get('ref')!r} is not a cell range")
        first, last = ends[0], ends[-1]
        top, bottom = int(re.search(r"\d+", first).group(0)), int(re.search(r"\d+", last).group(0))
        left = col_index(first)
        origin = by_number.get(top, [])
        value = origin[left] if left < len(origin) else ""
        for n in range(top, bottom + 1):
            if n in by_number:
                cells = by_number[n]
                if value or left < len(cells):
                    cells.extend([""] * (left + 1 - len(cells)))
                    cells[left] = value
    width = max((len(r) for r in rows), default=0)
    return name, [r + [""] * (width - len(r)) for r in rows], numbers


def cell_md(text):
    return text.replace("\r\n", "\n").replace("|", "\\|").replace("\n", "<br>")


def to_markdown(rows):
    rows = [r for r in rows if any(v.strip() for v in r)]
    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    lines = ["| " + " | ".join(cell_md(h) for h in head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    lines += ["| " + " | ".join(cell_md(v) for v in r) + " |" for r in body]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("xlsx")
    p.add_argument("--sheet")
    p.add_argument("--list", action="store_true")
    p.add_argument("--out")
    a = p.parse_args(argv)
    if a.list:
        with zipfile.ZipFile(a.xlsx) as z:
            print("\n".join(n for n, _ in sheet_parts(z)))
        return 0
    name, rows, _ = read_sheet(a.xlsx, a.sheet)
    with open(a.xlsx, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    base = os.path.basename(a.xlsx)
    text = (f"# {os.path.splitext(base)[0]}\n\nConverted from `{base}`, sheet `{name}`, sha256 `{digest}`.\n\n"
            + to_markdown(rows))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

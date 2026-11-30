#!/usr/bin/env python3
"""Convert one worksheet of an .xlsx workbook to a Markdown table, standard library only."""
import argparse
import collections
import contextlib
import datetime
import hashlib
import io
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

try:
    import lzma
except ImportError:
    lzma = None

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/package/2006/relationships}"
STRICT_PREFIXES = (("{http://purl.oclc.org/ooxml/spreadsheetml/main}", M),
                   ("{http://purl.oclc.org/ooxml/officeDocument/relationships}", R))


def to_transitional(root):
    def swap(name):
        for strict, transitional in STRICT_PREFIXES:
            if name.startswith(strict):
                return transitional + name[len(strict):]
        return name

    if not any(root.tag.startswith(strict) for strict, _ in STRICT_PREFIXES):
        return root
    for el in root.iter():
        el.tag = swap(el.tag)
        for key in list(el.attrib):
            new = swap(key)
            if new != key:
                el.attrib[new] = el.attrib.pop(key)
    return root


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


UNPACK_ERRORS = ((zipfile.BadZipFile, zlib.error, OSError, EOFError, RuntimeError, NotImplementedError,
                  ValueError)
                 + ((lzma.LZMAError,) if lzma else ()))


class PackageError(Exception):
    pass


MAX_PART_BYTES = 256 * 1024 * 1024
MAX_MEMBERS = 100_000


def read_bounded(z, part):
    buf = bytearray()
    try:
        if z.getinfo(part).compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise NotImplementedError("only stored and deflated members are read")
        with z.open(part) as fh:
            while True:
                chunk = fh.read(1 << 20)
                if not chunk:
                    break
                if len(buf) + len(chunk) > MAX_PART_BYTES:
                    raise PackageError(f"part {part!r} unpacks past {MAX_PART_BYTES / 1048576:g} MiB")
                buf += chunk
    except UNPACK_ERRORS as e:
        raise PackageError(f"part {part!r} cannot be unpacked ({e})")
    return buf


def read_part(z, part):
    if part not in z.namelist():
        raise PackageError(f"missing part {part!r}")
    data = read_bounded(z, part)
    try:
        return to_transitional(ET.fromstring(data))
    except (ET.ParseError, LookupError, ValueError) as e:
        raise PackageError(f"part {part!r} is not readable XML ({e})")


@contextlib.contextmanager
def open_package(source, name=None):
    if name is None:
        name = os.path.basename(source)
    try:
        try:
            z = zipfile.ZipFile(source)
        except (OSError, ValueError, NotImplementedError) as e:
            raise SystemExit(f"xlsx2md: {name}: {getattr(e, 'strerror', None) or e}")
        with z:
            n = len(z.infolist())
            if n > MAX_MEMBERS:
                raise PackageError(f"package has {n} members, past the limit of {MAX_MEMBERS}")
            counts = collections.Counter(z.namelist())
            for member in sorted(counts):
                if counts[member] > 1:
                    raise PackageError(f"member {member!r} appears {counts[member]} times")
            yield z
    except zipfile.BadZipFile as e:
        if str(e) == "File is not a zip file":
            raise SystemExit(f"xlsx2md: {name} is not an xlsx (zip) file")
        raise SystemExit(f"xlsx2md: {name} is not an xlsx (zip) file ({e})")
    except PackageError as e:
        raise SystemExit(f"xlsx2md: {name}: {e}")


def shared_strings(z):
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    return [si_text(si) for si in read_part(z, "xl/sharedStrings.xml").findall(M + "si")]


BUILTIN_DATE_SHAPES = {
    **dict.fromkeys((*range(14, 18), 27, 28, 29, 30, 31, 36, 50, 51, 54, 57, 58, 71, 72, 73, 74, 81),
                    (True, False, False)),
    **dict.fromkeys((18, 20, 32, 75), (False, True, False)),
    **dict.fromkeys((19, 21, 33, 45, 47, 76, 78, 80), (False, True, True)),
    **dict.fromkeys((22, 77), (True, True, False)),
}


def format_shape(code):
    section = re.match(r'(?:"[^"]*"|\\.|_.|\*.|\[[^\]]*\]|[^;"\\_*])*', code, re.S).group()
    section = re.sub(r'"[^"]*"|\\.|_.|\*.|(\[[^\]]*\])', lambda m: m.group(1) or "", section, flags=re.S)
    if re.search(r"\[(h+|m+|s+)\]", section, re.I):
        return None
    rest = re.sub(r"\[[^\]]*\]", "", section).lower()
    if not re.search(r"[dmyhs]", rest):
        return None
    has_time = "h" in rest or "s" in rest
    return ("d" in rest or "y" in rest or ("m" in rest and not has_time), has_time, "s" in rest)


def as_int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def date_shapes(z):
    if "xl/styles.xml" not in z.namelist():
        return []
    try:
        root = to_transitional(ET.fromstring(read_bounded(z, "xl/styles.xml")))
    except (ET.ParseError, LookupError, ValueError, PackageError) + UNPACK_ERRORS:
        return []
    custom = {}
    numfmts = root.find(M + "numFmts")
    for nf in (numfmts.findall(M + "numFmt") if numfmts is not None else []):
        fmt_id = as_int(nf.get("numFmtId"))
        if fmt_id is not None:
            custom[fmt_id] = format_shape(nf.get("formatCode") or "")
    xfs = root.find(M + "cellXfs")
    if xfs is None:
        return []
    shapes = []
    for xf in xfs.findall(M + "xf"):
        fmt_id = as_int(xf.get("numFmtId"))
        if fmt_id is None:
            shapes.append(None)
        elif fmt_id in custom:
            shapes.append(custom[fmt_id])
        else:
            shapes.append(BUILTIN_DATE_SHAPES.get(fmt_id))
    return shapes


EPOCH_1900 = datetime.datetime(1899, 12, 30)


def workbook_epoch(z):
    pr = read_part(z, "xl/workbook.xml").find(M + "workbookPr")
    if pr is not None and pr.get("date1904") in ("1", "true"):
        return datetime.datetime(1904, 1, 1)
    return EPOCH_1900


def render_date(d, shape):
    shows_date, shows_time, shows_seconds = shape
    parts = []
    if shows_date:
        parts.append(f"{d.year:04d}-{d.month:02d}-{d.day:02d}")
    if shows_time:
        parts.append(f"{d.hour:02d}:{d.minute:02d}" + (f":{d.second:02d}" if shows_seconds else ""))
    return " ".join(parts)


def render_serial_date(d, shape, epoch):
    if epoch != EPOCH_1900 or not shape[0]:
        return render_date(d, shape)
    day = (d - epoch).days
    if day >= 61:
        return render_date(d, shape)
    if day == 0:
        date = "1900-01-00"
    elif day == 60:
        date = "1900-02-29"
    else:
        date = render_date(datetime.datetime(1899, 12, 31) + datetime.timedelta(days=day), (True, False, False))
    time = render_date(d, (False,) + tuple(shape[1:]))
    return f"{date} {time}" if time else date


def date_only(shape):
    return shape is not None and shape[0] and not shape[1]


def date_text(text, shape, epoch):
    try:
        if epoch == EPOCH_1900 and shape[0] and float(text) < 0:
            return text
        if date_only(shape):
            d = epoch + datetime.timedelta(milliseconds=round(float(text) * 86400000))
        else:
            d = epoch + datetime.timedelta(seconds=round(float(text) * 86400))
    except (ValueError, OverflowError):
        return text
    return render_serial_date(d, shape, epoch)


ISO_DATE = re.compile(r"(?:([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]+))?)?)?"
                      r"|T?([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]+))?)?)(?:Z|[+-][0-9]{2}:[0-9]{2})?")


def iso_date_text(text, shape, epoch):
    m = ISO_DATE.fullmatch(text)
    if m is None:
        return text
    year, month, day, hour, minute, second, fraction, t_hour, t_minute, t_second, t_fraction = m.groups()
    time_only = year is None
    if time_only:
        hour, minute, second, fraction = t_hour, t_minute, t_second, t_fraction
    try:
        if time_only:
            d = epoch.replace(hour=int(hour), minute=int(minute), second=int(second or 0))
        else:
            d = datetime.datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0),
                                  int(second or 0))
        unrounded = d
        if fraction and not date_only(shape):
            d += datetime.timedelta(seconds=round(float("0." + fraction)))
    except (ValueError, OverflowError):
        return text
    if shape is not None:
        return render_serial_date(unrounded if date_only(shape) else d, shape, epoch if time_only else None)
    if time_only:
        return render_date(d, (False, True, d.second != 0))
    shows_time = d.time() != datetime.time(0) or d.date() != unrounded.date()
    return render_date(d, (True, shows_time, d.second != 0))


def sheet_parts(z):
    wb = read_part(z, "xl/workbook.xml")
    rels = read_part(z, "xl/_rels/workbook.xml.rels")
    target = {r.get("Id"): r.get("Target").lstrip("/") for r in rels.findall(P + "Relationship")
              if r.get("Target") is not None}
    sheets = wb.find(M + "sheets")
    out = []
    for s in sheets.findall(M + "sheet") if sheets is not None else []:
        rid = s.get(R + "id")
        if rid not in target:
            raise PackageError(f"sheet {s.get('name')!r} has no relationship {rid!r}")
        t = target[rid]
        out.append((s.get("name"), t if t.startswith("xl/") else "xl/" + t))
    return out


def cell_value(c, strings, shapes=(), epoch=EPOCH_1900):
    if c.get("t") == "inlineStr":
        node = c.find(M + "is")
        return si_text(node) if node is not None else ""
    v = c.find(M + "v")
    if v is None or v.text is None:
        return ""
    if c.get("t") == "b" and v.text in ("0", "1"):
        return "TRUE" if v.text == "1" else "FALSE"
    i = as_int(c.get("s"))
    shape = shapes[i] if i is not None and 0 <= i < len(shapes) else None
    if c.get("t") == "d":
        return iso_date_text(v.text, shape, epoch)
    if c.get("t") in (None, "n") and shape is not None:
        return date_text(v.text, shape, epoch)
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
    with open_package(path) as z:
        return sheet_rows(z, sheet)


def sheet_rows(z, sheet):
    parts = sheet_parts(z)
    match = parts[:1] if sheet is None else [p for p in parts if p[0] == sheet]
    if not match:
        raise SystemExit(f"xlsx2md: no sheet named {sheet!r}; sheets are {[p[0] for p in parts]}")
    name, part = match[0]
    strings = shared_strings(z)
    shapes = date_shapes(z)
    epoch = workbook_epoch(z)
    root = read_part(z, part)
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
                value = cell_value(c, strings, shapes, epoch)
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
        with open_package(a.xlsx) as z:
            print("\n".join(n for n, _ in sheet_parts(z)))
        return 0
    base = os.path.basename(a.xlsx)
    try:
        with open(a.xlsx, "rb") as fh:
            data = fh.read()
    except OSError as e:
        raise SystemExit(f"xlsx2md: {base}: {e.strerror or e}")
    digest = hashlib.sha256(data).hexdigest()
    with open_package(io.BytesIO(data), base) as z:
        name, rows, _ = sheet_rows(z, a.sheet)
    text = (f"# {os.path.splitext(base)[0]}\n\nConverted from `{base}`, sheet `{name}`, sha256 `{digest}`.\n\n"
            + to_markdown(rows))
    if a.out:
        try:
            with open(a.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError as e:
            raise SystemExit(f"xlsx2md: cannot write {a.out}: {e.strerror or e}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

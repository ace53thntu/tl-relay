import contextlib
import hashlib
import io
import json
import os
import re
import struct
import sys
import tempfile
import unittest
import warnings
import zipfile
from unittest import mock
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xlsx2md as x

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
RNS = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
STRICT = (("http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://purl.oclc.org/ooxml/spreadsheetml/main"),
          ("http://schemas.openxmlformats.org/officeDocument/2006/relationships",
           "http://purl.oclc.org/ooxml/officeDocument/relationships"))


def make_xlsx(path, sheets):
    """sheets is a list of (name, rows[, merges]); a tuple cell is rich text, a None row writes no row."""
    strings, index = [], {}

    def sid(value):
        if isinstance(value, tuple):
            xml = "".join(f"<r><t>{escape(t)}</t></r>" for t in value)
        else:
            xml = f'<t xml:space="preserve">{escape(value)}</t>'
        if xml not in index:
            index[xml] = len(strings)
            strings.append(xml)
        return index[xml]

    with zipfile.ZipFile(path, "w") as z:
        sheet_tags, rels = [], []
        for i, (name, rows, *rest) in enumerate(sheets, 1):
            merges = rest[0] if rest else []
            rels.append(f'<Relationship Id="rId{i}" Type="{REL}" Target="worksheets/sheet{i}.xml"/>')
            sheet_tags.append(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
            body = []
            for r, row in enumerate(rows, 1):
                if row is None:
                    continue
                cells = "".join(f'<c r="{chr(65 + c)}{r}" t="s"><v>{sid(v)}</v></c>'
                                for c, v in enumerate(row) if v != "")
                body.append(f'<row r="{r}">{cells}</row>')
            merge_xml = ""
            if merges:
                refs = "".join(f'<mergeCell ref="{m}"/>' for m in merges)
                merge_xml = f'<mergeCells count="{len(merges)}">{refs}</mergeCells>'
            z.writestr(f"xl/worksheets/sheet{i}.xml",
                       f'<?xml version="1.0"?><worksheet {NS}><sheetData>{"".join(body)}</sheetData>{merge_xml}</worksheet>')
        z.writestr("xl/workbook.xml",
                   f'<?xml version="1.0"?><workbook {NS} {RNS}><sheets>{"".join(sheet_tags)}</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'relationships">' + "".join(rels) + "</Relationships>")
        z.writestr("xl/sharedStrings.xml",
                   f'<?xml version="1.0"?><sst {NS}>' + "".join(f"<si>{s}</si>" for s in strings) + "</sst>")


class Xlsx2MdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "w.xlsx")
        make_xlsx(self.path, [
            ("Summary", [["x"]]),
            ("User stories", [["No.", "Scenario", "Rule"],
                              ["1", "Given a\nWhen b", "a | b"],
                              ["2", ("rich ", "text"), ""]]),
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def strict_twin(self, path):
        twin = os.path.join(self.tmp.name, "strict.xlsx")
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(twin, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                for transitional, strict in STRICT:
                    data = data.replace(transitional.encode(), strict.encode())
                dst.writestr(name, data)
        return twin

    def test_reads_a_named_sheet_with_gaps_newlines_pipes_and_rich_runs(self):
        name, rows, _ = x.read_sheet(self.path, "User stories")
        self.assertEqual(name, "User stories")
        self.assertEqual(rows, [["No.", "Scenario", "Rule"], ["1", "Given a\nWhen b", "a | b"], ["2", "rich text", ""]])

    def test_reads_the_first_sheet_by_default_and_fails_on_an_unknown_one(self):
        self.assertEqual(x.read_sheet(self.path)[0], "Summary")
        with self.assertRaises(SystemExit):
            x.read_sheet(self.path, "Nope")

    def test_markdown_escapes_cells_drops_blank_rows_and_uses_the_spaced_delimiter(self):
        md = x.to_markdown([["No.", "Scenario"], ["1", "Given a\nWhen b | c"], ["", ""]])
        self.assertEqual(md, "| No. | Scenario |\n| --- | --- |\n| 1 | Given a<br>When b \\| c |\n")

    def read(self, rows, merges):
        path = os.path.join(self.tmp.name, "m.xlsx")
        make_xlsx(path, [("S", rows, merges)])
        return x.read_sheet(path)[1]

    def test_fills_a_vertical_merge_with_its_top_value(self):
        rows = self.read([["No.", "Story", "Scenario"], ["1", "US-01", "s1"], ["2", "", "s2"], ["3", "", "s3"]], ["B2:B4"])
        self.assertEqual(rows[1:], [["1", "US-01", "s1"], ["2", "US-01", "s2"], ["3", "US-01", "s3"]])

    def test_fills_a_block_merge(self):
        rows = self.read([["A", "B", "C"], ["x", "", "y"], ["", "", "z"]], ["A2:B3"])
        self.assertEqual(rows, [["A", "B", "C"], ["x", "", "y"], ["x", "", "z"]])

    def test_an_empty_top_cell_blanks_the_range(self):
        rows = self.read([["A", "B"], ["", "1"], ["stale", "2"]], ["A2:A3"])
        self.assertEqual(rows, [["A", "B"], ["", "1"], ["", "2"]])

    def test_leaves_a_single_cell_merge_unchanged(self):
        rows = self.read([["A", "B"], ["x", "y"]], ["A2:A2"])
        self.assertEqual(rows, [["A", "B"], ["x", "y"]])

    def test_fills_by_row_number_when_the_sheet_omits_a_row(self):
        rows = self.read([["No.", "Story"], ["1", "US-01"], None, ["3", ""], ["4", ""]], ["B2:B4"])
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["3", "US-01"], ["4", ""]])

    def test_numbers_a_row_without_r_after_the_previous_one(self):
        path = os.path.join(self.tmp.name, "m.xlsx")
        make_xlsx(path, [("S", [["No.", "Story"], ["1", "US-01"], ["2", ""]], ["B2:B3"])])
        with zipfile.ZipFile(path) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        parts["xl/worksheets/sheet1.xml"] = re.sub(rb'<row r="\d+">', b"<row>", parts["xl/worksheets/sheet1.xml"])
        with zipfile.ZipFile(path, "w") as z:
            for n, data in parts.items():
                z.writestr(n, data)
        self.assertEqual(x.read_sheet(path)[1], [["No.", "Story"], ["1", "US-01"], ["2", "US-01"]])
        self.assertEqual(x.read_sheet(path)[2], [1, 2, 3])

    def test_a_horizontal_merge_fills_only_its_first_column(self):
        rows = self.read([["A"], ["x"]], ["A2:C2"])
        self.assertEqual(rows, [["A"], ["x"]])

    def test_an_empty_merge_right_of_the_data_does_not_widen(self):
        rows = self.read([["No.", "Story"], ["1", "US-01"], ["2", "US-02"]], ["F1:H2"])
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["2", "US-02"]])

    def test_an_empty_merge_blanks_only_rows_that_reach_its_column(self):
        rows = self.read([["A", "B", "C"], ["x"], ["y", "z", "stale"]], ["C2:C3"])
        self.assertEqual(rows, [["A", "B", "C"], ["x", "", ""], ["y", "z", ""]])

    def test_an_empty_whole_column_merge_does_not_widen(self):
        rows = self.read([["No.", "Story"], ["1", "US-01"], ["2", "US-02"]], ["XFD1:XFD2"])
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["2", "US-02"]])

    def read_raw(self, rows_xml, merges_xml="", strings=True, parts=None):
        path = os.path.join(self.tmp.name, "i.xlsx")
        make_xlsx(path, [("S", [["No."]])])
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        files["xl/worksheets/sheet1.xml"] = (
            f'<?xml version="1.0"?><worksheet {NS}><sheetData>{rows_xml}</sheetData>{merges_xml}</worksheet>'
        ).encode()
        files.update({n: t.encode() for n, t in (parts or {}).items()})
        with zipfile.ZipFile(path, "w") as z:
            for n, data in files.items():
                if strings or n != "xl/sharedStrings.xml":
                    z.writestr(n, data)
        return x.read_sheet(path)[1]

    def test_reads_plain_rich_and_empty_inline_strings(self):
        rows = self.read_raw(
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Story</t></is></c>'
            '<c r="C1"><v>3</v></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><r><t>rich </t></r><r><t>text</t></r></is></c>'
            '<c r="B2" t="inlineStr"/></row>')
        self.assertEqual(rows, [["No.", "Story", "3"], ["rich text", "", ""]])

    def test_fills_a_merge_whose_top_cell_is_an_inline_string(self):
        rows = self.read_raw(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>No.</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>Story</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>1</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>US-01</t></is></c></row>'
            '<row r="3"><c r="A3" t="inlineStr"><is><t>2</t></is></c></row>',
            '<mergeCells count="1"><mergeCell ref="B2:B3"/></mergeCells>')
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["2", "US-01"]])

    def test_places_cells_without_r_by_position(self):
        rows = self.read_raw(
            '<row r="1"><c t="inlineStr"><is><t>No.</t></is></c><c t="inlineStr"><is><t>Story</t></is></c></row>'
            '<row r="2"><c r="B2" t="inlineStr"><is><t>x</t></is></c><c t="inlineStr"><is><t>y</t></is></c></row>'
            '<row r="3"><c><v>1</v></c><c r="D3"><v>4</v></c><c><v>5</v></c></row>')
        self.assertEqual(rows, [["No.", "Story", "", "", ""],
                                ["", "x", "y", "", ""],
                                ["1", "", "", "4", "5"]])

    def test_fills_a_merge_over_cells_without_r(self):
        rows = self.read_raw(
            '<row r="1"><c t="inlineStr"><is><t>No.</t></is></c><c t="inlineStr"><is><t>Story</t></is></c></row>'
            '<row r="2"><c><v>1</v></c><c t="inlineStr"><is><t>US-01</t></is></c></row>'
            '<row r="3"><c><v>2</v></c></row>',
            '<mergeCells count="1"><mergeCell ref="B2:B3"/></mergeCells>')
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["2", "US-01"]])

    def test_a_styled_empty_cell_does_not_widen_its_row(self):
        rows = self.read_raw(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>No.</t></is></c><c r="B1" t="inlineStr"><is><t>Story</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>Notes</t></is></c><c r="E1" s="3"/></row>'
            '<row r="2"><c r="A2"><v>1</v></c><c r="B2" s="3"/><c r="C2" t="inlineStr"><is><t> </t></is></c>'
            '<c r="D2" s="3"/></row>'
            '<row r="3"><c r="A3"><v>2</v></c><c r="C3" s="3"/></row>')
        self.assertEqual(rows, [["No.", "Story", "Notes"], ["1", "", " "], ["2", "", ""]])

    def test_a_cell_without_r_counts_past_a_styled_empty_cell(self):
        rows = self.read_raw(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>No.</t></is></c><c s="3"/><c><v>3</v></c></row>')
        self.assertEqual(rows, [["No.", "", "3"]])

    def test_a_styled_empty_cell_under_an_empty_merge_does_not_widen(self):
        rows = self.read_raw(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>No.</t></is></c><c r="B1" t="inlineStr"><is><t>Story</t></is></c></row>'
            '<row r="2"><c r="A2"><v>1</v></c><c r="C2" s="3"/></row>'
            '<row r="3"><c r="A3"><v>2</v></c><c r="C3" s="3"/></row>',
            '<mergeCells count="1"><mergeCell ref="C2:C3"/></mergeCells>')
        self.assertEqual(rows, [["No.", "Story"], ["1", ""], ["2", ""]])

    def test_gen_register_keeps_rows_under_a_merged_story(self):
        import gen_register as g
        cols = {"number": "No.", "title": "Title", "impact": "Change impact", "scenario": "Scenario", "rule": "Rule and message"}
        rows = self.read([["No.", "Old ID", "Title", "Change impact", "Criterion", "Scenario", "Rule and message"],
                          ["1", "US-01", "A", "Low", "US-01-AC1a", "x", "y"],
                          ["2", "", "A", "Low", "US-01-AC2a", "x2", "y2"]], ["B2:B3"])
        blocks, criteria, skipped = g.build(rows, cols, id_col="Criterion", story_col="Old ID")
        self.assertEqual([(c["id"], c["story"]) for c in criteria], [("US-01-AC1a", "US-01"), ("US-01-AC2a", "US-01")])
        self.assertEqual(skipped, [])

    def test_a_merged_divider_row_is_skipped_by_gen_register(self):
        import gen_register as g
        cols = {"number": "No.", "title": "Title", "impact": "Change impact", "scenario": "Scenario", "rule": "Rule and message"}
        rows = self.read([["No.", "Old ID", "Title", "Change impact", "Criterion", "Scenario", "Rule and message"],
                          ["Module: Login", "", "", "", "", "", ""],
                          ["1", "US-01", "A", "Low", "US-01-AC1a", "x", "y"]], ["A2:G2"])
        blocks, criteria, skipped = g.build(rows, cols, id_col="Criterion", story_col="Old ID")
        self.assertEqual([(c["id"], c["story"]) for c in criteria], [("US-01-AC1a", "US-01")])
        self.assertEqual(skipped, [2])

    def test_returns_the_sheet_row_number_of_each_row(self):
        path = os.path.join(self.tmp.name, "n.xlsx")
        make_xlsx(path, [("S", [None, ["No.", "Story"], ["1", "US-01"], None, None, ["2", "US-02"]])])
        _, rows, numbers = x.read_sheet(path)
        self.assertEqual(rows, [["No.", "Story"], ["1", "US-01"], ["2", "US-02"]])
        self.assertEqual(numbers, [2, 3, 6])

    def test_gen_register_reports_the_real_sheet_row(self):
        import gen_register as g
        path = os.path.join(self.tmp.name, "g.xlsx")
        jsonl = os.path.join(self.tmp.name, "g.jsonl")
        make_xlsx(path, [("S", [None,
                                ["No.", "Old ID", "Title", "Change impact", "Criterion", "Scenario", "Rule and message"],
                                ["1", "US-01", "A", "Low", "US-01-AC1a", "x", "y"],
                                None,
                                ["2", "US-01", "A", "Low", "US-01-AC2a", "x2", "y2"],
                                ["3", "US-05", "B", "Low", "", "", ""]])])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            g.main([path, "--id-col", "Criterion", "--story-col", "Old ID", "--jsonl", jsonl])
        with open(jsonl, encoding="utf-8") as fh:
            self.assertEqual([json.loads(line)["sheet_row"] for line in fh], [3, 5])
        self.assertEqual(json.loads(out.getvalue())["skipped_rows"], [6])

    def assert_stops(self, text, rows_xml, strings=True):
        with self.assertRaises(SystemExit) as cm:
            self.read_raw(rows_xml, strings=strings)
        self.assertEqual(cm.exception.code, text)

    def test_stops_on_a_shared_string_index_past_the_end(self):
        self.assert_stops("xlsx2md: sheet 'S' cell B1 points at shared string 1, but the workbook holds 1",
                          '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>')

    def test_stops_on_a_negative_shared_string_index(self):
        self.assert_stops("xlsx2md: sheet 'S' cell C3 points at shared string -1, but the workbook holds 1",
                          '<row r="3"><c r="C3" t="s"><v>-1</v></c></row>')

    def test_stops_when_the_workbook_has_no_shared_strings(self):
        self.assert_stops("xlsx2md: sheet 'S' cell A1 points at shared string 0, but the workbook holds 0",
                          '<row r="1"><c r="A1" t="s"><v>0</v></c></row>', strings=False)

    def test_stops_on_a_shared_string_index_that_is_not_a_number(self):
        self.assert_stops("xlsx2md: sheet 'S' cell A2 holds 'x1', which is not a shared string index",
                          '<row r="2"><c r="A2" t="s"><v>x1</v></c></row>')

    def test_names_the_placed_cell_when_cell_and_row_lack_r(self):
        self.assert_stops("xlsx2md: sheet 'S' cell B5 points at shared string 5, but the workbook holds 1",
                          '<row r="4"><c t="s"><v>0</v></c></row><row><c t="s"><v>0</v></c><c t="s"><v>5</v></c></row>')

    def test_names_a_column_past_z(self):
        self.assert_stops("xlsx2md: sheet 'S' cell AA7 points at shared string 9, but the workbook holds 1",
                          '<row r="7"><c r="AA7" t="s"><v>9</v></c></row>')

    def test_a_shared_string_cell_without_a_value_reads_empty(self):
        rows = self.read_raw('<row r="1"><c r="A1" t="s"/><c r="B1" t="s"><v></v></c><c r="C1" t="s"><v>0</v></c></row>')
        self.assertEqual(rows, [["", "", "No."]])

    def test_a_bad_reference_writes_no_output(self):
        import gen_register as g
        path = os.path.join(self.tmp.name, "i.xlsx")
        out, jsonl = os.path.join(self.tmp.name, "i.md"), os.path.join(self.tmp.name, "i.jsonl")
        text = "xlsx2md: sheet 'S' cell A1 points at shared string 3, but the workbook holds 1"
        with self.assertRaises(SystemExit):
            self.read_raw('<row r="1"><c r="A1" t="s"><v>3</v></c></row>')
        for run in (lambda: x.main([path, "--out", out]),
                    lambda: g.main([path, "--mint", "S", "--jsonl", jsonl])):
            with self.assertRaises(SystemExit) as cm:
                run()
            self.assertEqual(cm.exception.code, text)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def assert_ref_stops(self, text, rows_xml, merges_xml=""):
        with self.assertRaises(SystemExit) as cm:
            self.read_raw(rows_xml, merges_xml)
        self.assertEqual(cm.exception.code, text)

    def test_stops_on_a_malformed_cell_ref(self):
        for r in ("a1", "1A", "A", "AB12x", "A01", "A0", "XFE1", "A1048577", "AAAA1", "A" + "1" * 5000):
            with self.subTest(r=r):
                self.assert_ref_stops(f"xlsx2md: sheet 'S' cell ref {r!r} is not a cell reference",
                                      f'<row r="1"><c r="{r}"><v>1</v></c></row>')

    def test_stops_on_a_malformed_row_ref(self):
        for r in ("x", "1.0", "0", "-3", "01", "1048577", "1" * 5000):
            with self.subTest(r=r):
                self.assert_ref_stops(f"xlsx2md: sheet 'S' row ref {r!r} is not a row number",
                                      f'<row r="{r}"><c><v>1</v></c></row>')

    def test_stops_on_a_malformed_merge_ref(self):
        for ref in ("A1:B", "a1:B2", "A1:B2:C3", "A1-B2", "XFE1:XFE2", "A1:"):
            with self.subTest(ref=ref):
                self.assert_ref_stops(f"xlsx2md: sheet 'S' merge ref {ref!r} is not a cell range",
                                      '<row r="1"><c r="A1"><v>1</v></c></row>',
                                      f'<mergeCells count="1"><mergeCell ref="{ref}"/></mergeCells>')
        self.assert_ref_stops("xlsx2md: sheet 'S' merge ref None is not a cell range",
                              '<row r="1"><c r="A1"><v>1</v></c></row>',
                              '<mergeCells count="1"><mergeCell/></mergeCells>')

    def test_reads_the_last_cell_excel_allows(self):
        rows = self.read_raw('<row r="1"><c r="XFD1"><v>1</v></c></row>'
                             '<row r="1048576"><c r="XFD1048576"><v>2</v></c></row>',
                             '<mergeCells count="1"><mergeCell ref="XFD1:XFD1048576"/></mergeCells>')
        self.assertEqual([(len(r), r[-1]) for r in rows], [(16384, "1"), (16384, "1")])

    def test_a_malformed_ref_writes_no_output(self):
        import gen_register as g
        path = os.path.join(self.tmp.name, "i.xlsx")
        out, jsonl = os.path.join(self.tmp.name, "i.md"), os.path.join(self.tmp.name, "i.jsonl")
        text = "xlsx2md: sheet 'S' cell ref 'a1' is not a cell reference"
        with self.assertRaises(SystemExit):
            self.read_raw('<row r="1"><c r="a1"><v>1</v></c></row>')
        for run in (lambda: x.main([path, "--out", out]),
                    lambda: g.main([path, "--mint", "S", "--jsonl", jsonl])):
            with self.assertRaises(SystemExit) as cm:
                run()
            self.assertEqual(cm.exception.code, text)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def test_reads_boolean_cells_as_true_and_false(self):
        rows = self.read_raw('<row r="1"><c r="A1" t="b"><v>1</v></c><c r="B1" t="b"><v>0</v></c>'
                             '<c r="C1" t="b"><v>2</v></c><c r="D1"><v>1</v></c></row>')
        self.assertEqual(rows, [["TRUE", "FALSE", "2", "1"]])

    def read_dated(self, cells_xml, xf_ids, custom=(), workbook_pr=""):
        fmts = "".join(f'<numFmt numFmtId="{i}" formatCode="{escape(code, {chr(34): "&quot;"})}"/>'
                       for i, code in custom)
        xfs = "".join(f'<xf numFmtId="{i}"/>' for i in xf_ids)
        styles = (f'<?xml version="1.0"?><styleSheet {NS}><numFmts count="{len(custom)}">{fmts}</numFmts>'
                  f'<cellXfs count="{len(xf_ids)}">{xfs}</cellXfs></styleSheet>')
        workbook = (f'<?xml version="1.0"?><workbook {NS} {RNS}>{workbook_pr}'
                    '<sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
        return self.read_raw(f'<row r="1">{cells_xml}</row>',
                             parts={"xl/styles.xml": styles, "xl/workbook.xml": workbook})[0]

    def test_reads_date_formatted_cells_as_iso_text(self):
        xf_ids = [0, 14, 22, 21, 164, 165, 166, 2, 167, 45, 20, 168, 169]
        custom = [(164, "dd\\-mmm\\-yy"), (165, "yyyy\\-mm\\-dd\\ hh:mm"), (166, "[h]:mm"),
                  (167, '"day" 0'), (168, "yyyy-mm-dd hh:mm:ss"), (169, "[hh]:mm")]
        cells = [(0, "46355"), (1, "46355"), (2, "46355.604166666664"), (3, "46355.604166666664"),
                 (4, "46355"), (5, "46355.75"), (6, "1.5"), (7, "46355"), (8, "3"),
                 (9, "0.5000069444444445"), (10, "0.5000046296296297"), (11, "46355.604166666664"),
                 (1, "abc"), (1, "2958466"), (99, "46355"),
                 (10, "0.5004629629629629"), (12, "1.5"), (-1, "46355"), (1, "-693593")]
        xml = "".join(f'<c r="{x.col_letters(i)}1" s="{s}"><v>{v}</v></c>' for i, (s, v) in enumerate(cells))
        xml += f'<c r="{x.col_letters(len(cells))}1" s="1" t="n"><v>46355</v></c>'
        self.assertEqual(self.read_dated(xml, xf_ids, custom),
                         ["46355", "2026-11-29", "2026-11-29 14:30", "14:30:00",
                          "2026-11-29", "2026-11-29 18:00", "1.5", "46355", "3",
                          "12:00:01", "12:00", "2026-11-29 14:30:00",
                          "abc", "2958466", "46355",
                          "12:00", "1.5", "46355", "-693593", "2026-11-29"])

    def test_an_explicit_numfmt_overrides_a_builtin_id(self):
        self.assertEqual(self.read_dated('<c r="A1" s="0"><v>46355</v></c>', [14], [(14, "0.00")]), ["46355"])
        self.assertEqual(self.read_dated('<c r="A1" s="0"><v>46355</v></c>', [31], [(31, "0.00")]), ["46355"])

    def test_reads_locale_builtin_date_ids_as_iso_text(self):
        expected = {**dict.fromkeys((27, 28, 29, 30, 31, 36, 50, 51, 54, 57, 58, 71, 72, 73, 74, 81), "2026-11-29"),
                    **dict.fromkeys((32, 75), "14:30"),
                    **dict.fromkeys((33, 76, 78, 80), "14:30:00"),
                    77: "2026-11-29 14:30"}
        for fmt_id, text in expected.items():
            with self.subTest(fmt_id=fmt_id):
                self.assertEqual(self.read_dated('<c r="A1" s="0"><v>46355.604166666664</v></c>', [fmt_id]), [text])

    def test_reads_ambiguous_elapsed_and_thai_number_ids_as_numbers(self):
        for fmt_id in (34, 35, 52, 53, 55, 56, 79, 59, 60, 61, 62, 67, 68, 69, 70):
            with self.subTest(fmt_id=fmt_id):
                self.assertEqual(self.read_dated('<c r="A1" s="0"><v>46355.604166666664</v></c>', [fmt_id]),
                                 ["46355.604166666664"])

    def test_reads_numbers_when_styles_lack_cellxfs_or_a_numfmtid(self):
        for styles in (f'<?xml version="1.0"?><styleSheet {NS}/>',
                       f'<?xml version="1.0"?><styleSheet {NS}><cellXfs count="1"><xf/></cellXfs></styleSheet>',
                       f'<?xml version="1.0"?><styleSheet {NS}><cellXfs count="1"><xf numFmtId="x"/></cellXfs></styleSheet>',
                       "<not xml",
                       '<?xml version="1.0" encoding="bogus"?><styleSheet/>',
                       '<?xml version="1.0" encoding="utf-32"?><styleSheet/>'):
            with self.subTest(styles=styles):
                rows = self.read_raw('<row r="1"><c r="A1" s="0"><v>46355</v></c></row>',
                                     parts={"xl/styles.xml": styles})
                self.assertEqual(rows, [["46355"]])

    def test_a_semicolon_inside_quoted_text_does_not_split_the_format(self):
        custom = [(164, '0.00 "hrs; total"'), (165, '"Items; "0')]
        for fmt_id, _ in custom:
            with self.subTest(fmt_id=fmt_id):
                self.assertEqual(self.read_dated('<c r="A1" s="0"><v>1.5</v></c>', [fmt_id], custom), ["1.5"])

    def test_an_elapsed_block_inside_quotes_does_not_block_a_date(self):
        self.assertEqual(self.read_dated('<c r="A1" s="0"><v>46355</v></c>', [164], [(164, '"[h] "yyyy-mm-dd')]),
                         ["2026-11-29"])

    def test_a_dxf_numfmt_does_not_override_a_cell_format(self):
        styles = (f'<?xml version="1.0"?><styleSheet {NS}>'
                  '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/></numFmts>'
                  '<cellXfs count="1"><xf numFmtId="164"/></cellXfs>'
                  '<dxfs count="1"><dxf><numFmt numFmtId="164" formatCode="0.00"/></dxf></dxfs></styleSheet>')
        rows = self.read_raw('<row r="1"><c r="A1" s="0"><v>46355</v></c></row>', parts={"xl/styles.xml": styles})
        self.assertEqual(rows, [["2026-11-29"]])

    def test_padding_and_fill_characters_do_not_make_a_date(self):
        xml = '<c r="A1" s="0"><v>46355</v></c><c r="B1" s="1"><v>46355</v></c>'
        self.assertEqual(self.read_dated(xml, [164, 165], [(164, "#,##0_s"), (165, "*s0")]), ["46355", "46355"])

    def test_padding_and_fill_take_the_next_character_as_excel_does(self):
        custom = [(164, "_\\dd"), (165, "*\\dd"), (166, '_"yyyy-mm-dd'), (167, '[$"-409]yyyy'),
                  (168, "_;yyyy"), (169, '0_"')]
        xml = "".join(f'<c r="{x.col_letters(i)}1" s="{i}"><v>46355</v></c>' for i in range(6))
        self.assertEqual(self.read_dated(xml, [164, 165, 166, 167, 168, 169], custom),
                         ["2026-11-29"] * 5 + ["46355"])

    def test_reads_a_custom_date_format_with_a_locale_or_colour_block(self):
        custom = [(164, "[$-409]dd\\-mmm\\-yy"), (165, "[Red]yyyy-mm-dd")]
        xml = '<c r="A1" s="0"><v>46355</v></c><c r="B1" s="1"><v>46355</v></c>'
        self.assertEqual(self.read_dated(xml, [164, 165], custom), ["2026-11-29", "2026-11-29"])

    def test_counts_days_from_1904_when_the_workbook_says_so(self):
        xml = '<c r="A1" s="0"><v>0</v></c>'
        self.assertEqual(self.read_dated(xml, [14], workbook_pr='<workbookPr date1904="1"/>'), ["1904-01-01"])
        self.assertEqual(self.read_dated(xml, [14], workbook_pr='<workbookPr date1904="true"/>'), ["1904-01-01"])

    def test_ignores_date_compatibility_like_excel(self):
        cases = [
            ('<workbookPr dateCompatibility="false"/>', "46355", "2026-11-29"),
            ('<workbookPr dateCompatibility="0"/>', "46355", "2026-11-29"),
            ('<workbookPr dateCompatibility="false"/>', "61", "1900-03-01"),
            ('<workbookPr date1904="1" dateCompatibility="false"/>', "0", "1904-01-01"),
        ]
        for workbook_pr, serial, expected in cases:
            with self.subTest(workbook_pr=workbook_pr, serial=serial):
                xml = f'<c r="A1" s="0"><v>{serial}</v></c>'
                self.assertEqual(self.read_dated(xml, [14], workbook_pr=workbook_pr), [expected])

    def test_renders_1900_serials_below_61_as_excel_shows_them(self):
        cases = [(0, "0", "1900-01-00"), (0, "1", "1900-01-01"), (0, "59", "1900-02-28"),
                 (0, "60", "1900-02-29"), (0, "61", "1900-03-01"), (0, "-1", "-1"),
                 (0, "59.9999999999", "1900-02-29"), (0, "-1e-12", "-1e-12"),
                 (1, "0.5", "1900-01-00 12:00"), (1, "60.5", "1900-02-29 12:00"), (1, "1.25", "1900-01-01 06:00"),
                 (1, "-0.000001", "-0.000001"),
                 (2, "0.5", "12:00"), (2, "60.5", "12:00"),
                 (3, "0.5", "1900-01-00 12:00:00")]
        for s, serial, expected in cases:
            with self.subTest(s=s, serial=serial):
                self.assertEqual(self.read_dated(f'<c r="A1" s="{s}"><v>{serial}</v></c>', [14, 22, 20, 164],
                                                 [(164, "yyyy-mm-dd hh:mm:ss")]), [expected])

    def test_a_1904_workbook_keeps_its_epoch_below_serial_61(self):
        for serial, expected in (("0", "1904-01-01"), ("60", "1904-03-01")):
            with self.subTest(serial=serial):
                self.assertEqual(self.read_dated(f'<c r="A1" s="0"><v>{serial}</v></c>', [14],
                                                 workbook_pr='<workbookPr date1904="1"/>'), [expected])

    def test_a_serial_before_year_one_returns_its_text(self):
        self.assertEqual(self.read_dated('<c r="A1" s="0"><v>-695056</v></c>', [14],
                                         workbook_pr='<workbookPr date1904="1"/>'), ["-695056"])

    def test_reads_a_styled_number_as_a_number_without_styles_xml(self):
        rows = self.read_raw('<row r="1"><c r="A1" s="1"><v>46355</v></c></row>')
        self.assertEqual(rows, [["46355"]])

    def test_renders_iso_date_cells_by_shape_or_by_content(self):
        xf_ids = [0, 14, 22, 21, 20]
        cases = [(0, "2026-11-29", "2026-11-29"), (0, "2026-11-29T00:00:00", "2026-11-29"),
                 (0, "2026-11-29T14:30", "2026-11-29 14:30"), (0, "2026-11-29T14:30:00", "2026-11-29 14:30"),
                 (0, "2026-11-29T14:30:05", "2026-11-29 14:30:05"), (0, "2026-11-29T00:00:30", "2026-11-29 00:00:30"),
                 (0, "2018-09-10T12:31:45.00000023748725325", "2018-09-10 12:31:45"),
                 (0, "2026-11-29T14:30:59.6", "2026-11-29 14:31"),
                 (0, "2026-11-29T14:30:00Z", "2026-11-29 14:30"), (0, "2026-11-29T14:30:00+07:00", "2026-11-29 14:30"),
                 (0, "14:30", "14:30"), (0, "T14:30:05", "14:30:05"), (0, "14:30:00-05:00", "14:30"),
                 (1, "2026-11-29T14:30:00", "2026-11-29"), (2, "2026-11-29", "2026-11-29 00:00"),
                 (3, "2026-11-29T14:30:05", "14:30:05"), (4, "14:30", "14:30"), (2, "14:30", "1900-01-00 14:30"),
                 (0, "not a date", "not a date"), (0, "2026-02-30", "2026-02-30"), (0, "2026-11-29T25:00", "2026-11-29T25:00"),
                 (1, "2026-11-29 14:30", "2026-11-29 14:30"), (0, "2026-11-29T", "2026-11-29T"), (0, "20261129", "20261129"),
                 (0, "01:34:00.00000000000154875", "01:34"), (3, "2018-09-10T12:31:45.00000023748725325", "12:31:45"),
                 (2, "2026-11-29T14:30:00.000Z", "2026-11-29 14:30"), (2, "T14:30", "1900-01-00 14:30"),
                 (1, "2026-11-29T14:30", "2026-11-29"), (0, "9999-12-31T23:59:59.999", "9999-12-31T23:59:59.999"),
                 (0, "٢٠٢٦-١١-٢٩", "٢٠٢٦-١١-٢٩")]
        for s, text, expected in cases:
            with self.subTest(s=s, text=text):
                self.assertEqual(self.read_dated(f'<c r="A1" s="{s}" t="d"><v>{text}</v></c>', xf_ids), [expected])
        self.assertEqual(self.read_dated('<c r="A1" t="d"><v>2026-11-29T14:30</v></c>', xf_ids), ["2026-11-29 14:30"])
        self.assertEqual(self.read_dated('<c r="A1" s="0" t="d"><v>14:30</v></c>', [22],
                                         workbook_pr='<workbookPr date1904="1"/>'), ["1904-01-01 14:30"])

    def test_a_strict_iso_date_reads_like_a_transitional_serial(self):
        serial = self.read_dated('<c r="A1" s="0"><v>46355</v></c><c r="B1" s="1"><v>46355.604166666664</v></c>',
                                 [14, 22])
        iso = self.read_dated('<c r="A1" s="0" t="d"><v>2026-11-29T00:00:00</v></c>'
                              '<c r="B1" s="1" t="d"><v>2026-11-29T14:30:00</v></c>', [14, 22])
        strict = x.read_sheet(self.strict_twin(os.path.join(self.tmp.name, "i.xlsx")))[1][0]
        self.assertEqual(serial, ["2026-11-29", "2026-11-29 14:30"])
        self.assertEqual(iso, serial)
        self.assertEqual(strict, serial)

    def test_a_serial_just_before_midnight_keeps_its_date_when_only_the_date_shows(self):
        cases = [(0, "46355.99999995", "2026-11-29"), (1, "46355.99999995", "2026-11-30 00:00"),
                 (2, "46355.99999995", "00:00"), (0, "46355.99999999999", "2026-11-30"),
                 (1, "46355.604166666664", "2026-11-29 14:30")]
        for s, value, expected in cases:
            with self.subTest(s=s, value=value):
                self.assertEqual(self.read_dated(f'<c r="A1" s="{s}"><v>{value}</v></c>', [14, 22, 20]), [expected])

    def test_an_iso_value_just_before_midnight_keeps_its_date_when_only_the_date_shows(self):
        cases = [(0, "2026-11-29T23:59:59.6", "2026-11-30 00:00"), (0, "2026-11-29T00:00:00.4", "2026-11-29"),
                 (1, "2026-11-29T23:59:59.6", "2026-11-29"), (2, "2026-11-29T23:59:59.6", "2026-11-30 00:00"),
                 (1, "9999-12-31T23:59:59.6", "9999-12-31"),
                 (0, "23:59:59.6", "00:00"), (1, "23:59:59.6", "1900-01-00"), (2, "23:59:59.6", "1900-01-01 00:00"),
                 (0, "2026-11-29T00:00:00", "2026-11-29"), (0, "2026-11-29T14:30:00.4", "2026-11-29 14:30")]
        for s, text, expected in cases:
            with self.subTest(s=s, text=text):
                self.assertEqual(self.read_dated(f'<c r="A1" s="{s}" t="d"><v>{text}</v></c>', [0, 14, 22]), [expected])

    def package(self, drop=(), parts=None, raw=None):
        path = os.path.join(self.tmp.name, "b.xlsx")
        if raw is not None:
            with open(path, "wb") as fh:
                fh.write(raw)
            return path
        make_xlsx(path, [("S", [["No."]])])
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist() if n not in drop}
        files.update({n: t.encode() for n, t in (parts or {}).items()})
        with zipfile.ZipFile(path, "w") as z:
            for n, data in files.items():
                z.writestr(n, data)
        return path

    def stop_text(self, run):
        with self.assertRaises(SystemExit) as cm:
            run()
        return cm.exception.code

    def test_a_styles_part_that_cannot_be_unpacked_reads_as_no_styles(self):
        styles = f'<?xml version="1.0"?><styleSheet {NS}><cellXfs count="1"><xf numFmtId="14"/></cellXfs></styleSheet>'
        cell = '<row r="1"><c r="A1" s="0"><v>46355</v></c></row>'
        self.assertEqual(self.read_raw(cell, parts={"xl/styles.xml": styles}), [["2026-11-29"]])
        path = os.path.join(self.tmp.name, "i.xlsx")
        with open(path, "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw.count(b"cellXfs"), 2)
        with open(path, "wb") as fh:
            fh.write(raw.replace(b"cellXfs", b"cellXfS", 1))
        self.assertEqual(x.read_sheet(path)[1], [["46355"]])

    def test_stops_on_a_file_that_is_not_a_zip(self):
        path = self.package(raw=b"hello")
        self.assertEqual(self.stop_text(lambda: x.read_sheet(path)), "xlsx2md: b.xlsx is not an xlsx (zip) file")

    def test_stops_on_a_missing_part(self):
        for part in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml"):
            with self.subTest(part=part):
                path = self.package(drop=(part,))
                self.assertEqual(self.stop_text(lambda: x.read_sheet(path)), f"xlsx2md: b.xlsx: missing part {part!r}")

    def test_stops_on_an_unreadable_part(self):
        for part in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml", "xl/worksheets/sheet1.xml"):
            for bad in ("<not xml", '<?xml version="1.0" encoding="utf-32"?><a/>',
                        '<?xml version="1.0" encoding="bogus"?><a/>'):
                with self.subTest(part=part, bad=bad):
                    path = self.package(parts={part: bad})
                    text = self.stop_text(lambda: x.read_sheet(path))
                    self.assertTrue(text.startswith(f"xlsx2md: b.xlsx: part {part!r} is not readable XML ("), text)
                    self.assertTrue(text.endswith(")"), text)

    def test_stops_on_a_part_that_cannot_be_unpacked(self):
        path = self.package()
        with open(path, "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw.count(b"sheetData"), 2)
        with open(path, "wb") as fh:
            fh.write(raw.replace(b"sheetData", b"sheetDatA", 1))
        text = self.stop_text(lambda: x.read_sheet(path))
        self.assertTrue(text.startswith("xlsx2md: b.xlsx: part 'xl/worksheets/sheet1.xml' cannot be unpacked ("), text)
        self.assertTrue(text.endswith(")"), text)

    def test_stops_on_a_compressed_part_that_cannot_be_unpacked(self):
        part = "xl/worksheets/sheet1.xml"
        for method, module in ((zipfile.ZIP_DEFLATED, "zlib"), (zipfile.ZIP_BZIP2, "bz2"), (zipfile.ZIP_LZMA, "lzma")):
            with self.subTest(method=method):
                try:
                    __import__(module)
                except ImportError:
                    self.skipTest(f"{module} is not available")
                path = self.package()
                with zipfile.ZipFile(path) as z:
                    files = {n: z.read(n) for n in z.namelist()}
                with zipfile.ZipFile(path, "w") as z:
                    for n, data in files.items():
                        z.writestr(n, data, compress_type=method if n == part else zipfile.ZIP_STORED)
                with zipfile.ZipFile(path) as z:
                    info = z.getinfo(part)
                with open(path, "rb") as fh:
                    raw = bytearray(fh.read())
                start = info.header_offset + 30 + len(part) + int.from_bytes(raw[info.header_offset + 28:info.header_offset + 30], "little")
                for i in range(start, start + 8):
                    raw[i] ^= 0xFF
                with open(path, "wb") as fh:
                    fh.write(raw)
                text = self.stop_text(lambda: x.read_sheet(path))
                self.assertTrue(text.startswith(f"xlsx2md: b.xlsx: part {part!r} cannot be unpacked ("), text)
                self.assertTrue(text.endswith(")"), text)

    def test_stops_on_a_part_past_the_limit(self):
        path = self.package(parts={"xl/worksheets/sheet1.xml": f'<worksheet {NS}><sheetData/>' + " " * 5000 + "</worksheet>"})
        with mock.patch.object(x, "MAX_PART_BYTES", 4096):
            self.assertEqual(self.stop_text(lambda: x.read_sheet(path)),
                             "xlsx2md: b.xlsx: part 'xl/worksheets/sheet1.xml' unpacks past 0.00390625 MiB")

    def test_stops_on_a_deflated_part_past_the_limit(self):
        path = self.package(parts={"xl/worksheets/sheet1.xml": f'<worksheet {NS}><sheetData/>' + " " * 5000 + "</worksheet>"})
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in files.items():
                z.writestr(n, data)
        with mock.patch.object(x, "MAX_PART_BYTES", 4096):
            self.assertEqual(self.stop_text(lambda: x.read_sheet(path)),
                             "xlsx2md: b.xlsx: part 'xl/worksheets/sheet1.xml' unpacks past 0.00390625 MiB")

    def test_a_part_at_the_limit_reads(self):
        body = f'<worksheet {NS}><sheetData/></worksheet>'
        path = self.package(parts={"xl/worksheets/sheet1.xml": body + " " * (4096 - len(body))})
        with mock.patch.object(x, "MAX_PART_BYTES", 4096):
            self.assertEqual(x.read_sheet(path)[1], [])

    def test_a_styles_part_past_the_limit_reads_as_no_styles(self):
        styles = f'<?xml version="1.0"?><styleSheet {NS}><cellXfs count="1"><xf numFmtId="14"/></cellXfs></styleSheet>'.ljust(4097)
        cell = '<row r="1"><c r="A1" s="0"><v>46355</v></c></row>'
        self.assertEqual(self.read_raw(cell, parts={"xl/styles.xml": styles}), [["2026-11-29"]])
        with mock.patch.object(x, "MAX_PART_BYTES", 4096):
            self.assertEqual(self.read_raw(cell, parts={"xl/styles.xml": styles}), [["46355"]])

    def test_stops_on_a_bzip2_part(self):
        try:
            __import__("bz2")
        except ImportError:
            self.skipTest("bz2 is not available")
        path = self.package()
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_BZIP2) as z:
            for n, data in files.items():
                z.writestr(n, data)
        text = self.stop_text(lambda: x.read_sheet(path))
        self.assertTrue(text.startswith("xlsx2md: b.xlsx: part '") and
                        text.endswith("' cannot be unpacked (only stored and deflated members are read)"), text)

    def test_gen_register_stops_on_a_part_past_the_limit(self):
        import gen_register as g
        path = self.package(parts={"xl/worksheets/sheet1.xml": f'<worksheet {NS}><sheetData/>' + " " * 5000 + "</worksheet>"})
        jsonl = os.path.join(self.tmp.name, "b.jsonl")
        with mock.patch.object(x, "MAX_PART_BYTES", 4096):
            self.assertEqual(self.stop_text(lambda: g.main([path, "--mint", "S", "--jsonl", jsonl])),
                             "xlsx2md: b.xlsx: part 'xl/worksheets/sheet1.xml' unpacks past 0.00390625 MiB")
        self.assertFalse(os.path.exists(jsonl))

    def test_the_real_part_limit_is_256_mib(self):
        self.assertEqual(x.MAX_PART_BYTES, 256 * 1024 * 1024)

    def test_stops_on_a_sheet_without_a_relationship(self):
        workbook = (f'<?xml version="1.0"?><workbook {NS} {RNS}>'
                    '<sheets><sheet name="S" sheetId="1" r:id="rId9"/></sheets></workbook>')
        path = self.package(parts={"xl/workbook.xml": workbook})
        self.assertEqual(self.stop_text(lambda: x.read_sheet(path)),
                         "xlsx2md: b.xlsx: sheet 'S' has no relationship 'rId9'")

    def test_a_workbook_without_sheets_lists_no_sheets(self):
        path = self.package(parts={"xl/workbook.xml": f'<?xml version="1.0"?><workbook {NS} {RNS}/>'})
        self.assertEqual(self.stop_text(lambda: x.read_sheet(path)), "xlsx2md: no sheet named None; sheets are []")

    def test_reads_a_strict_workbook_like_its_transitional_twin(self):
        styles = (f'<?xml version="1.0"?><styleSheet {NS}>'
                  '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>')
        rows = self.read_raw('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="b"><v>1</v></c></row>'
                             '<row r="2"><c r="A2" s="1"><v>46355</v></c></row>'
                             '<row r="4"><c r="B4" t="inlineStr"><is><t>x</t></is></c></row>',
                             '<mergeCells count="1"><mergeCell ref="A2:A4"/></mergeCells>',
                             parts={"xl/styles.xml": styles})
        self.assertEqual(rows, [["No.", "TRUE"], ["2026-11-29", ""], ["2026-11-29", "x"]])
        path = os.path.join(self.tmp.name, "i.xlsx")
        self.assertEqual(x.read_sheet(self.strict_twin(path)), x.read_sheet(path))

    def test_lists_and_reads_every_sheet_of_a_strict_workbook(self):
        twin = self.strict_twin(self.path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            x.main([twin, "--list"])
        self.assertEqual(out.getvalue(), "Summary\nUser stories\n")
        self.assertEqual(x.read_sheet(twin, "User stories"), x.read_sheet(self.path, "User stories"))

    def test_a_strict_workbook_stops_like_its_transitional_twin(self):
        with self.assertRaises(SystemExit) as plain:
            self.read_raw('<row r="1"><c r="A1" t="s"><v>9</v></c></row>')
        twin = self.strict_twin(os.path.join(self.tmp.name, "i.xlsx"))
        with self.assertRaises(SystemExit) as strict:
            x.read_sheet(twin)
        self.assertEqual(str(strict.exception), str(plain.exception))

    def test_list_names_a_broken_package(self):
        self.assertEqual(self.stop_text(lambda: x.main([self.package(raw=b"hello"), "--list"])),
                         "xlsx2md: b.xlsx is not an xlsx (zip) file")
        path = self.package(drop=("xl/_rels/workbook.xml.rels",))
        self.assertEqual(self.stop_text(lambda: x.main([path, "--list"])),
                         "xlsx2md: b.xlsx: missing part 'xl/_rels/workbook.xml.rels'")

    def test_a_broken_package_writes_no_output(self):
        import gen_register as g
        path = self.package(raw=b"hello")
        out, jsonl = os.path.join(self.tmp.name, "b.md"), os.path.join(self.tmp.name, "b.jsonl")
        runs = (lambda: x.main([path, "--out", out]),
                lambda: g.main([path, "--mint", "S", "--jsonl", jsonl]))
        for run in runs:
            self.assertEqual(self.stop_text(run), "xlsx2md: b.xlsx is not an xlsx (zip) file")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))
        self.package(drop=("xl/worksheets/sheet1.xml",))
        for run in runs:
            self.assertEqual(self.stop_text(run), "xlsx2md: b.xlsx: missing part 'xl/worksheets/sheet1.xml'")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def package_with_duplicate(self, name):
        path = self.package()
        with zipfile.ZipFile(path) as z:
            files = [(n, z.read(n)) for n in z.namelist()]
        if name not in dict(files):
            files.append((name, b"<x/>"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(path, "w") as z:
                for n, data in files + [(name, dict(files)[name])]:
                    z.writestr(n, data)
        return path

    def test_a_duplicate_member_name_stops_every_entry_point(self):
        import gen_register as g
        path = self.package_with_duplicate("xl/worksheets/sheet1.xml")
        out, jsonl = os.path.join(self.tmp.name, "b.md"), os.path.join(self.tmp.name, "b.jsonl")
        runs = (lambda: x.main([path, "--out", out]),
                lambda: x.main([path, "--list"]),
                lambda: x.read_sheet(path),
                lambda: g.main([path, "--mint", "S", "--jsonl", jsonl]))
        for run in runs:
            self.assertEqual(self.stop_text(run), "xlsx2md: b.xlsx: member 'xl/worksheets/sheet1.xml' appears 2 times")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def test_a_duplicate_of_an_unread_part_still_stops(self):
        path = self.package_with_duplicate("docProps/app.xml")
        self.assertEqual(self.stop_text(lambda: x.read_sheet(path)),
                         "xlsx2md: b.xlsx: member 'docProps/app.xml' appears 2 times")

    def member_count(self, path):
        with zipfile.ZipFile(path) as z:
            return len(z.infolist())

    def test_a_package_past_the_member_limit_stops_every_entry_point(self):
        import gen_register as g
        path = self.package()
        n = self.member_count(path)
        out, jsonl = os.path.join(self.tmp.name, "b.md"), os.path.join(self.tmp.name, "b.jsonl")
        runs = (lambda: x.main([path, "--out", out]),
                lambda: x.main([path, "--list"]),
                lambda: x.read_sheet(path),
                lambda: g.main([path, "--mint", "S", "--jsonl", jsonl]))
        with mock.patch.object(x, "MAX_MEMBERS", n - 1):
            for run in runs:
                self.assertEqual(self.stop_text(run),
                                 f"xlsx2md: b.xlsx: package has {n} members, past the limit of {n - 1}")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def test_a_package_at_the_member_limit_reads(self):
        path = self.package()
        expected = x.read_sheet(path)
        with mock.patch.object(x, "MAX_MEMBERS", self.member_count(path)):
            self.assertEqual(x.read_sheet(path), expected)

    def test_the_member_limit_is_checked_before_duplicate_names(self):
        path = self.package_with_duplicate("xl/worksheets/sheet1.xml")
        n = self.member_count(path)
        with mock.patch.object(x, "MAX_MEMBERS", n - 1):
            self.assertEqual(self.stop_text(lambda: x.read_sheet(path)),
                             f"xlsx2md: b.xlsx: package has {n} members, past the limit of {n - 1}")

    def test_the_real_member_limit_is_100000(self):
        self.assertEqual(x.MAX_MEMBERS, 100_000)

    def unopenable_paths(self):
        missing = os.path.join(self.tmp.name, "missing.xlsx")
        folder = os.path.join(self.tmp.name, "dir.xlsx")
        os.mkdir(folder)
        cases = [(missing, "No such file or directory"), (folder, "Is a directory")]
        noperm = os.path.join(self.tmp.name, "noperm.xlsx")
        make_xlsx(noperm, [("S", [["No."]])])
        os.chmod(noperm, 0)
        if not os.access(noperm, os.R_OK):
            cases.append((noperm, "Permission denied"))
        return cases

    def test_an_unopenable_path_stops_every_entry_point(self):
        import gen_register as g
        out, jsonl = os.path.join(self.tmp.name, "b.md"), os.path.join(self.tmp.name, "b.jsonl")
        for path, reason in self.unopenable_paths():
            runs = (lambda: x.main([path, "--out", out]),
                    lambda: x.main([path, "--list"]),
                    lambda: x.read_sheet(path),
                    lambda: g.main([path, "--mint", "S", "--jsonl", jsonl]))
            for i, run in enumerate(runs):
                with self.subTest(path=os.path.basename(path), run=i):
                    self.assertEqual(self.stop_text(run), f"xlsx2md: {os.path.basename(path)}: {reason}")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))

    def test_an_open_error_without_strerror_shows_its_text(self):
        path = self.package()
        with mock.patch.object(x.zipfile, "ZipFile", side_effect=OSError("boom")):
            self.assertEqual(self.stop_text(lambda: x.read_sheet(path)), "xlsx2md: b.xlsx: boom")

    def test_an_os_error_after_the_package_opens_propagates(self):
        path = self.package()
        with mock.patch("builtins.print", side_effect=BrokenPipeError(32, "Broken pipe")):
            with self.assertRaises(BrokenPipeError):
                x.main([path, "--list"])

    @unittest.skipUnless(os.environ.get("INGEST_LIVE_DIR"), "set INGEST_LIVE_DIR to read the story workbooks")
    def test_real_workbooks(self):
        raw = os.environ["INGEST_LIVE_DIR"]
        name, rows, _ = x.read_sheet(os.path.join(raw, "stories-part1.xlsx"))
        self.assertEqual((name, len(rows)), ("User stories (2)", 230))
        self.assertEqual(rows[0][:5], ["No.", "Title", "Change impact", "Scenario", "Rule and message"])
        self.assertEqual(rows[0][5:], [])
        name, rows, _ = x.read_sheet(os.path.join(raw, "stories-s5.xlsx"), "User stories")
        self.assertEqual((name, len(rows), rows[0][4]), ("User stories", 218, "Criterion"))

    def test_an_unwritable_out_stops_with_one_line(self):
        folder = os.path.join(self.tmp.name, "isdir")
        os.mkdir(folder)
        for out, reason in ((os.path.join(self.tmp.name, "no", "w.md"), "No such file or directory"),
                            (folder, "Is a directory")):
            with self.subTest(out=out):
                self.assertEqual(self.stop_text(lambda: x.main([self.path, "--out", out])),
                                 f"xlsx2md: cannot write {out}: {reason}")

    def test_an_out_error_without_strerror_shows_its_text(self):
        out = os.path.join(self.tmp.name, "w.md")
        real_open = open

        def fake_open(path, *args, **kwargs):
            if path == out:
                raise OSError("boom")
            return real_open(path, *args, **kwargs)

        with mock.patch("builtins.open", fake_open):
            self.assertEqual(self.stop_text(lambda: x.main([self.path, "--out", out])),
                             f"xlsx2md: cannot write {out}: boom")

    def change_after_first_read(self, path, change):
        real_open = open
        state = {"done": False}

        def opener(file, mode="r", *args, **kwargs):
            if file == path and "b" in mode and not state["done"]:
                state["done"] = True
                with real_open(file, "rb") as fh:
                    data = fh.read()
                change()
                return io.BytesIO(data)
            return real_open(file, mode, *args, **kwargs)

        return opener

    def convert_with(self, opener):
        out = os.path.join(self.tmp.name, "w.md")
        with mock.patch("builtins.open", opener), mock.patch("io.open", opener):
            self.assertEqual(x.main([self.path, "--out", out]), 0)
        with open(out, encoding="utf-8") as fh:
            return fh.read()

    def test_main_opens_the_workbook_once(self):
        real_open = open
        seen = []

        def opener(file, *args, **kwargs):
            if file == self.path:
                seen.append(file)
            return real_open(file, *args, **kwargs)

        self.convert_with(opener)
        self.assertEqual(len(seen), 1)

    def test_the_stamp_names_the_bytes_converted_when_the_file_changes(self):
        with open(self.path, "rb") as fh:
            want = hashlib.sha256(fh.read()).hexdigest()
        other = os.path.join(self.tmp.name, "other.xlsx")
        make_xlsx(other, [("Summary", [["changed"]])])
        text = self.convert_with(self.change_after_first_read(self.path, lambda: os.replace(other, self.path)))
        self.assertIn(f"sha256 `{want}`", text)
        self.assertIn("| x |", text)
        self.assertNotIn("changed", text)

    def test_a_file_removed_after_the_read_still_converts(self):
        with open(self.path, "rb") as fh:
            want = hashlib.sha256(fh.read()).hexdigest()
        text = self.convert_with(self.change_after_first_read(self.path, lambda: os.remove(self.path)))
        self.assertIn(f"sha256 `{want}`", text)
        self.assertIn("| x |", text)

    def test_a_negative_member_offset_stops_with_one_line(self):
        path = os.path.join(self.tmp.name, "neg.xlsx")
        out = os.path.join(self.tmp.name, "neg.md")
        make_xlsx(path, [("Summary", [["x"]])])
        with open(path, "rb") as fh:
            b = bytearray(fh.read())
        e = b.rfind(b"PK\x05\x06")
        off = struct.unpack_from("<I", b, e + 16)[0]
        struct.pack_into("<I", b, e + 16, off + e)
        with open(path, "wb") as fh:
            fh.write(bytes(b))
        text = self.stop_text(lambda: x.main([path, "--out", out]))
        self.assertTrue(text.startswith("xlsx2md: neg.xlsx: part 'xl/workbook.xml' cannot be unpacked ("), text)
        self.assertTrue(text.endswith(")"), text)
        self.assertFalse(os.path.exists(out))

    def test_a_central_directory_past_its_offset_stops_with_one_line(self):
        path = os.path.join(self.tmp.name, "bigcd.xlsx")
        out = os.path.join(self.tmp.name, "bigcd.md")
        make_xlsx(path, [("Summary", [["x"]])])
        with open(path, "rb") as fh:
            b = bytearray(fh.read())
        e = b.rfind(b"PK\x05\x06")
        struct.pack_into("<I", b, e + 12, e + 1000)
        with open(path, "wb") as fh:
            fh.write(bytes(b))
        text = self.stop_text(lambda: x.main([path, "--out", out]))
        self.assertTrue(text.startswith("xlsx2md: bigcd.xlsx"), text)
        self.assertFalse(os.path.exists(out))

    def test_a_read_error_without_strerror_shows_its_text(self):
        real_open = open

        def opener(file, *args, **kwargs):
            if file == self.path:
                raise OSError("boom")
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", opener), mock.patch("io.open", opener):
            self.assertEqual(self.stop_text(lambda: x.main([self.path, "--out", os.path.join(self.tmp.name, "w.md")])),
                             "xlsx2md: w.xlsx: boom")

    def test_an_unopenable_central_directory_stops_with_one_line(self):
        cases = [
            ("v9", lambda b, i: struct.pack_into("<H", b, i + 6, 90), "zip file version 9.0"),
            ("bn", lambda b, i: (struct.pack_into("<H", b, i + 8, struct.unpack_from("<H", b, i + 8)[0] | 0x800),
                                 b.__setitem__(i + 46, 0xFF)),
             "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte"),
        ]
        for stem, patch, reason in cases:
            path = os.path.join(self.tmp.name, f"{stem}.xlsx")
            out = os.path.join(self.tmp.name, f"{stem}.md")
            make_xlsx(path, [("Summary", [["x"]])])
            with open(path, "rb") as fh:
                b = bytearray(fh.read())
            patch(b, b.find(b"PK\x01\x02"))
            with open(path, "wb") as fh:
                fh.write(bytes(b))
            for entry, run in (("read_sheet", lambda: x.read_sheet(path)),
                               ("--list", lambda: x.main([path, "--list"])),
                               ("--out", lambda: x.main([path, "--out", out]))):
                with self.subTest(stem=stem, entry=entry):
                    self.assertEqual(self.stop_text(run), f"xlsx2md: {stem}.xlsx: {reason}")
            self.assertFalse(os.path.exists(out))

    def test_a_damaged_zip_names_its_reason(self):
        import gen_register as g
        path = self.package()
        out, jsonl = os.path.join(self.tmp.name, "b.md"), os.path.join(self.tmp.name, "b.jsonl")
        with open(path, "rb") as fh:
            b = bytearray(fh.read())
        i = b.find(b"PK\x01\x02")
        b[i:i + 4] = b"PK\x00\x00"
        with open(path, "wb") as fh:
            fh.write(bytes(b))
        for entry, run in (("read_sheet", lambda: x.read_sheet(path)),
                           ("--list", lambda: x.main([path, "--list"])),
                           ("--out", lambda: x.main([path, "--out", out])),
                           ("gen_register", lambda: g.main([path, "--mint", "S", "--jsonl", jsonl]))):
            with self.subTest(entry=entry):
                self.assertEqual(self.stop_text(run),
                                 "xlsx2md: b.xlsx is not an xlsx (zip) file (Bad magic number for central directory)")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(jsonl))



if __name__ == "__main__":
    unittest.main()

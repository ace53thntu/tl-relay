import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slices as sl

WS = "must not carry surrounding whitespace"

NEW = [{"id": f"S-{s:02d}-AC{i}", "story": f"S-{s:02d}"} for s in range(1, 11) for i in range(1, 4)]
PAIRED = {"S-01-AC1": "US-01-AC1a", "S-09-AC1": "US-09-AC1a"}
PAIRS = [{"new_id": n["id"], "old_id": PAIRED.get(n["id"], "")} for n in NEW]
OLD = [{"id": "US-01-AC1a", "story": "US-01"}, {"id": "US-01-AC9z", "story": "US-01"},
       {"id": "US-09-AC1a", "story": "US-09"}, {"id": "US-77-AC1a", "story": "US-77"}]
UNCLAIMED = ["US-01-AC9z", "US-77-AC1a"]


class SlicesTest(unittest.TestCase):
    def setUp(self):
        self.slices = sl.make_slices(NEW, PAIRS, OLD, UNCLAIMED, 3)

    def test_every_new_criterion_lands_in_exactly_one_slice_and_no_story_splits(self):
        self.assertEqual([s["name"] for s in self.slices], ["A", "B", "C"])
        ids = [i for s in self.slices for i in s["new_ids"]]
        self.assertEqual(sorted(ids), sorted(n["id"] for n in NEW))
        for s in self.slices:
            for story in s["stories"]:
                self.assertTrue(all(i in s["new_ids"] for i in (n["id"] for n in NEW if n["story"] == story)))

    def test_an_unpaired_old_criterion_follows_its_story_or_goes_to_the_smallest_slice(self):
        where = {i: s["name"] for s in self.slices for i in s["rule_on"]}
        self.assertEqual(where["US-01-AC9z"], "A")
        self.assertEqual(where["US-77-AC1a"], "B")

    def test_count_is_bounded(self):
        with self.assertRaises(SystemExit):
            sl.make_slices(NEW, PAIRS, OLD, UNCLAIMED, 9)


class SlicesMainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name
        self.new, self.old = os.path.join(d, "new.jsonl"), os.path.join(d, "old.jsonl")
        self.pairs, self.unc = os.path.join(d, "pairs.tsv"), os.path.join(d, "unclaimed.txt")
        self.out = os.path.join(d, "slices.json")
        self.write_jsonl(self.new, NEW)
        self.write_jsonl(self.old, OLD)
        with open(self.pairs, "w", encoding="utf-8") as fh:
            fh.write("new_id\told_id\tkind\trule_changed\tratio\n")
            for p in PAIRS:
                fh.write(f"{p['new_id']}\t{p['old_id']}\t\t\t\n")
        with open(self.unc, "w", encoding="utf-8") as fh:
            fh.write("".join(i + "\n" for i in UNCLAIMED))

    def write_jsonl(self, path, rows):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sl.main(["--new", self.new, "--old", self.old, "--pairs", self.pairs,
                            "--unclaimed", self.unc, "--count", "3", "--out", self.out])
        return code, out.getvalue(), err.getvalue()

    def write_pairs(self, text):
        with open(self.pairs, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_main_rejects_pairs_without_old_id(self):
        self.write_pairs("new_id\tkind\nS-01-AC1\t\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: missing column old_id\n"))

    def test_main_rejects_pairs_without_old_id_even_with_nothing_unclaimed(self):
        self.write_pairs("new_id\tkind\nS-01-AC1\t\n")
        open(self.unc, "w", encoding="utf-8").close()
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: missing column old_id\n"))

    def test_main_rejects_pairs_without_new_id(self):
        self.write_pairs("old_id\tkind\nUS-01-AC1a\t\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: missing column new_id\n"))

    def test_main_rejects_an_empty_pairs_tsv(self):
        self.write_pairs("")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: missing column new_id\n"))

    def test_main_accepts_a_bom_prefixed_pairs_tsv(self):
        with open(self.pairs, "w", encoding="utf-8-sig") as fh:
            fh.write("new_id\told_id\tkind\trule_changed\tratio\n")
            for p in PAIRS:
                fh.write(f"{p['new_id']}\t{p['old_id']}\t\t\t\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (0, ""))

    def test_main_reads_a_leading_quote_literally(self):
        self.write_pairs('new_id\told_id\nS-01-AC1\t"US-01-AC1a\nNOPE\tUS-01-AC2a\n')
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: line 3: new_id 'NOPE' is not in new.jsonl\n"))

    def test_main_rejects_a_short_pairs_row(self):
        self.write_pairs("new_id\told_id\tkind\nS-01-AC1\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: line 2: has 1 fields, header has 3\n"))

    def test_main_rejects_a_row_cut_inside_old_id(self):
        self.write_pairs("new_id\told_id\tkind\trule_changed\tratio\nS-01-AC1\tUS-0\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: line 2: has 2 fields, header has 5\n"))

    def test_main_rejects_a_row_with_an_extra_field(self):
        self.write_pairs("new_id\told_id\nS-01-AC1\tUS-01-AC1a\tx\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: line 2: has 3 fields, header has 2\n"))

    def test_main_counts_a_blank_line_in_the_line_number(self):
        self.write_pairs("new_id\told_id\tkind\n\nS-01-AC1\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (1, f"slices: cannot read {self.pairs}: line 3: has 1 fields, header has 3\n"))

    def test_main_accepts_a_full_row_under_a_repeated_header_column(self):
        self.write_pairs("new_id\told_id\tnew_id\nS-01-AC1\tUS-01-AC1a\tS-01-AC1\n")
        code, _, err = self.run_main()
        self.assertEqual((code, err), (0, ""))

    def test_main_rejects_a_missing_register(self):
        os.remove(self.new)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith(f"slices: cannot read {self.new}: "))

    def test_main_rejects_a_line_that_is_not_json(self):
        with open(self.old, "w", encoding="utf-8") as fh:
            fh.write('{"id": "US-01-AC1a"')
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith(f"slices: cannot read {self.old}: "))

    def test_main_rejects_a_list_story(self):
        rows = [dict(o) for o in OLD]
        rows[2]["story"] = ["US-09"]
        self.write_jsonl(self.old, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.old}: row 3: 'story' must be a non-empty string\n")

    def test_main_rejects_a_null_new_id(self):
        rows = [dict(n) for n in NEW]
        rows[0]["id"] = None
        self.write_jsonl(self.new, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.new}: row 1: 'id' must be a non-empty string\n")

    def test_main_rejects_a_trailing_space_in_a_new_id(self):
        rows = [dict(n) for n in NEW]
        rows[0]["id"] = "S-01-AC1 "
        self.write_jsonl(self.new, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.new}: row 1: 'id' {WS}\n")

    def test_main_rejects_a_leading_space_in_an_old_id(self):
        rows = [dict(o) for o in OLD]
        rows[1]["id"] = " US-01-AC9z"
        self.write_jsonl(self.old, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.old}: row 2: 'id' {WS}\n")

    def test_main_rejects_a_leading_space_in_an_old_story(self):
        rows = [dict(o) for o in OLD]
        rows[2]["story"] = " US-09"
        self.write_jsonl(self.old, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.old}: row 3: 'story' {WS}\n")

    def test_main_rejects_a_missing_unclaimed_file(self):
        os.remove(self.unc)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith(f"slices: cannot read {self.unc}: "))

    def test_main_rejects_a_malformed_pairs_tsv(self):
        with open(self.pairs, "wb") as fh:
            fh.write(b"new_id\told_id\n" + b"x" * 200000 + b"\n")
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith(f"slices: cannot read {self.pairs}: "))

    def test_main_rejects_a_repeated_new_id(self):
        rows = [dict(n) for n in NEW]
        rows[5]["id"] = rows[4]["id"]
        self.write_jsonl(self.new, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.new}: row 6: id 'S-02-AC2' repeats row 5\n")
        self.assertFalse(os.path.exists(self.out))

    def test_main_rejects_a_repeated_old_id(self):
        rows = [dict(o) for o in OLD]
        rows[2]["id"] = "US-01-AC9z"
        self.write_jsonl(self.old, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.old}: row 3: id 'US-01-AC9z' repeats row 2\n")
        self.assertFalse(os.path.exists(self.out))

    def test_main_reports_the_first_repeat_only(self):
        rows = [dict(n) for n in NEW]
        rows[4]["id"] = rows[5]["id"] = rows[3]["id"]
        self.write_jsonl(self.new, rows)
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.new}: row 5: id 'S-02-AC1' repeats row 4\n")
        self.assertFalse(os.path.exists(self.out))

    def test_main_accepts_an_id_in_both_registers(self):
        self.write_jsonl(self.old, OLD + [{"id": "S-01-AC1", "story": "US-50"}])
        code, _, _ = self.run_main()
        self.assertEqual(code, 0)

    def test_main_rejects_a_paired_new_id_missing_from_new_jsonl(self):
        self.write_jsonl(self.new, [n for n in NEW if n["id"] != "S-09-AC1"])
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.pairs}: line 26: new_id 'S-09-AC1' is not in new.jsonl\n")
        self.assertFalse(os.path.exists(self.out))

    def test_main_rejects_an_unclaimed_id_missing_from_old_jsonl(self):
        with open(self.unc, "w", encoding="utf-8") as fh:
            fh.write("US-01-AC9z\n\nUS-55-AC1a\n")
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err, f"slices: cannot read {self.unc}: row 2: id 'US-55-AC1a' is not in old.jsonl\n")
        self.assertFalse(os.path.exists(self.out))

    def test_main_ignores_an_unpaired_new_id_missing_from_new_jsonl(self):
        self.write_jsonl(self.new, [n for n in NEW if n["id"] != "S-10-AC3"])
        code, _, _ = self.run_main()
        self.assertEqual(code, 0)

    def test_main_reports_an_unwritable_out(self):
        folder = os.path.join(os.path.dirname(self.new), "isdir")
        os.mkdir(folder)
        for out, reason in ((os.path.join(os.path.dirname(self.new), "no", "slices.json"), "No such file or directory"),
                            (folder, "Is a directory")):
            with self.subTest(out=out):
                self.out = out
                self.assertEqual(self.run_main(), (1, "", f"slices: cannot write {out}: {reason}\n"))


if __name__ == "__main__":
    unittest.main()

import hashlib
import os
import struct
import sys
import tempfile
import unittest
import warnings
import zipfile
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import digest as dg


def write_zip(path, core_modified, sheet=b"<sheet><row>a</row></sheet>"):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("docProps/core.xml",
                   b'<cp:coreProperties><dcterms:modified>'
                   + core_modified.encode()
                   + b"</dcterms:modified></cp:coreProperties>")


def corrupt_member(path, name):
    with zipfile.ZipFile(path) as z:
        info = z.getinfo(name)
    with open(path, "r+b") as fh:
        fh.seek(info.header_offset + 26)
        name_len, extra_len = int.from_bytes(fh.read(2), "little"), int.from_bytes(fh.read(2), "little")
        start = info.header_offset + 30 + name_len + extra_len
        fh.seek(start)
        byte = fh.read(1)[0]
        fh.seek(start)
        fh.write(bytes([byte ^ 0xFF]))


def patch_first_entry(path, version=None, bad_name=False, local_bad_name=False):
    with open(path, "rb") as fh:
        b = bytearray(fh.read())
    i = b.find(b"PK\x01\x02")
    if version is not None:
        struct.pack_into("<H", b, i + 6, version)
    if bad_name:
        struct.pack_into("<H", b, i + 8, struct.unpack_from("<H", b, i + 8)[0] | 0x800)
        b[i + 46] = 0xFF
    if local_bad_name:
        struct.pack_into("<H", b, 6, struct.unpack_from("<H", b, 6)[0] | 0x800)
        b[30] = 0xFF
    with open(path, "wb") as fh:
        fh.write(bytes(b))


class DigestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a = os.path.join(self.tmp.name, "a.xlsx")
        self.b = os.path.join(self.tmp.name, "b.xlsx")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_resave_changes_the_file_digest(self):
        write_zip(self.a, "2026-09-20T10:15:53Z")
        write_zip(self.b, "2026-09-21T03:18:51Z")
        self.assertNotEqual(dg.file_sha256(self.a), dg.file_sha256(self.b))

    def test_a_resave_does_not_change_the_content_digest(self):
        write_zip(self.a, "2026-09-20T10:15:53Z")
        write_zip(self.b, "2026-09-21T03:18:51Z")
        self.assertEqual(dg.content_sha256(self.a), dg.content_sha256(self.b))

    def test_a_changed_sheet_does_change_the_content_digest(self):
        write_zip(self.a, "2026-09-20T10:15:53Z")
        write_zip(self.b, "2026-09-20T10:15:53Z", sheet=b"<sheet><row>b</row></sheet>")
        self.assertNotEqual(dg.content_sha256(self.a), dg.content_sha256(self.b))

    def test_a_non_zip_input_digests_its_bytes(self):
        p = os.path.join(self.tmp.name, "stories.md")
        with open(p, "wb") as fh:
            fh.write(b"# stories")
        self.assertEqual(dg.content_sha256(p), dg.file_sha256(p))
        self.assertEqual(dg.content_sha256(p), hashlib.sha256(b"# stories").hexdigest())

    def write_deflated(self, path, name="xl/worksheets/sheet1.xml"):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/worksheets/sheet1.xml", b"<row>a</row>" * 5000)
            z.writestr("docProps/core.xml", b"<c>" * 2000)
        if name:
            corrupt_member(path, name)

    def assert_names_member(self, text, ends=")"):
        with self.assertRaises(zipfile.BadZipFile) as cm:
            dg.content_sha256(self.a)
        self.assertTrue(str(cm.exception).startswith(text), str(cm.exception))
        self.assertTrue(str(cm.exception).endswith(ends), str(cm.exception))

    def test_a_corrupt_deflate_member_names_the_member(self):
        self.write_deflated(self.a)
        self.assert_names_member("member 'xl/worksheets/sheet1.xml' cannot be unpacked (")

    def test_a_bad_crc_member_names_the_member(self):
        with zipfile.ZipFile(self.a, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", b"<sheet/>")
        corrupt_member(self.a, "xl/worksheets/sheet1.xml")
        self.assert_names_member("member 'xl/worksheets/sheet1.xml' cannot be unpacked (")

    def test_every_unpack_error_names_the_member(self):
        write_zip(self.a, "2026-09-20T10:15:53Z")
        errors = (zlib.error("z"), OSError("o"), EOFError("e"), RuntimeError("r"), NotImplementedError("n"))
        for err in errors + ((dg.lzma.LZMAError("l"),) if dg.lzma else ()):
            with self.subTest(err=type(err).__name__):
                with mock.patch.object(zipfile.ZipFile, "open", side_effect=err):
                    self.assert_names_member("member 'xl/worksheets/sheet1.xml' cannot be unpacked (")

    def test_a_corrupt_volatile_member_is_skipped(self):
        self.write_deflated(self.a, name="docProps/core.xml")
        self.write_deflated(self.b, name=None)
        self.assertEqual(dg.content_sha256(self.a), dg.content_sha256(self.b))

    def write_members(self, path, members):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in members:
                z.writestr(name, data)

    def test_a_package_past_the_limit_names_the_member(self):
        self.write_members(self.a, [("xl/worksheets/sheet1.xml", b"\0" * 4097)])
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            self.assert_names_member("package unpacks past 0.00390625 MiB at member 'xl/worksheets/sheet1.xml'", ends="'")

    def test_the_limit_counts_the_whole_package(self):
        self.write_members(self.a, [("a.xml", b"\0" * 3000), ("b.xml", b"\0" * 3000)])
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            self.assert_names_member("package unpacks past 0.00390625 MiB at member 'b.xml'", ends="'")

    def test_a_package_at_the_limit_keeps_its_digest(self):
        data = b"\0" * 4096
        self.write_members(self.a, [("xl/worksheets/sheet1.xml", data)])
        expected = hashlib.sha256(b"xl/worksheets/sheet1.xml\0" + hashlib.sha256(data).digest()).hexdigest()
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            self.assertEqual(dg.content_sha256(self.a), expected)

    def test_a_volatile_member_is_not_counted(self):
        self.write_members(self.a, [("docProps/core.xml", b"\0" * 9000), ("xl/worksheets/sheet1.xml", b"<s/>")])
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            digest = dg.content_sha256(self.a)
        self.assertEqual(digest, hashlib.sha256(
            b"xl/worksheets/sheet1.xml\0" + hashlib.sha256(b"<s/>").digest()).hexdigest())

    def test_the_real_limit_is_256_mib(self):
        self.assertEqual(dg.MAX_UNPACKED, 256 * 1024 * 1024)

    def test_a_member_that_under_declares_its_size_is_stopped(self):
        self.write_members(self.a, [("xl/worksheets/sheet1.xml", b"\0" * 9000)])
        with open(self.a, "r+b") as fh:
            raw = fh.read()
            fh.seek(raw.rfind(b"PK\x01\x02") + 24)
            fh.write((100).to_bytes(4, "little"))
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            self.assert_names_member("member 'xl/worksheets/sheet1.xml' cannot be unpacked (Bad CRC-32")

    def test_a_bzip2_member_is_not_unpacked(self):
        try:
            __import__("bz2")
        except ImportError:
            self.skipTest("bz2 is not available")
        with zipfile.ZipFile(self.a, "w", zipfile.ZIP_BZIP2) as z:
            z.writestr("xl/worksheets/sheet1.xml", b"<s/>")
        self.assert_names_member(
            "member 'xl/worksheets/sheet1.xml' cannot be unpacked (only stored and deflated members are read)")

    def write_entries(self, path, entries):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.write_members(path, entries)

    def test_a_duplicate_member_name_is_refused(self):
        cases = [
            ([("x", b"1"), ("x", b"2")], "member 'x' appears 2 times"),
            ([("xl/worksheets/sheet1.xml", b"<s/>"), ("docProps/core.xml", b"a"), ("docProps/core.xml", b"b")],
             "member 'docProps/core.xml' appears 2 times"),
            ([("b.xml", b"1"), ("b.xml", b"2"), ("a.xml", b"1"), ("a.xml", b"2"), ("a.xml", b"3")],
             "member 'a.xml' appears 3 times"),
        ]
        for entries, message in cases:
            with self.subTest(message=message):
                self.write_entries(self.a, entries)
                with self.assertRaises(zipfile.BadZipFile) as cm:
                    dg.content_sha256(self.a)
                self.assertEqual(str(cm.exception), message)

    def test_a_duplicate_name_is_refused_before_the_unpack_limit(self):
        self.write_entries(self.a, [("x", b"\0" * 9000), ("x", b"\0" * 9000)])
        with mock.patch.object(dg, "MAX_UNPACKED", 4096):
            with self.assertRaises(zipfile.BadZipFile) as cm:
                dg.content_sha256(self.a)
        self.assertEqual(str(cm.exception), "member 'x' appears 2 times")

    def test_a_package_past_the_member_limit_is_refused(self):
        self.write_members(self.a, [("d/", b""), ("docProps/core.xml", b""), ("a", b""), ("b", b"")])
        with mock.patch.object(dg, "MAX_MEMBERS", 3):
            with self.assertRaises(zipfile.BadZipFile) as cm:
                dg.content_sha256(self.a)
        self.assertEqual(str(cm.exception), "package has 4 members, past the limit of 3")

    def test_a_package_at_the_member_limit_keeps_its_digest(self):
        self.write_members(self.a, [(f"m{i}", b"") for i in range(3)])
        expected = dg.content_sha256(self.a)
        with mock.patch.object(dg, "MAX_MEMBERS", 3):
            self.assertEqual(dg.content_sha256(self.a), expected)

    def test_the_member_limit_is_checked_before_duplicate_names(self):
        self.write_entries(self.a, [("x", b"1"), ("x", b"2"), ("y", b""), ("z", b"")])
        with mock.patch.object(dg, "MAX_MEMBERS", 3):
            with self.assertRaises(zipfile.BadZipFile) as cm:
                dg.content_sha256(self.a)
        self.assertEqual(str(cm.exception), "package has 4 members, past the limit of 3")

    def test_the_real_member_limit_is_100000(self):
        self.assertEqual(dg.MAX_MEMBERS, 100_000)

    def test_an_unopenable_central_directory_is_refused(self):
        cases = [
            ({"version": 90}, "package cannot be opened (zip file version 9.0)"),
            ({"bad_name": True},
             "package cannot be opened ('utf-8' codec can't decode byte 0xff in position 0: invalid start byte)"),
        ]
        for patch, message in cases:
            with self.subTest(message=message):
                self.write_members(self.a, [("xl/workbook.xml", b"<w/>"), ("b", b"x")])
                patch_first_entry(self.a, **patch)
                with self.assertRaises(zipfile.BadZipFile) as cm:
                    dg.content_sha256(self.a)
                self.assertEqual(str(cm.exception), message)

    def test_a_version_6_3_entry_keeps_its_digest(self):
        self.write_members(self.a, [("xl/workbook.xml", b"<w/>"), ("b", b"x")])
        expected = dg.content_sha256(self.a)
        patch_first_entry(self.a, version=63)
        self.assertEqual(dg.content_sha256(self.a), expected)

    def test_an_undecodable_local_header_name_names_the_member(self):
        self.write_members(self.a, [("xl/workbook.xml", b"<w/>"), ("b", b"x")])
        patch_first_entry(self.a, local_bad_name=True)
        with self.assertRaises(zipfile.BadZipFile) as cm:
            dg.content_sha256(self.a)
        self.assertEqual(str(cm.exception), "member 'xl/workbook.xml' cannot be unpacked "
                                            "('utf-8' codec can't decode byte 0xff in position 0: invalid start byte)")


if __name__ == "__main__":
    unittest.main()

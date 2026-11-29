import hashlib
import os
import sys
import tempfile
import unittest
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

    def assert_names_member(self, text):
        with self.assertRaises(zipfile.BadZipFile) as cm:
            dg.content_sha256(self.a)
        self.assertTrue(str(cm.exception).startswith(text), str(cm.exception))
        self.assertTrue(str(cm.exception).endswith(")"), str(cm.exception))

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
                with mock.patch.object(zipfile.ZipFile, "read", side_effect=err):
                    self.assert_names_member("member 'xl/worksheets/sheet1.xml' cannot be unpacked (")

    def test_a_corrupt_volatile_member_is_skipped(self):
        self.write_deflated(self.a, name="docProps/core.xml")
        self.write_deflated(self.b, name=None)
        self.assertEqual(dg.content_sha256(self.a), dg.content_sha256(self.b))


if __name__ == "__main__":
    unittest.main()

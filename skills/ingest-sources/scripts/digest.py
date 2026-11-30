#!/usr/bin/env python3
"""Two digests for a design input: its bytes, and its content ignoring volatile metadata."""
import collections
import hashlib
import zipfile
import zlib

try:
    import lzma
except ImportError:
    lzma = None

UNPACK_ERRORS = (zipfile.BadZipFile, zlib.error, OSError, EOFError, RuntimeError, NotImplementedError, ValueError)
if lzma:
    UNPACK_ERRORS += (lzma.LZMAError,)

# An Office package stamps the save moment into this part, so two runs of the same
# decrypt-and-save over one arriving file differ here and nowhere else.
VOLATILE = ("docProps/core.xml",)
MAX_UNPACKED = 256 * 1024 * 1024
MAX_MEMBERS = 100_000


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def content_sha256(path):
    if not zipfile.is_zipfile(path):
        return file_sha256(path)
    h = hashlib.sha256()
    total = 0
    try:
        z = zipfile.ZipFile(path)
    except (NotImplementedError, ValueError) as e:
        raise zipfile.BadZipFile(f"package cannot be opened ({e})")
    with z:
        n = len(z.infolist())
        if n > MAX_MEMBERS:
            raise zipfile.BadZipFile(f"package has {n} members, past the limit of {MAX_MEMBERS}")
        counts = collections.Counter(z.namelist())
        for name in sorted(counts):
            if counts[name] > 1:
                raise zipfile.BadZipFile(f"member {name!r} appears {counts[name]} times")
        for name in sorted(z.namelist()):
            if name in VOLATILE:
                continue
            member = hashlib.sha256()
            try:
                if z.getinfo(name).compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise NotImplementedError("only stored and deflated members are read")
                with z.open(name) as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        total += len(chunk)
                        if total > MAX_UNPACKED:
                            break
                        member.update(chunk)
            except UNPACK_ERRORS as e:
                raise zipfile.BadZipFile(f"member {name!r} cannot be unpacked ({e})")
            if total > MAX_UNPACKED:
                raise zipfile.BadZipFile(f"package unpacks past {MAX_UNPACKED / 1048576:g} MiB at member {name!r}")
            h.update(name.encode("utf-8"))
            h.update(b"\0")
            h.update(member.digest())
    return h.hexdigest()

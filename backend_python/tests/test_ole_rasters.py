"""Unit tests for dwg/ole_rasters.py -- extracting embedded certificate images from a DWG.

Scope: this module's own logic -- locating the compound document inside an OLE frame payload,
choosing a stream, finding the image within it, filtering vignettes, and honouring the cache.
Parsing the compound document is olefile's job and is stubbed rather than re-tested; reading the
frames out of the DWG is Aspose.CAD's, so the end-to-end path is covered by
`test_extracts_certificates_from_real_dwg`, which runs only when a real DWG is supplied via
DWG_TEST_SAMPLE.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import dwg.ole_rasters as ole_rasters
from dwg.ole_rasters import _image_from_ole, _sha256, extract_dwg_rasters

_CFB_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")


def _bmp_bytes(width: int = 40, height: int = 30) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (255, 0, 0)).save(buf, format="BMP")
    return buf.getvalue()


class _StubOle:
    """Minimal stand-in for olefile.OleFileIO exposing only what _image_from_ole uses."""

    def __init__(self, streams: "dict[str, bytes]") -> None:
        self._streams = streams
        self.closed = False

    def exists(self, name: str) -> bool:
        return name in self._streams

    def openstream(self, name: str):
        return io.BytesIO(self._streams[name])

    def close(self) -> None:
        self.closed = True


class _StubOlefileModule:
    def __init__(self, streams: "dict[str, bytes]") -> None:
        self._streams = streams
        self.last: "_StubOle | None" = None

    def OleFileIO(self, _fh):  # noqa: N802 - mirrors olefile's API
        self.last = _StubOle(self._streams)
        return self.last


def _with_streams(streams: "dict[str, bytes]"):
    """Patch the olefile import inside _image_from_ole with a stub exposing `streams`."""
    return mock.patch.dict("sys.modules", {"olefile": _StubOlefileModule(streams)})


class TestImageFromOle(unittest.TestCase):
    def test_extracts_bmp_from_contents_stream(self) -> None:
        # OLE2FRAME prefixes the compound document with the entity's own geometry, so the payload
        # is located by searching for the CFB magic rather than at a fixed offset.
        payload = b"\x00" * 128 + _CFB_MAGIC + b"rest-of-document"
        with _with_streams({"CONTENTS": _bmp_bytes()}):
            blob = _image_from_ole(payload)
        self.assertIsNotNone(blob)
        with Image.open(io.BytesIO(blob)) as im:
            self.assertEqual(im.size, (40, 30))

    def test_returns_none_when_payload_has_no_compound_document(self) -> None:
        self.assertIsNone(_image_from_ole(b"\x00" * 512))

    def test_returns_none_for_non_picture_ole_object(self) -> None:
        """An embedded spreadsheet stores a Package stream, not CONTENTS -- skip, don't fail."""
        payload = b"\x00" * 128 + _CFB_MAGIC
        with _with_streams({"Package": b"PK\x03\x04not-an-image"}):
            self.assertIsNone(_image_from_ole(payload))

    def test_falls_back_to_presentation_stream_with_leading_header(self) -> None:
        """OlePres streams prepend a small header before the image bytes."""
        payload = b"\x00" * 128 + _CFB_MAGIC
        with _with_streams({"\x02OlePres000": b"\x11\x22\x33\x44" + _bmp_bytes()}):
            blob = _image_from_ole(payload)
        self.assertIsNotNone(blob)
        self.assertTrue(blob.startswith(b"BM"))

    def test_closes_the_compound_document(self) -> None:
        payload = b"\x00" * 128 + _CFB_MAGIC
        stub = _StubOlefileModule({"CONTENTS": _bmp_bytes()})
        with mock.patch.dict("sys.modules", {"olefile": stub}):
            _image_from_ole(payload)
        self.assertTrue(stub.last.closed)


class TestExtraction(unittest.TestCase):
    def _fake_dwg(self, tmp: Path) -> Path:
        dwg = tmp / "drawing.dwg"
        dwg.write_bytes(b"pretend-dwg-bytes")
        return dwg

    def test_cache_manifest_short_circuits_a_second_extraction(self) -> None:
        """A cached manifest must avoid re-reading the whole drawing -- the slow part of a job."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dwg = self._fake_dwg(tmp)
            out = tmp / "rasters"
            out.mkdir()
            png = out / "cached.png"
            Image.new("RGB", (10, 10)).save(png)
            sha = _sha256(dwg)
            (out / f"{sha[:16]}.rasters.json").write_text(
                json.dumps({"dwg": dwg.name, "sha256": sha, "rasters": [str(png)]}), encoding="utf-8"
            )
            # _iter_ole_payloads is not stubbed here: honouring the cache means it is never called,
            # and the fake .dwg bytes would fail to parse if it were.
            self.assertEqual(extract_dwg_rasters(dwg, out), [png])

    def test_skips_vignettes_below_the_size_floor(self) -> None:
        """Logos, stamps and signatures are embedded the same way; they are not certificates."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dwg = self._fake_dwg(tmp)
            out = tmp / "rasters"
            payloads = [("A1", b"small"), ("A2", b"big")]
            images = {b"small": _bmp_bytes(20, 20), b"big": _bmp_bytes(600, 400)}
            with mock.patch.object(ole_rasters, "_iter_ole_payloads", return_value=iter(payloads)), \
                 mock.patch.object(ole_rasters, "_image_from_ole", side_effect=lambda p: images[p]):
                result = extract_dwg_rasters(dwg, out)
            self.assertEqual(len(result), 1)
            with Image.open(result[0]) as im:
                self.assertEqual(im.size, (600, 400))

    def test_results_are_named_by_entity_handle_and_ordered(self) -> None:
        """Named by the DWG's own stable handle, in traversal order."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dwg = self._fake_dwg(tmp)
            out = tmp / "rasters"
            payloads = [("6CDEAD", b"a"), ("680003", b"b")]
            with mock.patch.object(ole_rasters, "_iter_ole_payloads", return_value=iter(payloads)), \
                 mock.patch.object(ole_rasters, "_image_from_ole", side_effect=lambda p: _bmp_bytes(600, 400)):
                result = extract_dwg_rasters(dwg, out)
            self.assertEqual([p.name.split(".")[1] for p in result], ["ole6CDEAD", "ole680003"])
            self.assertTrue(all(p.exists() for p in result))

    def test_undecodable_payload_is_skipped_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dwg = self._fake_dwg(tmp)
            out = tmp / "rasters"
            with mock.patch.object(ole_rasters, "_iter_ole_payloads", return_value=iter([("A1", b"x"), ("A2", b"y")])), \
                 mock.patch.object(ole_rasters, "_image_from_ole",
                                   side_effect=[b"not-an-image", _bmp_bytes(600, 400)]):
                result = extract_dwg_rasters(dwg, out)
            self.assertEqual(len(result), 1)


class TestRealDwg(unittest.TestCase):
    """End-to-end against a real drawing; skipped unless one is supplied."""

    @unittest.skipUnless(os.environ.get("DWG_TEST_SAMPLE"), "set DWG_TEST_SAMPLE to a .dwg to run")
    def test_extracts_certificates_from_real_dwg(self) -> None:
        sample = Path(os.environ["DWG_TEST_SAMPLE"])
        with tempfile.TemporaryDirectory() as tmp:
            rasters = extract_dwg_rasters(sample, Path(tmp))
            self.assertTrue(rasters, "no embedded certificate images found")
            for path in rasters:
                with Image.open(path) as im:
                    self.assertGreaterEqual(im.width * im.height, 120_000)


if __name__ == "__main__":
    unittest.main()

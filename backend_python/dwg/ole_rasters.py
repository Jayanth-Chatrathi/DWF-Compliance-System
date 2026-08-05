"""Extract the embedded certificate rasters from a DWG, via Aspose.CAD.

Why this module exists
----------------------
The compliance flow needs the municipal certificates (planning conditions / plot certificate)
as OCR-able images. In the old DWF-based pipeline CloudConvert emitted them as sidecar rasters.
With DWG-only input there is no conversion step, so the images have to come out of the DWG itself.

Where the images actually live (verified against a real Sharjah submission DWG):

- `IMAGEDEF` / `CadRasterImage` are **not** the certificates. In DWG (as in DXF) a raster image
  reference stores only an external file path -- e.g. "siteplanreport_..._page-0001.jpg" -- and
  none of the pixel data. Those files are not shipped with the DWG, so this is a dead end.
- `PDFDEFINITION` / `CadPdfUnderlay` likewise reference external PDFs by filename only.
- The certificates are pasted into the drawing as OLE objects, so they live in `CadOle2Frame`
  entities. Each one's `binary_data` is an embedded **OLE Compound File Binary** document whose
  `CONTENTS` stream is a complete BMP ("Picture (Device Independent Bitmap)" / `StaticDib`).
  That BMP is the scanned certificate, and it is legible enough for OCR.

A note on the previous implementation, since the reasoning looked sound and was wrong: this module
originally shelled out to GNU LibreDWG's `dwgread`, on the belief that Aspose.CAD did not expose
OLE payload bytes. It does -- `CadOle2Frame.binary_data` -- and yields byte-identical images. The
mistaken conclusion came from an entity-type census that had been truncated to the top 18 types,
which hid the file's 6 `CadOle2Frame` entities. Dropping LibreDWG removed a 59 MB native
dependency that had to be provisioned separately on every machine running the backend; everything
here now comes from `aspose-cad` in requirements.txt.

(The DWG's compressed object stream is still why the payload cannot simply be scanned for out of
the raw file: the compound-document magic appears zero times in the bytes on disk. Aspose decodes
the section, which is what makes `binary_data` available.)
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Iterator, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)

# Compound File Binary (OLE2) header magic. The payload is located by searching for this rather
# than at a fixed offset, because the frame's data is prefixed by entity geometry whose length
# varies by DWG version.
_CFB_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")

# Image magics we can hand to PIL directly. A DIB pasted by AutoCAD arrives as a full BMP file.
_IMAGE_MAGICS: Tuple[Tuple[bytes, str], ...] = (
    (b"BM", "bmp"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
)

# Certificates are full-page scans; anything much smaller is a logo/stamp/signature vignette and
# is not worth an OCR round-trip. Kept deliberately permissive -- the OCR backend classifies each
# image anyway and returns kind='other' for non-certificates.
_MIN_PIXELS = 120_000  # e.g. ~415x290

_UNSAFE_NAME = re.compile(r"[^0-9A-Za-z_-]+")


class DwgRasterExtractionError(RuntimeError):
    """Raised when the drawing cannot be read at all."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _short_type_name(entity: Any) -> str:
    return str(entity.get_type()).rsplit(".", 1)[-1]


def _iter_ole_payloads(dwg_path: Path) -> Iterator[Tuple[str, bytes]]:
    """Stream (stable_id, payload_bytes) for every OLE frame in the drawing.

    Every block definition is scanned, not just placed geometry (unlike design/dwg_reader.py): a
    certificate is a certificate wherever it sits, the set is tiny, and choosing between several
    plots' certificates is guidelines/extractor.py's job, not this module's.
    """
    import aspose.cad as cad
    from aspose.cad.fileformats.cad import CadImage
    from aspose.cad.fileformats.cad.cadobjects import CadOle2Frame
    from aspose.pycore import cast

    from .parser import apply_license

    # Like every other Image.load() call site, and for the same reason: this runs in its own
    # `run_isolated` child process, where nothing else has applied the licence. An evaluation-mode
    # read here would silently drop certificates -- a plot whose conditions certificate went
    # missing gets no planning rules at all. See dwg/parser.apply_license.
    licence_warning = apply_license(cad)
    if licence_warning:
        LOGGER.warning("ole rasters: %s", licence_warning)

    try:
        image = cad.Image.load(str(dwg_path))
    except Exception as exc:
        raise DwgRasterExtractionError(f"Aspose.CAD could not read {dwg_path.name}: {exc}") from exc

    try:
        cad_image = cast(CadImage, image)
        seen_handles: set = set()
        ordinal = 0

        def frames_in(entities: Any) -> Iterator[Tuple[str, bytes]]:
            nonlocal ordinal
            for entity in entities:
                if _short_type_name(entity) != "CadOle2Frame":
                    continue
                handle = getattr(entity, "object_handle", None)
                if handle:
                    if handle in seen_handles:
                        continue
                    seen_handles.add(handle)
                ordinal += 1
                # The DWG's own handle is the stable identifier; fall back to traversal order.
                ident = _UNSAFE_NAME.sub("", str(handle)) if handle else ""
                ident = ident or f"n{ordinal:04d}"
                try:
                    frame = cast(CadOle2Frame, entity)
                    payload = bytes(frame.binary_data or b"")
                except Exception as exc:
                    LOGGER.warning("OLE frame %s: payload unreadable (%s)", ident, exc)
                    continue
                if payload:
                    yield (ident, payload)

        yield from frames_in(getattr(cad_image, "entities", []) or [])

        block_entities = getattr(cad_image, "block_entities", None)
        if block_entities is not None:
            names = list(block_entities.keys_typed)
            blocks = list(block_entities.values_typed)
            for name, block in zip(names, blocks):
                try:
                    entities = list(block.entities)
                except Exception as exc:
                    LOGGER.debug("block %r: entities unreadable (%s)", name, exc)
                    continue
                yield from frames_in(entities)
    finally:
        try:
            image.dispose()
        except Exception:  # disposal is best-effort; must not mask a real error
            pass


def _image_from_ole(payload: bytes) -> Optional[bytes]:
    """Return raw image bytes from one OLE frame payload, or None if it holds no picture.

    Non-picture OLE objects do occur in real drawings (an embedded Excel schedule, for example,
    stores a `Package` stream instead of `CONTENTS`); those are skipped rather than treated as
    an error.
    """
    start = payload.find(_CFB_MAGIC)
    if start == -1:
        return None
    try:
        import olefile
    except ImportError as exc:  # pragma: no cover - dependency is declared in requirements.txt
        raise DwgRasterExtractionError("olefile is required to read embedded OLE certificates") from exc

    try:
        ole = olefile.OleFileIO(io.BytesIO(payload[start:]))
    except Exception as exc:
        LOGGER.warning("OLE frame: unreadable compound document (%s)", exc)
        return None
    try:
        for stream in ("CONTENTS", "\x02OlePres000", "\x01Ole10Native"):
            if not ole.exists(stream):
                continue
            data = ole.openstream(stream).read()
            for magic, _fmt in _IMAGE_MAGICS:
                pos = data.find(magic, 0, 512)  # presentation streams prepend a small header
                if pos != -1:
                    return data[pos:]
        return None
    finally:
        ole.close()


def extract_dwg_rasters(
    dwg_path: "Path | str",
    out_dir: "Path | str",
    *,
    min_pixels: int = _MIN_PIXELS,
) -> List[Path]:
    """Extract embedded OLE certificate images from `dwg_path` into `out_dir` as PNGs.

    Returns the PNG paths in stable traversal order. Results are cached: a manifest keyed by the
    drawing's sha256 lets repeat runs skip the (slow) full-drawing read entirely.
    """
    from PIL import Image

    dwg_path = Path(dwg_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sha = _sha256(dwg_path)
    manifest_path = out_dir / f"{sha[:16]}.rasters.json"
    if manifest_path.exists():
        try:
            cached = [Path(p) for p in json.loads(manifest_path.read_text(encoding="utf-8"))["rasters"]]
        except (ValueError, KeyError):
            cached = []
        if cached and all(p.exists() for p in cached):
            LOGGER.info("dwg rasters: %d from cache (%s)", len(cached), manifest_path.name)
            return cached

    results: List[Path] = []
    skipped = 0
    for ident, payload in _iter_ole_payloads(dwg_path):
        blob = _image_from_ole(payload)
        if blob is None:
            skipped += 1
            continue
        try:
            with Image.open(io.BytesIO(blob)) as im:
                im.load()
                if im.width * im.height < min_pixels:
                    LOGGER.debug("dwg rasters: skipping %dx%d vignette at %s", im.width, im.height, ident)
                    skipped += 1
                    continue
                dest = out_dir / f"{sha[:16]}.ole{ident}.png"
                im.convert("RGB").save(dest)
        except Exception as exc:
            LOGGER.warning("OLE frame %s: image could not be decoded (%s)", ident, exc)
            skipped += 1
            continue
        results.append(dest)
        LOGGER.info("dwg rasters: extracted %s", dest.name)

    manifest_path.write_text(
        json.dumps({"dwg": dwg_path.name, "sha256": sha, "rasters": [str(p) for p in results]}, indent=2),
        encoding="utf-8",
    )
    LOGGER.info("dwg rasters: %d image(s) extracted, %d non-picture OLE object(s) skipped",
                len(results), skipped)
    return results


def main(argv: Optional[List[str]] = None) -> int:
    """CLI: python -m dwg.ole_rasters drawing.dwg [out_dir]"""
    import argparse

    p = argparse.ArgumentParser(description="Extract embedded OLE certificate rasters from a DWG.")
    p.add_argument("dwg")
    p.add_argument("out_dir", nargs="?", default="dwg_rasters")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    paths = extract_dwg_rasters(a.dwg, a.out_dir)
    for path in paths:
        print(path)
    return 0 if paths else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

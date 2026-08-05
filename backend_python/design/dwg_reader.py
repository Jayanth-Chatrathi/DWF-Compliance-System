"""Read a DesignModel straight out of a DWG via Aspose.CAD -- no conversion step.

Replaces the old CloudConvert -> DXF -> ezdxf route. Only the *text* layer of the drawing is
needed here (see annotations.py for why), so this module's job is to yield every placed TEXT and
MTEXT as `(text, x, y, owner_block)` and hand it to `build_design_model`.

Three Aspose.CAD details that are easy to get wrong (all confirmed by live introspection against
aspose-cad==26.6, and mirrored from dwg/parser.py):

- `Image.load()` returns a base `Image`; entities/blocks are only reachable after
  `aspose.pycore.cast(CadImage, image)`, and each entity likewise comes back as the base
  `CadEntityBase` and must be cast to its concrete subtype before its fields are readable. The
  reliable type discriminator is the .NET runtime type name, not the Python-side `type_name`
  (which is an opaque int).
- `CadImage.block_entities` is a .NET dictionary that raises on plain iteration
  ("Unkmown value type: 'System.Collections.DictionaryEntry'"); it must be walked via its
  `keys_typed` / `values_typed` views.
- **`CadImage.entities` is not the drawing.** On a real submission DWG it held 100 entities while
  the block table's own `*Model_Space` block held 5,357 -- the actual model-space content. Paper
  space likewise lives in `*Paper_Space*` blocks, not behind the per-entity `layout_tab_name` tag.
  Both are walked here, deduplicated by entity handle.

Text arrives with its inline formatting codes intact (unlike ezdxf's `plain_text()`), so
`clean_text` does that stripping -- see annotations.clean_text.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from dwg.parser import apply_license, release_image

from .annotations import Annotation, build_design_model, clean_text
from .models import DesignModel

LOGGER = logging.getLogger(__name__)

# Annotations in model space are grouped under this pseudo-block, matching how ezdxf exposed
# model space as a block and keeping per-block floor inference unchanged.
MODEL_SPACE = "*Model_Space"
_PAPER_SPACE_PREFIX = "*Paper_Space"

# Guards a pathological/self-referential block graph; real drawings nest only a few levels.
_MAX_INSERT_DEPTH = 12


def _short_type_name(entity: Any) -> str:
    return str(entity.get_type()).rsplit(".", 1)[-1]


def _xy(point: Any) -> Tuple[float, float]:
    if point is None:
        return (0.0, 0.0)
    return (float(getattr(point, "x", 0.0) or 0.0), float(getattr(point, "y", 0.0) or 0.0))


def _annotation(entity: Any, owner: str) -> Optional[Annotation]:
    """Return one cleaned annotation for a TEXT/MTEXT entity, else None."""
    from aspose.pycore import cast

    type_name = _short_type_name(entity)
    try:
        if type_name == "CadText":
            from aspose.cad.fileformats.cad.cadobjects import CadText

            text = cast(CadText, entity)
            raw = str(getattr(text, "default_value", "") or "")
            x, y = _xy(getattr(text, "first_alignment", None))
        elif type_name == "CadMText":
            from aspose.cad.fileformats.cad.cadobjects import CadMText

            mtext = cast(CadMText, entity)
            raw = str(getattr(mtext, "full_text", "") or getattr(mtext, "text", "") or "")
            x, y = _xy(getattr(mtext, "insertion_point", None))
        else:
            return None
    except Exception:  # never let one malformed entity abort the read
        return None

    cleaned = clean_text(raw)
    return (cleaned, x, y, owner) if cleaned else None


def _dimension_measurement(entity: Any) -> Optional[Tuple[str, float, float, float]]:
    """Return (anonymous_block, measurement, x, y) for a DIMENSION entity, else None."""
    from aspose.pycore import cast

    if "Dimension" not in _short_type_name(entity):
        return None
    from aspose.cad.fileformats.cad.cadobjects import CadDimensionBase

    try:
        dim = cast(CadDimensionBase, entity)
        block = str(getattr(dim, "block_name", "") or "")
        if not block:
            return None
        measurement = float(getattr(dim, "actual_measurement", 0.0) or 0.0)
        x, y = _xy(getattr(dim, "middle_text_location", None) or getattr(dim, "definition_point", None))
        return (block, measurement, x, y)
    except Exception:
        return None


def _insert_target(entity: Any) -> Optional[str]:
    """Return the block name an INSERT references, else None."""
    from aspose.pycore import cast

    if _short_type_name(entity) != "CadInsertObject":
        return None
    from aspose.cad.fileformats.cad.cadobjects import CadInsertObject

    try:
        return str(getattr(cast(CadInsertObject, entity), "name", "") or "") or None
    except Exception:
        return None


def _format_measurement(value: float) -> str:
    """Render a dimension measurement as a bare number ('3', '12.45') for annotation matching."""
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _block_map(cad_image: Any) -> Dict[str, Any]:
    block_entities = getattr(cad_image, "block_entities", None)
    if block_entities is None:
        return {}
    return dict(zip(list(block_entities.keys_typed), list(block_entities.values_typed)))


def _entities_of(block: Any, name: str) -> List[Any]:
    try:
        return list(block.entities)
    except Exception as exc:
        LOGGER.warning("block %r: entities unreadable (%s)", name, exc)
        return []


def iter_dwg_annotations(cad_image: Any) -> Iterator[Annotation]:
    """Yield the design annotations that are actually *placed* in the drawing.

    Scope
    -----
    Only geometry reachable from model space or a paper-space layout, following INSERT references
    transitively. This matters more than it sounds: the sample submission DWG defines **4,012**
    blocks but places only 188 of them. The unreferenced remainder are leftovers -- other
    buildings' floor plans, pasted in and deleted, or never purged -- and they are not part of the
    drawing. Reading every block definition instead pulled in three other buildings' worth of
    units (32 units / 2,616 m² instead of this plot's 10 units / 306.79 m²), invented an `office`
    use the plot does not have, and picked a road width off an unplaced sheet.

    Note that `CadImage.entities` is *not* a sufficient root -- see the module docstring. Model and
    paper space are read from the block table (`*Model_Space`, `*Paper_Space*`) and merged with
    `CadImage.entities`, deduplicated by entity handle.

    Dimensions
    ----------
    A dimension's *label* and its *value* are stored apart. AutoCAD renders each dimension into an
    anonymous `*D####` block holding the arrows, lines and the label text (e.g. an MTEXT reading
    "SETBACK"), while the measured number lives on the DIMENSION entity as `actual_measurement` and
    never appears as text anywhere. Reading only TEXT/MTEXT therefore finds every SETBACK callout
    but no distance to go with it. (The old CloudConvert route hid this: converting to DXF exploded
    dimensions into plain text, so the number was already an annotation.)

    Each placed dimension contributes its label block's text plus a synthetic numeric annotation at
    its text location, owned by that same `*D####` block, so the label/value pairing in
    `build_design_model` resolves with no special-casing downstream.
    """
    blocks = _block_map(cad_image)
    annotations: List[Annotation] = []
    dimensions: List[Tuple[str, float, float, float]] = []
    dimension_blocks: Set[str] = set()
    seen_handles: Set[Any] = set()
    visited_blocks: Set[str] = set()

    def walk(entities: List[Any], owner: str, depth: int) -> None:
        for entity in entities:
            handle = getattr(entity, "object_handle", None)
            if handle:
                if handle in seen_handles:
                    continue
                seen_handles.add(handle)

            ann = _annotation(entity, owner)
            if ann is not None:
                annotations.append(ann)

            target = _insert_target(entity)
            if target is not None:
                if target in blocks and target not in visited_blocks and depth < _MAX_INSERT_DEPTH:
                    visited_blocks.add(target)
                    walk(_entities_of(blocks[target], target), target, depth + 1)
                continue

            dim = _dimension_measurement(entity)
            if dim is not None:
                dimensions.append(dim)
                dimension_blocks.add(dim[0])

    roots = [n for n in blocks if n == MODEL_SPACE or n.startswith(_PAPER_SPACE_PREFIX)]
    visited_blocks.update(roots)
    walk(list(getattr(cad_image, "entities", []) or []), MODEL_SPACE, 0)
    for name in sorted(roots):
        walk(_entities_of(blocks[name], name), name, 0)

    # A drawing whose content sits somewhere this traversal cannot see would silently yield an
    # empty design, which is worse than over-reading. Fall back to every block definition.
    if not annotations:
        LOGGER.warning(
            "No placed annotations found via model/paper space; falling back to scanning all %d "
            "block definitions (results may include content not placed in the drawing).", len(blocks)
        )
        for name, block in blocks.items():
            for entity in _entities_of(block, name):
                ann = _annotation(entity, name)
                if ann is not None:
                    annotations.append(ann)
                dim = _dimension_measurement(entity)
                if dim is not None:
                    dimensions.append(dim)
                    dimension_blocks.add(dim[0])

    yield from annotations

    # The label text ("SETBACK") lives inside the *D block the DIMENSION points at.
    for name in sorted(dimension_blocks):
        block = blocks.get(name)
        if block is None:
            continue
        for entity in _entities_of(block, name):
            ann = _annotation(entity, name)
            if ann is not None:
                yield ann

    for name, measurement, x, y in dimensions:
        yield (_format_measurement(measurement), x, y, name)


def read_design(dwg_path: "Path | str") -> DesignModel:
    """Read `dwg_path` (a .dwg) into a DesignModel."""
    import aspose.cad as cad
    from aspose.cad.fileformats.cad import CadImage
    from aspose.pycore import cast

    dwg_path = Path(dwg_path)
    if not dwg_path.exists():
        raise FileNotFoundError(dwg_path)

    # This runs in its own `run_isolated` child process, so the licence has to be applied here
    # too -- dwg/parser.py applying it does not carry across the process boundary. Without it
    # this read was the one part of a job still parsing in evaluation mode, which does not fail
    # but does re-attribute annotations to different owner blocks. See dwg/parser.apply_license.
    licence_warning = apply_license(cad)
    if licence_warning:
        LOGGER.warning("design: %s", licence_warning)

    image = cad.Image.load(str(dwg_path))
    try:
        cad_image = cast(CadImage, image)
        texts: List[Annotation] = list(iter_dwg_annotations(cad_image))
    finally:
        # `aspose.cad.Image` has no `dispose()` - it is a context manager. The previous
        # `image.dispose()` therefore raised AttributeError on *every* run, and the bare
        # `except Exception: pass` swallowed it, so this drawing was never actually released.
        # See dwg/parser.py::release_image.
        release_image(image)

    LOGGER.info("design: read %d placed annotations from %s", len(texts), dwg_path.name)
    model = build_design_model(texts, source_drawing=dwg_path.name)
    if licence_warning:
        model.warnings.append(licence_warning)
    return model

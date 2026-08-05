"""Data models for the extracted design (what the drawing proposes)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Unit:
    """A labelled space in the design (shop, mezzanine unit, office, studio, room...)."""

    label: str
    kind: str = "unknown"          # commercial | office | residential | studio | mezzanine_unit | unknown
    floor: str = ""                # ground | mezzanine | first | ...
    area_sqm: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SetbackAnnotation:
    """A 'SETBACK' callout found on a plan, with the nearest dimension value if resolvable."""

    label: str
    value_m: Optional[float]
    block: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LevelAnnotation:
    """One levels datum read off the drawing ("+ 14.40 M PL", "FFL(+)7.65M").

    `marker` is what the sheet tags it with - FFL/SSL/RCC/PL - and it is the whole difficulty in
    "how tall is the building": the topmost *finished floor* is not the height, the parapet/apex is.
    """

    value_m: float
    marker: str = ""          # FFL | SSL | PL | RCC | LVL | ""
    kind: str = "level"       # readable expansion of `marker`
    text: str = ""            # the annotation verbatim

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DesignModel:
    """Structured, checkable summary of the proposed design."""

    source_drawing: str = ""
    plot_no: str = ""
    plot_no_candidates: List[str] = field(default_factory=list)
    # A site plan prints two different kinds of plot number and they answer different
    # questions. `plot_no_title_block` is the drawing's own claim about which plot it
    # governs; `plot_no_parcel_labels` is the survey's neighbourhood, which contains the
    # subject *and* its neighbours. See annotations.build_design_model. Only the
    # certificate settles it, so `plot_no_source` records where plot_no actually came
    # from ("certificate" once compliance has reconciled it).
    plot_no_title_block: str = ""
    plot_no_parcel_labels: List[str] = field(default_factory=list)
    plot_no_source: str = ""

    floors_present: List[str] = field(default_factory=list)     # canonical, ground..roof
    occupiable_floors: List[str] = field(default_factory=list)  # excludes roof
    height_code: str = ""                                       # e.g. "G+M+1"
    height_code_annotated: str = ""                             # first code printed on the drawing
    # Every distinct height code the drawing prints. A sheet can contradict itself - the sample's
    # title block says "(G+1)" and its section says "G + M + 1" - and reporting only the first
    # hides that one of them is wrong. See annotations._HEIGHT_CODE.
    height_codes_annotated: List[str] = field(default_factory=list)

    uses_present: List[str] = field(default_factory=list)       # commercial|office|residential|studio
    units: List[Unit] = field(default_factory=list)
    total_unit_area_sqm: Optional[float] = None
    studios_present: bool = False
    # Dwelling-indicator room labels and their counts. A drawing can lay flats out room by room
    # without ever writing FLAT-01, and then `units` lists no homes at all. These are raw label
    # occurrences until the geometry resolves the plan views (see design/depiction.py), after
    # which they are physical counts.
    dwelling_room_counts: Dict[str, int] = field(default_factory=dict)

    # Filled in once the plan views are known (design/depiction.apply_depiction). A sheet draws
    # every storey separately plus elevations and sections, so a raw label tally counts depictions
    # rather than objects; these are the resolved physical counts.
    plan_view_count: int = 0
    view_floors: Dict[str, str] = field(default_factory=dict)      # view index -> storey name
    label_physical_counts: Dict[str, int] = field(default_factory=dict)
    dwellings_by_floor: Dict[str, int] = field(default_factory=dict)

    levels: List["LevelAnnotation"] = field(default_factory=list)
    building_height_m: Optional[float] = None    # highest datum drawn (the apex, not the top floor)
    top_floor_level_m: Optional[float] = None    # highest FFL, kept apart so the two aren't confused

    setbacks: List[SetbackAnnotation] = field(default_factory=list)
    annotated_setback_m: Optional[float] = None                 # representative (modal) as-drawn setback

    parking_annotations: List[str] = field(default_factory=list)
    road_width_m: Optional[float] = None
    commercial_corridor_width_m: Optional[float] = None
    built_up_pct: Optional[float] = None

    text_annotation_count: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["units"] = [u.to_dict() for u in self.units]
        payload["setbacks"] = [s.to_dict() for s in self.setbacks]
        payload["levels"] = [l.to_dict() for l in self.levels]
        return payload

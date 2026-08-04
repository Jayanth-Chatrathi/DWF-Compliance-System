"""Tests for rag/chunker.py -- what the chat assistant can actually quote, and what it costs.

Compliance chunks: two engines emit `compliance_report.json` in the same shape but with
different evidence keys (see compliance/plot_engine.py's docstring): `engine.py`'s egress rules
use bare `measured`/`required` in millimetres, `plot_engine.py`'s municipal rules use
`observed_m`/`required_m` in metres and `observed_pct` for coverage. The chunker read only the
first pair, so every measured plot finding reached the retriever as a bare status with no
number attached.

CAD chunks: the chunker uses two fields of `cad_model.json` -- layer names and text labels --
which on a real job are 0.63 MB of a 2,831 MB file. It now reads them from the digest
`process_dwg.py` writes into `cad_model_summary.json`, and must produce byte-identical chunks
either way so that re-ingesting a job processed before the digest existed still works.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from rag.chunker import JobChunker


def _chunks_for(evaluations, summary=None):
    with tempfile.TemporaryDirectory() as tmp:
        job_dir = Path(tmp)
        (job_dir / "compliance_report.json").write_text(
            json.dumps({
                "summary": summary or {"total": len(evaluations), "passed": 0, "failed": 0,
                                       "warning": 0, "not_applicable": 0},
                "evaluations": evaluations,
            }),
            encoding="utf-8",
        )
        return JobChunker("job1", job_dir)._chunk_compliance()


def _evaluation(rule_id, evidence, status="FAILED"):
    return {
        "rule_id": rule_id,
        "rule_name": rule_id.replace("-", " ").title(),
        "status": status,
        "entity": "plot 9903",
        "page_id": None,
        "evidence": evidence,
        "confidence": 0.85,
    }


class TestComplianceChunkDetail(unittest.TestCase):
    def test_metre_evidence_reaches_the_chunk_text(self) -> None:
        """A measured setback is the whole point of the finding; it must be quotable."""
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})])

        self.assertIn("Measured 0.0m, required 3.0m.", chunks[0].text)

    def test_millimetre_evidence_still_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([_evaluation("R-DOOR-MIN-WIDTH", {"measured": 850.0, "required": 900.0})])

        self.assertIn("Measured 850.0mm, required 900.0mm.", chunks[0].text)

    def test_percentage_evidence_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-COVERAGE", {"observed_pct": 80.41, "required": "per approved manual"},
                        status="WARNING")
        ])

        self.assertIn("Measured 80.41%.", chunks[0].text)

    def test_built_up_area_evidence_reaches_the_chunk_text(self) -> None:
        """The real R-PLOT-COVERAGE evidence shape (compliance/plot_engine.py) carries the
        absolute built_up_area_sqm/plot_area_sqm figures alongside observed_pct - only the
        percentage used to reach chunk text, so the chat assistant could see "80.41%" but never
        the 518.64 m² of 645.0 m² it was a percentage of."""
        chunks = _chunks_for([
            _evaluation("R-PLOT-COVERAGE", {
                "observed_pct": 80.41,
                "built_up_area_sqm": 518.64,
                "plot_area_sqm": 645.0,
                "required": "per approved manual",
            }, status="WARNING")
        ])

        self.assertIn("Built-up area 518.64m2 of 645.0m2 plot (80.41% coverage).", chunks[0].text)

    def test_built_up_area_without_percentage_still_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-COVERAGE", {
                "built_up_area_sqm": 518.64,
                "plot_area_sqm": 645.0,
            }, status="WARNING")
        ])

        self.assertIn("Built-up area 518.64m2 of 645.0m2 plot.", chunks[0].text)

    def test_reason_is_used_when_there_is_nothing_measured(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-MEZZ-USE", {"reason": "no mezzanine floor in design"},
                        status="NOT_APPLICABLE")
        ])

        self.assertIn("Reason: no mezzanine floor in design.", chunks[0].text)

    def test_a_finding_with_no_numbers_still_chunks(self) -> None:
        chunks = _chunks_for([_evaluation("R-PLOT-USE", {"method": "unit labels"}, status="PASSED")])

        self.assertEqual(len(chunks), 2)  # the finding plus the summary
        self.assertIn("R-PLOT-USE", chunks[0].text)

    def test_a_measured_zero_is_not_dropped_as_missing(self) -> None:
        """`0.0` is falsy; a building on the boundary is exactly what must not go unreported."""
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})])

        self.assertIn("Measured 0.0m", chunks[0].text)


class TestStatedRequirementEvidence(unittest.TestCase):
    """Most municipal rules aren't measurements — they compare a stated requirement against what
    the drawing shows, as a plain `required`/`observed` pair. Nothing read that pair, so six of
    the eight findings on the sample report reached the retriever as a bare PASSED/FAILED with
    every number stripped out, and the assistant answered "the plot area is not specified in the
    context" from a report stating 645 m² twice."""

    def test_the_certificates_plot_area_reaches_the_chunk_text(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-AREA-CORROBORATION", {
                "required": "645 m2 (21.5 x 30 m)",
                "observed": "645 m2 (21.5 x 30 m)",
                "certificate_area_sqm": 645.0,
            }, status="PASSED")
        ])

        self.assertIn("Required: 645 m2 (21.5 x 30 m); observed: 645 m2 (21.5 x 30 m).", chunks[0].text)

    def test_list_valued_evidence_reads_as_prose_not_repr(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-PLOT-USE", {
                "required": ["commercial", "office", "residential"],
                "observed": ["commercial", "residential"],
            }, status="PASSED")
        ])

        self.assertIn(
            "Required: commercial, office, residential; observed: commercial, residential.",
            chunks[0].text,
        )

    def test_a_measured_finding_keeps_both_its_measurement_and_its_requirement(self) -> None:
        """R-PLOT-COVERAGE carries measured areas *and* a stated requirement; appending rather
        than another elif branch is what keeps both halves."""
        chunks = _chunks_for([
            _evaluation("R-PLOT-COVERAGE", {
                "observed_pct": 80.41,
                "built_up_area_sqm": 518.64,
                "plot_area_sqm": 645.0,
                "required": "per approved manual",
                "observed": "80.41%",
            }, status="WARNING")
        ])

        self.assertIn("Built-up area 518.64m2 of 645.0m2 plot (80.41% coverage).", chunks[0].text)
        self.assertIn("Required: per approved manual; observed: 80.41%.", chunks[0].text)

    def test_a_millimetre_finding_is_not_restated_as_a_pair(self) -> None:
        """engine.py's egress rules carry `required` in mm with no `observed`; the pair clause
        must not fire off the half of it that happens to be present."""
        chunks = _chunks_for([_evaluation("R-DOOR-MIN-WIDTH", {"measured": 850.0, "required": 900.0})])

        self.assertIn("Measured 850.0mm, required 900.0mm.", chunks[0].text)
        self.assertNotIn("Required:", chunks[0].text)

    def test_a_stated_zero_is_not_treated_as_absent(self) -> None:
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {"required": 3.0, "observed": 0.0})])

        self.assertIn("Required: 3.0; observed: 0.0.", chunks[0].text)

    def test_reason_still_fires_when_the_pair_is_half_present(self) -> None:
        chunks = _chunks_for([
            _evaluation("R-DOOR-MIN-WIDTH",
                        {"reason": "door width unavailable", "required": 900.0}, status="WARNING")
        ])

        self.assertIn("Reason: door width unavailable.", chunks[0].text)


class TestCadModelChunks(unittest.TestCase):
    LAYERS = {"A-Wall": {"purpose": "WALL"}, "plot": {"purpose": "UNKNOWN"}}
    LABELS = [
        {"entity_id": "e1", "text_content": "SHOP-01", "evidence": ["primitive_is_text"]},
        {"entity_id": "e2", "text_content": "AREA=50.91SQ.M"},
        {"entity_id": "e3", "text_content": "SHOP-01"},          # repeated across views
        {"entity_id": "e4", "text_content": "   "},              # whitespace only
    ]

    def _job(self, tmp, *, full=False, digest=False):
        job_dir = Path(tmp)
        if full:
            (job_dir / "cad_model.json").write_text(json.dumps({
                "documents": [{
                    "source_file": "input.dwg", "entity_count": 4,
                    "layer_table": self.LAYERS, "text_labels": self.LABELS,
                    # The sections nothing reads, and which make the real file multi-gigabyte.
                    "topology": {"wall_relationships": [{"entity_id_a": "a", "entity_id_b": "b"}]},
                    "evidence_records": [{"entity_id": "e1", "predicted": "TEXT"}],
                }],
            }), encoding="utf-8")
        if digest:
            (job_dir / "cad_model_summary.json").write_text(json.dumps({
                "total_entities": 4, "document_count": 1, "global_type_counts": {}, "warning_count": 0,
                "documents": [{
                    "source_file": "input.dwg", "entity_count": 4, "type_counts": {},
                    "layer_names": list(self.LAYERS),
                    "text_labels": {"SHOP-01": 2, "AREA=50.91SQ.M": 1},
                }],
            }), encoding="utf-8")
        return JobChunker("job1", job_dir)

    def test_digest_and_full_file_produce_identical_chunks(self) -> None:
        """A job ingested before the digest existed must chunk exactly the same way."""
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            legacy = self._job(a, full=True)._chunk_cad_model()
            digest = self._job(b, digest=True)._chunk_cad_model()

        self.assertEqual([c.text for c in legacy], [c.text for c in digest])
        self.assertEqual([c.metadata for c in legacy], [c.metadata for c in digest])

    def test_legacy_list_format_digest_degrades_to_count_one_without_crashing(self) -> None:
        """Digests written before counts existed store a bare deduplicated list. Counts aren't
        recoverable from that, but ingestion must not break on an old job's digest."""
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            (job_dir / "cad_model_summary.json").write_text(json.dumps({
                "total_entities": 4, "document_count": 1, "global_type_counts": {}, "warning_count": 0,
                "documents": [{
                    "source_file": "input.dwg", "entity_count": 4, "type_counts": {},
                    "layer_names": list(self.LAYERS),
                    "text_labels": ["SHOP-01", "AREA=50.91SQ.M"],
                }],
            }), encoding="utf-8")

            chunks = JobChunker("job1", job_dir)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("'SHOP-01'", labels.text)
        self.assertIn("Total 2 distinct label string(s), 2 occurrence(s)", labels.text)

    def test_digest_is_preferred_over_the_multi_gigabyte_file(self) -> None:
        """Both present: the digest must win, or the saving never materialises."""
        with tempfile.TemporaryDirectory() as tmp:
            job = self._job(tmp, full=True, digest=True)
            # Make reading the full file fail loudly, so preferring it cannot pass silently.
            (Path(tmp) / "cad_model.json").write_text("{ not json", encoding="utf-8")

            chunks = job._chunk_cad_model()

        self.assertEqual(len(chunks), 2)
        self.assertIn("SHOP-01", chunks[1].text)

    def test_labels_are_counted_not_deduplicated_and_blanks_are_dropped(self) -> None:
        """SHOP-01 appears twice in LABELS (repeated across views) - the count must survive,
        not collapse to one occurrence the way a plain dedup would."""
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("'SHOP-01' x2", labels.text)
        self.assertIn("Total 2 distinct label string(s), 3 occurrence(s)", labels.text)

    def test_layer_names_are_chunked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, digest=True)._chunk_cad_model()

        layers = next(c for c in chunks if c.metadata["chunk_type"] == "layer_summary")
        self.assertIn("A-Wall", layers.text)
        self.assertIn("Total 2 layer(s)", layers.text)

    def test_no_cad_artifacts_at_all_yields_no_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_cad_model(), [])

    def test_digest_without_documents_falls_back_to_the_full_file(self) -> None:
        """cad_model_summary.json predates the digest on jobs between the two changes."""
        with tempfile.TemporaryDirectory() as tmp:
            job = self._job(tmp, full=True)
            (Path(tmp) / "cad_model_summary.json").write_text(
                json.dumps({"total_entities": 4, "document_count": 1}), encoding="utf-8")

            chunks = job._chunk_cad_model()

        self.assertEqual(len(chunks), 2)
        self.assertIn("SHOP-01", chunks[1].text)


class TestDesignChunks(unittest.TestCase):
    """design.json (the flow's DesignModel) is the only source of per-floor labelled area -
    R-PLOT-COVERAGE is a single whole-building geometry measurement, not a per-floor one. Before
    _chunk_design existed the chunker never read design.json at all, so "total buildup area" /
    "floor area" questions had nothing correct to quote."""

    def _design_job(self, tmp, design):
        job_dir = Path(tmp)
        (job_dir / "design.json").write_text(json.dumps(design), encoding="utf-8")
        return JobChunker("job1", job_dir)

    def test_no_design_json_yields_no_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_design(), [])

    def test_area_is_summed_per_floor_not_reported_as_one_total(self) -> None:
        design = {
            "units": [
                {"label": "SHOP-01", "kind": "commercial", "floor": "ground", "area_sqm": 55.2},
                {"label": "SHOP-02", "kind": "commercial", "floor": "ground", "area_sqm": 50.91},
                {"label": "MEZZANINE-01", "kind": "mezzanine_unit", "floor": "mezzanine", "area_sqm": 43.0},
            ],
            "total_unit_area_sqm": 149.11,
        }
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        summary = chunks[0]
        self.assertEqual(summary.metadata["chunk_type"], "design_summary")
        self.assertIn("ground: 106.11 m² (2 unit(s))", summary.text)
        self.assertIn("mezzanine: 43.00 m² (1 unit(s))", summary.text)
        self.assertIn("Total labelled area across all units: 149.11 m².", summary.text)

    def test_summary_distinguishes_itself_from_the_coverage_figure(self) -> None:
        """The two numbers (labelled unit area vs. measured built-up coverage) are legitimately
        different quantities - the chunk text must not let the model conflate them."""
        design = {"units": [{"label": "SHOP-01", "floor": "ground", "area_sqm": 55.2}],
                   "total_unit_area_sqm": 55.2}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertIn("distinct from any compliance-report built-up/coverage figure", chunks[0].text)

    def test_one_chunk_per_unit_with_its_own_floor_and_area(self) -> None:
        design = {"units": [
            {"label": "SHOP-01", "kind": "commercial", "floor": "ground", "area_sqm": 55.2},
            {"label": "STUDIO-04", "kind": "studio", "floor": "first", "area_sqm": 32.5},
        ], "total_unit_area_sqm": 87.7}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        unit_chunks = {c.metadata["entity_id"]: c.text for c in chunks if c.metadata["chunk_type"] == "unit"}
        self.assertIn("Unit SHOP-01 (commercial) on floor 'ground': 55.20 m².", unit_chunks["SHOP-01"])
        self.assertIn("Unit STUDIO-04 (studio) on floor 'first': 32.50 m².", unit_chunks["STUDIO-04"])

    def test_storeys_without_labelled_units_are_still_named(self) -> None:
        """A storey with no tenancy labels still exists. Deriving the storey list from the unit
        list answered "which floors does this building have" with two of the sample's four."""
        design = {
            "units": [{"label": "SHOP-01", "kind": "commercial", "floor": "ground", "area_sqm": 55.2}],
            "total_unit_area_sqm": 55.2,
            "floors_present": ["ground", "mezzanine", "first", "roof"],
            "height_code": "G+M+1",
        }
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertIn(
            "Storeys present in the drawing: ground, mezzanine, first, roof (height code G+M+1).",
            chunks[0].text,
        )

    def test_a_design_without_a_storey_list_still_chunks(self) -> None:
        design = {"units": [{"label": "SHOP-01", "floor": "ground", "area_sqm": 55.2}],
                  "total_unit_area_sqm": 55.2}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertNotIn("Storeys present", chunks[0].text)
        self.assertIn("ground: 55.20 m² (1 unit(s))", chunks[0].text)

    def test_unlabelled_area_is_reported_as_missing_not_zero(self) -> None:
        design = {"units": [{"label": "STORE", "kind": "unknown", "floor": "ground", "area_sqm": None}],
                   "total_unit_area_sqm": None}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertIn("area not labelled (1 unit(s))", chunks[0].text)
        self.assertIn("area not labelled", chunks[1].text)
        self.assertNotIn("0.00 m²", chunks[0].text)


class TestRulesChunks(unittest.TestCase):
    """compliance/rules.json is the flow's parsed certificate - the only source of the actual
    prose conditions, the mezzanine carve-out, and the certificate's own plot identity. It lives
    under job_dir/compliance/, not job_dir directly (api/routes.py only copies
    compliance_report.json/.pdf up to the job dir - see wiki/pipeline.md)."""

    RULES = {
        "plot": {
            "plot_no": "9903", "owner": "Fatima Abdulrahman Abdullah Al Hajri",
            "zone": "Muzeira'a / Al Rahmaniya", "area_sqm": 645.0, "survey_no": "86/7971",
        },
        "permitted_use": ["commercial", "office", "residential"],
        "permitted_use_text": "تجاري / مكاتب / سكني",
        "permitted_floors": ["ground", "mezzanine", "first"],
        "height_code": "G+M+1",
        "setback_side_m": 3.0,
        "setback_rear_m": 3.0,
        "setback_front_note": "",
        "parking_mandatory": False,
        "parking_note": "parking not mandatory without studios",
        "mezzanine_residential_allowed": False,
        "mezzanine_uses": ["Commercial and office use (residential not allowed)"],
        "conditions": [
            "Ensure window height of the ground floor and first floor matches the adjacent "
            "building in height, color, and architectural style",
        ],
    }

    def _job(self, tmp, rules=None):
        job_dir = Path(tmp)
        compliance_dir = job_dir / "compliance"
        compliance_dir.mkdir()
        (compliance_dir / "rules.json").write_text(
            json.dumps(rules if rules is not None else self.RULES), encoding="utf-8"
        )
        return JobChunker("job1", job_dir)

    def test_no_compliance_subdir_yields_no_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_rules(), [])

    def test_rules_json_at_top_level_is_not_read(self) -> None:
        """Must read job_dir/compliance/rules.json, not job_dir/rules.json."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "rules.json").write_text(json.dumps(self.RULES), encoding="utf-8")

            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_rules(), [])

    def test_certificate_plot_identity_is_chunked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        plot_chunk = next(c for c in chunks if c.metadata["chunk_type"] == "certificate_plot")
        self.assertIn("plot number 9903", plot_chunk.text)
        self.assertIn("owner Fatima Abdulrahman Abdullah Al Hajri", plot_chunk.text)
        self.assertIn("area 645 m²", plot_chunk.text)

    def test_mezzanine_residential_ban_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        mezz = next(c for c in chunks if "mezzanine" in c.text.lower() and "residential" in c.text.lower())
        self.assertIn("NOT permitted", mezz.text)

    def test_missing_front_setback_is_stated_as_absent_not_silently_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        setback = next(c for c in chunks if "Setback requirements" in c.text)
        self.assertIn("No front setback", setback.text)
        self.assertNotIn("front setback 3", setback.text)

    def test_front_setback_note_is_quoted_when_present_instead_of_a_number(self) -> None:
        rules = dict(self.RULES, setback_front_note="برج جمالي أو مظلات وفق الكتيب المعتمد")
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, rules)._chunk_rules()

        setback = next(c for c in chunks if "Setback requirements" in c.text)
        self.assertIn("No numeric front setback is printed", setback.text)
        self.assertIn("برج جمالي", setback.text)

    def test_each_condition_gets_its_own_chunk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        condition_chunks = [c for c in chunks if c.metadata["chunk_type"] == "certificate_condition"]
        self.assertEqual(len(condition_chunks), 1)
        self.assertIn("window height of the ground floor and first floor", condition_chunks[0].text)

    def test_conditions_summary_states_absence_is_conclusive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        summary = next(c for c in chunks if c.metadata["chunk_type"] == "certificate_conditions_summary")
        self.assertIn("must not be assumed or inferred", summary.text)
        self.assertIn("window height", summary.text)

    def test_parking_waiver_note_is_chunked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp)._chunk_rules()

        parking = next(c for c in chunks if "Parking requirement" in c.text)
        self.assertIn("not unconditionally mandatory", parking.text)
        self.assertIn("not mandatory without studios", parking.text)


class TestComplianceSummaryChunk(unittest.TestCase):
    def test_failed_rules_are_named_in_the_summary(self) -> None:
        chunks = _chunks_for(
            [_evaluation("R-PLOT-SETBACK", {"observed_m": 0.0, "required_m": 3.0})],
            summary={"total": 8, "passed": 4, "failed": 1, "warning": 3, "not_applicable": 0},
        )
        summary = chunks[-1]

        self.assertEqual(summary.metadata["chunk_type"], "compliance_summary")
        self.assertIn("8 check(s)", summary.text)
        self.assertIn("Failed rules: R-PLOT-SETBACK.", summary.text)


if __name__ == "__main__":
    unittest.main()

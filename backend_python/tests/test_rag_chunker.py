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

    def test_encroachment_is_stated_not_left_as_a_zero_clearance(self) -> None:
        """"Measured 0.0m, required 3.0m" reads as a building placed on the line. The
        outline actually crosses it, and nothing else in the chunk can say so."""
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {
            "observed_m": 0.0, "required_m": 3.0,
            "encroachment_area_sqm": 38.39,
            "encroaching_edges": [{"edge_index": 1, "beyond_boundary_m": 2.075, "along_edge_m": 18.5}],
        })])

        text = chunks[0].text
        self.assertIn("ENCROACHMENT", text)
        self.assertIn("2.075 m past the boundary", text)
        self.assertIn("38.39 m2 of the building lies outside the plot", text)
        self.assertIn("building across it is not", text)

    def test_no_encroachment_adds_no_encroachment_text(self) -> None:
        chunks = _chunks_for([_evaluation("R-PLOT-SETBACK", {
            "observed_m": 1.93, "required_m": 3.0, "encroaching_edges": [],
        })])

        self.assertNotIn("ENCROACHMENT", chunks[0].text)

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
        # Formatting runs arrive verbatim from a raw DWG read and must be stripped, or the
        # retriever matches against the font spec instead of the words.
        {"entity_id": "e2", "text_content": "{\\fVerdana|b0|i0|c0|p34;AREA=50.91SQ.M}"},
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
                    "text_labels": ["SHOP-01", "AREA=50.91SQ.M"],
                    "text_label_counts": {"SHOP-01": 2, "AREA=50.91SQ.M": 1},
                }],
            }), encoding="utf-8")
        return JobChunker("job1", job_dir)

    def _labels_chunk(self, job_dir, physical=None):
        if physical is not None:
            (Path(job_dir) / "design.json").write_text(
                json.dumps({"label_physical_counts": physical}), encoding="utf-8"
            )
        chunks = self._job(job_dir, digest=True)._chunk_cad_model()
        return next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")

    def test_resolved_physical_counts_annotate_the_inventory(self) -> None:
        """'SHOP-01' x2 counts depictions. Once the storey plans are known it is one shop,
        and the inventory has to say so or every count stays an upper bound."""
        with tempfile.TemporaryDirectory() as tmp:
            chunk = self._labels_chunk(tmp, physical={"SHOP-01": 1})

        self.assertIn("'SHOP-01' x2 [1 physical]", chunk.text)
        self.assertIn("ALWAYS quote the [N physical] figure", chunk.text)

    def test_without_resolved_counts_the_tally_stays_an_upper_bound(self) -> None:
        """A job whose plot geometry did not reconcile has no storey plans to count on."""
        with tempfile.TemporaryDirectory() as tmp:
            chunk = self._labels_chunk(tmp)

        self.assertIn("'SHOP-01' x2", chunk.text)
        self.assertNotIn("[1 physical]", chunk.text)
        self.assertNotIn("ALWAYS quote", chunk.text)
        self.assertIn("upper bound on the physical count", chunk.text)

    def test_labels_without_a_resolved_count_are_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunk = self._labels_chunk(tmp, physical={"SHOP-01": 1})

        self.assertIn("'AREA=50.91SQ.M'", chunk.text)
        self.assertNotIn("'AREA=50.91SQ.M' [", chunk.text)

    def test_digest_and_full_file_produce_identical_chunks(self) -> None:
        """A job ingested before the digest existed must chunk exactly the same way."""
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            legacy = self._job(a, full=True)._chunk_cad_model()
            digest = self._job(b, digest=True)._chunk_cad_model()

        self.assertEqual([c.text for c in legacy], [c.text for c in digest])
        self.assertEqual([c.metadata for c in legacy], [c.metadata for c in digest])

    def test_digest_is_preferred_over_the_multi_gigabyte_file(self) -> None:
        """Both present: the digest must win, or the saving never materialises."""
        with tempfile.TemporaryDirectory() as tmp:
            job = self._job(tmp, full=True, digest=True)
            # Make reading the full file fail loudly, so preferring it cannot pass silently.
            (Path(tmp) / "cad_model.json").write_text("{ not json", encoding="utf-8")

            chunks = job._chunk_cad_model()

        self.assertEqual(len(chunks), 2)
        self.assertIn("SHOP-01", chunks[1].text)

    def test_labels_are_deduplicated_and_blanks_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("all 2 distinct labels", labels.text)

    def test_formatting_codes_are_stripped_from_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("AREA=50.91SQ.M", labels.text)
        self.assertNotIn("fVerdana", labels.text)

    def test_repeated_labels_carry_their_occurrence_count(self) -> None:
        """'how many bathrooms' has nothing to work from if BATH is deduplicated to one entry."""
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("'SHOP-01' x2", labels.text)
        self.assertNotIn("'AREA=50.91SQ.M' x", labels.text)   # a single occurrence stays bare
        self.assertIn("upper bound", labels.text)

    def test_the_inventory_declares_itself_complete(self) -> None:
        """Absence ("is there a swimming pool?") is only answerable from a complete list."""
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, full=True)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        self.assertIn("nothing omitted", labels.text)
        self.assertIn("genuinely absent", labels.text)
        # ...but only after scanning: telling the model to answer zero without qualification made
        # it assert "no bathrooms" over an inventory containing 'BATH' x16.
        self.assertIn("scan this whole list before answering", labels.text)
        self.assertIn("abbreviation", labels.text)

    def test_prose_notes_are_split_out_of_the_label_inventory(self) -> None:
        note = "Notes: " + "All external walls should be atleast 20cm thick thermal block. " * 3
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            (job_dir / "cad_model_summary.json").write_text(json.dumps({
                "documents": [{
                    "layer_names": ["A-Wall"],
                    "text_labels": ["SHOP-01", note],
                    "text_label_counts": {"SHOP-01": 1, note: 1},
                }],
            }), encoding="utf-8")
            chunks = JobChunker("job1", job_dir)._chunk_cad_model()

        labels = next(c for c in chunks if c.metadata["chunk_type"] == "text_labels")
        notes = [c for c in chunks if c.metadata["chunk_type"] == "drawing_note"]
        self.assertIn("SHOP-01", labels.text)
        self.assertNotIn("thermal block", labels.text)
        self.assertEqual(len(notes), 1)
        self.assertIn("thermal block", notes[0].text)

    def test_layer_names_are_chunked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._job(tmp, digest=True)._chunk_cad_model()

        layers = next(c for c in chunks if c.metadata["chunk_type"] == "layer_summary")
        self.assertIn("A-Wall", layers.text)
        self.assertIn("2 in total, all listed", layers.text)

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

    def test_largest_and_smallest_unit_are_stated(self) -> None:
        """A superlative asked of [unit] chunks is answered from whichever ones hybrid
        search ranked -- a sample, not the extreme. Stating it in the summary is what
        lets the generator refuse to compute one."""
        design = {"units": [
            {"label": "SHOP-01", "kind": "commercial", "floor": "ground", "area_sqm": 50.91},
            {"label": "SHOP-03", "kind": "commercial", "floor": "ground", "area_sqm": 57.11},
            {"label": "MEZZANINE-04", "kind": "mezzanine_unit", "floor": "mezzanine", "area_sqm": 19.53},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("Largest labelled unit: SHOP-03 at 57.11 m²", summary.text)
        self.assertIn("Smallest labelled unit: MEZZANINE-04 at 19.53 m²", summary.text)

    def test_extremes_disclose_the_units_they_could_not_cover(self) -> None:
        """Two of the sample's ten units carry no AREA= callout, so the stated maximum
        is a maximum over eight -- saying so keeps it from reading as the building's."""
        design = {"units": [
            {"label": "SHOP-01", "floor": "ground", "area_sqm": 50.91},
            {"label": "STORE", "floor": "ground"},
            {"label": "STUDIO", "floor": "mezzanine"},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("extremes over the 1 unit(s) carrying an AREA= callout, not over all 3",
                      summary.text)

    def test_a_single_measured_unit_is_not_reported_twice(self) -> None:
        design = {"units": [{"label": "SHOP-01", "floor": "ground", "area_sqm": 50.91}]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("Largest labelled unit: SHOP-01", summary.text)
        self.assertNotIn("Smallest labelled unit", summary.text)

    def test_unlabelled_areas_yield_no_extremes(self) -> None:
        design = {"units": [{"label": "STORE", "floor": "ground"}]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertNotIn("Largest labelled unit", summary.text)

    def test_title_block_plot_mismatch_is_printed_not_smoothed_over(self) -> None:
        """The drawing's title block naming a different plot than the certificate
        is a real identity defect on the submission. Reporting only the reconciled
        number hides it, so both have to appear verbatim in the chunk."""
        design = {
            "units": [],
            "plot_no": "9903",
            "plot_no_source": "certificate",
            "plot_no_title_block": "9904",
            "plot_no_parcel_labels": ["9901", "9902", "9903", "9904"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("9903", summary.text)
        self.assertIn("9904", summary.text)
        self.assertIn("MISMATCH", summary.text)
        # The neighbours must be named as neighbours, not left to look like candidates.
        self.assertIn("9901, 9902, 9904", summary.text)

    def test_unreconciled_plot_number_is_marked_provisional(self) -> None:
        design = {"units": [], "plot_no": "9904", "plot_no_source": "title_block",
                  "plot_no_title_block": "9904"}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("PROVISIONAL", summary.text)
        self.assertNotIn("MISMATCH", summary.text)

    def test_agreeing_sources_raise_no_mismatch(self) -> None:
        design = {"units": [], "plot_no": "9903", "plot_no_source": "certificate",
                  "plot_no_title_block": "9903", "plot_no_parcel_labels": ["9903"]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, design)._chunk_design()[0]

        self.assertIn("Subject plot: 9903, established from the municipal certificate", summary.text)
        self.assertNotIn("MISMATCH", summary.text)
        self.assertNotIn("neighbouring plots", summary.text)

    def test_design_without_a_plot_number_says_nothing_about_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            summary = self._design_job(tmp, {"units": []})._chunk_design()[0]

        self.assertNotIn("Subject plot", summary.text)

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

        # Without occupiable_floors, the roof is still excluded from the storey count rather than
        # the whole list being reported as non-occupiable.
        self.assertIn("3 occupiable storey(s): ground, mezzanine, first (height code G+M+1)",
                      chunks[0].text)
        self.assertIn("NOT counted as occupiable storeys: roof", chunks[0].text)

    def test_the_roof_is_not_counted_as_a_storey(self) -> None:
        """"How many storeys" answered "4: ground, mezzanine, first and roof" for a G+M+1
        building - the roof is drawn and named like a floor but carries services."""
        design = {
            "units": [],
            "floors_present": ["ground", "mezzanine", "first", "roof"],
            "occupiable_floors": ["ground", "mezzanine", "first"],
            "height_code": "G+M+1",
        }
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        text = chunks[0].text
        self.assertIn("3 occupiable storey(s): ground, mezzanine, first", text)
        self.assertIn("NOT counted as occupiable storeys: roof", text)

    def test_contradicting_printed_height_codes_are_surfaced(self) -> None:
        """The sample's title block prints (G+1) and its section prints G+M+1."""
        design = {
            "units": [],
            "floors_present": ["ground", "mezzanine", "first", "roof"],
            "occupiable_floors": ["ground", "mezzanine", "first"],
            "height_code": "G+M+1",
            "height_codes_annotated": ["G+1", "G+M+1"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        text = chunks[0].text
        self.assertIn("more than one height code — G+1, G+M+1", text)
        self.assertIn("Report the conflict", text)

    def test_a_single_printed_height_code_raises_no_conflict(self) -> None:
        design = {"units": [], "floors_present": ["ground", "first"],
                  "occupiable_floors": ["ground", "first"], "height_codes_annotated": ["G+1"]}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertNotIn("more than one height code", chunks[0].text)

    def test_unlabelled_dwellings_are_flagged_so_apartments_are_not_reported_as_zero(self) -> None:
        design = {
            "units": [{"label": "SHOP-01", "kind": "commercial", "floor": "ground"},
                      {"label": "STUDIO", "kind": "studio", "floor": "ground"}],
            "dwelling_room_counts": {"BEDROOM": 14, "HALL": 13, "KITCHEN": 12},
        }
        with tempfile.TemporaryDirectory() as tmp:
            text = self._design_job(tmp, design)._chunk_design()[0].text

        self.assertIn("do NOT answer that the building has no apartments", text)
        self.assertIn("KITCHEN x12", text)
        self.assertIn("upper bound", text)

    def test_a_fully_labelled_scheme_gets_no_dwelling_caveat(self) -> None:
        design = {
            "units": [{"label": "FLAT-01", "kind": "residential", "floor": "first"},
                      {"label": "FLAT-02", "kind": "residential", "floor": "first"}],
            "dwelling_room_counts": {"KITCHEN": 2},
        }
        with tempfile.TemporaryDirectory() as tmp:
            text = self._design_job(tmp, design)._chunk_design()[0].text

        self.assertNotIn("no apartments", text)

    def test_height_is_the_apex_and_the_top_floor_is_distinguished(self) -> None:
        design = {"units": [], "building_height_m": 14.4, "top_floor_level_m": 11.45}
        with tempfile.TemporaryDirectory() as tmp:
            text = self._design_job(tmp, design)._chunk_design()[0].text

        self.assertIn("Overall building height: 14.4 m", text)
        self.assertIn("Do not quote the topmost finished floor level (11.45 m FFL)", text)

    def test_a_design_without_levels_says_nothing_about_height(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = self._design_job(tmp, {"units": []})._chunk_design()[0].text
        self.assertNotIn("Overall building height", text)

    def test_a_design_without_a_storey_list_still_chunks(self) -> None:
        design = {"units": [{"label": "SHOP-01", "floor": "ground", "area_sqm": 55.2}],
                  "total_unit_area_sqm": 55.2}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertNotIn("occupiable storey", chunks[0].text)
        self.assertIn("ground: 55.20 m² (1 unit(s))", chunks[0].text)

    def test_unlabelled_area_is_reported_as_missing_not_zero(self) -> None:
        design = {"units": [{"label": "STORE", "kind": "unknown", "floor": "ground", "area_sqm": None}],
                   "total_unit_area_sqm": None}
        with tempfile.TemporaryDirectory() as tmp:
            chunks = self._design_job(tmp, design)._chunk_design()

        self.assertIn("area not labelled (1 unit(s))", chunks[0].text)
        self.assertIn("area not labelled", chunks[1].text)
        self.assertNotIn("0.00 m²", chunks[0].text)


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


class TestUnitsChunk(unittest.TestCase):
    """What the drawing is drawn in, as distinct from what the pipeline stores.

    Only dxf_semantic.json carried the source unit, and at 23 MB nothing reads it for one small
    block - so "is this drawing in metres or millimetres?" was answered "millimetres" from the
    pipeline's canonical unit, which is a different question. The drawing is in metres.
    """

    def _chunks(self, units):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            (job_dir / "cad_model_summary.json").write_text(
                json.dumps({"units": units, "documents": []}), encoding="utf-8"
            )
            return JobChunker("job1", job_dir)._units_chunk()

    def test_a_metre_drawing_is_reported_as_metres(self) -> None:
        chunks = self._chunks({"source_unit": "OVERRIDE_ASSUMED_M", "scale_to_mm": 1000.0,
                               "insunits_code": -1, "canonical_unit": "MILLIMETERS"})

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].metadata["chunk_type"], "units_summary")
        self.assertIn("the drawing itself is drawn in metres", chunks[0].text)
        self.assertIn("extraction artifacts are in millimetres", chunks[0].text)

    def test_an_assumed_unit_is_flagged_as_assumed_with_its_corroboration(self) -> None:
        chunks = self._chunks({"source_unit": "UNITLESS_ASSUMED_MM", "scale_to_mm": 1.0})
        self.assertIn("configured/assumed unit", chunks[0].text)
        self.assertIn("the drawing itself is drawn in millimetres", chunks[0].text)

    def test_a_read_unit_is_not_flagged_as_assumed(self) -> None:
        chunks = self._chunks({"source_unit": "METERS", "scale_to_mm": 1000.0})
        self.assertNotIn("configured/assumed", chunks[0].text)

    def test_no_units_block_yields_no_chunk(self) -> None:
        self.assertEqual(self._chunks({}), [])


class TestRuleChunks(unittest.TestCase):
    """rules.json is the municipal certificate - what the plot is *permitted*.

    It was extracted correctly and then never indexed (it stayed in the flow's compliance/
    subdirectory and the chunker never read it), so questions about the permit were answered
    from compliance verdicts, which carry a rule's outcome but not its text. The assistant
    invented a front setback the certificate does not state and a workers'-housing prohibition
    that appears nowhere on it.
    """

    RULES = {
        "plot": {"plot_no": "9903", "area_sqm": 645.0, "owner": "Fatima Abdulrahman Abdullah Al Hajri",
                 "dimensions_m": {"front": 30.0, "side": 21.5},
                 "reference": "2026-279", "issued_date": "19/02/2026"},
        "permitted_use": ["commercial", "office", "residential"],
        "permitted_floors": ["ground", "mezzanine", "first"],
        "height_code": "G+M+1",
        "setback_side_m": 3.0,
        "setback_rear_m": 3.0,
        "setback_front_note": "decorative projection per the approved booklet",
        "parking_mandatory": False,
        "parking_note": "parking not mandatory without studios",
        "mezzanine_residential_allowed": False,
        "mezzanine_uses": ["Commercial and office use (residential not allowed)"],
        "conditions": ["Allowed to open commercial shops on the commercial corridor side",
                       "Ensure window height of the ground floor and first floor matches"],
    }

    def _chunks(self, rules=None):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            (job_dir / "rules.json").write_text(
                json.dumps(self.RULES if rules is None else rules), encoding="utf-8"
            )
            return JobChunker("job1", job_dir)._chunk_rules()

    def _summary(self, rules=None):
        return next(c for c in self._chunks(rules) if c.metadata["chunk_type"] == "rules_summary")

    def test_no_rules_json_yields_no_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_rules(), [])

    def test_an_unstated_front_setback_is_stated_as_unstated(self) -> None:
        text = self._summary().text
        self.assertIn("side 3 m, rear 3 m", text)
        self.assertIn("No front (street) setback distance is stated", text)

    def test_conditions_are_reproduced_in_full_in_the_always_included_summary(self) -> None:
        """The per-condition chunks are ranked by hybrid search and may not be retrieved; the
        summary always is, and "is X prohibited?" can only be answered from the complete set."""
        text = self._summary().text
        self.assertIn("exactly 2 condition(s)", text)
        self.assertIn("commercial corridor side", text)
        self.assertIn("window height of the ground floor and first floor", text)
        self.assertIn("complete set", text)

    def test_each_condition_is_also_its_own_retrievable_chunk(self) -> None:
        conditions = [c for c in self._chunks() if c.metadata["chunk_type"] == "rule_condition"]
        ids = [c.metadata["rule_id"] for c in conditions]
        self.assertEqual(ids, ["CERT-COND-1", "CERT-COND-2", "CERT-MEZZ-1"])

    def test_mezzanine_carve_out_is_not_flattened_into_the_plot_wide_permission(self) -> None:
        text = self._summary().text
        self.assertIn("commercial, office, residential", text)
        self.assertIn("NOT permitted on the mezzanine", text)

    def test_parking_waiver_records_the_studio_condition(self) -> None:
        self.assertIn("no studio units", self._summary().text)

    def test_certificate_owner_is_attributed_to_the_certificate(self) -> None:
        text = self._summary().text
        self.assertIn("Fatima Abdulrahman Abdullah Al Hajri", text)
        self.assertIn("title block may name someone else", text)

    def test_a_certificate_stating_no_setbacks_says_so(self) -> None:
        rules = {k: v for k, v in self.RULES.items()
                 if k not in {"setback_side_m", "setback_rear_m", "setback_front_note"}}
        self.assertIn("states no setback distance", self._summary(rules).text)

    def test_mezzanine_permitted_is_reported_plainly(self) -> None:
        rules = dict(self.RULES, mezzanine_residential_allowed=True)
        self.assertIn("residential use is permitted on the mezzanine", self._summary(rules).text)

    def test_the_certificate_is_not_presented_as_a_building_permit(self) -> None:
        """An issue date left unqualified reads as proof of a permit - the assistant went from
        "certificate issued 19/02/2026" straight to "yes, a building permit has been issued"."""
        text = self._summary().text
        self.assertIn("NOT a building permit", text)
        self.assertIn("unanswerable from this document set", text)


class TestSpatialSummaryChunk(unittest.TestCase):
    """The wall figures are drawn linework, and the gap to a physical quantity is a large
    multiple: the sample answered "how much wall is there?" with 6,828 m for a 645 m2
    three-storey building. Two multipliers stack -- a wall is drawn as two parallel lines,
    and every storey is drawn again in plan, section and elevation.
    """

    MODEL = {
        "summary": {"wall_edge_count": 4502, "wall_network_count": 910, "opening_count": 824},
        "wall_network": {"edges": [{"length": 1000.0}, {"length": 2500.0}]},
        "openings": [{"type": "door"}, {"type": "window"}],
        "unmatched_openings": [],
    }

    def _summary(self, model=None):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            (job_dir / "building_spatial_model.json").write_text(
                json.dumps(model or self.MODEL), encoding="utf-8"
            )
            return JobChunker("job1", job_dir)._chunk_spatial_model()[0]

    def test_wall_length_is_labelled_as_linework(self) -> None:
        text = self._summary().text

        self.assertIn("Total wall linework length", text)
        self.assertIn("DRAWN LINEWORK, not a physical wall quantity", text)

    def test_the_two_multipliers_are_named(self) -> None:
        """Naming them is what stops the figure reading as a measurement."""
        text = self._summary().text

        self.assertIn("two parallel lines", text)
        self.assertIn("every storey is drawn on its own plan", text)

    def test_the_model_is_told_not_to_quote_it_as_a_wall_quantity(self) -> None:
        text = self._summary().text

        self.assertIn("Do NOT quote the total as", text)
        self.assertIn("upper bound", text)

    def test_no_spatial_model_yields_no_chunk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(JobChunker("job1", Path(tmp))._chunk_spatial_model(), [])


if __name__ == "__main__":
    unittest.main()

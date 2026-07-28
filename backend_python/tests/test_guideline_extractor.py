"""Unit tests for guidelines/extractor.py -- resolving certificates into PlanningRules.

The certificate-selection behaviour here exists because of DWG-only input: a DWG embeds the
certificates of the *neighbouring* plots alongside the subject plot's, so "first certificate
recognized" silently mixes plots. The old DWF, being a single plotted sheet, never exposed this.
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from guidelines.extractor import GuidelineExtractionError, extract_planning_rules


class _Certificates:
    """Writes cache entries so `extract_planning_rules` resolves rasters without any network."""

    def __init__(self, tmp: Path) -> None:
        self.dir = tmp
        self.cache = tmp / "cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self._n = 0

    def add(self, kind: str, fields: dict) -> Path:
        from guidelines.extractor import _sha256

        self._n += 1
        raster = self.dir / f"cert{self._n}.png"
        raster.write_bytes(b"raster-bytes-%d" % self._n)
        entry = {"kind": kind, "fields": fields}
        (self.cache / f"{_sha256(raster)}.json").write_text(json.dumps(entry), encoding="utf-8")
        return raster


class TestPlotCertificateSelection(unittest.TestCase):
    def test_picks_the_plot_certificate_matching_the_planning_conditions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            # Neighbour's certificate comes first in raster order, as it does in the real drawing.
            neighbour = certs.add("plot_certificate", {"plot_no": "9966", "area_sqm": 1290.0,
                                                       "owner": "Someone Else", "survey_no": "59/7976"})
            subject = certs.add("plot_certificate", {"plot_no": "9903", "area_sqm": 645.0,
                                                     "owner": "Fatima Al Hajri", "survey_no": "86/7971"})
            conditions = certs.add("planning_conditions", {"plot_no": "9903", "height_code": "G+M+1"})

            rules = extract_planning_rules([neighbour, subject, conditions],
                                           backend="cache", cache_dir=certs.cache)

        self.assertEqual(rules.plot.plot_no, "9903")
        self.assertEqual(rules.plot.area_sqm, 645.0)
        self.assertEqual(rules.plot.survey_no, "86/7971")
        self.assertEqual(rules.plot.owner, "Fatima Al Hajri")

    def test_declines_to_enrich_when_no_plot_certificate_matches(self) -> None:
        """Better an empty field than another plot's area and owner on the report."""
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            neighbour = certs.add("plot_certificate", {"plot_no": "9966", "area_sqm": 1290.0})
            conditions = certs.add("planning_conditions", {"plot_no": "9903", "height_code": "G+M+1"})
            rules = extract_planning_rules([neighbour, conditions], backend="cache", cache_dir=certs.cache)

        self.assertEqual(rules.plot.plot_no, "9903")  # falls back to the conditions certificate
        self.assertIsNone(rules.plot.area_sqm)

    def test_single_plot_certificate_is_used_when_conditions_name_no_plot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            plot = certs.add("plot_certificate", {"plot_no": "9903", "area_sqm": 645.0})
            conditions = certs.add("planning_conditions", {"height_code": "G+M+1"})
            rules = extract_planning_rules([plot, conditions], backend="cache", cache_dir=certs.cache)

        self.assertEqual(rules.plot.area_sqm, 645.0)

    def test_missing_planning_conditions_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            plot = certs.add("plot_certificate", {"plot_no": "9903"})
            with self.assertRaises(GuidelineExtractionError):
                extract_planning_rules([plot], backend="cache", cache_dir=certs.cache)


class TestZoneTransliteration(unittest.TestCase):
    def test_prefers_a_latin_zone_over_an_arabic_one(self) -> None:
        """The PDF font drops Arabic glyphs, so an Arabic-only zone would render as a blank row."""
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            plot = certs.add("plot_certificate", {"plot_no": "9903", "zone": "مزرعة"})
            conditions = certs.add("planning_conditions", {"plot_no": "9903", "zone": "Muzeira'a"})
            rules = extract_planning_rules([plot, conditions], backend="cache", cache_dir=certs.cache)

        self.assertEqual(rules.plot.zone, "Muzeira'a")

    def test_falls_back_to_the_arabic_zone_when_no_transliteration_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            plot = certs.add("plot_certificate", {"plot_no": "9903", "zone": "مزرعة"})
            conditions = certs.add("planning_conditions", {"plot_no": "9903"})
            rules = extract_planning_rules([plot, conditions], backend="cache", cache_dir=certs.cache)

        self.assertEqual(rules.plot.zone, "مزرعة")


class TestLiveExtractionConcurrency(unittest.TestCase):
    """Cache misses on a live backend are OCR'd concurrently, not one raster at a time."""

    def test_live_extraction_runs_certificates_in_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            certs = _Certificates(Path(tmp))
            # No cache entries written -- every raster is a cache miss, forcing _live_extract calls.
            neighbour = certs.dir / "neighbour.png"
            neighbour.write_bytes(b"neighbour-bytes")
            subject = certs.dir / "subject.png"
            subject.write_bytes(b"subject-bytes")
            conditions = certs.dir / "conditions.png"
            conditions.write_bytes(b"conditions-bytes")

            fixtures = {
                str(neighbour): {"kind": "plot_certificate", "fields": {"plot_no": "9966", "area_sqm": 1290.0}},
                str(subject): {"kind": "plot_certificate", "fields": {"plot_no": "9903", "area_sqm": 645.0}},
                str(conditions): {"kind": "planning_conditions", "fields": {"plot_no": "9903", "height_code": "G+M+1"}},
            }

            def fake_live_extract(image, backend, cache_dir):
                time.sleep(0.2)  # stands in for a slow network OCR call
                return fixtures[str(image)]

            with patch("guidelines.extractor._live_extract", side_effect=fake_live_extract):
                started = time.monotonic()
                rules = extract_planning_rules(
                    [neighbour, subject, conditions], backend="gemini", cache_dir=certs.cache
                )
                elapsed = time.monotonic() - started

        # Three 0.2s calls run one-at-a-time would take >= 0.6s; run concurrently they should
        # finish in well under that, close to a single call's latency.
        self.assertLess(elapsed, 0.5)
        # Selection/ordering behaviour must be unaffected by completion order.
        self.assertEqual(rules.plot.plot_no, "9903")
        self.assertEqual(rules.plot.area_sqm, 645.0)


if __name__ == "__main__":
    unittest.main()

"""Unit tests for extract_vsdx.py helpers."""

from datetime import date
from xml.etree import ElementTree as ET

import pytest

from extract_vsdx import (
    _assign_section,
    _get_text,
    _infer_proximity_rels,
    _month_fracs_for_year,
    _parse_color,
    build_section_map,
    detect_data_date_from_filename,
    x_to_date,
)

V_NS = "http://schemas.microsoft.com/office/visio/2012/main"


def _shape_with_text(*, direct: str = "", tail: str = ""):
    """Build a minimal Visio shape element for _get_text tests."""
    shape = ET.Element(f"{{{V_NS}}}Shape")
    text_el = ET.SubElement(shape, f"{{{V_NS}}}Text")
    if direct:
        text_el.text = direct
    if tail:
        cp = ET.SubElement(text_el, f"{{{V_NS}}}cp")
        cp.set("IX", "0")
        cp.tail = tail
    return shape


def _activity(shape_id, py, xs, xe, start_dt, finish_dt):
    return {
        "shape_id": shape_id,
        "py": py,
        "xs": xs,
        "xe": xe,
        "start_dt": start_dt,
        "finish_dt": finish_dt,
    }


class TestMonthFracsForYear:
    def test_leap_year_has_366_days(self):
        _, days, total = _month_fracs_for_year(2024)
        assert days[1] == 29
        assert total == 366

    def test_common_year_has_365_days(self):
        _, days, total = _month_fracs_for_year(2025)
        assert days[1] == 28
        assert total == 365


class TestXToDate:
    @pytest.fixture
    def year_bounds(self):
        return {2025: (0.0, 10.0)}

    def test_start_of_year_band(self, year_bounds):
        assert x_to_date(0.0, year_bounds) == date(2025, 1, 1)

    def test_end_of_year_band(self, year_bounds):
        result = x_to_date(10.0, year_bounds)
        assert result.year == 2025
        assert result.month == 12

    def test_before_earliest_band_uses_first_year(self, year_bounds):
        assert x_to_date(-5.0, year_bounds) == date(2025, 1, 1)


class TestParseColor:
    def test_hex_lowercased(self):
        assert _parse_color("#FF0000") == "#ff0000"

    def test_non_hex_returns_empty(self):
        assert _parse_color("") == ""
        assert _parse_color("red") == ""


class TestGetText:
    def test_direct_text_content(self):
        shape = _shape_with_text(direct="Pour Foundation")
        assert _get_text(shape) == "Pour Foundation"

    def test_tail_text_from_cp_element(self):
        """Visio often stores labels in cp.tail, not Text.text."""
        shape = _shape_with_text(tail="Steel Erection")
        assert _get_text(shape) == "Steel Erection"

    def test_combines_text_and_tail(self):
        shape = _shape_with_text(direct="Phase", tail="1")
        assert _get_text(shape) == "Phase 1"


class TestDetectDataDateFromFilename:
    def test_parses_mm_dd_yy(self):
        assert detect_data_date_from_filename("CCWPB 06.16.26.vsdx") == date(2026, 6, 16)

    def test_parses_mm_dd_yyyy(self):
        assert detect_data_date_from_filename("schedule_06.16.2026.vsdx") == date(2026, 6, 16)

    def test_returns_none_when_no_date_in_name(self):
        assert detect_data_date_from_filename("schedule.vsdx") is None


class TestBuildSectionMap:
    def test_creates_sections_from_dividers(self):
        sections = build_section_map([12.2, 14.3], ["Site", "Structure", "Buildout"])
        assert len(sections) == 3
        assert sections[0] == (0.0, 12.2, "Site")
        assert sections[1] == (12.2, 14.3, "Structure")
        assert sections[2] == (14.3, 999.0, "Buildout")

    def test_default_names_when_not_provided(self):
        sections = build_section_map([5.0])
        assert sections[0][2] == "Section 1"
        assert sections[1][2] == "Section 2"


class TestAssignSection:
    @pytest.fixture
    def boundaries(self):
        return [
            (0.0, 12.2, "Site"),
            (12.2, 14.3, "Structure"),
            (14.3, 999.0, "Buildout"),
        ]

    def test_assigns_by_y_position(self, boundaries):
        assert _assign_section(10.0, boundaries) == "Site"
        assert _assign_section(13.0, boundaries) == "Structure"

    def test_uncategorized_when_outside_bounds(self, boundaries):
        assert _assign_section(-1.0, boundaries) == "Uncategorized"


class TestInferProximityRels:
    def test_same_row_finish_to_start(self):
        a = _activity("1", py=10.0, xs=1.0, xe=3.0, start_dt="2025-01-01", finish_dt="2025-01-31")
        b = _activity("2", py=10.0, xs=3.2, xe=5.0, start_dt="2025-02-01", finish_dt="2025-02-28")

        rels = _infer_proximity_rels([a, b])

        assert len(rels) == 1
        assert rels[0]["pred_id"] == "1"
        assert rels[0]["succ_id"] == "2"
        assert rels[0]["rel_type"] == "Finish_to_Start"
        assert rels[0]["source"] == "prox:same-row"

    def test_adjacent_row_finish_to_start(self):
        a = _activity("1", py=10.0, xs=1.0, xe=3.0, start_dt="2025-01-01", finish_dt="2025-01-31")
        b = _activity("2", py=10.45, xs=3.1, xe=5.0, start_dt="2025-02-01", finish_dt="2025-02-28")

        rels = _infer_proximity_rels([a, b])

        fs_rels = [r for r in rels if r["source"] == "prox:adj-rows"]
        assert len(fs_rels) == 1
        assert fs_rels[0]["rel_type"] == "Finish_to_Start"

    def test_adjacent_row_start_to_start_with_lag_on_overlap(self):
        a = _activity("1", py=10.0, xs=1.0, xe=6.0, start_dt="2025-01-01", finish_dt="2025-03-31")
        b = _activity("2", py=10.45, xs=2.0, xe=7.0, start_dt="2025-02-15", finish_dt="2025-04-30")

        rels = _infer_proximity_rels([a, b])

        ss_rels = [r for r in rels if r["source"] == "prox:adj-overlap"]
        assert len(ss_rels) == 1
        assert ss_rels[0]["rel_type"] == "Start_to_Start"
        assert ss_rels[0]["lag_hours"] == 45 * 8  # 45 days between starts

    def test_deduplicates_identical_pairs(self):
        a = _activity("1", py=10.0, xs=1.0, xe=3.0, start_dt="2025-01-01", finish_dt="2025-01-31")
        b = _activity("2", py=10.0, xs=3.2, xe=5.0, start_dt="2025-02-01", finish_dt="2025-02-28")

        rels = _infer_proximity_rels([a, b, a, b])

        assert len(rels) == 1

    def test_same_row_three_activity_chain(self):
        """Unsorted input still yields FS pairs in left-to-right x-order."""
        a = _activity("1", py=10.0, xs=1.0, xe=2.0, start_dt="2025-01-01", finish_dt="2025-01-31")
        b = _activity("2", py=10.0, xs=2.2, xe=4.0, start_dt="2025-02-01", finish_dt="2025-02-28")
        c = _activity("3", py=10.0, xs=4.2, xe=6.0, start_dt="2025-03-01", finish_dt="2025-03-31")

        rels = _infer_proximity_rels([c, a, b])

        same_row = [r for r in rels if r["source"] == "prox:same-row"]
        pairs = {(r["pred_id"], r["succ_id"]) for r in same_row}
        assert pairs == {("1", "2"), ("2", "3")}

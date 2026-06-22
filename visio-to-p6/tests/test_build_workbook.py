"""Unit tests for build_workbook.py helpers."""

from datetime import date, datetime

import pytest

from build_workbook import (
    FALLBACK_FILLS,
    SECTION_FILL_DEFAULTS,
    format_long_date,
    _build_wbs_path,
    _determine_status,
    _section_fill,
    fill_activities_sheet,
)
from openpyxl import Workbook


class TestFormatLongDate:
    """Cross-platform long date formatting (no POSIX %-d)."""

    def test_single_digit_day(self):
        assert format_long_date(date(2025, 1, 5)) == "January 5, 2025"

    def test_double_digit_day(self):
        assert format_long_date(date(2025, 12, 25)) == "December 25, 2025"

    def test_accepts_datetime(self):
        assert format_long_date(datetime(2025, 3, 9, 14, 30)) == "March 9, 2025"

    def test_no_zero_padded_day(self):
        result = format_long_date(date(2025, 1, 5))
        assert ", 05," not in result
        assert result.endswith("5, 2025")


class TestBuildWbsPath:
    """WBS path construction with optional project prefix."""

    def test_prefixes_code_when_project_num_set(self):
        assert _build_wbs_path("PRJ001", "Site", {"Site": "2.1"}) == "PRJ001.2.1"

    def test_uses_code_only_when_no_project_num(self):
        assert _build_wbs_path("", "Site", {"Site": "2.1"}) == "2.1"

    def test_falls_back_to_section_name_when_not_in_map(self):
        assert _build_wbs_path("PRJ001", "Site", {}) == "PRJ001.Site"


class TestFillActivitiesSheet:
    """Activities sheet population."""

    @staticmethod
    def _make_activities_ws():
        wb = Workbook()
        ws = wb.active
        ws.title = "Activities"
        headers = [
            "ACTIVITY_ID",
            "ACTIVITY_NAME",
            "PLANNED_START_DATE",
            "PLANNED_FINISH_DATE",
            "WBS_ID",
        ]
        for col, name in enumerate(headers, start=1):
            ws.cell(1, col, name)
        return ws

    def test_parses_date_only_iso_strings(self):
        """date.fromisoformat handles 'YYYY-MM-DD' on all supported Python versions."""
        ws = self._make_activities_ws()
        acts_data = {
            "activities": [
                {
                    "activity_id": "A1",
                    "text": "Pour Foundation",
                    "section": "Site",
                    "start_dt": "2025-06-01",
                    "finish_dt": "2025-06-30",
                    "dur_days": 30,
                }
            ],
            "project_num": "P100",
            "data_date": "2025-01-01",
            "section_names": ["Site"],
            "wbs_map": {"Site": "2.1"},
        }

        fill_activities_sheet(ws, acts_data)

        assert ws.cell(3, 3).value == date(2025, 6, 1)
        assert ws.cell(3, 4).value == date(2025, 6, 30)

    def test_wbs_id_includes_project_prefix(self):
        ws = self._make_activities_ws()
        acts_data = {
            "activities": [
                {
                    "activity_id": "A1",
                    "text": "Pour Foundation",
                    "section": "Site",
                    "start_dt": "2025-06-01",
                    "finish_dt": "2025-06-30",
                    "dur_days": 30,
                }
            ],
            "project_num": "P100",
            "data_date": "2025-01-01",
            "section_names": ["Site"],
            "wbs_map": {"Site": "2.1"},
        }

        fill_activities_sheet(ws, acts_data)

        assert ws.cell(3, 5).value == "P100.2.1"


class TestDetermineStatus:
    """Activity status from data date."""

    @pytest.fixture
    def activity(self):
        return {
            "start_dt": "2025-01-01",
            "finish_dt": "2025-06-30",
        }

    def test_completed_when_finish_on_or_before_data_date(self, activity):
        assert _determine_status(activity, "2025-06-30") == "Completed"
        assert _determine_status(activity, "2025-12-31") == "Completed"

    def test_in_progress_when_started_but_not_finished(self, activity):
        assert _determine_status(activity, "2025-03-15") == "In_Progress"

    def test_not_started_before_start(self, activity):
        assert _determine_status(activity, "2024-12-31") == "Not_Started"

    def test_invalid_data_date_defaults_to_not_started(self, activity):
        assert _determine_status(activity, "not-a-date") == "Not_Started"


class TestSectionFill:
    """WBS section row colours."""

    def test_known_section_uses_default_palette(self):
        assert _section_fill("Site", ["Site"]) == SECTION_FILL_DEFAULTS["Site"]

    def test_unknown_section_uses_fallback_by_index(self):
        sections = ["Alpha", "Beta", "Gamma"]
        assert _section_fill("Beta", sections) == FALLBACK_FILLS[1]

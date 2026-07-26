from datetime import date
import unittest

from main import ParsedResult, apply_date_hints, format_date_hints, normalize_due_time, resolve_relative_date_hints


class RelativeDateParsingTest(unittest.TestCase):
    def test_next_week_monday_from_saturday(self):
        hints = resolve_relative_date_hints("来週月曜日上長面談あるわ", date(2026, 7, 25))

        self.assertEqual(hints, {"来週月曜日": "2026-07-27"})
        self.assertEqual(format_date_hints(hints), "来週月曜日=2026-07-27")

    def test_next_week_short_monday_from_saturday(self):
        hints = resolve_relative_date_hints("来週月曜上長面談あるわ", date(2026, 7, 25))

        self.assertEqual(hints, {"来週月曜": "2026-07-27"})

    def test_apply_single_date_hint_overrides_llm_due_date(self):
        parsed = ParsedResult(type="task", title="上長面談", due_date="2026-07-29")

        fixed = apply_date_hints(parsed, {"来週月曜": "2026-07-27"})

        self.assertEqual(fixed.due_date, "2026-07-27")
        self.assertEqual(fixed.start_date, "")
        self.assertEqual(fixed.end_date, "")

    def test_weekend_range_from_saturday(self):
        hints = resolve_relative_date_hints("\u571f\u65e5\u3067\u8a73\u7d30\u8a2d\u8a08\u66f8\u3092\u4ed5\u4e0a\u3052\u306a\u304d\u3083", date(2026, 7, 25))

        self.assertEqual(hints, {"\u571f\u65e5": "2026-07-25..2026-07-26"})

    def test_next_weekend_range(self):
        hints = resolve_relative_date_hints("\u6765\u9031\u672b\u3067\u4ed5\u4e0a\u3052\u308b", date(2026, 7, 25))

        self.assertEqual(hints, {"\u6765\u9031\u672b": "2026-08-01..2026-08-02"})

    def test_apply_weekend_range_hint_overrides_llm_due_date(self):
        parsed = ParsedResult(type="task", title="\u8a73\u7d30\u8a2d\u8a08\u66f8", due_date="2026-07-29")

        fixed = apply_date_hints(parsed, {"\u571f\u65e5": "2026-07-25..2026-07-26"})

        self.assertEqual(fixed.due_date, "")
        self.assertEqual(fixed.start_date, "2026-07-25")
        self.assertEqual(fixed.end_date, "2026-07-26")

    def test_this_week_deadline(self):
        hints = resolve_relative_date_hints("\u4eca\u9031\u4e2d\u306b\u8cc7\u6599\u4f5c\u6210", date(2026, 7, 25))

        self.assertEqual(hints, {"\u4eca\u9031\u4e2d": "2026-07-26"})

    def test_today_hint_from_sunday(self):
        hints = resolve_relative_date_hints("\u4eca\u65e515:00\u307e\u3067\u306b\u8a2d\u8a08\u66f8\u53d6\u308a\u639b\u304b\u308b", date(2026, 7, 26))

        self.assertEqual(hints, {"\u4eca\u65e5": "2026-07-26"})

    def test_due_time_from_colon(self):
        self.assertEqual(normalize_due_time("", "\u4eca\u65e515:00\u307e\u3067\u306b\u8a2d\u8a08\u66f8\u53d6\u308a\u639b\u304b\u308b"), "15:00")

    def test_due_time_from_japanese_hour(self):
        self.assertEqual(normalize_due_time("", "\u4eca\u65e515\u6642\u307e\u3067"), "15:00")


if __name__ == "__main__":
    unittest.main()

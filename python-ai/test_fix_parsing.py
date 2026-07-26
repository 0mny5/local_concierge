from main import ParsedResult, apply_date_hints, merge_fix_result, parsed_from_dict
import unittest


class FixParsingTest(unittest.TestCase):
    def test_fix_result_inherits_type_when_llm_omits_it(self):
        merged = merge_fix_result(
            {
                "type": "task",
                "title": "アプリ使ってもらう",
                "target": "工藤さん 長谷川さん",
                "start_date": "2026-07-25",
                "end_date": "2026-07-26",
            },
            {
                "title": "アプリ使ってもらう",
                "target": "工藤さん 長谷川さん",
            },
        )
        parsed = parsed_from_dict(merged, "土日で工藤さん 長谷川さんにアプリ使ってもらう", "test")

        self.assertEqual(parsed.type, "task")
        self.assertEqual(parsed.target, "工藤さん 長谷川さん")
        self.assertEqual(parsed.start_date, "2026-07-25")
        self.assertEqual(parsed.end_date, "2026-07-26")

    def test_fix_result_keeps_existing_dates_when_llm_omits_them(self):
        merged = merge_fix_result(
            {
                "type": "task",
                "title": "旧タイトル",
                "target": "工藤さん",
                "start_date": "2026-07-25",
                "end_date": "2026-07-26",
            },
            {"title": "新タイトル"},
        )

        self.assertEqual(merged["type"], "task")
        self.assertEqual(merged["title"], "新タイトル")
        self.assertEqual(merged["target"], "工藤さん")
        self.assertEqual(merged["start_date"], "2026-07-25")
        self.assertEqual(merged["end_date"], "2026-07-26")

    def test_fix_date_hint_can_override_merged_dates(self):
        parsed = ParsedResult(type="task", title="アプリ使ってもらう", start_date="2026-07-25", end_date="2026-07-26")

        fixed = apply_date_hints(parsed, {"来週月曜": "2026-07-27"})

        self.assertEqual(fixed.due_date, "2026-07-27")
        self.assertEqual(fixed.start_date, "")
        self.assertEqual(fixed.end_date, "")


if __name__ == "__main__":
    unittest.main()

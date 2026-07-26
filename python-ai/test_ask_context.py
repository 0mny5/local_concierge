from domain.task_analysis import analyze_tasks
from main import apply_date_hints, ask_supported_until, build_db_context, detect_query_time_scope, filter_overdue_tasks_for_ask, filter_tasks_by_time_scope, filter_tasks_for_ask, format_task_context_line, is_overdue_query, is_query_time_scope_out_of_range, parsed_from_dict, persist_parsed, resolve_relative_date_hints
import main
from pathlib import Path
import tempfile
from datetime import date
import unittest


class AskContextTest(unittest.TestCase):
    def test_ask_context_omits_overdue_and_keeps_tomorrow(self):
        analyzed = analyze_tasks([
            {"id": "old", "title": "old", "due_date": "2026-07-18", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "tomorrow", "title": "tomorrow", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 25))

        visible = filter_tasks_for_ask(analyzed)

        self.assertEqual([task["id"] for task in visible], ["tomorrow"])

    def test_ask_context_omits_no_due_tasks(self):
        analyzed = analyze_tasks([
            {"id": "no-due", "title": "no due", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "today", "title": "today", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 26))

        visible = filter_tasks_for_ask(analyzed)

        self.assertEqual([task["id"] for task in visible], ["today"])

    def test_context_line_includes_deadline_and_priority(self):
        analyzed = analyze_tasks([
            {"id": "tomorrow", "title": "tomorrow", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 25))

        line = format_task_context_line(analyzed[0])

        self.assertIn("priority:", line)
        self.assertIn("deadline_status:due_tomorrow", line)
        self.assertIn("completion_status:due_tomorrow", line)
        self.assertIn("completion_date:2026-07-26", line)
        self.assertIn("due:2026-07-26", line)

    def test_context_line_includes_target(self):
        analyzed = analyze_tasks([
            {"id": "targeted", "title": "?????????", "target": "???? ?????", "start_date": "2026-07-25", "end_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 25))

        line = format_task_context_line(analyzed[0])

        self.assertIn("target:???? ?????", line)
        self.assertNotIn("owner:", line)


class AskRangeCompletionContextTest(unittest.TestCase):
    def test_range_ending_tomorrow_exposes_completion_deadline(self):
        analyzed = analyze_tasks([
            {"id": "weekend", "title": "weekend", "start_date": "2026-07-25", "end_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 25))

        line = format_task_context_line(analyzed[0])

        self.assertIn("bucket:in_progress_range", line)
        self.assertIn("deadline_status:due_tomorrow", line)
        self.assertIn("completion_status:due_tomorrow", line)
        self.assertIn("completion_date:2026-07-26", line)
        self.assertIn("end:2026-07-26", line)


class AskOverdueQueryContextTest(unittest.TestCase):
    def test_overdue_query_is_detected(self):
        self.assertTrue(is_overdue_query("\u7de0\u3081\u5207\u308a\u904e\u304e\u305f\u30bf\u30b9\u30af\u3042\u308b\uff1f"))
        self.assertTrue(is_overdue_query("\u671f\u9650\u5207\u308c\u306e\u30bf\u30b9\u30af\u306f\uff1f"))

    def test_overdue_question_includes_only_overdue_tasks_in_context(self):
        old_db_path = main.DB_PATH
        try:
            tmp = tempfile.mkdtemp()
            main.DB_PATH = Path(tmp) / "aicon.db"
            main.init_db()
            with main.connect() as conn:
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("future", "\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7\u3042\u308b", "", "2026-07-30", "", "", "open", "2026-07-25T00:00:00Z"),
                )
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("old", "\u904e\u53bb\u306e\u30bf\u30b9\u30af", "", "2026-07-20", "", "", "open", "2026-07-17T00:00:00Z"),
                )

            context = build_db_context("\u7de0\u3081\u5207\u308a\u904e\u304e\u305f\u30bf\u30b9\u30af\u3042\u308b\uff1f")

            self.assertEqual([task["id"] for task in context["tasks"]], ["old"])
            self.assertEqual(context["knowledge"], [])
            self.assertIn("query_intent: overdue_task_check", context["text"])
            self.assertIn("\u904e\u53bb\u306e\u30bf\u30b9\u30af", context["text"])
            self.assertIn("deadline_status:overdue", context["text"])
            self.assertNotIn("\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7\u3042\u308b", context["text"])
        finally:
            main.DB_PATH = old_db_path

    def test_filter_overdue_tasks_for_ask_keeps_past_range(self):
        analyzed = analyze_tasks([
            {"id": "past-range", "title": "past range", "start_date": "2026-07-20", "end_date": "2026-07-21", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "future", "title": "future", "due_date": "2026-07-30", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 26))

        overdue = filter_overdue_tasks_for_ask(analyzed)

        self.assertEqual([task["id"] for task in overdue], ["past-range"])


class AskTimeScopeContextTest(unittest.TestCase):
    def test_year_queries_are_out_of_supported_range(self):
        today = date(2026, 7, 26)

        this_year = detect_query_time_scope("\u4eca\u5e74\u306e\u4e88\u5b9a\u3042\u308b\uff1f", today=today)
        next_year = detect_query_time_scope("\u6765\u5e74\u306e\u4e88\u5b9a\u3042\u308b\uff1f", today=today)
        future = detect_query_time_scope("\u4eca\u5e74\u4ee5\u964d\u306e\u30bf\u30b9\u30af\u3042\u308b\uff1f", today=today)

        self.assertEqual(this_year, {"scope": "this_year", "label_ja": "\u4eca\u5e74", "start": "2026-01-01", "end": "2026-12-31", "mode": "exact_range"})
        self.assertEqual(next_year, {"scope": "next_year", "label_ja": "\u6765\u5e74", "start": "2027-01-01", "end": "2027-12-31", "mode": "exact_range"})
        self.assertEqual(future, {"scope": "wide_future_range", "label_ja": "\u958b\u3044\u305f\u671f\u9593\u8868\u73fe", "start": "2026-07-26", "end": "", "mode": "wide_range"})
        self.assertTrue(is_query_time_scope_out_of_range(this_year, today))
        self.assertTrue(is_query_time_scope_out_of_range(next_year, today))
        self.assertTrue(is_query_time_scope_out_of_range(future, today))

    def test_non_whitelisted_date_phrases_are_out_of_supported_range(self):
        for question in [
            "3\u30f6\u6708\u5f8c\u306e\u4e88\u5b9a\u3042\u308b\uff1f",
            "10\u5e74\u524d\u306e\u4e88\u5b9a\u306f\uff1f",
            "10\u5e74\u5f8c\u306e\u4e88\u5b9a\u306f\uff1f",
            "8\u5e74\u76ee\u306e\u4e88\u5b9a\u306f\uff1f",
            "9\u5e74\u76ee\u306e\u4e88\u5b9a\u306f\uff1f",
        ]:
            scope = detect_query_time_scope(question, today=date(2026, 7, 26))

            self.assertEqual(scope["scope"], "unrecognized_date_query")
            self.assertEqual(scope["mode"], "unrecognized_date_query")
            self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_open_ended_week_query_is_out_of_supported_range(self):
        scope = detect_query_time_scope("\u518d\u6765\u9031\u4ee5\u964d\u306e\u4e88\u5b9a", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "wide_future_range", "label_ja": "\u958b\u3044\u305f\u671f\u9593\u8868\u73fe", "start": "2026-07-26", "end": "", "mode": "wide_range"})
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_past_broad_year_query_is_out_of_supported_range(self):
        scope = detect_query_time_scope("\u6628\u5e74\u306e\u4e88\u5b9a\u306f\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope["scope"], "unrecognized_date_query")
        self.assertEqual(scope["mode"], "unrecognized_date_query")
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_non_date_query_is_not_blocked_as_out_of_supported_range(self):
        scope = detect_query_time_scope("\u512a\u5148\u5ea6\u9ad8\u3044\u3082\u306e\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope["scope"], "unspecified")
        self.assertFalse(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_week_after_next_query_time_scope_is_not_misread_as_next_week(self):
        scope = detect_query_time_scope("\u518d\u6765\u9031\u306e\u4e88\u5b9a\u3063\u3066\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "week_after_next", "label_ja": "\u518d\u6765\u9031", "start": "2026-08-03", "end": "2026-08-09", "mode": "exact_range"})


    def test_today_scope_is_exact_date(self):
        analyzed = analyze_tasks([
            {"id": "today", "title": "today", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "tomorrow", "title": "tomorrow", "due_date": "2026-07-27", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "next-week", "title": "next-week", "due_date": "2026-07-30", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 26))
        scope = detect_query_time_scope("\u4eca\u65e5\u306e\u30bf\u30b9\u30af\u306a\u3093\u3060\u3063\u3051", today=date(2026, 7, 26))

        filtered = filter_tasks_by_time_scope(filter_tasks_for_ask(analyzed), scope)

        self.assertEqual([task["id"] for task in filtered], ["today"])


    def test_weekday_no_query_is_specific_date(self):
        scope = detect_query_time_scope("\u6765\u9031\u91d1\u66dc\u306e\u4e88\u5b9a\u306f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "specific_date", "label_ja": "\u6765\u9031\u91d1\u66dc", "start": "2026-07-31", "end": "2026-07-31", "mode": "exact_date"})

    def test_weekday_until_query_is_today_to_target_date(self):
        scope = detect_query_time_scope("\u6765\u9031\u91d1\u66dc\u307e\u3067\u306e\u30bf\u30b9\u30af\u306f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "until_date", "label_ja": "\u6765\u9031\u91d1\u66dc\u307e\u3067", "start": "2026-07-26", "end": "2026-07-31", "mode": "until"})

    def test_specific_weekday_context_excludes_other_days_in_same_week(self):
        old_db_path = main.DB_PATH
        old_date = main.date

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        try:
            tmp = tempfile.mkdtemp()
            main.DB_PATH = Path(tmp) / "aicon.db"
            main.date = FakeDate
            main.init_db()
            with main.connect() as conn:
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("monday", "\u6765\u9031\u6708\u66dc\u9762\u8ac7", "", "2026-07-27", "", "", "open", "2026-07-25T00:00:00Z"),
                )
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("friday", "\u6765\u9031\u91d1\u66dc\u8cc7\u6599\u78ba\u8a8d", "", "2026-07-31", "", "", "open", "2026-07-25T00:00:00Z"),
                )

            context = build_db_context("\u6765\u9031\u91d1\u66dc\u306e\u4e88\u5b9a\u306f")

            self.assertEqual([task["id"] for task in context["tasks"]], ["friday"])
            self.assertIn("query_time_mode: exact_date", context["text"])
            self.assertNotIn("\u6765\u9031\u6708\u66dc\u9762\u8ac7", context["text"])
        finally:
            main.DB_PATH = old_db_path
            main.date = old_date

    def test_until_weekday_context_includes_today_through_target_date(self):
        analyzed = analyze_tasks([
            {"id": "today", "title": "today", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "friday", "title": "friday", "due_date": "2026-07-31", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "after", "title": "after", "due_date": "2026-08-01", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 26))
        scope = detect_query_time_scope("\u6765\u9031\u91d1\u66dc\u307e\u3067\u306e\u30bf\u30b9\u30af\u306f", today=date(2026, 7, 26))

        filtered = filter_tasks_by_time_scope(filter_tasks_for_ask(analyzed), scope)

        self.assertEqual([task["id"] for task in filtered], ["today", "friday"])


    def test_next_month_query_is_out_of_supported_range(self):
        scope = detect_query_time_scope("\u6765\u6708\u306e\u4e88\u5b9a\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "next_month", "label_ja": "\u6765\u6708", "start": "2026-08-01", "end": "2026-08-31", "mode": "exact_range"})
        self.assertEqual(ask_supported_until(date(2026, 7, 26)), date(2026, 8, 9))
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))


    def test_absolute_specific_date_beyond_week_after_next_is_out_of_supported_range(self):
        scope = detect_query_time_scope("8/14\u306e\u4e88\u5b9a\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "specific_date", "label_ja": "8/14", "start": "2026-08-14", "end": "2026-08-14", "mode": "exact_date"})
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_add_then_ask_far_specific_date_can_return_single_day_task(self):
        old_db_path = main.DB_PATH
        old_date = main.date

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        try:
            tmp = tempfile.mkdtemp()
            main.DB_PATH = Path(tmp) / "aicon.db"
            main.date = FakeDate
            main.init_db()
            with main.connect() as conn:
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("aug14", "8/14\u306b\u4e0b\u95a2\u3044\u304f", "", "2026-08-14", "", "", "open", "2026-07-26T00:00:00Z"),
                )
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("jul30", "\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7", "", "2026-07-30", "", "", "open", "2026-07-26T00:00:00Z"),
                )

            context = build_db_context("8/14\u306e\u4e88\u5b9a\u3042\u308b\uff1f")

            self.assertEqual([task["id"] for task in context["tasks"]], [])
            self.assertIn("query_time_mode: exact_date", context["text"])
            self.assertNotIn("8/14\u306b\u4e0b\u95a2\u3044\u304f", context["text"])
            self.assertNotIn("\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7", context["text"])
        finally:
            main.DB_PATH = old_db_path
            main.date = old_date

    def test_absolute_open_ended_date_is_out_of_supported_range(self):
        scope = detect_query_time_scope("8/14\u4ee5\u964d\u306e\u4e88\u5b9a\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "wide_future_range", "label_ja": "8/14\u4ee5\u964d", "start": "2026-08-14", "end": "", "mode": "wide_range"})
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_absolute_until_date_beyond_week_after_next_is_out_of_supported_range(self):
        scope = detect_query_time_scope("8/14\u307e\u3067\u306e\u30bf\u30b9\u30af\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "until_date", "label_ja": "8/14\u307e\u3067", "start": "2026-07-26", "end": "2026-08-14", "mode": "until"})
        self.assertTrue(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_absolute_until_date_within_week_after_next_is_supported(self):
        scope = detect_query_time_scope("8/9\u307e\u3067\u306e\u30bf\u30b9\u30af\u3042\u308b\uff1f", today=date(2026, 7, 26))

        self.assertEqual(scope, {"scope": "until_date", "label_ja": "8/9\u307e\u3067", "start": "2026-07-26", "end": "2026-08-09", "mode": "until"})
        self.assertFalse(is_query_time_scope_out_of_range(scope, date(2026, 7, 26)))

    def test_ask_out_of_supported_range_returns_rule_response_without_llm(self):
        old_date = main.date
        old_require = main.require_ollama_response

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        def fail_if_called(*args, **kwargs):
            raise AssertionError("LLM should not be called for out-of-range ask")

        try:
            main.date = FakeDate
            main.require_ollama_response = fail_if_called
            response = main.ask(main.AskRequest(question="\u6765\u6708\u306e\u4e88\u5b9a\u3042\u308b\uff1f"))

            self.assertEqual(response["source"], "rule_out_of_scope")
            self.assertEqual(response["tasks_used"], 0)
            self.assertIn("\u5bfe\u5fdc\u671f\u9593\u5916", response["answer"])
            self.assertIn("2026-08-09", response["answer"])
            self.assertIn("add/fix", response["answer"])
            self.assertIn("\u76f4\u8fd11\u9031\u9593", response["answer"])
        finally:
            main.date = old_date
            main.require_ollama_response = old_require

    def test_recent_images_out_of_supported_range_returns_rule_response_without_llm(self):
        old_date = main.date
        old_require = main.require_ollama_response

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        def fail_if_called(*args, **kwargs):
            raise AssertionError("LLM should not be called for out-of-range ask")

        try:
            main.date = FakeDate
            main.require_ollama_response = fail_if_called
            for question in ["\u518d\u6765\u9031\u4ee5\u964d\u306e\u4e88\u5b9a", "\u6628\u5e74\u306e\u4e88\u5b9a\u306f\uff1f"]:
                response = main.ask(main.AskRequest(question=question))

                self.assertEqual(response["source"], "rule_out_of_scope")
                self.assertEqual(response["tasks_used"], 0)
                self.assertIn("\u5bfe\u5fdc\u671f\u9593\u5916", response["answer"])
        finally:
            main.date = old_date
            main.require_ollama_response = old_require
    def test_week_after_next_context_excludes_next_week_tasks(self):
        old_db_path = main.DB_PATH
        old_date = main.date

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        try:
            tmp = tempfile.mkdtemp()
            main.DB_PATH = Path(tmp) / "aicon.db"
            main.date = FakeDate
            main.init_db()
            with main.connect() as conn:
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("next-week", "\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7", "", "2026-07-30", "", "", "open", "2026-07-25T00:00:00Z"),
                )
                conn.execute(
                    "INSERT INTO tasks (id, title, target, due_date, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("week-after-next", "\u518d\u6765\u9031\u706b\u66dc\u8cc7\u6599\u78ba\u8a8d", "", "2026-08-04", "", "", "open", "2026-07-25T00:00:00Z"),
                )

            context = build_db_context("\u518d\u6765\u9031\u306e\u4e88\u5b9a\u3063\u3066\u3042\u308b\uff1f")

            self.assertEqual([task["id"] for task in context["tasks"]], ["week-after-next"])
            self.assertIn("query_time_scope: week_after_next", context["text"])
            self.assertIn("query_time_start: 2026-08-03", context["text"])
            self.assertIn("\u518d\u6765\u9031\u706b\u66dc\u8cc7\u6599\u78ba\u8a8d", context["text"])
            self.assertNotIn("\u6765\u9031\u6728\u66dc\u5f79\u54e1\u9762\u8ac7", context["text"])
        finally:
            main.DB_PATH = old_db_path
            main.date = old_date

    def test_context_line_includes_due_time(self):
        analyzed = analyze_tasks([
            {"id": "today-time", "title": "today-time", "due_date": "2026-07-26", "due_time": "15:00", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 26))

        line = format_task_context_line(analyzed[0])

        self.assertIn("due_time:15:00", line)


class AddAskIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.old_db_path = main.DB_PATH
        self.old_date = main.date

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        self.tmp = tempfile.mkdtemp()
        main.DB_PATH = Path(self.tmp) / "aicon.db"
        main.date = FakeDate
        main.init_db()

    def tearDown(self):
        main.DB_PATH = self.old_db_path
        main.date = self.old_date

    def add_like(self, original_input: str, llm_result: dict):
        hints = resolve_relative_date_hints(original_input, date(2026, 7, 26))
        parsed = parsed_from_dict(llm_result, original_input, "test_add")
        persisted = apply_date_hints(parsed, hints)
        persist_parsed(persisted)
        return persisted

    def test_add_then_ask_specific_weekday_excludes_other_week_tasks(self):
        monday = "\u6765\u9031\u6708\u66dc\u4e0a\u9577\u9762\u8ac7"
        friday = "\u6765\u9031\u91d1\u66dc\u8cc7\u6599\u78ba\u8a8d"
        self.add_like(monday, {"type": "task", "title": "ignored", "due_date": "2026-07-29"})
        self.add_like(friday, {"type": "task", "title": "ignored", "due_date": ""})

        context = build_db_context("\u6765\u9031\u91d1\u66dc\u306e\u4e88\u5b9a\u306f")

        self.assertEqual([task["title"] for task in context["tasks"]], [friday])
        self.assertIn("query_time_mode: exact_date", context["text"])
        self.assertIn("due:2026-07-31", context["text"])
        self.assertNotIn(monday, context["text"])

    def test_add_then_ask_until_weekday_includes_today_through_target_date(self):
        today_task = "\u4eca\u65e515:00\u307e\u3067\u306b\u8a2d\u8a08\u66f8\u53d6\u308a\u639b\u304b\u308b"
        friday = "\u6765\u9031\u91d1\u66dc\u8cc7\u6599\u78ba\u8a8d"
        after = "\u6765\u9031\u571f\u66dc\u8ffd\u52a0\u4f5c\u696d"
        self.add_like(today_task, {"type": "task", "title": "ignored", "due_date": "", "due_time": ""})
        self.add_like(friday, {"type": "task", "title": "ignored", "due_date": ""})
        self.add_like(after, {"type": "task", "title": "ignored", "due_date": ""})

        context = build_db_context("\u6765\u9031\u91d1\u66dc\u307e\u3067\u306e\u30bf\u30b9\u30af\u306f")

        self.assertEqual([task["title"] for task in context["tasks"]], [today_task, friday])
        self.assertIn("query_time_mode: until", context["text"])
        self.assertIn("due_time:15:00", context["text"])
        self.assertNotIn(after, context["text"])

    def test_add_weekend_range_then_ask_today_includes_active_range(self):
        weekend = "\u5de5\u85e4\u3055\u3093\u9577\u8c37\u5ddd\u3055\u3093\u306b\u30a2\u30d7\u30ea\u4f7f\u3063\u3066\u3082\u3089\u3046"
        tomorrow = "\u660e\u65e5\u5358\u767a\u3067\u30e1\u30e2\u78ba\u8a8d"
        self.add_like(weekend, {"type": "task", "title": "ignored", "start_date": "2026-07-26", "end_date": "2026-07-27"})
        self.add_like(tomorrow, {"type": "task", "title": "ignored", "due_date": ""})

        context = build_db_context("\u4eca\u65e5\u306e\u30bf\u30b9\u30af\u306f")

        self.assertEqual([task["title"] for task in context["tasks"]], [weekend])
        self.assertIn("start:2026-07-26", context["text"])
        self.assertIn("end:2026-07-27", context["text"])
        self.assertNotIn(tomorrow, context["text"])


class AddPersistenceWindowTest(unittest.TestCase):
    def setUp(self):
        self.old_db_path = main.DB_PATH
        self.old_date = main.date

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 26)

        self.tmp = tempfile.mkdtemp()
        main.DB_PATH = Path(self.tmp) / "aicon.db"
        main.date = FakeDate
        main.init_db()

    def tearDown(self):
        main.DB_PATH = self.old_db_path
        main.date = self.old_date

    def test_add_rejects_past_task_date(self):
        parsed = main.ParsedResult(type="task", title="past", due_date="2026-07-25")

        with self.assertRaises(main.HTTPException):
            persist_parsed(parsed)

    def test_add_rejects_task_date_after_week_after_next(self):
        parsed = main.ParsedResult(type="task", title="far", due_date="2026-08-10")

        with self.assertRaises(main.HTTPException):
            persist_parsed(parsed)

    def test_add_accepts_task_date_through_week_after_next_end(self):
        parsed = main.ParsedResult(type="task", title="edge", due_date="2026-08-09")

        entry_id = persist_parsed(parsed)

        self.assertTrue(entry_id.startswith("task_"))


class SchemaMigrationTest(unittest.TestCase):
    def test_migration_preserves_old_task_rows_and_moves_owner_to_target(self):
        old_db_path = main.DB_PATH
        try:
            tmp = tempfile.mkdtemp()
            main.DB_PATH = Path(tmp) / "aicon.db"
            with main.connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE tasks (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        owner TEXT,
                        due_date TEXT,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO tasks (id, title, owner, due_date, status, created_at)
                    VALUES ('old-task', 'old title', 'old owner', '2026-07-30', 'open', '2026-07-25T00:00:00Z');
                    """
                )

            main.init_db()

            with main.connect() as conn:
                row = conn.execute("SELECT id, title, target, due_date, status FROM tasks WHERE id = 'old-task'").fetchone()
                columns = {item["name"] for item in conn.execute("PRAGMA table_info(tasks)").fetchall()}

            self.assertIsNotNone(row)
            self.assertEqual(row["target"], "old owner")
            self.assertIn("due_time", columns)
            self.assertIn("start_date", columns)
            self.assertIn("end_date", columns)
        finally:
            main.DB_PATH = old_db_path


if __name__ == "__main__":
    unittest.main()







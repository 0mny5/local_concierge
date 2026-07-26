from datetime import date
import unittest

from domain.task_analysis import analyze_tasks, classify_due_bucket


class TaskAnalysisTest(unittest.TestCase):
    def test_classify_due_bucket(self):
        self.assertEqual(classify_due_bucket(-1), "overdue")
        self.assertEqual(classify_due_bucket(0), "due_today")
        self.assertEqual(classify_due_bucket(1), "due_tomorrow")
        self.assertEqual(classify_due_bucket(2), "due_soon")
        self.assertEqual(classify_due_bucket(5), "due_this_week")
        self.assertEqual(classify_due_bucket(10), "future")
        self.assertEqual(classify_due_bucket(None), "no_due")

    def test_analyze_tasks_sorts_by_priority(self):
        tasks = [
            {"id": "later", "title": "later", "due_date": "2026-07-30", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "today", "title": "today", "due_date": "2026-07-18", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "done", "title": "done", "due_date": "2026-07-18", "status": "done", "created_at": "2026-07-01T00:00:00Z"},
        ]

        analyzed = analyze_tasks(tasks, today=date(2026, 7, 18))

        self.assertEqual(analyzed[0]["id"], "today")
        self.assertEqual(analyzed[0]["due_bucket"], "due_today")
        self.assertGreater(analyzed[0]["priority_score"], analyzed[1]["priority_score"])
        self.assertEqual(analyzed[-1]["id"], "done")

    def test_date_range_containing_today_is_not_due_today(self):
        tasks = [
            {"id": "deadline", "title": "deadline", "due_date": "2026-07-25", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "weekend", "title": "weekend", "start_date": "2026-07-25", "end_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ]

        analyzed = analyze_tasks(tasks, today=date(2026, 7, 25))
        by_id = {task["id"]: task for task in analyzed}

        self.assertEqual(by_id["deadline"]["due_bucket"], "due_today")
        self.assertEqual(by_id["deadline"]["priority_score"], 90)
        self.assertEqual(by_id["weekend"]["due_bucket"], "in_progress_range")
        self.assertEqual(by_id["weekend"]["date_scope"], "range")
        self.assertEqual(by_id["weekend"]["deadline_status"], "due_tomorrow")
        self.assertEqual(by_id["weekend"]["completion_status"], "due_tomorrow")
        self.assertEqual(by_id["weekend"]["completion_date"], "2026-07-26")
        self.assertEqual(by_id["weekend"]["work_status"], "active_range")
        self.assertIn("completion deadline", by_id["weekend"]["date_meaning"])
        self.assertEqual(by_id["weekend"]["days_until_end"], 1)
        self.assertEqual(by_id["weekend"]["days_until_completion"], 1)
        self.assertLess(by_id["weekend"]["priority_score"], by_id["deadline"]["priority_score"])

    def test_date_range_ending_today_is_close_to_deadline_but_distinct(self):
        tasks = [
            {"id": "range", "title": "range", "start_date": "2026-07-24", "end_date": "2026-07-25", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ]

        analyzed = analyze_tasks(tasks, today=date(2026, 7, 25))

        self.assertEqual(analyzed[0]["due_bucket"], "range_ends_today")
        self.assertEqual(analyzed[0]["deadline_status"], "range_ends_today")
        self.assertEqual(analyzed[0]["completion_status"], "due_today")
        self.assertEqual(analyzed[0]["completion_date"], "2026-07-25")
        self.assertEqual(analyzed[0]["work_status"], "active_range")
        self.assertEqual(analyzed[0]["priority_score"], 85)

    def test_tomorrow_deadline_is_visible_but_lower_priority(self):
        tasks = [
            {"id": "today", "title": "today", "due_date": "2026-07-25", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
            {"id": "tomorrow", "title": "tomorrow", "due_date": "2026-07-26", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ]

        analyzed = analyze_tasks(tasks, today=date(2026, 7, 25))
        by_id = {task["id"]: task for task in analyzed}

        self.assertEqual(by_id["tomorrow"]["due_bucket"], "due_tomorrow")
        self.assertEqual(by_id["tomorrow"]["deadline_status"], "due_tomorrow")
        self.assertIn("lower priority", by_id["tomorrow"]["date_meaning"])
        self.assertLess(by_id["tomorrow"]["priority_score"], by_id["today"]["priority_score"])

    def test_overdue_task_is_marked_for_ask_exclusion(self):
        analyzed = analyze_tasks([
            {"id": "old", "title": "old", "due_date": "2026-07-18", "status": "open", "created_at": "2026-07-01T00:00:00Z"},
        ], today=date(2026, 7, 25))

        self.assertEqual(analyzed[0]["due_bucket"], "overdue")
        self.assertEqual(analyzed[0]["deadline_status"], "overdue")


if __name__ == "__main__":
    unittest.main()

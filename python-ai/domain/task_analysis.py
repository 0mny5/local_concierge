from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class TaskAnalysis:
    id: str
    title: str
    target: str
    due_date: str
    due_time: str
    start_date: str
    end_date: str
    status: str
    due_bucket: str
    priority_score: int
    priority_reason: str
    days_until_due: int | None
    days_until_start: int | None
    days_until_end: int | None
    completion_date: str
    days_until_completion: int | None
    completion_status: str
    date_scope: str
    deadline_status: str
    work_status: str
    date_meaning: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "target": self.target,
            "due_date": self.due_date,
            "due_time": self.due_time,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "status": self.status,
            "due_bucket": self.due_bucket,
            "priority_score": self.priority_score,
            "priority_reason": self.priority_reason,
            "days_until_due": self.days_until_due,
            "days_until_start": self.days_until_start,
            "days_until_end": self.days_until_end,
            "completion_date": self.completion_date,
            "days_until_completion": self.days_until_completion,
            "completion_status": self.completion_status,
            "date_scope": self.date_scope,
            "deadline_status": self.deadline_status,
            "work_status": self.work_status,
            "date_meaning": self.date_meaning,
            "created_at": self.created_at,
        }


def analyze_tasks(tasks: list[dict[str, Any]], today: date | None = None) -> list[dict[str, Any]]:
    today = today or date.today()
    analyzed = [analyze_task(task, today).to_dict() for task in tasks]
    return sorted(analyzed, key=_priority_sort_key)


def analyze_task(task: dict[str, Any], today: date) -> TaskAnalysis:
    status = str(task.get("status") or "open")
    due_date = str(task.get("due_date") or "")
    due_time = str(task.get("due_time") or "")
    start_date = str(task.get("start_date") or "")
    end_date = str(task.get("end_date") or "")
    date_window = analyze_date_window(due_date, start_date, end_date, today)
    due_bucket = date_window["due_bucket"]
    priority_score, reason = calculate_priority(
        status,
        due_bucket,
        date_window["days_until_due"],
        date_window["date_scope"],
    )
    meaning = describe_date_meaning(due_date, start_date, end_date, date_window)
    completion = describe_completion(due_date, end_date, date_window)
    return TaskAnalysis(
        id=str(task.get("id") or ""),
        title=str(task.get("title") or ""),
        target=str(task.get("target") or ""),
        due_date=due_date,
        due_time=due_time,
        start_date=start_date,
        end_date=end_date,
        status=status,
        due_bucket=due_bucket,
        priority_score=priority_score,
        priority_reason=reason,
        days_until_due=date_window["days_until_due"],
        days_until_start=date_window["days_until_start"],
        days_until_end=date_window["days_until_end"],
        completion_date=completion["completion_date"],
        days_until_completion=completion["days_until_completion"],
        completion_status=completion["completion_status"],
        date_scope=date_window["date_scope"],
        deadline_status=meaning["deadline_status"],
        work_status=meaning["work_status"],
        date_meaning=meaning["date_meaning"],
        created_at=str(task.get("created_at") or ""),
    )


def analyze_date_window(due_date: str, start_date: str, end_date: str, today: date) -> dict[str, Any]:
    due = _parse_date(due_date)
    start = _parse_date(start_date)
    end = _parse_date(end_date)

    if start and end and end < start:
        start, end = end, start

    if start and end:
        days_until_start = (start - today).days
        days_until_end = (end - today).days
        if days_until_end < 0:
            return _date_window("overdue", "range_past", None, days_until_start, days_until_end)
        if days_until_start <= 0 <= days_until_end:
            if days_until_end == 0:
                return _date_window("range_ends_today", "range", days_until_end, days_until_start, days_until_end)
            return _date_window("in_progress_range", "range", days_until_end, days_until_start, days_until_end)
        if days_until_start <= 3:
            return _date_window("range_starts_soon", "range", days_until_end, days_until_start, days_until_end)
        if days_until_start <= 7:
            return _date_window("range_this_week", "range", days_until_end, days_until_start, days_until_end)
        return _date_window("future", "range", days_until_end, days_until_start, days_until_end)

    if due:
        days_until_due = (due - today).days
        return _date_window(classify_due_bucket(days_until_due), "due_date", days_until_due, None, None)

    if end:
        days_until_end = (end - today).days
        return _date_window(classify_due_bucket(days_until_end), "end_date", days_until_end, None, days_until_end)

    if start:
        days_until_start = (start - today).days
        if days_until_start < 0:
            return _date_window("in_progress_range", "start_date", None, days_until_start, None)
        if days_until_start == 0:
            return _date_window("starts_today", "start_date", None, days_until_start, None)
        if days_until_start <= 3:
            return _date_window("range_starts_soon", "start_date", None, days_until_start, None)
        if days_until_start <= 7:
            return _date_window("range_this_week", "start_date", None, days_until_start, None)
        return _date_window("future", "start_date", None, days_until_start, None)

    return _date_window("no_due", "none", None, None, None)


def _date_window(
    due_bucket: str,
    date_scope: str,
    days_until_due: int | None,
    days_until_start: int | None,
    days_until_end: int | None,
) -> dict[str, Any]:
    return {
        "due_bucket": due_bucket,
        "date_scope": date_scope,
        "days_until_due": days_until_due,
        "days_until_start": days_until_start,
        "days_until_end": days_until_end,
    }


def describe_date_meaning(due_date: str, start_date: str, end_date: str, date_window: dict[str, Any]) -> dict[str, str]:
    bucket = str(date_window.get("due_bucket") or "no_due")
    scope = str(date_window.get("date_scope") or "none")
    days_until_due = date_window.get("days_until_due")
    days_until_start = date_window.get("days_until_start")
    days_until_end = date_window.get("days_until_end")

    if scope == "range":
        if bucket == "in_progress_range":
            deadline_status = "due_tomorrow" if days_until_end == 1 else "not_due_today"
            return {
                "deadline_status": deadline_status,
                "work_status": "active_range",
                "date_meaning": f"Date range is active today. The completion deadline is its end_date={end_date}; days_until_end={days_until_end}. If days_until_end=1, it is scheduled to complete tomorrow.",
            }
        if bucket == "range_ends_today":
            return {
                "deadline_status": "range_ends_today",
                "work_status": "active_range",
                "date_meaning": f"Date range is active and ends today. Treat as due today because the end date is {end_date}.",
            }
        if bucket in {"range_starts_soon", "range_this_week", "future"}:
            return {
                "deadline_status": "not_due_today",
                "work_status": "upcoming_range",
                "date_meaning": f"Date range has not started today. It starts on {start_date} and ends on {end_date}; days_until_start={days_until_start}.",
            }
        if bucket == "overdue":
            return {
                "deadline_status": "overdue",
                "work_status": "past_range",
                "date_meaning": f"Date range ended before today. It ended on {end_date}; days_until_end={days_until_end}.",
            }

    if scope == "due_date":
        if bucket == "due_today":
            return {
                "deadline_status": "due_today",
                "work_status": "deadline_task",
                "date_meaning": f"Single-day deadline is today. due_date={due_date}.",
            }
        if bucket == "overdue":
            return {
                "deadline_status": "overdue",
                "work_status": "deadline_task",
                "date_meaning": f"Single-day deadline is overdue. due_date={due_date}; days_until_due={days_until_due}.",
            }
        if bucket == "due_tomorrow":
            return {
                "deadline_status": "due_tomorrow",
                "work_status": "deadline_task",
                "date_meaning": f"Single-day deadline is tomorrow, not today. Include it in today's planning with lower priority than due_today. due_date={due_date}; days_until_due=1.",
            }
        return {
            "deadline_status": "not_due_today",
            "work_status": "deadline_task",
            "date_meaning": f"Single-day deadline is not today. due_date={due_date}; days_until_due={days_until_due}.",
        }

    if scope == "end_date":
        if bucket == "due_today":
            return {
                "deadline_status": "due_today",
                "work_status": "end_date_task",
                "date_meaning": f"End date is today. end_date={end_date}.",
            }
        if bucket == "due_tomorrow":
            return {
                "deadline_status": "due_tomorrow",
                "work_status": "end_date_task",
                "date_meaning": f"End date is tomorrow, not today. Include it in today's planning with lower priority than due_today. end_date={end_date}; days_until_end=1.",
            }
        return {
            "deadline_status": "not_due_today" if bucket != "overdue" else "overdue",
            "work_status": "end_date_task",
            "date_meaning": f"Task has an end date but no start date. end_date={end_date}; days_until_end={days_until_end}.",
        }

    if scope == "start_date":
        return {
            "deadline_status": "not_due_today",
            "work_status": "starts_today" if bucket == "starts_today" else "start_date_task",
            "date_meaning": f"Task has a start date but no deadline. start_date={start_date}; days_until_start={days_until_start}. Do not treat this as due today.",
        }

    return {
        "deadline_status": "no_due",
        "work_status": "unscheduled",
        "date_meaning": "No due date or date range is set.",
    }


def describe_completion(due_date: str, end_date: str, date_window: dict[str, Any]) -> dict[str, Any]:
    scope = str(date_window.get("date_scope") or "none")
    if scope == "due_date" and due_date:
        days = date_window.get("days_until_due")
        return {
            "completion_date": due_date,
            "days_until_completion": days,
            "completion_status": classify_due_bucket(days),
        }
    if scope in {"range", "end_date"} and end_date:
        days = date_window.get("days_until_end")
        return {
            "completion_date": end_date,
            "days_until_completion": days,
            "completion_status": classify_due_bucket(days),
        }
    return {
        "completion_date": "",
        "days_until_completion": None,
        "completion_status": "no_due",
    }


def classify_due_bucket(days_until_due: int | None) -> str:
    if days_until_due is None:
        return "no_due"
    if days_until_due < 0:
        return "overdue"
    if days_until_due == 0:
        return "due_today"
    if days_until_due == 1:
        return "due_tomorrow"
    if days_until_due <= 3:
        return "due_soon"
    if days_until_due <= 7:
        return "due_this_week"
    return "future"


def calculate_priority(status: str, due_bucket: str, days_until_due: int | None, date_scope: str = "due_date") -> tuple[int, str]:
    normalized_status = status.lower().strip()
    if normalized_status == "done":
        return 0, "done"

    score = 10
    reasons: list[str] = []

    status_bonus = {
        "blocked": -20,
        "open": 10,
        "in_progress": 15,
    }.get(normalized_status, 5)
    score += status_bonus
    reasons.append(f"status:{normalized_status or 'unknown'}")

    due_bonus = {
        "overdue": 80,
        "due_today": 70,
        "range_ends_today": 65,
        "due_tomorrow": 40,
        "due_soon": 35,
        "starts_today": 45,
        "in_progress_range": 45,
        "range_starts_soon": 40,
        "due_this_week": 35,
        "range_this_week": 30,
        "future": 10,
        "no_due": 0,
    }[due_bucket]
    score += due_bonus
    reasons.append(f"due:{due_bucket}")
    reasons.append(f"scope:{date_scope}")

    if days_until_due is not None and days_until_due < 0:
        score += min(abs(days_until_due), 14)
        reasons.append("overdue_age")

    return max(score, 0), ",".join(reasons)


def _days_until_due(value: str, today: date) -> int | None:
    due = _parse_date(value)
    if due is None:
        return None
    return (due - today).days


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _priority_sort_key(task: dict[str, Any]) -> tuple[int, str, str]:
    due_date = task.get("due_date") or task.get("end_date") or task.get("start_date") or "9999-12-31"
    created_at = task.get("created_at") or ""
    return (-int(task.get("priority_score") or 0), str(due_date), str(created_at))

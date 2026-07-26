from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from domain.task_analysis import analyze_tasks

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

DB_PATH = Path(os.getenv("AICON_DB_PATH", "/data/aicon.db"))
OLLAMA_URL = os.getenv("AICON_OLLAMA_URL", "").rstrip("/")
DEFAULT_MODEL = "gemma3:4b"
DEFAULT_OLLAMA_URLS = [
    "http://127.0.0.1:11434",
    "http://localhost:11434",
    "http://host.docker.internal:11434",
    "http://gateway.docker.internal:11434",
    "http://172.18.0.1:11434",
]

app = FastAPI(title="AI Concierge Local Engine")


class EntryRequest(BaseModel):
    input: str = Field(min_length=1)


class FixRequest(BaseModel):
    ref: str = Field(min_length=1)
    instruction: str = Field(min_length=1)


class DeleteRequest(BaseModel):
    ref: str = Field(min_length=1)


class AskRequest(BaseModel):
    question: str = Field(min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)


class LLMSetupRequest(BaseModel):
    install: bool = False
    model: str = ""


@dataclass
class ParsedResult:
    type: str
    target: str = ""
    title: str = ""
    due_date: str = ""
    due_time: str = ""
    start_date: str = ""
    end_date: str = ""
    content: str = ""
    raw: str = ""
    entities: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return {key: value for key, value in data.items() if value not in ("", None, {})}


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                target TEXT,
                due_date TEXT,
                due_time TEXT,
                start_date TEXT,
                end_date TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS knowledge (
                id TEXT PRIMARY KEY,
                content TEXT NOT NULL,
                type TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS learning_logs (
                id TEXT PRIMARY KEY,
                input TEXT,
                predicted_intent TEXT,
                corrected_intent TEXT,
                predicted_entities TEXT,
                corrected_entities TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        migrate_task_schema(conn)


def migrate_task_schema(conn: sqlite3.Connection) -> None:
    columns = task_columns(conn)
    for name in ("target", "due_time", "start_date", "end_date"):
        if name not in columns:
            conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} TEXT")
            columns.add(name)
    if "owner" in columns:
        conn.execute("UPDATE tasks SET target = owner WHERE COALESCE(target, '') = '' AND COALESCE(owner, '') != ''")


def task_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row["name"]) for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/capabilities")
def capabilities() -> dict[str, Any]:
    return {"features": ["add", "fix", "history", "ask", "chat", "delete"]}


@app.get("/llm/setup")
def setup_llm() -> dict[str, Any]:
    return build_llm_setup_response(install=False, requested_model="")


@app.post("/llm/setup")
def setup_llm_with_install(request: LLMSetupRequest) -> dict[str, Any]:
    return build_llm_setup_response(install=request.install, requested_model=request.model.strip())


@app.post("/entries")
def create_entry(request: EntryRequest) -> dict[str, Any]:
    parsed = parse_input_with_llm(request.input)
    entry_id = persist_parsed(parsed)
    predicted = parsed.to_dict()
    predicted["id"] = entry_id
    learning_id = save_learning_log(request.input, parsed.type, "", predicted, {})
    set_state("last_learning_log_id", learning_id)
    set_state("last_entry_id", entry_id)
    message = "task saved" if parsed.type == "task" else "knowledge saved"
    return {"id": entry_id, "learning_id": learning_id, "message": message, "parsed": parsed.to_dict()}


@app.get("/history")
def history(limit: int = 10) -> list[dict[str, Any]]:
    return list_history(limit)


@app.post("/fix")
def fix_prediction(request: FixRequest) -> dict[str, Any]:
    ref = resolve_learning_ref(request.ref)
    with connect() as conn:
        row = conn.execute("SELECT * FROM learning_logs WHERE id = ?", (ref,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="learning log not found")

    instruction = request.instruction.strip()
    if not instruction:
        raise HTTPException(status_code=422, detail="instruction is required")
    original_input = row["input"] or ""
    predicted = json.loads(row["corrected_entities"] or row["predicted_entities"] or "{}")
    corrected = restructure_fix(original_input, predicted, instruction)
    entry_id = persist_parsed(corrected)
    previous_intent = row["corrected_intent"] or row["predicted_intent"] or ""
    corrected_payload = corrected.to_dict()
    corrected_payload["id"] = entry_id
    learning_id = save_learning_log(original_input, previous_intent, corrected.type, predicted, corrected_payload)
    set_state("last_learning_log_id", learning_id)
    set_state("last_entry_id", entry_id)
    return {"id": entry_id, "learning_id": learning_id, "message": "fix saved", "parsed": corrected.to_dict()}


@app.post("/delete")
def delete_entry(request: DeleteRequest) -> dict[str, Any]:
    ref = resolve_learning_ref(request.ref)
    with connect() as conn:
        row = conn.execute("SELECT * FROM learning_logs WHERE id = ?", (ref,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="history item not found")

    deleted = delete_history_target(row)
    if not deleted:
        raise HTTPException(status_code=404, detail="entry not found")
    if get_state("last_learning_log_id") == ref:
        set_state("last_learning_log_id", "")
    if get_state("last_entry_id") == deleted["id"]:
        set_state("last_entry_id", "")
    return {"id": deleted["id"], "learning_id": ref, "message": "deleted", "deleted_type": deleted["type"], "summary": deleted["summary"]}

@app.post("/ask")
def ask(request: AskRequest) -> dict[str, Any]:
    question = request.question.strip()
    today = date.today()
    if not is_overdue_query(question) and is_query_time_scope_out_of_range(detect_query_time_scope(question, today), today):
        supported_until = ask_supported_until(today).isoformat()
        answer = (
            f"\u5bfe\u5fdc\u671f\u9593\u5916\u3001\u307e\u305f\u306f\u73fe\u5728\u5bfe\u5fdc\u3057\u3066\u3044\u306a\u3044\u671f\u9593\u8868\u73fe\u3067\u3059\u3002ask\u3067\u78ba\u8a8d\u3067\u304d\u308b\u901a\u5e38\u306e\u4e88\u5b9a\u30fb\u30bf\u30b9\u30af\u306f\u3001\u672c\u65e5\u304b\u3089\u518d\u6765\u9031\u672b\uff08{supported_until}\uff09\u307e\u3067\u3067\u3059\u3002"
            "\u65e5\u4ed8\u3042\u308a\u306e\u30bf\u30b9\u30af\u3092add/fix\u3067\u767b\u9332\u3067\u304d\u308b\u671f\u9593\u3082\u540c\u3058\u3067\u3059\u3002\u671f\u9650\u5207\u308c\u306e\u78ba\u8a8d\u306f\u3001\u671f\u9650\u5207\u308c\u3092\u660e\u793a\u3057\u305fask\u3067\u76f4\u8fd11\u9031\u9593\u5206\u307e\u3067\u78ba\u8a8d\u3067\u304d\u307e\u3059\u3002"
        )
        return {"answer": answer, "source": "rule_out_of_scope", "tasks_used": 0, "knowledge_used": 0}
    context = build_db_context(question)
    prompt = (
        "You are a local-first personal business concierge. "
        "Answer in Japanese using only the DB context below. "
        "If the DB does not contain enough information, say that it is unknown. "
        "When asked about priority, schedule, deadlines, or planned completion, use deadline_status, completion_status, completion_date, work_status, date_meaning, due/end date, and priority_score as the source of truth. For date-range tasks, end_date is the planned completion/deadline date. Overdue or past-ended tasks are omitted from normal DB context. If the user asks about overdue or past-deadline tasks, use only overdue or past-ended tasks from DB context and do not substitute active or future tasks. Tomorrow completions/deadlines are valid planning items but lower priority than due_today. For every task you show, include both its deadline or date range and its priority_score.\n\n"
        f"Today: {date.today().isoformat()}\n"
        f"DB context:\n{context['text']}\n\n"
        f"User question: {question}\n"
    )
    answer = require_ollama_response(prompt, timeout=45)
    return {"answer": answer, "source": "llm_with_db", "tasks_used": len(context["tasks"]), "knowledge_used": len(context["knowledge"])}


@app.post("/chat")
def chat(request: ChatRequest) -> dict[str, Any]:
    message = request.message.strip()
    prompt = (
        "You are a local personal AI concierge. "
        "Do not use saved DB context in this chat mode. "
        "Reply naturally and concisely in Japanese.\n\n"
        f"User: {message}\n"
    )
    answer = require_ollama_response(prompt, timeout=45)
    return {"answer": answer, "source": "llm", "tasks_used": 0, "knowledge_used": 0}


def parse_input_with_llm(text: str) -> ParsedResult:
    today = date.today()
    date_hints = resolve_relative_date_hints(text, today)
    hint_text = format_date_hints(date_hints)
    prompt = (
        "Classify and structure the user input for a personal task/knowledge database. "
        "Return only valid JSON with keys: type, title, target, due_date, due_time, start_date, end_date, content. "
        "type must be task or knowledge. "
        "For task, title should be the original user input exactly. For knowledge, content is required. People mentioned in a task may be stored in target. "
        "due_date, start_date, and end_date must be YYYY-MM-DD or empty. due_time must be HH:MM or empty. Use due_date for a single deadline. Use start_date and end_date for date ranges such as weekends or multi-day work. Resolve relative dates using Today.\n\n"
        f"Today: {today.isoformat()}\n"
        f"Resolved relative dates: {hint_text}\n"
        f"Input: {text.strip()}\n"
    )
    response = require_ollama_response(prompt, timeout=30, json_format=True)
    try:
        parsed_json = json.loads(response)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail=f"LLM returned invalid JSON: {exc}") from exc
    parsed = parsed_from_dict(parsed_json, text, "llm_add")
    return apply_date_hints(parsed, date_hints)


def restructure_fix(original_input: str, predicted: dict[str, Any], instruction: str) -> ParsedResult:
    today = date.today()
    date_hints = resolve_relative_date_hints(instruction, today) or resolve_relative_date_hints(original_input, today)
    hint_text = format_date_hints(date_hints)
    prompt = (
        "Return only valid JSON with keys: type, title, target, due_date, due_time, start_date, end_date, content. "
        "type must be task or knowledge. For task, title should be the corrected natural-language task text exactly. due_date, start_date, and end_date must be YYYY-MM-DD or empty. due_time must be HH:MM or empty. Use due_date for a single deadline. Use start_date and end_date for date ranges. People mentioned in a task may be stored in target. "
        "Use the correction as source of truth.\n\n"
        f"Today: {today.isoformat()}\n"
        f"Resolved relative dates: {hint_text}\n"
        f"Original input: {original_input}\n"
        f"Previous prediction: {json.dumps(predicted, ensure_ascii=False)}\n"
        f"Correction: {instruction}\n"
    )
    response = require_ollama_response(prompt, timeout=30, json_format=True)
    try:
        parsed_json = json.loads(response)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail=f"LLM returned invalid JSON: {exc}") from exc
    merged_json = merge_fix_result(predicted, parsed_json)
    display_input = instruction.strip() or original_input
    parsed = parsed_from_dict(merged_json, display_input, "llm_fix")
    return apply_date_hints(parsed, date_hints)


def merge_fix_result(predicted: dict[str, Any], corrected: dict[str, Any]) -> dict[str, Any]:
    merged = dict(predicted or {})
    for key, value in (corrected or {}).items():
        if value not in (None, "", {}):
            merged[key] = value
    if not merged.get("type"):
        merged["type"] = predicted.get("type") or "task"
    return merged


WEEKDAY_INDEX = {
    "\u6708": 0,
    "\u706b": 1,
    "\u6c34": 2,
    "\u6728": 3,
    "\u91d1": 4,
    "\u571f": 5,
    "\u65e5": 6,
}
WEEK_OFFSET = {"\u3053\u306e": 0, "\u4eca": 0, "\u4eca\u9031": 0, "\u6765": 1, "\u6765\u9031": 1, "\u518d\u6765": 2, "\u518d\u6765\u9031": 2}
RELATIVE_DAY_PATTERN = re.compile(r"(?P<label>\u4eca\u65e5|\u672c\u65e5|\u660e\u65e5|\u3042\u3057\u305f|\u660e\u5f8c\u65e5|\u3042\u3055\u3063\u3066)")
ABSOLUTE_MONTH_DAY_PATTERN = re.compile(r"(?P<month>1[0-2]|0?[1-9])\s*[/-]\s*(?P<day>3[01]|[12]\d|0?[1-9])")
RELATIVE_WEEKDAY_PATTERN = re.compile(r"(?P<week>\u4eca\u9031|\u6765\u9031|\u518d\u6765\u9031)(?:\u306e)?\s*(?P<weekday>[\u6708\u706b\u6c34\u6728\u91d1\u571f\u65e5])\u66dc(?:\u65e5)?")
WEEKEND_RANGE_PATTERN = re.compile(r"(?P<week>\u3053\u306e|\u4eca\u9031|\u6765\u9031|\u518d\u6765\u9031|\u4eca|\u6765|\u518d\u6765)?(?:\u306e)?\s*(?P<label>\u571f\u65e5|\u9031\u672b)")
WEEK_DEADLINE_PATTERN = re.compile(r"(?P<week>\u4eca\u9031|\u6765\u9031|\u518d\u6765\u9031)(?:\u306e)?\s*\u4e2d")
DATE_RANGE_SEPARATOR = ".."


def resolve_relative_date_hints(text: str, today: date) -> dict[str, str]:
    hints: dict[str, str] = {}
    occupied: list[range] = []

    for match in RELATIVE_DAY_PATTERN.finditer(text):
        phrase = match.group(0)
        label = match.group("label")
        if label in {"\u660e\u65e5", "\u3042\u3057\u305f"}:
            resolved = today + timedelta(days=1)
        elif label in {"\u660e\u5f8c\u65e5", "\u3042\u3055\u3063\u3066"}:
            resolved = today + timedelta(days=2)
        else:
            resolved = today
        hints[phrase] = resolved.isoformat()
        occupied.append(range(match.start(), match.end()))

    for match in RELATIVE_WEEKDAY_PATTERN.finditer(text):
        if overlaps_existing_hint(match.start(), match.end(), occupied):
            continue
        phrase = match.group(0)
        week = match.group("week")
        weekday = match.group("weekday")
        resolved = resolve_weekday(today, week, weekday)
        hints[phrase] = resolved.isoformat()
        occupied.append(range(match.start(), match.end()))

    for match in WEEKEND_RANGE_PATTERN.finditer(text):
        if overlaps_existing_hint(match.start(), match.end(), occupied):
            continue
        phrase = match.group(0)
        week = match.group("week") or "\u3053\u306e"
        start_date, end_date = resolve_weekend_range(today, week)
        hints[phrase] = f"{start_date.isoformat()}{DATE_RANGE_SEPARATOR}{end_date.isoformat()}"
        occupied.append(range(match.start(), match.end()))

    for match in WEEK_DEADLINE_PATTERN.finditer(text):
        if overlaps_existing_hint(match.start(), match.end(), occupied):
            continue
        phrase = match.group(0)
        week = match.group("week")
        _, end_date = resolve_weekend_range(today, week)
        hints[phrase] = end_date.isoformat()

    return hints

def resolve_weekday(today: date, week: str, weekday: str) -> date:
    week_start = today - timedelta(days=today.weekday())
    return week_start + timedelta(days=(WEEK_OFFSET[week] * 7) + WEEKDAY_INDEX[weekday])


def resolve_weekend_range(today: date, week: str) -> tuple[date, date]:
    week_start = today - timedelta(days=today.weekday())
    saturday = week_start + timedelta(days=(WEEK_OFFSET[week] * 7) + WEEKDAY_INDEX["\u571f"])
    sunday = week_start + timedelta(days=(WEEK_OFFSET[week] * 7) + WEEKDAY_INDEX["\u65e5"])
    return saturday, sunday


def overlaps_existing_hint(start: int, end: int, occupied: list[range]) -> bool:
    return any(start < item.stop and end > item.start for item in occupied)


def format_date_hints(hints: dict[str, str]) -> str:
    if not hints:
        return "none"
    return ", ".join(f"{phrase}={resolved}" for phrase, resolved in hints.items())


def apply_date_hints(parsed: ParsedResult, hints: dict[str, str]) -> ParsedResult:
    if parsed.type != "task" or not hints:
        return parsed
    resolved_dates = list(hints.values())
    if len(resolved_dates) == 1:
        resolved = resolved_dates[0]
        if DATE_RANGE_SEPARATOR in resolved:
            parsed.start_date, parsed.end_date = resolved.split(DATE_RANGE_SEPARATOR, 1)
            parsed.due_date = ""
        else:
            parsed.due_date = resolved
            parsed.start_date = ""
            parsed.end_date = ""
    return parsed


def require_ollama_response(prompt: str, timeout: int, json_format: bool = False) -> str:
    response = generate_with_ollama(prompt, timeout=timeout, json_format=json_format)
    if not response:
        raise HTTPException(status_code=503, detail="LLM is required but not ready")
    return response


def generate_with_ollama(prompt: str, timeout: int, json_format: bool = False) -> str:
    base_url, models, _ = find_ollama()
    model = resolve_llm_model(models)
    if not base_url or model not in models:
        return ""
    body: dict[str, Any] = {"model": model, "prompt": prompt, "stream": False}
    if json_format:
        body["format"] = "json"
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(f"{base_url}/api/generate", data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return ""
    return str(data.get("response", "")).strip()


def find_ollama() -> tuple[str, list[str], str]:
    errors = []
    for base_url in ollama_url_candidates():
        request = urllib.request.Request(f"{base_url}/api/tags", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            errors.append(f"{base_url}: {exc}")
            continue
        models = sorted(str(item.get("name", "")) for item in data.get("models", []) if item.get("name"))
        return base_url, models, ""
    return "", [], "; ".join(errors)


def ollama_url_candidates() -> list[str]:
    return [OLLAMA_URL] if OLLAMA_URL else DEFAULT_OLLAMA_URLS


def inspect_ollama_url(base_url: str) -> tuple[bool, list[str], str]:
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base_url}/api/tags", method="GET"), timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return False, [], str(exc)
    models = sorted(str(item.get("name", "")) for item in data.get("models", []) if item.get("name"))
    return True, models, ""


def resolve_llm_model(models: list[str]) -> str:
    selected = get_state("selected_llm_model")
    if selected:
        return selected
    if not models:
        return DEFAULT_MODEL
    return ""


def build_llm_setup_response(install: bool, requested_model: str) -> dict[str, Any]:
    active_url, models, error = find_ollama()
    connected = active_url != ""
    selected_model = get_state("selected_llm_model")
    install_attempted = False
    next_steps: list[str] = []

    if requested_model:
        if not connected:
            return setup_payload(active_url, requested_model, selected_model, False, False, False, models, "Ollama is not reachable. Start Ollama before selecting a model.", ["Start Ollama", "Run aicon.exe setup-llm again"])
        if requested_model not in models:
            return setup_payload(active_url, requested_model, selected_model, True, False, False, models, f"Model {requested_model} is not installed.", ["Choose one of available_models", f"Or run: ollama pull {requested_model}"])
        set_state("selected_llm_model", requested_model)
        selected_model = requested_model

    model = resolve_llm_model(models)
    model_available = bool(model and model in models)

    if connected and install and (not models or (model != "" and not model_available)):
        install_attempted = True
        model = model or DEFAULT_MODEL
        ok, pull_error = pull_ollama_model(active_url, model)
        connected, models, error = inspect_ollama_url(active_url)
        if ok and model in models:
            set_state("selected_llm_model", model)
            selected_model = model
        model_available = model in models
        if not ok and pull_error:
            error = pull_error

    if not connected:
        message = "Ollama is not reachable. This app requires Ollama to start."
        next_steps = ["Install Ollama from https://ollama.com/download", "Start Ollama", f"If no model is installed, run aicon.exe setup-llm install to pull {DEFAULT_MODEL}", "Set AICON_OLLAMA_URL if needed"]
        if error:
            next_steps.append(f"Last connection error: {error}")
    elif not models:
        model = DEFAULT_MODEL
        message = f"Ollama is running, but no models are installed. {DEFAULT_MODEL} will be used as the default model."
        next_steps = [f"Run aicon.exe setup-llm install to pull {DEFAULT_MODEL}"]
    elif not selected_model:
        message = "Ollama is running. Select a model before starting the app."
        next_steps = ["Run: aicon.exe setup-llm use <model>"]
    elif not model_available:
        message = f"Selected model {model} is not installed."
        next_steps = ["Run: aicon.exe setup-llm use <model>"]
    elif install_attempted:
        message = f"Ollama is ready. {model} was installed and selected successfully."
    else:
        message = f"Ollama is ready. Using selected model {model}."

    return setup_payload(active_url, model or DEFAULT_MODEL, selected_model, connected, model_available, install_attempted, models, message, next_steps)


def setup_payload(active_url: str, model: str, selected_model: str, connected: bool, model_available: bool, install_attempted: bool, models: list[str], message: str, next_steps: list[str]) -> dict[str, Any]:
    return {
        "configured_url": active_url or (OLLAMA_URL or ", ".join(DEFAULT_OLLAMA_URLS)),
        "model": model,
        "selected_model": selected_model,
        "connected": connected,
        "model_available": model_available,
        "install_attempted": install_attempted,
        "available_models": models,
        "message": message,
        "next_steps": next_steps,
    }


def pull_ollama_model(base_url: str, model: str) -> tuple[bool, str]:
    payload = json.dumps({"name": model, "stream": False}).encode("utf-8")
    request = urllib.request.Request(f"{base_url}/api/pull", data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return False, str(exc)
    status = str(data.get("status", "")).lower()
    if "success" in status or "already" in status:
        return True, ""
    return False, json.dumps(data, ensure_ascii=False)


def parsed_from_dict(data: dict[str, Any], original_input: str, source: str) -> ParsedResult:
    result_type = str(data.get("type") or "").strip()
    if result_type not in {"task", "knowledge"}:
        raise HTTPException(status_code=502, detail="LLM returned invalid type")
    if result_type == "task":
        title = original_input.strip() or str(data.get("title") or data.get("content") or "").strip()
        if not title:
            raise HTTPException(status_code=502, detail="LLM returned task without title")
        target = normalize_target(str(data.get("target") or ""), original_input)
        return ParsedResult(type="task", target=target, title=title, due_date=normalize_due_date(str(data.get("due_date") or "")), due_time=normalize_due_time(str(data.get("due_time") or ""), original_input), start_date=normalize_due_date(str(data.get("start_date") or "")), end_date=normalize_due_date(str(data.get("end_date") or "")), raw=original_input, entities={"source": source})
    content = str(data.get("content") or data.get("title") or "").strip()
    if not content:
        raise HTTPException(status_code=502, detail="LLM returned knowledge without content")
    return ParsedResult(type="knowledge", content=content, raw=original_input, entities={"source": source})


def normalize_target(value: str, original_input: str) -> str:
    value = value.strip()
    people = extract_person_mentions(value) or extract_person_mentions(original_input)
    if people:
        return " ".join(people)
    return value


def extract_person_mentions(text: str) -> list[str]:
    people: list[str] = []
    for token in re.split(r"[\s\u3000\u3001,\u3002]+", text):
        for match in re.finditer(r"[\w\u4e00-\u9fa5\u3041-\u3093\u30a1-\u30f6]+?\u3055\u3093", token):
            person = re.split(r"[\u3067\u306b\u3078\u3068\u306f\u3092\u304c]+", match.group(0))[-1]
            if person and person not in people:
                people.append(person)
    return people


def normalize_due_date(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", value):
        return value
    return ""


def normalize_due_time(value: str, original_input: str = "") -> str:
    source = value.strip() or original_input
    if not source:
        return ""
    exact = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", source.strip())
    if exact:
        return f"{int(exact.group(1)):02d}:{exact.group(2)}"
    match = re.search(r"(?<!\d)([01]?\d|2[0-3])\s*(?::|\uff1a|\u6642)\s*(?:(\d{2})|\u534a)?", source)
    if not match:
        return ""
    hour = int(match.group(1))
    minute = match.group(2) or ("30" if "\u534a" in match.group(0) else "00")
    if not re.fullmatch(r"[0-5]\d", minute):
        return ""
    return f"{hour:02d}:{minute}"


def build_db_context(question: str) -> dict[str, Any]:
    tokens = extract_search_tokens(question)
    today = date.today()
    with connect() as conn:
        raw_tasks = [dict(row) for row in conn.execute("SELECT * FROM tasks WHERE status != 'done' ORDER BY COALESCE(due_date, end_date, start_date, '9999-12-31'), created_at DESC LIMIT 50").fetchall()]
        knowledge = [dict(row) for row in conn.execute("SELECT * FROM knowledge ORDER BY created_at DESC LIMIT 30").fetchall()]
    analyzed_tasks = analyze_tasks(raw_tasks, today=today)
    overdue_query = is_overdue_query(question)
    time_scope = detect_query_time_scope(question, today)
    if overdue_query:
        tasks = filter_overdue_tasks_for_ask(analyzed_tasks)
        knowledge = []
    else:
        tasks = filter_tasks_for_ask(analyzed_tasks)
        tasks = filter_tasks_by_time_scope(tasks, time_scope)
    if not overdue_query and tokens:
        filtered_tasks = [task for task in tasks if any(token in f"{task.get('title', '')} {task.get('target', '')}" for token in tokens)]
        filtered_knowledge = [item for item in knowledge if any(token in item.get("content", "") for token in tokens)]
        if filtered_tasks or filtered_knowledge:
            tasks = filtered_tasks
            knowledge = filtered_knowledge
    summary = summarize_task_analysis(tasks)
    completion_summary = summarize_completion_analysis(tasks)
    lines = [
        "Task analysis:",
        f"- today: {today.isoformat()}",
        f"- query_time_scope: {time_scope['scope']}",
        f"- query_time_label_ja: {time_scope['label_ja']}",
        f"- query_time_start: {time_scope['start'] or '-'}",
        f"- query_time_end: {time_scope['end'] or '-'}",
        f"- query_time_mode: {time_scope['mode']}",
        "- ask_visibility: normal ask omits overdue and past-ended tasks; overdue ask includes only overdue and past-ended tasks",
        "- response_rule: when listing tasks, include each task's due date or date range and priority_score",
        "- response_rule: for date-range tasks, treat end_date/completion_date as the planned completion date",
        "- response_rule: completion_status=due_tomorrow tasks answer questions about tomorrow planned completion",
        "- response_rule: due_tomorrow tasks may appear in today's planning, but rank below due_today tasks",
        "- response_rule: answer opening must match query_time_label_ja; do not say today when query_time_scope is next_week, week_after_next, or this_week",
        "- response_rule: if query_time_mode=until, answer about tasks from today through query_time_end",
        "- response_rule: if query_time_mode=exact_date, answer only about tasks on that specific date",
        "- response_rule: if query_time_start/end are set, only tasks within that range are included below",
    ]
    if overdue_query:
        lines += [
            "- query_intent: overdue_task_check",
            "- response_rule: list only tasks shown in Prioritized tasks as overdue/past-ended tasks",
            "- response_rule: if Prioritized tasks is none, answer that there are no overdue tasks",
            "- response_rule: do not list active or future tasks as overdue substitutes",
        ]
    lines += [
        f"- due_bucket_counts: {summary}",
        f"- completion_status_counts: {completion_summary}",
        "Prioritized tasks:",
    ]
    lines += [format_task_context_line(task) for task in tasks[:20]] or ["- none"]
    lines.append("Knowledge:")
    lines += [f"- {item.get('content')} / type:{item.get('type')}" for item in knowledge[:20]] or ["- none"]
    return {"text": "\n".join(lines), "tasks": tasks, "knowledge": knowledge}


def detect_query_time_scope(text: str, today: date | None = None) -> dict[str, str]:
    today = today or date.today()
    normalized = text.strip().lower()

    absolute_date_scope = detect_absolute_date_query_scope(normalized, today)
    if absolute_date_scope["scope"] != "unspecified":
        return absolute_date_scope

    broad_date_scope = detect_broad_date_query_scope(normalized, today)
    if broad_date_scope["scope"] != "unspecified":
        return broad_date_scope

    month_scope = detect_month_query_scope(normalized, today)
    if month_scope["scope"] != "unspecified":
        return month_scope

    weekday_scope = detect_weekday_query_scope(normalized, today)
    if weekday_scope["scope"] != "unspecified":
        return weekday_scope

    relative_day_scope = detect_relative_day_query_scope(normalized, today)
    if relative_day_scope["scope"] != "unspecified":
        return relative_day_scope

    week_start = today - timedelta(days=today.weekday())
    if "\u518d\u6765\u9031" in normalized:
        start_date = week_start + timedelta(days=14)
        end_date = start_date + timedelta(days=6)
        return query_time_scope("week_after_next", "\u518d\u6765\u9031", start_date, end_date, "exact_range")
    if "\u6765\u9031" in normalized:
        start_date = week_start + timedelta(days=7)
        end_date = start_date + timedelta(days=6)
        return query_time_scope("next_week", "\u6765\u9031", start_date, end_date, "exact_range")
    if "\u4eca\u9031" in normalized:
        start_date = week_start
        end_date = start_date + timedelta(days=6)
        return query_time_scope("this_week", "\u4eca\u9031", start_date, end_date, "exact_range")
    if has_non_whitelisted_time_expression(normalized):
        return query_time_scope("unrecognized_date_query", "\u672a\u5bfe\u5fdc\u306e\u671f\u9593\u8868\u73fe", None, None, "unrecognized_date_query")
    return query_time_scope("unspecified", "\u8cea\u554f\u306e\u5bfe\u8c61\u671f\u9593", None, None, "unspecified")


def detect_absolute_date_query_scope(text: str, today: date) -> dict[str, str]:
    match = ABSOLUTE_MONTH_DAY_PATTERN.search(text)
    if not match:
        return query_time_scope("unspecified", "", None, None, "unspecified")
    month = int(match.group("month"))
    day = int(match.group("day"))
    try:
        target = date(today.year, month, day)
    except ValueError:
        return query_time_scope("unspecified", "", None, None, "unspecified")
    if target < today:
        try:
            target = date(today.year + 1, month, day)
        except ValueError:
            return query_time_scope("unspecified", "", None, None, "unspecified")
    label = f"{month}/{day}"
    if is_open_ended_query_after(text, match.end()):
        return query_time_scope("wide_future_range", label + "\u4ee5\u964d", target, None, "wide_range")
    if is_until_query_after(text, match.end()):
        return query_time_scope("until_date", label + "\u307e\u3067", today, target, "until")
    return query_time_scope("specific_date", label, target, target, "exact_date")


def detect_month_query_scope(text: str, today: date) -> dict[str, str]:
    if "\u518d\u6765\u6708" in text:
        start = add_months(date(today.year, today.month, 1), 2)
        return query_time_scope("month_after_next", "\u518d\u6765\u6708", start, last_day_of_month(start), "exact_range")
    if "\u6765\u6708" in text:
        start = add_months(date(today.year, today.month, 1), 1)
        return query_time_scope("next_month", "\u6765\u6708", start, last_day_of_month(start), "exact_range")
    if "\u4eca\u6708" in text:
        start = date(today.year, today.month, 1)
        return query_time_scope("this_month", "\u4eca\u6708", start, last_day_of_month(start), "exact_range")
    return query_time_scope("unspecified", "", None, None, "unspecified")


def detect_broad_date_query_scope(text: str, today: date) -> dict[str, str]:
    open_ended_terms = [
        "\u4eca\u65e5", "\u672c\u65e5", "\u660e\u65e5", "\u3042\u3057\u305f", "\u6765\u9031", "\u518d\u6765\u9031",
        "\u4eca\u6708", "\u6765\u6708", "\u518d\u6765\u6708", "\u4eca\u5e74", "\u6765\u5e74", "\u518d\u6765\u5e74",
    ]
    if ("\u4ee5\u964d" in text or "\u304b\u3089\u5148" in text or "\u3088\u308a\u5f8c" in text) and any(term in text for term in open_ended_terms):
        return query_time_scope("wide_future_range", "\u958b\u3044\u305f\u671f\u9593\u8868\u73fe", today, None, "wide_range")
    if "\u518d\u6765\u5e74" in text:
        return query_time_scope("year_after_next", "\u518d\u6765\u5e74", date(today.year + 2, 1, 1), date(today.year + 2, 12, 31), "exact_range")
    if "\u6765\u5e74" in text:
        return query_time_scope("next_year", "\u6765\u5e74", date(today.year + 1, 1, 1), date(today.year + 1, 12, 31), "exact_range")
    if "\u4eca\u5e74" in text:
        return query_time_scope("this_year", "\u4eca\u5e74", date(today.year, 1, 1), date(today.year, 12, 31), "exact_range")
    return query_time_scope("unspecified", "", None, None, "unspecified")


def add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, 1)


def last_day_of_month(value: date) -> date:
    return add_months(value, 1) - timedelta(days=1)


def detect_weekday_query_scope(text: str, today: date) -> dict[str, str]:
    match = RELATIVE_WEEKDAY_PATTERN.search(text)
    if not match:
        return query_time_scope("unspecified", "", None, None, "unspecified")
    target = resolve_weekday(today, match.group("week"), match.group("weekday"))
    label = match.group(0)
    if is_until_query_after(text, match.end()):
        return query_time_scope("until_date", label + "\u307e\u3067", today, target, "until")
    return query_time_scope("specific_date", label, target, target, "exact_date")


def detect_relative_day_query_scope(text: str, today: date) -> dict[str, str]:
    match = RELATIVE_DAY_PATTERN.search(text)
    if not match:
        return query_time_scope("unspecified", "", None, None, "unspecified")
    label = match.group("label")
    if label in {"\u660e\u65e5", "\u3042\u3057\u305f"}:
        target = today + timedelta(days=1)
    elif label in {"\u660e\u5f8c\u65e5", "\u3042\u3055\u3063\u3066"}:
        target = today + timedelta(days=2)
    else:
        target = today
    if is_until_query_after(text, match.end()):
        return query_time_scope("until_date", label + "\u307e\u3067", today, target, "until")
    scope = "today" if target == today else "specific_date"
    return query_time_scope(scope, label, target, target, "exact_date")


def has_non_whitelisted_time_expression(text: str) -> bool:
    if re.search(r"[0-9]+\s*(?:\u5e74\u76ee|\u5e74|\u30f6\u6708|\u30f5\u6708|\u304b\u6708|\u30ab\u6708|\u6708|\u9031\u9593|\u9031)\s*(?:\u524d|\u5f8c|\u76ee)?", text):
        return True
    non_whitelisted_markers = [
        "\u6628\u65e5", "\u304d\u306e\u3046", "\u4e00\u6628\u65e5", "\u304a\u3068\u3068\u3044",
        "\u5148\u9031", "\u5148\u3005\u9031", "\u5148\u6708", "\u5148\u3005\u6708",
        "\u6628\u5e74", "\u53bb\u5e74", "\u4e00\u6628\u5e74", "\u304a\u3068\u3068\u3057",
        "\u5e74\u5ea6", "\u5e74\u5185", "\u56db\u534a\u671f", "\u4e0a\u671f", "\u4e0b\u671f", "\u534a\u671f",
    ]
    return any(marker in text for marker in non_whitelisted_markers)


def is_until_query_after(text: str, position: int) -> bool:
    return "\u307e\u3067" in text[position : position + 6]


def is_open_ended_query_after(text: str, position: int) -> bool:
    tail = text[position : position + 8]
    return "\u4ee5\u964d" in tail or "\u304b\u3089\u5148" in tail or "\u3088\u308a\u5f8c" in tail


def query_time_scope(scope: str, label_ja: str, start: date | None, end: date | None, mode: str) -> dict[str, str]:
    if start and end and end < start:
        start, end = end, start
    return {
        "scope": scope,
        "label_ja": label_ja,
        "start": start.isoformat() if start else "",
        "end": end.isoformat() if end else "",
        "mode": mode,
    }


def ask_supported_from(today: date) -> date:
    return today


def overdue_supported_since(today: date) -> date:
    return today - timedelta(days=7)


def validate_parsed_for_persist(parsed: ParsedResult, today: date | None = None) -> None:
    if parsed.type != "task":
        return
    today = today or date.today()
    dates = parsed_task_dates(parsed)
    if not dates:
        return
    start = min(dates)
    end = max(dates)
    supported_until = ask_supported_until(today)
    if start < ask_supported_from(today) or end > supported_until:
        raise HTTPException(
            status_code=422,
            detail=("\u30bf\u30b9\u30af\u306e\u65e5\u4ed8\u306f\u672c\u65e5\u304b\u3089\u518d\u6765\u9031\u672b\uff08" + supported_until.isoformat() + "\uff09\u307e\u3067\u306e\u7bc4\u56f2\u3067\u6307\u5b9a\u3057\u3066\u304f\u3060\u3055\u3044\u3002\u904e\u53bb\u65e5\u3084\u305d\u308c\u3088\u308a\u5148\u306e\u65e5\u4ed8\u306f\u767b\u9332\u3067\u304d\u307e\u305b\u3093\u3002"),
        )


def parsed_task_dates(parsed: ParsedResult) -> list[date]:
    dates = []
    for value in [parsed.due_date, parsed.start_date, parsed.end_date]:
        parsed_date = parse_iso_date(value)
        if parsed_date is not None:
            dates.append(parsed_date)
    return dates


def ask_supported_until(today: date) -> date:
    week_start = today - timedelta(days=today.weekday())
    return week_start + timedelta(days=20)


def is_query_time_scope_out_of_range(time_scope: dict[str, str], today: date) -> bool:
    if time_scope.get("scope") in {"unspecified", "overdue"}:
        return False
    if time_scope.get("mode") in {"wide_range", "unrecognized_date_query"}:
        return True
    start = parse_iso_date(time_scope.get("start", ""))
    end = parse_iso_date(time_scope.get("end", ""))
    if start is None or end is None:
        return True
    supported_until = ask_supported_until(today)
    if end < ask_supported_from(today):
        return True
    return start > supported_until or end > supported_until


def filter_tasks_by_time_scope(tasks: list[dict[str, Any]], time_scope: dict[str, str]) -> list[dict[str, Any]]:
    start = parse_iso_date(time_scope.get("start", ""))
    end = parse_iso_date(time_scope.get("end", ""))
    if start is None or end is None:
        return tasks
    return [task for task in tasks if task_intersects_date_range(task, start, end)]


def task_intersects_date_range(task: dict[str, Any], start: date, end: date) -> bool:
    task_start, task_end = task_date_window(task)
    if task_start is None or task_end is None:
        return False
    return task_start <= end and task_end >= start


def task_date_window(task: dict[str, Any]) -> tuple[date | None, date | None]:
    start_date = parse_iso_date(str(task.get("start_date") or ""))
    end_date = parse_iso_date(str(task.get("end_date") or ""))
    due_date = parse_iso_date(str(task.get("due_date") or ""))
    completion_date = parse_iso_date(str(task.get("completion_date") or ""))
    if start_date and end_date:
        if end_date < start_date:
            start_date, end_date = end_date, start_date
        return start_date, end_date
    single = due_date or completion_date or end_date or start_date
    if single:
        return single, single
    return None, None


def parse_iso_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def is_overdue_query(text: str) -> bool:
    normalized = text.strip().lower()
    overdue_terms = [
        "\u671f\u9650\u5207\u308c",
        "\u671f\u9650\u904e\u304e",
        "\u671f\u9650\u3092\u904e\u304e",
        "\u671f\u9650\u304c\u904e\u304e",
        "\u7de0\u3081\u5207\u308a\u904e\u304e",
        "\u7de0\u5207\u904e\u304e",
        "\u7de0\u3081\u5207\u308a\u3092\u904e\u304e",
        "\u7de0\u5207\u3092\u904e\u304e",
        "\u7de0\u3081\u5207\u308a\u304c\u904e\u304e",
        "\u7de0\u5207\u304c\u904e\u304e",
        "\u904e\u304e\u305f\u30bf\u30b9\u30af",
        "overdue",
        "past due",
    ]
    return any(term in normalized for term in overdue_terms)

def filter_tasks_for_ask(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    today = date.today()
    return [task for task in tasks if is_task_visible_in_ask(task) and is_task_in_active_ask_window(task, today)]


def filter_overdue_tasks_for_ask(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    today = date.today()
    return [task for task in tasks if is_task_overdue_for_ask(task) and is_task_in_overdue_ask_window(task, today)]


def is_task_in_active_ask_window(task: dict[str, Any], today: date) -> bool:
    start, end = task_date_window(task)
    if start is None or end is None:
        return False
    supported_until = ask_supported_until(today)
    return end >= ask_supported_from(today) and start <= supported_until and end <= supported_until


def is_task_in_overdue_ask_window(task: dict[str, Any], today: date) -> bool:
    start, end = task_date_window(task)
    if start is None or end is None:
        return False
    return overdue_supported_since(today) <= end < today


def is_task_overdue_for_ask(task: dict[str, Any]) -> bool:
    if str(task.get("status") or "").lower().strip() == "done":
        return False
    if str(task.get("deadline_status") or "") == "overdue":
        return True
    if str(task.get("due_bucket") or "") == "overdue":
        return True
    if str(task.get("work_status") or "") == "past_range":
        return True
    if str(task.get("completion_status") or "") == "overdue":
        return True
    return False


def is_task_visible_in_ask(task: dict[str, Any]) -> bool:
    if str(task.get("status") or "").lower().strip() == "done":
        return False
    if str(task.get("deadline_status") or "") == "overdue":
        return False
    if str(task.get("due_bucket") or "") == "overdue":
        return False
    if str(task.get("work_status") or "") == "past_range":
        return False
    return True


def summarize_task_analysis(tasks: list[dict[str, Any]]) -> str:
    buckets = ["due_today", "range_ends_today", "due_tomorrow", "in_progress_range", "starts_today", "due_soon", "range_starts_soon", "due_this_week", "range_this_week", "future", "no_due"]
    counts = {bucket: 0 for bucket in buckets}
    for task in tasks:
        bucket = str(task.get("due_bucket") or "no_due")
        counts[bucket] = counts.get(bucket, 0) + 1
    return ", ".join(f"{bucket}={counts[bucket]}" for bucket in buckets)


def summarize_completion_analysis(tasks: list[dict[str, Any]]) -> str:
    buckets = ["due_today", "due_tomorrow", "due_soon", "due_this_week", "future", "overdue", "no_due"]
    counts = {bucket: 0 for bucket in buckets}
    for task in tasks:
        bucket = str(task.get("completion_status") or "no_due")
        counts[bucket] = counts.get(bucket, 0) + 1
    return ", ".join(f"{bucket}={counts[bucket]}" for bucket in buckets)


def format_task_context_line(task: dict[str, Any]) -> str:
    target = task.get("target") or "-"
    due = task.get("due_date") or "-"
    due_time = task.get("due_time") or "-"
    completion = task.get("completion_date") or "-"
    days = task.get("days_until_due")
    days_text = "-" if days is None else str(days)
    completion_days = task.get("days_until_completion")
    completion_days_text = "-" if completion_days is None else str(completion_days)
    return (
        f"- priority:{task.get('priority_score')} / bucket:{task.get('due_bucket')} / "
        f"deadline_status:{task.get('deadline_status')} / completion_status:{task.get('completion_status')} / "
        f"completion_date:{completion} / days_until_completion:{completion_days_text} / "
        f"work_status:{task.get('work_status')} / scope:{task.get('date_scope')} / days_until_due:{days_text} / "
        f"days_until_start:{task.get('days_until_start') if task.get('days_until_start') is not None else '-'} / "
        f"days_until_end:{task.get('days_until_end') if task.get('days_until_end') is not None else '-'} / "
        f"{task.get('title')} / target:{target} / due:{due} / due_time:{due_time} / "
        f"start:{task.get('start_date') or '-'} / end:{task.get('end_date') or '-'} / "
        f"status:{task.get('status')} / reason:{task.get('priority_reason')} / "
        f"date_meaning:{task.get('date_meaning')}"
    )


def extract_search_tokens(text: str) -> list[str]:
    tokens = []
    tokens.extend(person for person in re.findall(r"(?P<person>[\w\u4e00-\u9fa5\u3041-\u3093\u30a1-\u30f6]+?)\u3055\u3093", text) if person)
    for token in re.findall(r"[A-Za-z0-9\u4e00-\u9fa5\u3041-\u3093\u30a1-\u30f6]{2,}", text):
        token = token.removesuffix("\u95a2\u9023").removesuffix("\u30bf\u30b9\u30af").removesuffix("\u3042\u308b")
        if token and token not in {"\u4eca\u65e5", "\u672c\u65e5", "\u4e88\u5b9a", "\u30bf\u30b9\u30af", "\u30ca\u30ec\u30c3\u30b8", "\u306b\u3064\u3044\u3066", "\u3042\u308a\u307e\u3059", "\u304f\u3060\u3055\u3044", "\u95a2\u9023"}:
            tokens.append(token)
    deduped = []
    for token in tokens:
        if token not in deduped:
            deduped.append(token)
    return deduped[:6]


def persist_parsed(parsed: ParsedResult) -> str:
    validate_parsed_for_persist(parsed)
    item_id = new_id(parsed.type)
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    with connect() as conn:
        if parsed.type == "task":
            conn.execute("INSERT INTO tasks (id, title, target, due_date, due_time, start_date, end_date, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (item_id, parsed.title, parsed.target, parsed.due_date, parsed.due_time, parsed.start_date, parsed.end_date, "open", now))
        else:
            conn.execute("INSERT INTO knowledge (id, content, type, created_at) VALUES (?, ?, ?, ?)", (item_id, parsed.content, parsed.type, now))
    return item_id


def delete_history_target(row: sqlite3.Row) -> dict[str, str]:
    predicted = json.loads(row["predicted_entities"] or "{}")
    corrected = json.loads(row["corrected_entities"] or "{}")
    parsed = corrected or predicted
    item_type = str(parsed.get("type") or row["corrected_intent"] or row["predicted_intent"] or "")
    if item_type not in {"task", "knowledge"}:
        raise HTTPException(status_code=422, detail="history item cannot be deleted")

    item_id = str(parsed.get("id") or "")
    with connect() as conn:
        if not item_id:
            return {}
        if item_type == "task":
            target = conn.execute("SELECT id, title FROM tasks WHERE id = ?", (item_id,)).fetchone()
            if target is None:
                return {}
            conn.execute("DELETE FROM tasks WHERE id = ?", (target["id"],))
            conn.execute("DELETE FROM learning_logs WHERE id = ?", (row["id"],))
            return {"id": target["id"], "type": "task", "summary": f"task: {target['title']}"}

        target = conn.execute("SELECT id, content FROM knowledge WHERE id = ?", (item_id,)).fetchone()
        if target is None:
            return {}
        conn.execute("DELETE FROM knowledge WHERE id = ?", (target["id"],))
        conn.execute("DELETE FROM learning_logs WHERE id = ?", (row["id"],))
        return {"id": target["id"], "type": "knowledge", "summary": f"knowledge: {target['content']}"}

def save_learning_log(input_text: str, predicted_intent: str, corrected_intent: str, predicted_entities: dict[str, Any], corrected_entities: dict[str, Any]) -> str:
    log_id = new_id("log")
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    with connect() as conn:
        conn.execute("""
            INSERT INTO learning_logs
            (id, input, predicted_intent, corrected_intent, predicted_entities, corrected_entities, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (log_id, input_text, predicted_intent, corrected_intent, json.dumps(predicted_entities, ensure_ascii=False), json.dumps(corrected_entities, ensure_ascii=False), now))
    return log_id


def resolve_learning_ref(ref: str) -> str:
    ref = ref.strip()
    if ref == "last":
        resolved = get_state("last_learning_log_id")
        if not resolved:
            raise HTTPException(status_code=404, detail="learning log not found")
        return resolved
    if ref.isdigit():
        index = int(ref)
        if index < 1:
            raise HTTPException(status_code=404, detail="history item not found")
        history = list_history(max(index, 20))
        if index > len(history):
            raise HTTPException(status_code=404, detail="history item not found")
        return str(history[index - 1]["id"])
    return ref


def list_history(limit: int = 10) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 50))
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM learning_logs
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [history_item(index, row) for index, row in enumerate(rows, start=1)]


def history_item(index: int, row: sqlite3.Row) -> dict[str, Any]:
    predicted = json.loads(row["predicted_entities"] or "{}")
    corrected = json.loads(row["corrected_entities"] or "{}")
    parsed = corrected or predicted
    intent = row["corrected_intent"] or row["predicted_intent"] or str(parsed.get("type") or "")
    action = "fixed" if corrected else "added"
    return {
        "index": index,
        "id": row["id"],
        "action": action,
        "input": row["input"] or "",
        "intent": intent,
        "parsed": parsed,
        "summary": summarize_history_item(intent, parsed),
        "created_at": row["created_at"],
    }


def summarize_history_item(intent: str, parsed: dict[str, Any]) -> str:
    item_type = str(parsed.get("type") or intent or "item")
    if item_type == "task":
        title = str(parsed.get("title") or parsed.get("content") or "untitled")
        target = str(parsed.get("target") or "-")
        due = str(parsed.get("due_date") or "-")
        due_time = str(parsed.get("due_time") or "-")
        start = str(parsed.get("start_date") or "-")
        end = str(parsed.get("end_date") or "-")
        if start != "-" or end != "-":
            return f"task: {title} / target:{target} / due:{due} / due_time:{due_time} / start:{start} / end:{end}"
        return f"task: {title} / target:{target} / due:{due} / due_time:{due_time}"
    content = str(parsed.get("content") or parsed.get("title") or "untitled")
    return f"knowledge: {content}"

def set_state(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO app_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def get_state(key: str) -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return "" if row is None else row["value"]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("AICON_AI_PORT", "8000")))









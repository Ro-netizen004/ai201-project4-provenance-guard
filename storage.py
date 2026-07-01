import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DATA_DIR = Path("data")
CONTENT_FILE = DATA_DIR / "contents.json"
AUDIT_FILE = DATA_DIR / "audit_log.json"


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def ensure_data_files() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    if not CONTENT_FILE.exists():
        write_json(CONTENT_FILE, {})
    if not AUDIT_FILE.exists():
        write_json(AUDIT_FILE, [])


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except json.JSONDecodeError:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, sort_keys=True)
    temp_path.replace(path)


def save_content(record: dict[str, Any]) -> None:
    ensure_data_files()
    contents = read_json(CONTENT_FILE, {})
    contents[record["content_id"]] = record
    write_json(CONTENT_FILE, contents)


def get_content(content_id: str) -> dict[str, Any] | None:
    ensure_data_files()
    contents = read_json(CONTENT_FILE, {})
    return contents.get(content_id)


def update_content(content_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
    ensure_data_files()
    contents = read_json(CONTENT_FILE, {})
    record = contents.get(content_id)
    if record is None:
        return None
    record.update(updates)
    contents[content_id] = record
    write_json(CONTENT_FILE, contents)
    return record


def append_audit_entry(entry: dict[str, Any]) -> dict[str, Any]:
    ensure_data_files()
    entries = read_json(AUDIT_FILE, [])
    entry_with_timestamp = {
        "timestamp": utc_timestamp(),
        **entry,
    }
    entries.append(entry_with_timestamp)
    write_json(AUDIT_FILE, entries)
    return entry_with_timestamp


def recent_audit_entries(limit: int = 25) -> list[dict[str, Any]]:
    ensure_data_files()
    entries = read_json(AUDIT_FILE, [])
    return entries[-limit:]

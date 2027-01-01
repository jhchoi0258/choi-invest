from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
JOURNAL_PATH = DATA_DIR / "trade_journal.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


def load_journal() -> list[dict[str, Any]]:
    if not JOURNAL_PATH.exists():
        return []
    return json.loads(JOURNAL_PATH.read_text(encoding="utf-8"))


def save_journal(rows: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    JOURNAL_PATH.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


def add_trade(fields: dict[str, str]) -> dict[str, Any]:
    rows = load_journal()
    row = {
        "id": datetime.now().strftime("%Y%m%d%H%M%S"),
        "date": fields.get("date") or datetime.now().strftime("%Y-%m-%d"),
        "market": fields.get("market", ""),
        "exchange": fields.get("exchange", ""),
        "ticker": fields.get("ticker", "").upper(),
        "name": fields.get("name", ""),
        "sector": fields.get("sector", ""),
        "currency": fields.get("currency", ""),
        "side": fields.get("side", ""),
        "strategy": fields.get("strategy", ""),
        "reason": fields.get("reason", ""),
        "entry_price": fields.get("entry_price", ""),
        "quantity": fields.get("quantity", ""),
        "target_price": fields.get("target_price", ""),
        "stop_loss": fields.get("stop_loss", ""),
        "exit_price": fields.get("exit_price", ""),
        "fees": fields.get("fees", ""),
        "result": fields.get("result", ""),
        "emotion": fields.get("emotion", ""),
        "mistake": fields.get("mistake", ""),
        "lesson": fields.get("lesson", ""),
        "plan_followed": fields.get("plan_followed", ""),
        "tags": fields.get("tags", ""),
        "link": fields.get("link", ""),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    rows.append(row)
    save_journal(rows[-1000:])
    return row


def delete_trade(row_id: str) -> None:
    rows = [row for row in load_journal() if row.get("id") != row_id]
    save_journal(rows)

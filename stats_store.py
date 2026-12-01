"""Local daily statistics persistence with atomic JSON writes."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from config import atomic_write_json

logger = logging.getLogger("focus_timer.stats")


@dataclass(frozen=True)
class DailyStats:
    """Aggregated focus metrics for a single calendar day."""

    day: str
    sessions: int = 0
    focus_seconds: int = 0
    skipped_breaks: int = 0
    out_seconds: int = 0

    @property
    def focus_minutes(self) -> int:
        return self.focus_seconds // 60

    @property
    def out_minutes(self) -> int:
        return self.out_seconds // 60


def format_duration_compact(total_seconds: int) -> str:
    """Format seconds into compact human-readable minutes/hours (e.g., 1h 15m or 2m)."""
    total_minutes = max(0, total_seconds // 60)
    hours, minutes = divmod(total_minutes, 60)
    if hours > 0 and minutes > 0:
        return f"{hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h"
    return f"{minutes}m"


class StatsStore:
    """Persists completed sessions, focus time, skipped breaks, and out-of-fullscreen time."""

    def __init__(self, path: Path | str = "stats.json") -> None:
        self.path = Path(path)
        self._data: dict[str, Any] = self._load()

    def _default_data(self) -> dict[str, Any]:
        return {"version": 1, "days": {}, "events": []}

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_data()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("days"), dict):
                raise ValueError("Invalid stats schema")
            if not isinstance(raw.get("events"), list):
                raw["events"] = []
            return raw
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            logger.warning("Failed to parse %s (%s); recovering with fresh stats.", self.path, exc)
            return self._default_data()

    def _save(self) -> None:
        atomic_write_json(self.path, self._data)

    def _ensure_day(self, day_str: str) -> dict[str, int]:
        days = self._data.setdefault("days", {})
        entry = days.get(day_str)
        if not isinstance(entry, dict):
            entry = {
                "sessions": 0,
                "focus_seconds": 0,
                "skipped_breaks": 0,
                "out_seconds": 0,
            }
            days[day_str] = entry
        for key in ("sessions", "focus_seconds", "skipped_breaks", "out_seconds"):
            try:
                entry[key] = max(0, int(entry.get(key, 0)))
            except (TypeError, ValueError):
                entry[key] = 0
        return entry

    def _append_event(self, kind: str, seconds: int = 0, target_date: date | None = None) -> str:
        now = datetime.now()
        day_str = (target_date or now.date()).isoformat()
        events = self._data.setdefault("events", [])
        events.append(
            {
                "timestamp": now.isoformat(timespec="seconds"),
                "date": day_str,
                "kind": kind,
                "seconds": max(0, int(seconds)),
            }
        )
        # Keep event log bounded while preserving daily aggregates forever
        if len(events) > 2000:
            self._data["events"] = events[-2000:]
        return day_str

    def record_completed_session(
        self, focus_seconds: int, target_date: date | None = None
    ) -> None:
        """Record a completed focus block."""
        secs = max(0, int(focus_seconds))
        day_str = self._append_event("session_completed", secs, target_date)
        entry = self._ensure_day(day_str)
        entry["sessions"] += 1
        entry["focus_seconds"] += secs
        self._save()

    def record_skipped_break(self, target_date: date | None = None) -> None:
        """Record a skipped break."""
        day_str = self._append_event("break_skipped", 0, target_date)
        entry = self._ensure_day(day_str)
        entry["skipped_breaks"] += 1
        self._save()

    def record_out_of_fullscreen(
        self, out_seconds: int, target_date: date | None = None
    ) -> None:
        """Record exited-fullscreen duration in seconds."""
        secs = max(0, int(out_seconds))
        if secs <= 0:
            return
        day_str = self._append_event("out_of_fullscreen", secs, target_date)
        entry = self._ensure_day(day_str)
        entry["out_seconds"] += secs
        self._save()

    def get_summary(self, target_date: date | None = None) -> DailyStats:
        """Return aggregated stats for the given date (defaults to today)."""
        day_str = (target_date or date.today()).isoformat()
        raw = self._data.get("days", {}).get(day_str)
        if not isinstance(raw, dict):
            return DailyStats(day=day_str)
        return DailyStats(
            day=day_str,
            sessions=max(0, int(raw.get("sessions", 0))),
            focus_seconds=max(0, int(raw.get("focus_seconds", 0))),
            skipped_breaks=max(0, int(raw.get("skipped_breaks", 0))),
            out_seconds=max(0, int(raw.get("out_seconds", 0))),
        )

    def get_today_summary(self) -> DailyStats:
        """Return aggregated stats for today."""
        return self.get_summary(date.today())

    def format_tray_summary(self, target_date: date | None = None) -> str:
        """Format daily stats for the disabled system tray summary item."""
        s = self.get_summary(target_date)
        unit = "session" if s.sessions == 1 else "sessions"
        focus_str = format_duration_compact(s.focus_seconds)
        out_str = format_duration_compact(s.out_seconds)
        return f"Today: {s.sessions} {unit} \u2022 {focus_str} \u2022 Out: {out_str}"

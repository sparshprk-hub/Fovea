"""Habit analytics: 90-day heatmap aggregation, streaks, ratios, and study receipts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from stats_store import DailyStats, StatsStore, format_duration_compact

__all__ = [
    "DailyStats",
    "HeatmapDay",
    "ReceiptData",
    "StatsStore",
    "build_90_day_heatmap",
    "build_receipt_data",
    "compute_current_streak",
    "compute_focus_out_ratio",
    "format_duration_compact",
    "intensity_level",
]


@dataclass(frozen=True)
class HeatmapDay:
    """Single day cell in the 90-day focus heatmap."""

    day: date
    focus_minutes: int
    sessions: int
    level: int


@dataclass(frozen=True)
class ReceiptData:
    """Summary payload rendered onto the shareable Study Receipt PNG."""

    date_str: str
    total_focus_seconds: int
    completed_sessions: int
    out_seconds: int
    current_streak: int
    ratio_label: str


def intensity_level(focus_minutes: int) -> int:
    """Map daily focused minutes to a 5-step GitHub-style intensity level (0..4)."""
    mins = max(0, int(focus_minutes))
    if mins == 0:
        return 0
    if mins < 25:
        return 1
    if mins < 60:
        return 2
    if mins < 120:
        return 3
    return 4


def build_90_day_heatmap(store: StatsStore, today: date | None = None) -> list[HeatmapDay]:
    """Return 90 chronological HeatmapDay entries ending on `today`."""
    end_day = today or date.today()
    start_day = end_day - timedelta(days=89)
    cells: list[HeatmapDay] = []
    for offset in range(90):
        cur = start_day + timedelta(days=offset)
        summary = store.get_summary(cur)
        mins = summary.focus_minutes
        cells.append(
            HeatmapDay(
                day=cur,
                focus_minutes=mins,
                sessions=summary.sessions,
                level=intensity_level(mins),
            )
        )
    return cells


def compute_current_streak(store: StatsStore, today: date | None = None) -> int:
    """Return consecutive days with focus activity ending today (or yesterday)."""
    cur = today or date.today()
    today_summary = store.get_summary(cur)
    if today_summary.focus_seconds <= 0 and today_summary.sessions <= 0:
        cur = cur - timedelta(days=1)

    streak = 0
    for _ in range(3650):
        summary = store.get_summary(cur)
        if summary.focus_seconds > 0 or summary.sessions > 0:
            streak += 1
            cur = cur - timedelta(days=1)
        else:
            break
    return streak


def compute_focus_out_ratio(
    store: StatsStore, target_date: date | None = None
) -> tuple[float, str]:
    """Compute focus-to-out percentage and display string for `target_date`."""
    summary = store.get_summary(target_date or date.today())
    focus_s = summary.focus_seconds
    out_s = summary.out_seconds
    if focus_s <= 0:
        return 0.0, "0% Focus"
    total = focus_s + out_s
    pct = 100.0 * focus_s / total if total > 0 else 100.0
    return pct, f"{round(pct)}% Focus"


def build_receipt_data(store: StatsStore, target_date: date | None = None) -> ReceiptData:
    """Assemble ReceiptData for the given day (defaults to today)."""
    day = target_date or date.today()
    summary = store.get_summary(day)
    streak = compute_current_streak(store, today=day)
    _, ratio_label = compute_focus_out_ratio(store, target_date=day)
    return ReceiptData(
        date_str=day.strftime("%b %d, %Y"),
        total_focus_seconds=summary.focus_seconds,
        completed_sessions=summary.sessions,
        out_seconds=summary.out_seconds,
        current_streak=streak,
        ratio_label=ratio_label,
    )

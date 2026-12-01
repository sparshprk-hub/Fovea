"""Stats window with 90-day GitHub-style heatmap and one-click Study Receipt PNG."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from stats_manager import (
    HeatmapDay,
    ReceiptData,
    StatsStore,
    build_90_day_heatmap,
    build_receipt_data,
    compute_current_streak,
    compute_focus_out_ratio,
    format_duration_compact,
)
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BREAK,
    ACCENT_FOCUS,
    SURFACE_CARD,
    SURFACE_OBSIDIAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    make_font,
    shared_qss,
)

HEATMAP_COLORS: tuple[str, ...] = (
    "#1E222B",  # level 0 (0m)
    "#283868",  # level 1 (1-24m)
    "#3B54A4",  # level 2 (25-59m)
    "#5373DA",  # level 3 (60-119m)
    "#6B8AFF",  # level 4 (120m+)
)


class HeatmapWidget(QWidget):
    """QPainter 90-day GitHub-style contribution heatmap with cell hover tooltips."""

    def __init__(self, cells: list[HeatmapDay] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._cells: list[HeatmapDay] = cells or []
        self._cell_rects: list[tuple[QRectF, HeatmapDay]] = []
        self.setMinimumSize(460, 126)
        self.setFixedHeight(126)

    def set_cells(self, cells: list[HeatmapDay]) -> None:
        self._cells = list(cells)
        self.update()

    def _compute_layout(self) -> list[tuple[QRectF, HeatmapDay]]:
        if not self._cells:
            return []
        cell_size = 13.0
        gap = 4.0
        step = cell_size + gap
        # Align cells on a 7-row weekday grid (Monday=0..Sunday=6)
        first_offset = self._cells[0].day.weekday()
        total_slots = first_offset + len(self._cells)
        total_cols = (total_slots + 6) // 7
        grid_w = total_cols * step - gap
        start_x = max(8.0, (self.width() - grid_w) / 2.0)
        start_y = 10.0

        rects: list[tuple[QRectF, HeatmapDay]] = []
        for idx, cell in enumerate(self._cells):
            slot = first_offset + idx
            col = slot // 7
            row = slot % 7
            x = start_x + col * step
            y = start_y + row * step
            rects.append((QRectF(x, y, cell_size, cell_size), cell))
        return rects

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        for rect, cell in self._cell_rects:
            if rect.contains(pos):
                unit = "session" if cell.sessions == 1 else "sessions"
                tip = f"{cell.day.strftime('%b %d, %Y')}: {cell.focus_minutes}m ({cell.sessions} {unit})"
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
                return
        QToolTip.hideText()
        super().mouseMoveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._cell_rects = self._compute_layout()

        for rect, cell in self._cell_rects:
            lvl = max(0, min(len(HEATMAP_COLORS) - 1, cell.level))
            painter.setPen(QPen(QColor(255, 255, 255, 16), 0.75))
            painter.setBrush(QColor(HEATMAP_COLORS[lvl]))
            painter.drawRoundedRect(rect, 3.0, 3.0)


def render_study_receipt(receipt: ReceiptData) -> QPixmap:
    """Render a crisp high-DPI dark-mode Study Receipt card via QPainter."""
    logical_w, logical_h = 620, 340
    scale = 2.0
    pixmap = QPixmap(int(logical_w * scale), int(logical_h * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card_rect = QRectF(1.0, 1.0, logical_w - 2.0, logical_h - 2.0)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 20.0, 20.0)

        bg = QLinearGradient(QPointF(0, 0), QPointF(logical_w, logical_h))
        bg.setColorAt(0.0, QColor("#171A22"))
        bg.setColorAt(1.0, QColor("#101218"))
        painter.fillPath(card_path, bg)
        painter.setPen(QPen(QColor(255, 255, 255, 34), 1.2))
        painter.drawPath(card_path)

        # Fovea icon emblem
        painter.setPen(QPen(QColor("#FFFFFF"), 3.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(32.0, 32.0, 20.0, 20.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ACCENT_FOCUS))
        painter.drawEllipse(QRectF(39.0, 39.0, 6.0, 6.0))

        # Brand & date header
        painter.setPen(QColor(TEXT_PRIMARY))
        painter.setFont(make_font(15, QFont.Weight.DemiBold))
        painter.drawText(QRectF(62.0, 28.0, 200.0, 28.0), Qt.AlignmentFlag.AlignVCenter, "FOVEA")

        painter.setPen(QColor(TEXT_MUTED))
        painter.setFont(make_font(12, QFont.Weight.Medium))
        painter.drawText(
            QRectF(300.0, 28.0, 288.0, 28.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"STUDY RECEIPT \u2022 {receipt.date_str.upper()}",
        )

        # Divider
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1.0))
        painter.drawLine(QPointF(32.0, 74.0), QPointF(logical_w - 32.0, 74.0))

        # Hero focus total
        painter.setPen(QColor(TEXT_MUTED))
        painter.setFont(make_font(12, QFont.Weight.Medium))
        painter.drawText(QRectF(32.0, 96.0, 300.0, 20.0), "TOTAL FOCUSED TIME")

        hero_text = format_duration_compact(receipt.total_focus_seconds)
        painter.setPen(QColor(TEXT_PRIMARY))
        painter.setFont(make_font(48, QFont.Weight.Light, tabular=True))
        painter.drawText(QRectF(32.0, 118.0, 400.0, 64.0), Qt.AlignmentFlag.AlignVCenter, hero_text)

        painter.setPen(QColor(ACCENT_BREAK))
        painter.setFont(make_font(13, QFont.Weight.DemiBold))
        painter.drawText(
            QRectF(400.0, 128.0, 188.0, 32.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            receipt.ratio_label,
        )

        # Metric cards row
        metrics = (
            ("COMPLETED CYCLES", str(receipt.completed_sessions), ACCENT_FOCUS),
            ("OUT TIME", format_duration_compact(receipt.out_seconds), ACCENT_AMBER),
            ("CURRENT STREAK", f"{receipt.current_streak}d", ACCENT_BREAK),
        )
        card_w = (logical_w - 64.0 - 24.0) / 3.0
        for idx, (label, val, accent) in enumerate(metrics):
            cx = 32.0 + idx * (card_w + 12.0)
            mrect = QRectF(cx, 204.0, card_w, 82.0)
            mpath = QPainterPath()
            mpath.addRoundedRect(mrect, 12.0, 12.0)
            painter.fillPath(mpath, QColor(SURFACE_CARD))
            painter.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
            painter.drawPath(mpath)

            painter.setPen(QColor(TEXT_MUTED))
            painter.setFont(make_font(10, QFont.Weight.DemiBold))
            painter.drawText(QRectF(cx + 14.0, 216.0, card_w - 28.0, 16.0), label)

            painter.setPen(QColor(accent))
            painter.setFont(make_font(22, QFont.Weight.DemiBold, tabular=True))
            painter.drawText(QRectF(cx + 14.0, 238.0, card_w - 28.0, 34.0), val)

        # Footer
        painter.setPen(QColor(TEXT_MUTED))
        painter.setFont(make_font(11, QFont.Weight.Normal))
        painter.drawText(
            QRectF(32.0, 300.0, logical_w - 64.0, 24.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            "One window in razor-sharp focus, everything else out of sight.",
        )
    finally:
        painter.end()

    return pixmap


class _SummaryCard(QFrame):
    """Dark summary metric card for Today's Focus, Streak, and Focus Ratio."""

    def __init__(self, title: str, value: str, accent: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(
            f"QFrame {{ background-color: {SURFACE_CARD}; border: 1px solid rgba(255,255,255,0.08);"
            "border-radius: 12px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(6)

        title_lbl = QLabel(title, self)
        title_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        title_lbl.setFont(make_font(11, QFont.Weight.DemiBold))

        self.value_lbl = QLabel(value, self)
        self.value_lbl.setStyleSheet(f"color: {accent}; border: none;")
        self.value_lbl.setFont(make_font(22, QFont.Weight.DemiBold, tabular=True))

        layout.addWidget(title_lbl)
        layout.addWidget(self.value_lbl)


class StatsWindow(QDialog):
    """Dark-mode Stats & Study Receipt dialog backed by StatsStore."""

    receipt_copied = Signal()

    def __init__(
        self,
        stats_store: StatsStore,
        today: date | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.stats_store = stats_store
        self._today = today or date.today()
        self.setWindowTitle("Fovea — Stats & Receipt")
        self.setMinimumWidth(560)
        self.setStyleSheet(shared_qss())
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Focus Analytics", self)
        title.setFont(make_font(18, QFont.Weight.DemiBold))
        header.addWidget(title)
        header.addStretch(1)
        root.addLayout(header)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        self.card_today = _SummaryCard("TODAY'S FOCUS", "0m", ACCENT_FOCUS, self)
        self.card_streak = _SummaryCard("CURRENT STREAK", "0d", ACCENT_BREAK, self)
        self.card_ratio = _SummaryCard("FOCUS-TO-OUT RATIO", "0% Focus", ACCENT_AMBER, self)
        cards_row.addWidget(self.card_today)
        cards_row.addWidget(self.card_streak)
        cards_row.addWidget(self.card_ratio)
        root.addLayout(cards_row)

        heatmap_card = QFrame(self)
        heatmap_card.setStyleSheet(
            f"QFrame {{ background-color: {SURFACE_CARD}; border: 1px solid rgba(255,255,255,0.08);"
            "border-radius: 12px; }}"
        )
        hm_layout = QVBoxLayout(heatmap_card)
        hm_layout.setContentsMargins(16, 14, 16, 12)
        hm_layout.setSpacing(8)

        hm_title = QLabel("90-DAY ACTIVITY", heatmap_card)
        hm_title.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        hm_title.setFont(make_font(11, QFont.Weight.DemiBold))
        hm_layout.addWidget(hm_title)

        self.heatmap = HeatmapWidget(parent=heatmap_card)
        hm_layout.addWidget(self.heatmap)
        root.addWidget(heatmap_card)

        footer = QHBoxLayout()
        self.toast_label = QLabel("", self)
        self.toast_label.setStyleSheet(f"color: {ACCENT_BREAK}; font-size: 12px;")
        footer.addWidget(self.toast_label)
        footer.addStretch(1)

        self.copy_btn = QPushButton("Copy Study Receipt", self)
        self.copy_btn.setObjectName("PrimaryButton")
        self.copy_btn.clicked.connect(self.copy_study_receipt)

        self.close_btn = QPushButton("Close", self)
        self.close_btn.clicked.connect(self.accept)

        footer.addWidget(self.copy_btn)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

    def refresh(self) -> None:
        """Reload metrics and 90-day heatmap from StatsStore."""
        summary = self.stats_store.get_summary(self._today)
        streak = compute_current_streak(self.stats_store, today=self._today)
        _, ratio_label = compute_focus_out_ratio(self.stats_store, target_date=self._today)
        cells = build_90_day_heatmap(self.stats_store, today=self._today)

        self.card_today.value_lbl.setText(format_duration_compact(summary.focus_seconds))
        self.card_streak.value_lbl.setText(f"{streak}d")
        self.card_ratio.value_lbl.setText(ratio_label)
        self.heatmap.set_cells(cells)

    def build_receipt_pixmap(self) -> QPixmap:
        """Render the current Study Receipt QPixmap."""
        return render_study_receipt(build_receipt_data(self.stats_store, target_date=self._today))

    def copy_study_receipt(self) -> QPixmap:
        """Copy the Study Receipt PNG card to the system clipboard."""
        pixmap = self.build_receipt_pixmap()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setPixmap(pixmap)
        self.toast_label.setText("Study Receipt copied to clipboard!")
        QTimer.singleShot(2500, lambda: self.toast_label.setText(""))
        self.receipt_copied.emit()
        return pixmap

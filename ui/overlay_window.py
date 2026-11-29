import sys
import ctypes
from PyQt5.QtWidgets import QWidget, QApplication
from PyQt5.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QLinearGradient, QBrush, QPen, QFont, QPolygonF


class DesktopOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        # Configurable settings
        self.max_opacity = 0.65       # Max dimming opacity (0.0 - 1.0)
        self.dimming_color_hex = "#0f172a"  # Dark navy vignette
        self.show_hud_pill = True

        # Current animation state
        self.current_opacity = 0.0
        self.target_opacity = 0.0
        self.risk_category = "Aman"
        self.risk_score = 0.0

        # Setup frameless transparent always-on-top window
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool |
            Qt.WindowTransparentForInput
        )

        # Fill primary monitor screen
        screen = QApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.geometry())

        # Setup Windows Click-Through
        self._enable_click_through()

        # Animation timer (runs on-demand only during fade transitions to avoid idle CPU)
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._step_fade)

    def _enable_click_through(self):
        """Enforces true click-through & no-activate on Windows so game input is never intercepted."""
        if sys.platform.startswith("win"):
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                GWL_EXSTYLE = -20
                WS_EX_TRANSPARENT = 0x00000020
                WS_EX_LAYERED = 0x00080000
                WS_EX_NOACTIVATE = 0x08000000

                style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(
                    hwnd, GWL_EXSTYLE,
                    style | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE
                )
            except Exception as e:
                print(f"[Overlay] Click-through warning: {e}")

    def update_risk(self, risk_score: float, risk_category: str):
        cat_changed = (risk_category != self.risk_category)
        self.risk_score = risk_score
        self.risk_category = risk_category

        # Determine target opacity based on risk
        if risk_category in ("Aman", "Tidak Terdeteksi") or risk_score < 30.0:
            self.target_opacity = 0.0
        elif risk_category == "Waspada":
            # Visible peripheral edge dimming (50% of max opacity)
            self.target_opacity = self.max_opacity * 0.50
        else:  # Bahaya
            # Full dimming
            self.target_opacity = self.max_opacity

        if abs(self.target_opacity - self.current_opacity) > 0.001:
            if not self.anim_timer.isActive():
                self.anim_timer.start(16)
        elif cat_changed:
            self.update()

    def _get_scheme_palette(self):
        """Returns (vignette_qcolor, waspada_border_qcolor, bahaya_border_qcolor)."""
        hex_code = (self.dimming_color_hex or "#070c14").lower()
        if hex_code == "#18181b":
            # Stealth Charcoal: deep dark shadow + slate/silver monochrome accents (no green)
            return QColor(5, 5, 7), QColor(148, 163, 184), QColor(226, 232, 240)
        elif hex_code == "#450a0a":
            # Crimson Vignette: deep dark crimson tint + amber/crimson edge glow
            return QColor(95, 8, 16), QColor(245, 158, 11), QColor(239, 68, 68)
        elif hex_code in ("#070c14", "#0f172a", "#111827"):
            # Dark Obsidian: deep midnight obsidian tint + blue/royal-blue accents (no green)
            return QColor(3, 8, 22), QColor(96, 165, 250), QColor(59, 130, 246)
        base = QColor(hex_code)
        return base, QColor(245, 158, 11), base

    def configure_intervention(self, max_opacity: float, color_hex: str):
        """Customizable intervention settings from dashboard."""
        self.max_opacity = max(0.1, min(0.95, max_opacity))
        self.dimming_color_hex = color_hex
        self.update_risk(self.risk_score, self.risk_category)
        self.update()

    def _step_fade(self):
        """Smoothly interpolates opacity and stops timer when settled."""
        diff = self.target_opacity - self.current_opacity
        if abs(diff) > 0.005:
            self.current_opacity += diff * 0.08
            self.update()
        else:
            if self.current_opacity != self.target_opacity:
                self.current_opacity = self.target_opacity
                self.update()
            self.anim_timer.stop()

    def paintEvent(self, event):
        show_pill = self.show_hud_pill and self.risk_category in ("Waspada", "Bahaya")
        if self.current_opacity <= 0.001 and not show_pill:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())

        # 1. Slim 4-Edge Rectangular Frame Dimming (seamless mitered linear gradients, no center oval)
        base_color, waspada_border, bahaya_border = self._get_scheme_palette()
        if self.current_opacity > 0.001:
            alpha_int = int(min(200, self.current_opacity * 195))
            edge_x = max(32.0, w * 0.10)
            edge_y = max(32.0, h * 0.115)

            def make_edge_grad(x1, y1, x2, y2):
                g = QLinearGradient(x1, y1, x2, y2)
                g.setColorAt(0.0, QColor(base_color.red(), base_color.green(), base_color.blue(), alpha_int))
                g.setColorAt(0.45, QColor(base_color.red(), base_color.green(), base_color.blue(), int(alpha_int * 0.62)))
                g.setColorAt(0.78, QColor(base_color.red(), base_color.green(), base_color.blue(), int(alpha_int * 0.25)))
                g.setColorAt(1.0, QColor(base_color.red(), base_color.green(), base_color.blue(), 0))
                return g

            painter.setPen(Qt.NoPen)

            # Top edge band
            painter.setBrush(QBrush(make_edge_grad(0.0, 0.0, 0.0, edge_y)))
            painter.drawPolygon(QPolygonF([
                QPointF(0.0, 0.0), QPointF(w, 0.0),
                QPointF(w - edge_x, edge_y), QPointF(edge_x, edge_y)
            ]))

            # Bottom edge band
            painter.setBrush(QBrush(make_edge_grad(0.0, h, 0.0, h - edge_y)))
            painter.drawPolygon(QPolygonF([
                QPointF(0.0, h), QPointF(w, h),
                QPointF(w - edge_x, h - edge_y), QPointF(edge_x, h - edge_y)
            ]))

            # Left edge band
            painter.setBrush(QBrush(make_edge_grad(0.0, 0.0, edge_x, 0.0)))
            painter.drawPolygon(QPolygonF([
                QPointF(0.0, 0.0), QPointF(0.0, h),
                QPointF(edge_x, h - edge_y), QPointF(edge_x, edge_y)
            ]))

            # Right edge band
            painter.setBrush(QBrush(make_edge_grad(w, 0.0, w - edge_x, 0.0)))
            painter.drawPolygon(QPolygonF([
                QPointF(w, 0.0), QPointF(w, h),
                QPointF(w - edge_x, h - edge_y), QPointF(w - edge_x, edge_y)
            ]))

            # Subtle inset rim
            is_crimson = self.dimming_color_hex.lower() == "#450a0a"
            if self.risk_category == "Bahaya" and bahaya_border is not None and self.current_opacity > 0.10:
                painter.setBrush(Qt.NoBrush)
                if is_crimson:
                    outer_alpha = int(min(90, self.current_opacity * 85))
                    inner_alpha = int(min(150, self.current_opacity * 140))
                    painter.setPen(QPen(QColor(bahaya_border.red(), bahaya_border.green(), bahaya_border.blue(), outer_alpha), 6))
                    painter.drawRect(self.rect().adjusted(3, 3, -3, -3))
                    painter.setPen(QPen(QColor(bahaya_border.red(), bahaya_border.green(), bahaya_border.blue(), inner_alpha), 2))
                    painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
                else:
                    rim_alpha = int(min(140, self.current_opacity * 155))
                    painter.setPen(QPen(QColor(bahaya_border.red(), bahaya_border.green(), bahaya_border.blue(), rim_alpha), 2.5))
                    painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
            elif self.risk_category == "Waspada" and waspada_border is not None and self.current_opacity > 0.06:
                painter.setBrush(Qt.NoBrush)
                if is_crimson:
                    rim_alpha = int(min(110, self.current_opacity * 125))
                    painter.setPen(QPen(QColor(waspada_border.red(), waspada_border.green(), waspada_border.blue(), rim_alpha), 2))
                    painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
                else:
                    rim_alpha = int(min(95, self.current_opacity * 115))
                    painter.setPen(QPen(QColor(waspada_border.red(), waspada_border.green(), waspada_border.blue(), rim_alpha), 2))
                    painter.drawRect(self.rect().adjusted(1, 1, -1, -1))

        # 2. Subtle Discreet Status Pill (Top-Right Screen Corner)
        if self.show_hud_pill and self.risk_category in ["Waspada", "Bahaya"]:
            pill_w = 160
            pill_h = 32
            pill_x = w - pill_w - 24
            pill_y = 20

            # Glass background
            painter.setBrush(QBrush(QColor(15, 23, 42, int(min(220, self.current_opacity * 280 + 80)))))
            if self.risk_category == "Waspada":
                pill_color = waspada_border if waspada_border is not None else QColor(245, 158, 11)
            else:
                pill_color = bahaya_border if bahaya_border is not None else QColor(239, 68, 68)
            painter.setPen(QPen(pill_color, 1.5))
            painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 16, 16)

            # Warning icon dot
            painter.setBrush(QBrush(pill_color))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(pill_x + 18, pill_y + 16), 5, 5)

            # Text
            painter.setPen(QColor(248, 250, 252))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            hud_text = f"SIERRA: {self.risk_category.upper()}"
            painter.drawText(QRectF(pill_x + 30, pill_y, pill_w - 35, pill_h), Qt.AlignVCenter | Qt.AlignLeft, hud_text)

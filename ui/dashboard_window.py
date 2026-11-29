import io
import math
import struct
import sys
import time
import wave
import ctypes
import platform
import subprocess
from datetime import datetime
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QProgressBar, QSlider, QFrame, QTabWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QDialog,
    QMessageBox, QComboBox, QCheckBox, QScrollArea, QSizePolicy, QMenu
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QSize, QPoint, QEvent
from PyQt5.QtGui import QFont, QColor, QIcon, QPainter, QBrush, QPen, QPixmap

if sys.platform.startswith("win"):
    import winsound


_CHIME_WAV_CACHE = {}


def _build_chime_wav(risk_cat: str) -> bytes:
    """Synthesizes a soft, pleasant chime WAV buffer in memory (Zero disk I/O)."""
    if risk_cat in _CHIME_WAV_CACHE:
        return _CHIME_WAV_CACHE[risk_cat]

    sample_rate = 22050
    if risk_cat == "Bahaya":
        # Urgent 3-note alert chime (A5 -> F5 -> A5)
        notes = [(880.0, 0.13), (0.0, 0.04), (698.46, 0.13), (0.0, 0.04), (880.0, 0.22)]
    else:
        # Gentle 2-note reminder chime (C5 -> E5)
        notes = [(523.25, 0.14), (0.0, 0.04), (659.25, 0.20)]

    frames = bytearray()
    for freq, dur in notes:
        n_samples = int(sample_rate * dur)
        for i in range(n_samples):
            if freq <= 0.0:
                sample = 0
            else:
                t = i / sample_rate
                attack = min(1.0, t / 0.015)
                decay = math.exp(-5.0 * (t / max(dur, 1e-4)))
                env = attack * decay
                val = 0.35 * env * (
                    0.85 * math.sin(2.0 * math.pi * freq * t)
                    + 0.15 * math.sin(4.0 * math.pi * freq * t)
                )
                sample = max(-32767, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))

    data = buf.getvalue()
    _CHIME_WAV_CACHE[risk_cat] = data
    return data


class InteractiveCameraLabel(QLabel):
    mouse_moved = pyqtSignal(float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._dragging = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._update_angles(event.pos())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = False

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._update_angles(event.pos())

    def _update_angles(self, pos: QPoint):
        w = float(self.width())
        h = float(self.height())
        if w == 0 or h == 0:
            return
        # map x from 0..w to -40..40 (shoulder tilt) for easier movement
        shoulder = ((pos.x() / w) - 0.5) * -80.0
        # map y from 0..h to -10..70 (neck flexion)
        neck = (pos.y() / h) * 80.0 - 10.0
        self.mouse_moved.emit(neck, shoulder, pos.x() / w, pos.y() / h)


from .components.gauge_widget import CircularRiskGauge
from .overlay_window import DesktopOverlay
from core.camera_worker import CameraWorker
from database.db_manager import DatabaseManager
from assets.icons import get_svg_icon


class UserGuideDialog(QDialog):
    """Clean, minimalist user guide modal dialog with Dark/Light mode support."""
    def __init__(self, parent=None, dark_mode: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Panduan Penggunaan SIERRA")
        self.resize(660, 540)
        self.setMinimumSize(580, 460)

        if dark_mode:
            bg, card_bg, border = "#0b0f17", "#111827", "#1f2937"
            text, sub, accent, accent_hover = "#f1f5f9", "#94a3b8", "#14b8a6", "#0d9488"
        else:
            bg, card_bg, border = "#f8fafc", "#ffffff", "#e2e8f0"
            text, sub, accent, accent_hover = "#0f172a", "#64748b", "#0d9488", "#0f766e"

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {bg};
                color: {text};
                font-family: 'SF Pro Text', 'Segoe UI', system-ui, sans-serif;
            }}
            QLabel {{
                color: {text};
            }}
            QFrame.guide-step {{
                background-color: {card_bg};
                border: 1px solid {border};
                border-radius: 10px;
                padding: 12px;
            }}
            QPushButton {{
                background-color: {accent};
                color: #ffffff;
                border: none;
                border-radius: 8px;
                padding: 8px 22px;
                font-size: 12.5px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {accent_hover};
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        # Title
        title_box = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(get_svg_icon("info", accent, 24).pixmap(24, 24))
        title_lbl = QLabel("PANDUAN PENGGUNAAN SIERRA")
        title_lbl.setFont(QFont("SF Pro Display", 14, QFont.Bold))
        title_lbl.setStyleSheet(f"color: {accent}; letter-spacing: 0.4px;")
        title_box.addWidget(icon_lbl)
        title_box.addWidget(title_lbl)
        title_box.addStretch()
        layout.addLayout(title_box)

        sub_lbl = QLabel(
            "Sistem Intervensi Ergonomi Real-Time untuk menjaga postur tubuh selama gaming "
            "tanpa menghalangi kursor mouse atau mengganggu konsentrasi permainan."
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet(f"color: {sub}; font-size: 12px; margin-bottom: 4px;")
        layout.addWidget(sub_lbl)

        # Scroll Area for steps
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setSpacing(10)
        c_layout.setContentsMargins(0, 0, 0, 0)

        steps = [
            ("Langkah 1: Kalibrasi Postur Ideal",
             "Saat duduk tegak dan nyaman di kursi gaming Anda, klik tombol 'Kalibrasi Baseline (10 Detik)' "
             "pada tab Live Monitor. Sistem akan merekam anatomi unik dan tinggi kursi Anda sehingga tidak ada false alarm."),

            ("Langkah 2: Menjalankan Game Favorit",
             "Buka game Anda dalam mode Borderless Windowed atau Windowed. Jendela Desktop Overlay SIERRA akan "
             "melayang transparan di atas game dengan teknologi True Click-Through, sehingga kursor mouse Anda bebas 100%."),

            ("Langkah 3: Intervensi Visual & Suara (Non-Intrusif)",
             "Jika Anda menunduk atau membungkuk terlalu lama, bagian sudut/tepi monitor akan meredup perlahan "
             "(vignette dimming) disertai notifikasi pop-up dan suara pengingat halus bila diaktifkan."),

            ("Langkah 4: Pemulihan Otomatis",
             "Begitu Anda menegakkan kembali leher dan bahu, layar monitor akan langsung cerah dan jernih kembali secara otomatis."),

            ("Mode Simulasi (Demo Tanpa Kamera)",
             "Jika Anda ingin menguji atau mendemonstrasikan sistem tanpa webcam fisik, cukup pilih opsi 'Simulasi' "
             "pada dropdown Sumber Data di bagian atas dashboard.")
        ]

        for num_title, desc in steps:
            card = QFrame()
            card.setProperty("class", "guide-step")
            c_v = QVBoxLayout(card)
            c_v.setContentsMargins(14, 10, 14, 10)
            c_v.setSpacing(4)

            t = QLabel(num_title)
            t.setFont(QFont("SF Pro Text", 11, QFont.Bold))
            t.setStyleSheet(f"color: {accent};")

            d = QLabel(desc)
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {sub}; font-size: 11.5px; line-height: 1.4;")

            c_v.addWidget(t)
            c_v.addWidget(d)
            c_layout.addWidget(card)

        scroll.setWidget(content)
        layout.addWidget(scroll)

        # Close button
        btn_close = QPushButton("Tutup Panduan")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)


class PostureAlertPopup(QFrame):
    """Pop-up peringatan melayang di atas game tanpa mencuri fokus kursor."""
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool |
            Qt.WindowDoesNotAcceptFocus |
            Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFixedWidth(340)

        self._enable_click_through()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(4)

        self.title_lbl = QLabel("PERINGATAN POSTUR")
        self.title_lbl.setFont(QFont("SF Pro Display", 12, QFont.Bold))

        self.msg_lbl = QLabel("Segera tegakkan leher dan bahu Anda.")
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setStyleSheet("color: #f8fafc; font-size: 11.5px;")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.msg_lbl)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)

    def _enable_click_through(self):
        """Enforces click-through and no-activate flags on Windows."""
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
            except Exception:
                pass

    def show_alert(self, risk_cat: str, duration_sec: int):
        if risk_cat == "Bahaya":
            border_color = "#f43f5e"
            bg_color = "#1f0910"
            title_color = "#fb7185"
            title_text = "SIERRA: POSTUR BAHAYA!"
            msg_text = f"Posisi tidak aman selama {duration_sec} detik. Segera tegakkan leher dan bahu Anda!"
        else:
            border_color = "#f59e0b"
            bg_color = "#1f1606"
            title_color = "#fbbf24"
            title_text = "SIERRA: POSTUR WASPADA"
            msg_text = f"Postur mulai membungkuk selama {duration_sec} detik. Perbaiki posisi duduk Anda."

        self.setStyleSheet(f"""
            PostureAlertPopup {{
                background-color: {bg_color};
                border: 2px solid {border_color};
                border-radius: 12px;
            }}
        """)
        self.title_lbl.setText(title_text)
        self.title_lbl.setStyleSheet(f"color: {title_color};")
        self.msg_lbl.setText(msg_text)
        self.adjustSize()

        # Posisikan di pojok kanan atas layar
        screen_obj = QApplication.primaryScreen()
        if screen_obj is not None:
            screen = screen_obj.availableGeometry()
            x = screen.right() - self.width() - 24
            y = screen.top() + 56
            self.move(x, y)

        self.show()
        self.raise_()
        self.hide_timer.start(5000)  # Otomatis hilang setelah 5 detik


class DashboardWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SIERRA - Sistem Intervensi Ergonomi Real-Time")
        self.resize(1020, 680)
        self.setMinimumSize(920, 620)

        # Theme state (True = Dark Mode, False = Light Mode)
        self.is_dark_mode = True
        self._last_risk_cat = "Aman"
        self._last_risk_duration = 0.0
        self._last_status_err = False

        # Database and state
        self.db = DatabaseManager()
        self.session_id = None
        self.session_start_time = None
        self.safe_seconds = 0
        self.warning_seconds = 0
        self.danger_seconds = 0
        self.total_seconds = 0
        self.neck_sum = 0.0
        self.shoulder_sum = 0.0
        self.sample_count = 0

        # Overlay window
        self.overlay = DesktopOverlay()
        settings = self.db.get_settings()
        saved_color = settings.get("dimming_color", "#070c14")
        if saved_color not in ("#070c14", "#18181b", "#450a0a"):
            saved_color = "#070c14"
        self.overlay.configure_intervention(
            settings.get("max_dimming_opacity", 0.65),
            saved_color
        )
        self.overlay.show()

        # Camera worker thread
        self.worker = CameraWorker(camera_index=0)
        self.worker.game_mode_enabled = bool(settings.get("game_mode_enabled", 1))
        neck_base, shoulder_base = self.db.get_calibration()
        self._initial_neck_base = neck_base
        self._initial_shoulder_base = shoulder_base
        self.worker.set_baseline(neck_base, shoulder_base)

        # Pop-up & Audio Alert State
        self.popup_alert_enabled = True
        self._last_alert_time = 0.0
        self._last_alert_cat = None
        self.alert_popup = PostureAlertPopup()

        # Connect worker signals
        self.worker.metrics_updated.connect(self._on_metrics_updated)
        self.worker.calibration_updated.connect(self._on_calibration_updated)
        self.worker.status_updated.connect(self._on_status_updated)
        self.worker.fps_updated.connect(self._on_fps_updated)
        self.worker.resource_metrics_updated.connect(self._on_resource_metrics_updated)
        self.worker.frame_ready.connect(self._on_frame_ready)

        # Session update timer (every 1 second)
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self._on_session_tick)

        # Setup UI Layout first, then apply theme
        self._init_ui()
        self._apply_theme()

        # Start Camera and Auto-start initial session
        self.worker.start()
        self._start_new_session()

    def _toggle_theme(self):
        self.is_dark_mode = not self.is_dark_mode
        self._apply_theme()

    def _apply_theme(self):
        """Applies clean, minimalist Dark Mode or Light Mode styling."""
        if self.is_dark_mode:
            bg = "#0b0f17"
            surface = "#111827"
            surface_alt = "#182132"
            border = "#1f2937"
            text = "#f1f5f9"
            subtext = "#94a3b8"
            accent = "#14b8a6"
            accent_hover = "#0d9488"
            btn_bg = "#1e293b"
            btn_hover = "#283548"
            safe_bg, safe_fg = "#062b26", "#2dd4bf"
            warn_bg, warn_fg = "#2b2009", "#fbbf24"
            danger_bg, danger_fg = "#2d0e16", "#fb7185"
            badge_bg, badge_fg = "#063b2d", "#34d399"
            icon_color = "#cbd5e1"
            self.btn_theme.setText("Light Mode")
        else:
            bg = "#f1f5f9"
            surface = "#ffffff"
            surface_alt = "#f8fafc"
            border = "#e2e8f0"
            text = "#0f172a"
            subtext = "#64748b"
            accent = "#0d9488"
            accent_hover = "#0f766e"
            btn_bg = "#e2e8f0"
            btn_hover = "#cbd5e1"
            safe_bg, safe_fg = "#ecfdf5", "#059669"
            warn_bg, warn_fg = "#fffbeb", "#d97706"
            danger_bg, danger_fg = "#fff1f2", "#e11d48"
            badge_bg, badge_fg = "#d1fae5", "#047857"
            icon_color = "#334155"
            self.btn_theme.setText("Dark Mode")

        self.setStyleSheet(f"""
            QMainWindow {{
                background-color: {bg};
            }}
            QWidget {{
                color: {text};
                font-family: 'SF Pro Text', 'Segoe UI', system-ui, sans-serif;
            }}
            QLabel.section-title {{
                color: {subtext};
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.8px;
            }}
            QLabel.subtext {{
                color: {subtext};
                font-size: 11px;
            }}
            QLabel.accent-text {{
                color: {accent};
                font-weight: 700;
            }}
            QLabel.metric-pill {{
                background-color: {surface_alt};
                border: 1px solid {border};
                border-radius: 8px;
                padding: 8px 12px;
                color: {text};
                font-size: 12px;
                font-weight: 600;
            }}
            QLabel.stat-safe {{
                background-color: {safe_bg};
                color: {safe_fg};
                border-radius: 8px;
                padding: 8px 6px;
                font-weight: 700;
                font-size: 11.5px;
            }}
            QLabel.stat-warn {{
                background-color: {warn_bg};
                color: {warn_fg};
                border-radius: 8px;
                padding: 8px 6px;
                font-weight: 700;
                font-size: 11.5px;
            }}
            QLabel.stat-danger {{
                background-color: {danger_bg};
                color: {danger_fg};
                border-radius: 8px;
                padding: 8px 6px;
                font-weight: 700;
                font-size: 11.5px;
            }}
            QLabel.camera-box {{
                background-color: #070b12;
                border: 1px solid {border};
                border-radius: 10px;
            }}
            QLabel.telemetry-pill {{
                background-color: {surface_alt};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 4px 10px;
                color: {text};
                font-size: 11.5px;
                font-weight: 600;
            }}
            QTabWidget::pane {{
                border: none;
                background: transparent;
                margin-top: 6px;
            }}
            QTabBar::tab {{
                background: transparent;
                color: {subtext};
                padding: 8px 18px;
                margin-right: 6px;
                border-radius: 8px;
                font-weight: 600;
                font-size: 12.5px;
                min-width: 90px;
            }}
            QTabBar::tab:hover {{
                background: {surface_alt};
                color: {text};
            }}
            QTabBar::tab:selected {{
                background: {surface};
                color: {accent};
                border: 1px solid {border};
            }}
            QFrame.card {{
                background-color: {surface};
                border: 1px solid {border};
                border-radius: 12px;
            }}
            QFrame.privacy-badge {{
                background-color: {badge_bg};
                border-radius: 14px;
                padding: 2px 10px;
            }}
            QLabel.privacy-text {{
                color: {badge_fg};
                font-size: 11px;
                font-weight: 700;
                background: transparent;
            }}
            QPushButton {{
                background-color: {btn_bg};
                color: {text};
                border: none;
                border-radius: 8px;
                padding: 8px 14px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
            }}
            QPushButton.primary {{
                background-color: {accent};
                color: #ffffff;
            }}
            QPushButton.primary:hover {{
                background-color: {accent_hover};
            }}
            QProgressBar {{
                border: none;
                border-radius: 5px;
                text-align: center;
                background-color: {surface_alt};
                color: {text};
                font-size: 10px;
                font-weight: 700;
                height: 12px;
            }}
            QProgressBar::chunk {{
                background-color: {accent};
                border-radius: 5px;
            }}
            QSlider::groove:horizontal {{
                height: 5px;
                background: {border};
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: {accent};
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: {accent};
                width: 14px;
                margin: -5px 0;
                border-radius: 7px;
            }}
            QComboBox {{
                background-color: {surface};
                color: {text};
                border: 1px solid {border};
                border-radius: 8px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 600;
            }}
            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {surface};
                color: {text};
                selection-background-color: {accent};
                selection-color: #ffffff;
                border: 1px solid {border};
                border-radius: 6px;
                outline: none;
                padding: 4px;
            }}
            QComboBox QAbstractItemView::item {{
                min-height: 26px;
                padding: 4px 8px;
            }}
            QCheckBox {{
                color: {text};
                font-size: 12px;
                font-weight: 600;
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                background-color: {surface_alt};
                border: 1px solid {accent};
                border-radius: 4px;
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent};
            }}
            QTableWidget {{
                background-color: {surface};
                border: 1px solid {border};
                gridline-color: {border};
                border-radius: 10px;
                color: {text};
            }}
            QHeaderView {{
                background-color: {surface};
                border: none;
            }}
            QHeaderView::section {{
                background-color: {surface_alt};
                color: {subtext};
                font-weight: 700;
                font-size: 11.5px;
                padding: 8px;
                border: none;
                border-bottom: 1px solid {border};
            }}
            QTableCornerButton::section {{
                background-color: {surface_alt};
                border: none;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 8px;
            }}
            QScrollBar::handle:vertical {{
                background: {border};
                min-height: 20px;
                border-radius: 4px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar:horizontal {{
                background: transparent;
                height: 8px;
            }}
            QScrollBar::handle:horizontal {{
                background: {border};
                min-width: 20px;
                border-radius: 4px;
            }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                width: 0px;
            }}
            QMessageBox {{
                background-color: {surface};
            }}
            QMessageBox QLabel {{
                color: {text};
            }}
            QMessageBox QPushButton {{
                background-color: {accent};
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 6px 16px;
            }}
            QMessageBox QPushButton:hover {{
                background-color: {accent_hover};
            }}
            QMenu {{
                background-color: {surface};
                color: {text};
                border: 1px solid {border};
                border-radius: 8px;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 7px 16px;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 600;
            }}
            QMenu::item:selected {{
                background-color: {accent};
                color: #ffffff;
            }}
        """)

        # Refresh theme-aware icons & dynamic banners
        self.btn_guide.setIcon(get_svg_icon("info", accent, 16))
        self.shield_icon.setPixmap(get_svg_icon("shield", badge_fg, 14).pixmap(14, 14))
        self.btn_reset_session.setIcon(get_svg_icon("refresh", icon_color, 15))
        if self.overlay.isVisible():
            self.overlay_toggle_btn.setIcon(get_svg_icon("eye_off", icon_color, 15))
        else:
            self.overlay_toggle_btn.setIcon(get_svg_icon("eye", icon_color, 15))

        self._update_duration_banner(self._last_risk_cat, self._last_risk_duration)
        self._update_status_style(self._last_status_err)

    def _update_duration_banner(self, risk_cat: str, duration: float):
        self._last_risk_cat = risk_cat
        self._last_risk_duration = duration
        if duration > 1.0 and risk_cat in ["Waspada", "Bahaya"]:
            bg = "#2d0e16" if self.is_dark_mode else "#fff1f2"
            fg = "#fb7185" if self.is_dark_mode else "#e11d48"
            self.lbl_duration.setText(f"Durasi Posisi Berisiko: {int(duration)} detik")
            self.lbl_duration.setStyleSheet(
                f"color: {fg}; background-color: {bg}; border-radius: 8px; "
                f"padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )
        else:
            bg = "#062b26" if self.is_dark_mode else "#ecfdf5"
            fg = "#2dd4bf" if self.is_dark_mode else "#059669"
            self.lbl_duration.setText("Postur Tubuh Ergonomis")
            self.lbl_duration.setStyleSheet(
                f"color: {fg}; background-color: {bg}; border-radius: 8px; "
                f"padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )

    def _update_status_style(self, is_err: bool):
        self._last_status_err = is_err
        if is_err:
            color = "#fb7185" if self.is_dark_mode else "#e11d48"
        else:
            color = "#94a3b8" if self.is_dark_mode else "#64748b"
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 11px;")

    def _init_ui(self):
        main_widget = QWidget()
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(20, 16, 20, 12)
        main_layout.setSpacing(12)

        # Header Bar
        header = self._create_header()
        main_layout.addWidget(header)

        # Tab Navigation (ringkas agar teks tidak terpotong)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_monitor_tab(), "Live Monitor")
        self.tabs.addTab(self._create_analytics_tab(), "Analitik")
        self.tabs.addTab(self._create_settings_tab(), "Pengaturan")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        main_layout.addWidget(self.tabs)

        # Footer Status Bar
        footer = self._create_footer()
        main_layout.addWidget(footer)

        self.setCentralWidget(main_widget)

    def _create_header(self) -> QWidget:
        header = QWidget()
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 4)
        h_layout.setSpacing(10)

        # App Logo & Title
        title_box = QVBoxLayout()
        title_box.setSpacing(1)

        title = QLabel("SIERRA")
        title.setFont(QFont("SF Pro Display", 18, QFont.Bold))
        title.setStyleSheet("color: #14b8a6; letter-spacing: 1px;")

        subtitle = QLabel("Sistem Intervensi Ergonomi Real-Time")
        subtitle.setProperty("class", "subtext")

        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        h_layout.addLayout(title_box)

        h_layout.addStretch()

        # Data Source Mode Selection (Webcam vs Simulation)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            "Kamera Fisik (Webcam)",
            "Simulasi Otomatis",
            "Simulasi Manual"
        ])
        self.mode_combo.currentIndexChanged.connect(self._on_source_mode_changed)
        h_layout.addWidget(self.mode_combo)

        # Guide Button
        self.btn_guide = QPushButton("Panduan")
        self.btn_guide.clicked.connect(self._open_guide)
        h_layout.addWidget(self.btn_guide)

        # Dark / Light Mode Toggle Button
        self.btn_theme = QPushButton("Light Mode")
        self.btn_theme.clicked.connect(self._toggle_theme)
        h_layout.addWidget(self.btn_theme)

        # Minimalist Privacy Badge
        privacy_badge = QFrame()
        privacy_badge.setProperty("class", "privacy-badge")
        pb_layout = QHBoxLayout(privacy_badge)
        pb_layout.setContentsMargins(6, 4, 8, 4)
        pb_layout.setSpacing(5)

        self.shield_icon = QLabel()
        pb_text = QLabel("Zero-Retention")
        pb_text.setProperty("class", "privacy-text")

        pb_layout.addWidget(self.shield_icon)
        pb_layout.addWidget(pb_text)
        h_layout.addWidget(privacy_badge)

        return header

    def _open_guide(self):
        dlg = UserGuideDialog(self, dark_mode=self.is_dark_mode)
        dlg.exec_()

    def _on_source_mode_changed(self, idx: int):
        if idx == 0:
            self.worker.set_simulation_mode(False)
        elif idx == 1:
            self.worker.set_simulation_mode(True, "auto")
        elif idx == 2:
            self.worker.set_simulation_mode(True, "manual")

    def _create_monitor_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setSpacing(14)
        layout.setContentsMargins(0, 6, 0, 0)

        # Left Column: Camera & Kinematics
        left_card = QFrame()
        left_card.setProperty("class", "card")
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        l_title = QLabel("KAMERA REAL-TIME (AR HUD)")
        l_title.setProperty("class", "section-title")
        l_layout.addWidget(l_title)

        self.camera_feed_label = InteractiveCameraLabel()
        self.camera_feed_label.setProperty("class", "camera-box")
        self.camera_feed_label.setAlignment(Qt.AlignCenter)
        self.camera_feed_label.setScaledContents(False)
        self.camera_feed_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.camera_feed_label.setMinimumSize(460, 260)
        self.camera_feed_label.mouse_moved.connect(self.worker.set_manual_angles)
        l_layout.addWidget(self.camera_feed_label)

        # Kinematic metrics row
        metrics_box = QHBoxLayout()
        metrics_box.setSpacing(10)

        self.lbl_neck = QLabel("Deviasi Leher: 0.0°")
        self.lbl_neck.setProperty("class", "metric-pill")

        self.lbl_shoulder = QLabel("Deviasi Bahu: 0.0°")
        self.lbl_shoulder.setProperty("class", "metric-pill")

        metrics_box.addWidget(self.lbl_neck)
        metrics_box.addWidget(self.lbl_shoulder)
        l_layout.addLayout(metrics_box)

        # Calibration Box
        calib_box = QVBoxLayout()
        calib_box.setSpacing(6)

        self.calib_status_lbl = QLabel(
            f"Baseline Terkalibrasi: Leher {self._initial_neck_base:.1f}°, Bahu {self._initial_shoulder_base:.1f}°"
        )
        self.calib_status_lbl.setProperty("class", "subtext")
        calib_box.addWidget(self.calib_status_lbl)

        self.calib_btn = QPushButton("Kalibrasi Baseline (10 Detik)")
        self.calib_btn.setIcon(get_svg_icon("target", "#ffffff", 16))
        self.calib_btn.setProperty("class", "primary")
        self.calib_btn.clicked.connect(self._trigger_calibration)
        calib_box.addWidget(self.calib_btn)

        self.calib_progress = QProgressBar()
        self.calib_progress.setValue(0)
        self.calib_progress.setVisible(False)
        calib_box.addWidget(self.calib_progress)

        l_layout.addLayout(calib_box)
        layout.addWidget(left_card, 6)

        # Right Column: Risk Gauge, Compact Duration & Controls
        right_card = QFrame()
        right_card.setProperty("class", "card")
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        r_title = QLabel("EVALUASI RISIKO FUZZY")
        r_title.setProperty("class", "section-title")
        r_layout.addWidget(r_title)

        r_layout.addStretch(1)

        # Circular Gauge in center
        self.gauge_widget = CircularRiskGauge()
        r_layout.addWidget(self.gauge_widget, alignment=Qt.AlignCenter)

        r_layout.addStretch(1)

        # Compact Posture Duration & Status Card
        self.lbl_duration = QLabel("Postur Tubuh Ergonomis")
        self.lbl_duration.setAlignment(Qt.AlignCenter)
        self.lbl_duration.setFixedHeight(36)
        r_layout.addWidget(self.lbl_duration)

        # Compact Session Metrics Grid
        sess_box = QHBoxLayout()
        sess_box.setSpacing(8)
        self.lbl_safe_time = QLabel("Aman\n0m 0s")
        self.lbl_safe_time.setAlignment(Qt.AlignCenter)
        self.lbl_safe_time.setProperty("class", "stat-safe")

        self.lbl_warn_time = QLabel("Waspada\n0m 0s")
        self.lbl_warn_time.setAlignment(Qt.AlignCenter)
        self.lbl_warn_time.setProperty("class", "stat-warn")

        self.lbl_danger_time = QLabel("Bahaya\n0m 0s")
        self.lbl_danger_time.setAlignment(Qt.AlignCenter)
        self.lbl_danger_time.setProperty("class", "stat-danger")

        sess_box.addWidget(self.lbl_safe_time)
        sess_box.addWidget(self.lbl_warn_time)
        sess_box.addWidget(self.lbl_danger_time)
        r_layout.addLayout(sess_box)

        # Quick On/Off Pop-up & Suara Toggle
        self.cb_popup_alert_live = QCheckBox("Pop-up && Suara Peringatan")
        self.cb_popup_alert_live.setChecked(True)
        self.cb_popup_alert_live.toggled.connect(self._on_popup_alert_toggled)
        r_layout.addWidget(self.cb_popup_alert_live)

        # Overlay & Session Controls
        overlay_btn_box = QHBoxLayout()
        overlay_btn_box.setSpacing(8)

        self.overlay_toggle_btn = QPushButton("Sembunyikan Overlay")
        self.overlay_toggle_btn.clicked.connect(self._toggle_overlay)
        overlay_btn_box.addWidget(self.overlay_toggle_btn)

        self.btn_reset_session = QPushButton("Sesi Baru")
        self.btn_reset_session.clicked.connect(self._start_new_session)
        overlay_btn_box.addWidget(self.btn_reset_session)
        r_layout.addLayout(overlay_btn_box)

        layout.addWidget(right_card, 4)
        return tab

    def _create_analytics_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)
        layout.setContentsMargins(0, 6, 0, 0)

        # Top Aggregate Cards
        stat_cards = QHBoxLayout()
        stat_cards.setSpacing(10)
        self.lbl_agg_sessions = self._make_stat_card("Total Sesi", "0")
        self.lbl_agg_duration = self._make_stat_card("Total Waktu", "0 Menit")
        self.lbl_agg_score = self._make_stat_card("Rata-rata Skor", "100.0%")
        self.lbl_agg_danger = self._make_stat_card("Waktu Bahaya", "0 Menit")

        stat_cards.addWidget(self.lbl_agg_sessions)
        stat_cards.addWidget(self.lbl_agg_duration)
        stat_cards.addWidget(self.lbl_agg_score)
        stat_cards.addWidget(self.lbl_agg_danger)
        layout.addLayout(stat_cards)

        # Posture Summary Card (Numbers + Concise Narrative)
        summary_card = QFrame()
        summary_card.setProperty("class", "card")
        s_layout = QVBoxLayout(summary_card)
        s_layout.setContentsMargins(16, 12, 16, 12)
        s_layout.setSpacing(8)

        s_title = QLabel("RINGKASAN KONDISI POSTUR (AMAN • WASPADA • BAHAYA)")
        s_title.setProperty("class", "section-title")
        s_layout.addWidget(s_title)

        s_pills = QHBoxLayout()
        s_pills.setSpacing(10)
        self.lbl_sum_safe = QLabel("Aman: 0.0% (0m 0s)")
        self.lbl_sum_safe.setAlignment(Qt.AlignCenter)
        self.lbl_sum_safe.setProperty("class", "stat-safe")

        self.lbl_sum_warn = QLabel("Waspada: 0.0% (0m 0s)")
        self.lbl_sum_warn.setAlignment(Qt.AlignCenter)
        self.lbl_sum_warn.setProperty("class", "stat-warn")

        self.lbl_sum_danger = QLabel("Bahaya: 0.0% (0m 0s)")
        self.lbl_sum_danger.setAlignment(Qt.AlignCenter)
        self.lbl_sum_danger.setProperty("class", "stat-danger")

        s_pills.addWidget(self.lbl_sum_safe)
        s_pills.addWidget(self.lbl_sum_warn)
        s_pills.addWidget(self.lbl_sum_danger)
        s_layout.addLayout(s_pills)

        self.lbl_analytics_narrative = QLabel("Memuat ringkasan analitik postur...")
        self.lbl_analytics_narrative.setWordWrap(True)
        self.lbl_analytics_narrative.setStyleSheet("font-size: 12px;")
        s_layout.addWidget(self.lbl_analytics_narrative)

        layout.addWidget(summary_card)

        # Table of Recent Sessions
        table_lbl = QLabel("RIWAYAT SESI TERAKHIR (LOKAL)")
        table_lbl.setProperty("class", "section-title")
        layout.addWidget(table_lbl)

        self.history_table = QTableWidget()
        self.history_table.setColumnCount(6)
        self.history_table.setHorizontalHeaderLabels([
            "Waktu Mulai", "Durasi", "Skor Postur", "Aman", "Waspada", "Bahaya"
        ])
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.history_table)

        self.btn_hapus = QPushButton("Hapus Riwayat")
        self.btn_hapus.setProperty("class", "primary")
        hapus_menu = QMenu(self.btn_hapus)
        self.action_delete_selected = hapus_menu.addAction("Hapus Sesi Terpilih")
        self.action_delete_selected.triggered.connect(self._delete_selected_session)
        self.action_delete_all = hapus_menu.addAction("Hapus Semua Riwayat")
        self.action_delete_all.triggered.connect(self._delete_all_sessions)
        self.btn_hapus.setMenu(hapus_menu)
        layout.addWidget(self.btn_hapus, alignment=Qt.AlignRight)

        self._refresh_analytics()
        return tab

    def _make_stat_card(self, title: str, value: str) -> QFrame:
        card = QFrame()
        card.setProperty("class", "card")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(4)

        t_lbl = QLabel(title)
        t_lbl.setProperty("class", "subtext")

        val_lbl = QLabel(value)
        val_lbl.setObjectName("val")
        val_lbl.setFont(QFont("SF Pro Display", 16, QFont.Bold))
        val_lbl.setProperty("class", "accent-text")

        v.addWidget(t_lbl)
        v.addWidget(val_lbl)
        return card

    def _create_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        main_tab = QWidget()
        main_tab.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(main_tab)
        layout.setSpacing(12)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setAlignment(Qt.AlignTop)

        # Section: Overlay Settings
        ov_card = QFrame()
        ov_card.setProperty("class", "card")
        ov_layout = QVBoxLayout(ov_card)
        ov_layout.setContentsMargins(16, 14, 16, 14)
        ov_layout.setSpacing(10)

        ov_title = QLabel("INTERVENSI VISUAL (ADAPTIVE EDGE DIMMING)")
        ov_title.setProperty("class", "section-title")
        ov_layout.addWidget(ov_title)

        self.lbl_slider_val = QLabel(f"Opasitas Maksimal Peredupan: {int(self.overlay.max_opacity * 100)}%")
        ov_layout.addWidget(self.lbl_slider_val)

        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(20, 95)
        self.opacity_slider.setValue(int(self.overlay.max_opacity * 100))
        self.opacity_slider.valueChanged.connect(self._on_opacity_slider_changed)
        ov_layout.addWidget(self.opacity_slider)

        color_row = QHBoxLayout()
        color_lbl = QLabel("Skema Warna Dimming:")
        color_lbl.setProperty("class", "subtext")
        self.color_combo = QComboBox()
        self.color_combo.addItems([
            "Dark Obsidian (#070c14)",
            "Stealth Charcoal (#18181b)",
            "Crimson Vignette (#450a0a)"
        ])
        color_map = ["#070c14", "#18181b", "#450a0a"]
        if self.overlay.dimming_color_hex in color_map:
            self.color_combo.setCurrentIndex(color_map.index(self.overlay.dimming_color_hex))
        self.color_combo.currentIndexChanged.connect(self._on_color_changed)
        color_row.addWidget(color_lbl)
        color_row.addWidget(self.color_combo)
        color_row.addStretch()
        ov_layout.addLayout(color_row)

        layout.addWidget(ov_card)

        # Section: Game-Mode & Pop-up Alert
        gm_card = QFrame()
        gm_card.setProperty("class", "card")
        gm_layout = QVBoxLayout(gm_card)
        gm_layout.setContentsMargins(16, 14, 16, 14)
        gm_layout.setSpacing(8)

        gm_title = QLabel("MODE PERFORMA & NOTIFIKASI")
        gm_title.setProperty("class", "section-title")
        gm_layout.addWidget(gm_title)

        self.cb_game_mode = QCheckBox("Aktifkan Game-Mode Auto-Detect (Hemat CPU saat Fullscreen Game)")
        self.cb_game_mode.setChecked(self.worker.game_mode_enabled)
        self.cb_game_mode.toggled.connect(self._on_game_mode_toggled)
        gm_layout.addWidget(self.cb_game_mode)

        gm_desc = QLabel(
            "Secara otomatis mendeteksi ketika game atau aplikasi layar penuh berjalan, "
            "lalu menyesuaikan alokasi thread pelacakan agar performa tetap maksimal."
        )
        gm_desc.setWordWrap(True)
        gm_desc.setProperty("class", "subtext")
        gm_layout.addWidget(gm_desc)

        self.cb_popup_alert = QCheckBox("Aktifkan Pop-up && Suara Peringatan (Saat Waspada / Bahaya)")
        self.cb_popup_alert.setChecked(True)
        self.cb_popup_alert.toggled.connect(self._on_popup_alert_toggled)
        gm_layout.addWidget(self.cb_popup_alert)

        layout.addWidget(gm_card)

        # Section: Privacy & Resource Optimization
        pr_card = QFrame()
        pr_card.setProperty("class", "card")
        pr_layout = QVBoxLayout(pr_card)
        pr_layout.setContentsMargins(16, 14, 16, 14)
        pr_layout.setSpacing(10)

        pr_title = QLabel("PRIVASI & EFISIENSI SUMBER DAYA")
        pr_title.setProperty("class", "section-title")
        pr_layout.addWidget(pr_title)

        pr_grid = QHBoxLayout()
        self.lbl_card_ram = QLabel("RAM: 0.0 MB")
        self.lbl_card_ram.setProperty("class", "telemetry-pill")
        self.lbl_card_cpu = QLabel("CPU: 0.0%")
        self.lbl_card_cpu.setProperty("class", "telemetry-pill")
        self.lbl_card_dropped = QLabel("Frame Dihapus: 0")
        self.lbl_card_dropped.setProperty("class", "telemetry-pill")

        pr_grid.addWidget(self.lbl_card_ram)
        pr_grid.addWidget(self.lbl_card_cpu)
        pr_grid.addWidget(self.lbl_card_dropped)
        pr_grid.addStretch()
        pr_layout.addLayout(pr_grid)

        pr_desc = QLabel(
            "• Ephemeral Frame Dropper: Frame video mentah segera dihapus dari RAM begitu koordinat diekstrak.\n"
            "• 0 Byte Media Disimpan: Tidak ada video/foto yang direkam, disimpan ke disk, atau dikirim ke internet.\n"
            "• Eksekusi CPU-Only: Backend GPU dinonaktifkan agar daya GPU tetap fokus untuk game."
        )
        pr_desc.setWordWrap(True)
        pr_desc.setProperty("class", "subtext")
        pr_layout.addWidget(pr_desc)

        pr_btn_layout = QHBoxLayout()
        btn_force_gc = QPushButton("Bersihkan Cache RAM Manual (Force GC)")
        btn_force_gc.setIcon(get_svg_icon("clean", "#14b8a6", 15))
        btn_force_gc.clicked.connect(self._manual_clean_memory)
        pr_btn_layout.addWidget(btn_force_gc)
        pr_btn_layout.addStretch()
        pr_layout.addLayout(pr_btn_layout)

        layout.addWidget(pr_card)
        layout.addStretch()

        scroll.setWidget(main_tab)
        return scroll

    def _create_footer(self) -> QWidget:
        footer = QWidget()
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(2, 4, 2, 0)

        self.lbl_status = QLabel("Status: Inisialisasi SIERRA...")
        self.lbl_status.setProperty("class", "subtext")

        self.lbl_ram_telemetry = QLabel("RAM: 0 MB")
        self.lbl_ram_telemetry.setProperty("class", "accent-text")
        self.lbl_ram_telemetry.setStyleSheet("font-size: 11px;")

        self.lbl_cpu_telemetry = QLabel("CPU: 0%")
        self.lbl_cpu_telemetry.setProperty("class", "accent-text")
        self.lbl_cpu_telemetry.setStyleSheet("font-size: 11px;")

        self.lbl_fps = QLabel("FPS: 0.0")
        self.lbl_fps.setProperty("class", "accent-text")
        self.lbl_fps.setStyleSheet("font-size: 11px;")

        f_layout.addWidget(self.lbl_status)
        f_layout.addStretch()
        f_layout.addWidget(self.lbl_ram_telemetry)
        f_layout.addSpacing(14)
        f_layout.addWidget(self.lbl_cpu_telemetry)
        f_layout.addSpacing(14)
        f_layout.addWidget(self.lbl_fps)

        return footer

    def _on_resource_metrics_updated(self, metrics: dict):
        ram = metrics.get("ram_mb", 0.0)
        cpu = metrics.get("cpu_percent", 0.0)
        dropped = metrics.get("frames_dropped", 0)

        self.lbl_ram_telemetry.setText(f"RAM: {ram:.1f} MB")
        self.lbl_cpu_telemetry.setText(f"CPU: {cpu:.1f}%")

        if hasattr(self, "lbl_card_ram"):
            self.lbl_card_ram.setText(f"RAM: {ram:.1f} MB (Ringan)")
            self.lbl_card_cpu.setText(f"CPU: {cpu:.1f}% (CPU-Only)")
            self.lbl_card_dropped.setText(f"Frame Dihapus: {dropped:,} frame")

    def _manual_clean_memory(self):
        self.worker.privacy_manager.clean_memory()
        QMessageBox.information(
            self, "Pembersihan Memori",
            "Garbage Collection berhasil dijalankan.\nCache RAM telah dibersihkan dan dikompaksi."
        )

    # --- Callbacks & Signal Handlers ---
    def _on_metrics_updated(self, data: dict):
        is_detected = data.get("skeleton") is not None
        eff_neck = data.get("effective_neck", 0.0)
        eff_sh = data.get("effective_shoulder", 0.0)
        risk_score = data.get("risk_score", 0.0)
        risk_cat = data.get("risk_category", "Aman")
        duration = data.get("duration_sec", 0.0)

        # Update Gauge
        self.gauge_widget.set_risk(risk_score, risk_cat)

        # Update Labels
        self.lbl_neck.setText(f"Deviasi Leher: {eff_neck:.1f}°")
        self.lbl_shoulder.setText(f"Deviasi Bahu: {eff_sh:.1f}°")

        # Update Theme-Aware Duration Banner
        self._update_duration_banner(risk_cat, duration)

        # Update Overlay Dimming
        self.overlay.update_risk(risk_score, risk_cat)

        # Trigger Pop-up & Suara Peringatan tepat saat status Waspada / Bahaya muncul
        if risk_cat in ("Aman", "Tidak Terdeteksi"):
            self._last_alert_time = 0.0
            self._last_alert_cat = None
            if self.alert_popup.isVisible():
                self.alert_popup.hide()
        elif risk_cat in ("Waspada", "Bahaya"):
            self._send_posture_alert(risk_cat, duration)

        # Accumulate metrics for session
        if is_detected:
            self.neck_sum += eff_neck
            self.shoulder_sum += eff_sh
            self.sample_count += 1

            if risk_cat == "Aman":
                self.safe_seconds += 1
            elif risk_cat == "Waspada":
                self.warning_seconds += 1
            else:
                self.danger_seconds += 1

    def _on_frame_ready(self, q_img):
        pixmap = QPixmap.fromImage(q_img)
        if not pixmap.isNull():
            self.camera_feed_label.setPixmap(
                pixmap.scaled(self.camera_feed_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

    def _delete_selected_session(self):
        row = self.history_table.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "Pilih Sesi",
                "Silakan pilih salah satu baris sesi pada tabel terlebih dahulu."
            )
            return

        item = self.history_table.item(row, 0)
        if item:
            session_id = item.data(Qt.UserRole)
            reply = QMessageBox.question(
                self, "Hapus Sesi",
                "Apakah Anda yakin ingin menghapus sesi terpilih dari riwayat?",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                self.db.delete_session(session_id)
                if session_id == self.session_id:
                    self.session_id = self.db.start_session()
                    self.safe_seconds = 0
                    self.warning_seconds = 0
                    self.danger_seconds = 0
                    self.total_seconds = 0
                    self.neck_sum = 0.0
                    self.shoulder_sum = 0.0
                    self.sample_count = 0
                self._refresh_analytics()

    def _delete_all_sessions(self):
        reply = QMessageBox.question(
            self, "Hapus Semua Riwayat",
            "Apakah Anda yakin ingin menghapus SEMUA riwayat sesi lokal? Tindakan ini tidak dapat dibatalkan.",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.db.delete_all_sessions()
            # Reset active live session cleanly so deleted rows are not recreated
            self.session_id = self.db.start_session()
            self.session_start_time = datetime.now()
            self.safe_seconds = 0
            self.warning_seconds = 0
            self.danger_seconds = 0
            self.total_seconds = 0
            self.neck_sum = 0.0
            self.shoulder_sum = 0.0
            self.sample_count = 0
            self.lbl_safe_time.setText("Aman\n0m 0s")
            self.lbl_warn_time.setText("Waspada\n0m 0s")
            self.lbl_danger_time.setText("Bahaya\n0m 0s")
            self._refresh_analytics()

    def _on_calibration_updated(self, calib_data: dict):
        prog = calib_data.get("progress", 0.0)
        is_done = calib_data.get("is_done", False)
        baseline = calib_data.get("baseline")
        warning = calib_data.get("warning")

        self.calib_progress.setValue(int(prog * 100))

        if is_done:
            self.calib_progress.setVisible(False)
            self.calib_btn.setEnabled(True)
            self.calib_btn.setText("Kalibrasi Baseline (10 Detik)")

            if baseline:
                neck_b, sh_b = baseline
                self.db.save_calibration(neck_b, sh_b)
                self.calib_status_lbl.setText(f"Baseline Disimpan: Leher {neck_b:.1f}°, Bahu {sh_b:.1f}°")
                if warning:
                    QMessageBox.warning(
                        self, "Kalibrasi Selesai dengan Catatan",
                        f"Baseline disimpan: Leher {neck_b:.1f}°, Bahu {sh_b:.1f}°.\n\n{warning}"
                    )
                else:
                    QMessageBox.information(
                        self, "Kalibrasi Berhasil",
                        f"Postur ideal Anda telah dipelajari!\n\nBaseline Leher: {neck_b:.1f}°\nBaseline Bahu: {sh_b:.1f}°\n\nSistem kini terkalibrasi khusus untuk tubuh dan meja gaming Anda."
                    )
            else:
                fail_msg = warning or "Kalibrasi Gagal: Kerangka tidak terdeteksi secara konsisten."
                self.calib_status_lbl.setText(fail_msg)

    def _trigger_calibration(self):
        self.calib_btn.setEnabled(False)
        self.calib_btn.setText("Mengukur postur ideal... (10 Detik)")
        self.calib_progress.setValue(0)
        self.calib_progress.setVisible(True)
        self.calib_status_lbl.setText("Harap duduk tegak dan nyaman menghadap layar...")
        self.worker.start_calibration()

    def _on_session_tick(self):
        if self.session_id is not None:
            self.total_seconds += 1
            avg_n = self.neck_sum / max(1, self.sample_count)
            avg_s = self.shoulder_sum / max(1, self.sample_count)

            # Update live indicators (compact 2-line layout)
            self.lbl_safe_time.setText(f"Aman\n{self.safe_seconds // 60}m {self.safe_seconds % 60}s")
            self.lbl_warn_time.setText(f"Waspada\n{self.warning_seconds // 60}m {self.warning_seconds % 60}s")
            self.lbl_danger_time.setText(f"Bahaya\n{self.danger_seconds // 60}m {self.danger_seconds % 60}s")

            # Persist to database periodically (every 5 seconds)
            if self.total_seconds % 5 == 0:
                self.db.update_session(
                    self.session_id, self.total_seconds,
                    self.safe_seconds, self.warning_seconds, self.danger_seconds,
                    avg_n, avg_s
                )

    def _start_new_session(self):
        if self.session_id is not None:
            avg_n = self.neck_sum / max(1, self.sample_count)
            avg_s = self.shoulder_sum / max(1, self.sample_count)
            self.db.update_session(
                self.session_id, self.total_seconds,
                self.safe_seconds, self.warning_seconds, self.danger_seconds,
                avg_n, avg_s
            )

        self.session_id = self.db.start_session()
        self.session_start_time = datetime.now()
        self.safe_seconds = 0
        self.warning_seconds = 0
        self.danger_seconds = 0
        self.total_seconds = 0
        self.neck_sum = 0.0
        self.shoulder_sum = 0.0
        self.sample_count = 0

        if not self.session_timer.isActive():
            self.session_timer.start(1000)

        self._refresh_analytics()

    def _refresh_analytics(self):
        stats = self.db.get_aggregate_stats()
        total_sessions = int(stats.get("total_sessions", 0))
        total_duration = int(stats.get("total_duration", 0))
        score = float(stats.get("overall_avg_score", 100.0))
        total_safe = int(stats.get("total_safe", 0))
        total_warn = int(stats.get("total_warning", 0))
        total_danger = int(stats.get("total_danger", 0))

        self.lbl_agg_sessions.findChild(QLabel, "val").setText(str(total_sessions))
        dur_min = total_duration // 60
        self.lbl_agg_duration.findChild(QLabel, "val").setText(f"{dur_min} Menit")
        self.lbl_agg_score.findChild(QLabel, "val").setText(f"{score:.1f}%")
        danger_min = total_danger // 60
        self.lbl_agg_danger.findChild(QLabel, "val").setText(f"{danger_min} Menit")

        # Update Posture Summary (numbers + concise 1-paragraph narrative)
        total_samples = total_safe + total_warn + total_danger
        if total_sessions > 0 and total_samples > 0:
            safe_pct = (total_safe / total_samples) * 100.0
            warn_pct = (total_warn / total_samples) * 100.0
            danger_pct = (total_danger / total_samples) * 100.0

            est_safe = int(round(total_duration * (total_safe / total_samples)))
            est_warn = int(round(total_duration * (total_warn / total_samples)))
            est_danger = max(0, total_duration - est_safe - est_warn)

            def _fmt_dur(sec: int) -> str:
                return f"{sec // 60}m {sec % 60}s"

            self.lbl_sum_safe.setText(f"Aman: {safe_pct:.1f}% ({_fmt_dur(est_safe)})")
            self.lbl_sum_warn.setText(f"Waspada: {warn_pct:.1f}% ({_fmt_dur(est_warn)})")
            self.lbl_sum_danger.setText(f"Bahaya: {danger_pct:.1f}% ({_fmt_dur(est_danger)})")

            total_dur_txt = _fmt_dur(total_duration)
            if safe_pct >= 75.0:
                advice = "Pertahankan posisi duduk ergonomis ini dan lakukan peregangan ringan secara berkala."
                dominant = f"didominasi kondisi Aman ({safe_pct:.1f}%)"
            elif danger_pct >= 25.0:
                advice = "Perlu lebih sering menegakkan leher dan bahu begitu peringatan dimming atau suara muncul."
                dominant = f"memiliki proporsi Bahaya cukup tinggi ({danger_pct:.1f}%)"
            else:
                advice = "Kurangi durasi menunduk atau bahu miring pada fase Waspada agar tidak berlanjut ke Bahaya."
                dominant = f"berada pada fase Aman {safe_pct:.1f}% dengan Waspada {warn_pct:.1f}%"

            self.lbl_analytics_narrative.setText(
                f"Dari {total_sessions} sesi tersimpan ({total_dur_txt}) dengan rata-rata skor {score:.1f}%, "
                f"postur Anda {dominant} dan total kondisi Bahaya {danger_pct:.1f}% ({_fmt_dur(est_danger)}). {advice}"
            )
        else:
            self.lbl_sum_safe.setText("Aman: 0.0% (0m 0s)")
            self.lbl_sum_warn.setText("Waspada: 0.0% (0m 0s)")
            self.lbl_sum_danger.setText("Bahaya: 0.0% (0m 0s)")
            self.lbl_analytics_narrative.setText(
                "Belum ada riwayat sesi yang tersimpan. Lakukan pemantauan minimal 5 detik untuk melihat "
                "ringkasan proporsi serta narasi kondisi postur Aman, Waspada, dan Bahaya."
            )

        # History table
        sessions = self.db.get_recent_sessions(limit=15)
        self.history_table.setRowCount(len(sessions))
        for row, s in enumerate(sessions):
            start = s.get("start_time", "").replace("T", " ")[:16]
            dur = f"{s.get('duration_seconds', 0) // 60}m {s.get('duration_seconds', 0) % 60}s"
            score_txt = f"{s.get('posture_score', 100.0):.1f}%"
            safe_txt = f"{s.get('safe_duration_seconds', 0)}s"
            warn_txt = f"{s.get('warning_duration_seconds', 0)}s"
            danger_txt = f"{s.get('danger_duration_seconds', 0)}s"

            item = QTableWidgetItem(start)
            item.setData(Qt.UserRole, s.get("id"))
            self.history_table.setItem(row, 0, item)
            self.history_table.setItem(row, 1, QTableWidgetItem(dur))
            self.history_table.setItem(row, 2, QTableWidgetItem(score_txt))
            self.history_table.setItem(row, 3, QTableWidgetItem(safe_txt))
            self.history_table.setItem(row, 4, QTableWidgetItem(warn_txt))
            self.history_table.setItem(row, 5, QTableWidgetItem(danger_txt))

    def _toggle_overlay(self):
        icon_color = "#cbd5e1" if self.is_dark_mode else "#334155"
        if self.overlay.isVisible():
            self.overlay.hide()
            self.overlay_toggle_btn.setText("Tampilkan Overlay")
            self.overlay_toggle_btn.setIcon(get_svg_icon("eye", icon_color, 15))
        else:
            self.overlay.show()
            self.overlay_toggle_btn.setText("Sembunyikan Overlay")
            self.overlay_toggle_btn.setIcon(get_svg_icon("eye_off", icon_color, 15))

    def _on_opacity_slider_changed(self, val: int):
        opacity = val / 100.0
        self.lbl_slider_val.setText(f"Opasitas Maksimal Peredupan: {val}%")
        self.overlay.configure_intervention(opacity, self.overlay.dimming_color_hex)
        self.db.update_settings(opacity, self.overlay.dimming_color_hex, self.worker.game_mode_enabled)

    def _on_color_changed(self, idx: int):
        colors = ["#070c14", "#18181b", "#450a0a"]
        selected = colors[min(idx, len(colors) - 1)]
        self.overlay.configure_intervention(self.overlay.max_opacity, selected)
        self.db.update_settings(self.overlay.max_opacity, selected, self.worker.game_mode_enabled)

    def _on_game_mode_toggled(self, checked: bool):
        self.worker.game_mode_enabled = checked
        self.db.update_settings(self.overlay.max_opacity, self.overlay.dimming_color_hex, checked)

    def _on_status_updated(self, msg: str, is_err: bool):
        self.lbl_status.setText(f"Status: {msg}")
        self._update_status_style(is_err)

    def _on_fps_updated(self, fps: float):
        self.lbl_fps.setText(f"FPS: {fps:.1f}")

    def _on_popup_alert_toggled(self, checked: bool):
        self.popup_alert_enabled = checked
        if hasattr(self, "cb_popup_alert_live"):
            self.cb_popup_alert_live.blockSignals(True)
            self.cb_popup_alert_live.setChecked(checked)
            self.cb_popup_alert_live.blockSignals(False)
        if hasattr(self, "cb_popup_alert"):
            self.cb_popup_alert.blockSignals(True)
            self.cb_popup_alert.setChecked(checked)
            self.cb_popup_alert.blockSignals(False)
        if not checked and self.alert_popup.isVisible():
            self.alert_popup.hide()

    def _play_alert_sound(self, risk_cat: str):
        """Plays non-blocking audio chime on Windows/macOS."""
        if sys.platform.startswith("win"):
            try:
                wav_data = _build_chime_wav(risk_cat)
                winsound.PlaySound(wav_data, winsound.SND_MEMORY | winsound.SND_ASYNC)
                return
            except Exception:
                pass
            QApplication.beep()
        elif platform.system() == "Darwin":
            if risk_cat == "Bahaya":
                sound_file = "/System/Library/Sounds/Basso.aiff"
            else:
                sound_file = "/System/Library/Sounds/Glass.aiff"
            subprocess.Popen(
                ["afplay", sound_file],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        else:
            QApplication.beep()

    def _send_posture_alert(self, risk_cat: str, duration: float):
        if not self.popup_alert_enabled:
            return

        now = time.time()
        severity = {"Waspada": 1, "Bahaya": 2}
        prev_sev = severity.get(self._last_alert_cat, 0)
        curr_sev = severity.get(risk_cat, 0)
        is_escalation = curr_sev > prev_sev

        # Bunyikan langsung saat status baru muncul atau naik level (misal Waspada -> Bahaya).
        # Jika status masih sama (atau turun dari Bahaya -> Waspada), ulangi tiap 10 detik.
        if not is_escalation and (now - self._last_alert_time < 10.0):
            return
        self._last_alert_time = now
        self._last_alert_cat = risk_cat

        # 1. Tampilkan Pop-up melayang di atas game
        self.alert_popup.show_alert(risk_cat, int(duration))

        # 2. Putar suara peringatan (+ notifikasi macOS jika di macOS)
        self._play_alert_sound(risk_cat)
        if platform.system() == "Darwin":
            title = "SIERRA: POSTUR BAHAYA!" if risk_cat == "Bahaya" else "SIERRA: POSTUR WASPADA"
            msg = f"Posisi {risk_cat} selama {int(duration)} detik. Segera tegakkan leher dan bahu!"
            script = f'display notification "{msg}" with title "{title}"'
            subprocess.Popen(
                ["osascript", "-e", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )

    def _on_tab_changed(self, idx: int):
        """Pauses AR preview rendering when away from Live Monitor & refreshes Analytics."""
        self._sync_preview_state()
        if idx == 1:
            self._refresh_analytics()

    def _sync_preview_state(self):
        is_live_tab = hasattr(self, "tabs") and self.tabs.currentIndex() == 0
        self.worker.set_preview_enabled((not self.isMinimized()) and is_live_tab)

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_preview_state()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self._sync_preview_state()
        super().changeEvent(event)

    def closeEvent(self, event):
        # Stop timers & worker gracefully
        if hasattr(self, "session_timer") and self.session_timer.isActive():
            self.session_timer.stop()
        if hasattr(self, "gauge_widget") and self.gauge_widget.anim_timer.isActive():
            self.gauge_widget.anim_timer.stop()
        if hasattr(self, "overlay") and self.overlay.anim_timer.isActive():
            self.overlay.anim_timer.stop()
        if self.worker.isRunning():
            self.worker.stop_worker()
        # Close overlay & alert popup
        self.overlay.close()
        self.alert_popup.close()
        # Save last session state
        if self.session_id is not None:
            avg_n = self.neck_sum / max(1, self.sample_count)
            avg_s = self.shoulder_sum / max(1, self.sample_count)
            self.db.update_session(
                self.session_id, self.total_seconds,
                self.safe_seconds, self.warning_seconds, self.danger_seconds,
                avg_n, avg_s
            )
        event.accept()

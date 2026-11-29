import sys
import unittest
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt

# Ensure QApplication exists for widget testing
app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)

from ui.components.posture_avatar import PostureAvatarWidget
from ui.components.gauge_widget import CircularRiskGauge
from ui.overlay_window import DesktopOverlay


class TestUIComponents(unittest.TestCase):
    def test_posture_avatar_widget(self):
        widget = PostureAvatarWidget()
        self.assertIsNotNone(widget)
        widget.update_posture(15.0, 3.0, 20.0, "Aman", is_detected=True)
        self.assertEqual(widget.risk_category, "Aman")

    def test_circular_risk_gauge(self):
        gauge = CircularRiskGauge()
        self.assertIsNotNone(gauge)
        gauge.set_risk(75.0, "Bahaya")
        self.assertEqual(gauge.target_score, 75.0)
        self.assertEqual(gauge.category, "Bahaya")

    def test_desktop_overlay_attributes(self):
        overlay = DesktopOverlay()
        self.assertIsNotNone(overlay)
        # Verify non-intrusive flags
        flags = overlay.windowFlags()
        self.assertTrue(bool(flags & Qt.FramelessWindowHint))
        self.assertTrue(bool(flags & Qt.WindowStaysOnTopHint))

        # Waspada should have visible subtle dimming
        overlay.update_risk(45.0, "Waspada")
        self.assertAlmostEqual(overlay.target_opacity, overlay.max_opacity * 0.50, places=2)

        # Bahaya should use full max_opacity
        overlay.update_risk(80.0, "Bahaya")
        self.assertGreater(overlay.target_opacity, 0.4)

        # Scheme palettes should be distinct (not all hardcoded red)
        overlay.configure_intervention(0.65, "#070c14")
        v_obs, w_obs, b_obs = overlay._get_scheme_palette()
        overlay.configure_intervention(0.65, "#18181b")
        v_char, w_char, b_char = overlay._get_scheme_palette()
        overlay.configure_intervention(0.65, "#450a0a")
        v_crim, w_crim, b_crim = overlay._get_scheme_palette()
        self.assertNotEqual(v_obs.getRgb(), v_char.getRgb())
        self.assertNotEqual(w_char.getRgb(), w_crim.getRgb())
        self.assertNotEqual(b_obs.getRgb(), b_crim.getRgb())
        self.assertNotEqual(b_char.getRgb(), b_crim.getRgb())
        overlay.close()

    def test_user_guide_dialog(self):
        from ui.dashboard_window import UserGuideDialog
        for dark in (True, False):
            dialog = UserGuideDialog(dark_mode=dark)
            self.assertIsNotNone(dialog)
            self.assertIn("SIERRA", dialog.windowTitle())
            dialog.close()

    def test_posture_alert_popup_and_chime_wav(self):
        from ui.dashboard_window import PostureAlertPopup, _build_chime_wav
        popup = PostureAlertPopup()
        flags = popup.windowFlags()
        self.assertTrue(bool(flags & Qt.FramelessWindowHint))
        self.assertTrue(bool(flags & Qt.WindowStaysOnTopHint))
        self.assertTrue(bool(flags & Qt.WindowDoesNotAcceptFocus))
        popup.show_alert("Waspada", 12)
        self.assertIn("WASPADA", popup.title_lbl.text())
        popup.show_alert("Bahaya", 25)
        self.assertIn("BAHAYA", popup.title_lbl.text())
        popup.close()

        for cat in ("Waspada", "Bahaya"):
            wav_bytes = _build_chime_wav(cat)
            self.assertTrue(wav_bytes.startswith(b"RIFF"))
            self.assertGreater(len(wav_bytes), 1000)

    def test_analytics_summary_and_delete_dropdown(self):
        import os
        from unittest.mock import patch
        from database.db_manager import DatabaseManager
        from ui.dashboard_window import DashboardWindow

        tmp_db = "test_ui_analytics.db"
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(tmp_db + suffix):
                os.remove(tmp_db + suffix)

        db = DatabaseManager(tmp_db)
        sid = db.start_session()
        db.update_session(sid, 120, 90, 20, 10, 10.0, 2.0)

        with patch("ui.dashboard_window.DatabaseManager", return_value=db), \
             patch("ui.dashboard_window.CameraWorker") as mock_worker_cls:
            mock_worker = mock_worker_cls.return_value
            mock_worker.isRunning.return_value = False
            mock_worker.game_mode_enabled = True
            win = DashboardWindow()

            # Verify dropdown menu actions on Delete button
            menu = win.btn_hapus.menu()
            self.assertIsNotNone(menu)
            actions = [a.text() for a in menu.actions()]
            self.assertEqual(actions, ["Hapus Sesi Terpilih", "Hapus Semua Riwayat"])

            # Verify numeric summary and narrative paragraph populated
            self.assertIn("75.0%", win.lbl_sum_safe.text())
            self.assertIn("16.7%", win.lbl_sum_warn.text())
            self.assertIn("8.3%", win.lbl_sum_danger.text())
            self.assertIn("Dari 1 sesi tersimpan", win.lbl_analytics_narrative.text())

            # Test delete_all via DB + refresh
            db.delete_all_sessions()
            win._refresh_analytics()
            self.assertIn("Belum ada riwayat sesi", win.lbl_analytics_narrative.text())
            win.close()

        del db
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(tmp_db + suffix):
                try:
                    os.remove(tmp_db + suffix)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()

import os
import time
import unittest
import numpy as np

from core.fuzzy_engine import MamdaniFuzzyEngine
from core.calibrator import BaselineCalibrator
from database.db_manager import DatabaseManager


class TestMamdaniFuzzyEngine(unittest.TestCase):
    def setUp(self):
        self.engine = MamdaniFuzzyEngine()

    def test_ideal_posture_is_safe(self):
        """Test ideal posture produces risk category 'Aman' with low score."""
        score, category = self.engine.evaluate(neck_deg=5.0, shoulder_deg=1.0, duration_sec=5.0)
        self.assertEqual(category, "Aman")
        self.assertLess(score, 30.0)

    def test_moderate_flexion_is_warning(self):
        """Test moderate neck flexion after moderate duration triggers 'Waspada' or 'Bahaya'."""
        score, category = self.engine.evaluate(neck_deg=18.0, shoulder_deg=2.0, duration_sec=25.0)
        self.assertIn(category, ["Waspada", "Bahaya"])
        self.assertGreater(score, 25.0)

    def test_severe_posture_is_danger(self):
        """Test sharp forward head tilt for prolonged duration triggers 'Bahaya'."""
        score, category = self.engine.evaluate(neck_deg=35.0, shoulder_deg=8.0, duration_sec=60.0)
        self.assertEqual(category, "Bahaya")
        self.assertGreaterEqual(score, 60.0)

    def test_centroid_defuzzification_bounds(self):
        """Test that defuzzification output is strictly bounded [0, 100]."""
        for n in [0.0, 15.0, 30.0, 50.0]:
            for s in [0.0, 10.0, 25.0]:
                for d in [0.0, 20.0, 60.0, 120.0]:
                    score, cat = self.engine.evaluate(n, s, d)
                    self.assertGreaterEqual(score, 0.0)
                    self.assertLessEqual(score, 100.0)
                    self.assertIn(cat, ["Aman", "Waspada", "Bahaya"])

    def test_no_dead_zones_in_rule_base(self):
        """Test that tilted shoulders never fall into a 0.0 dead zone (Aman)."""
        # Dengan MF shoulder v6 ([2,5,8] / [6,10,40,40]),
        # shoulder=9° sudah masuk zona 'berat' → mungkin Waspada atau Bahaya.
        # Test purpose = "tidak jatuh ke dead zone (Aman)", bukan spesifik Waspada.
        score1, cat1 = self.engine.evaluate(neck_deg=0.0, shoulder_deg=9.0, duration_sec=28.0)
        self.assertIn(cat1, ["Waspada", "Bahaya"])       # ← (dari assertEqual)
        self.assertGreater(score1, 30.0)

        # Ideal neck + heavy shoulder tilt + short duration -> minimal Waspada
        score2, cat2 = self.engine.evaluate(neck_deg=0.0, shoulder_deg=20.0, duration_sec=5.0)
        self.assertIn(cat2, ["Waspada", "Bahaya"])       # ← (lebih robust)
        self.assertGreater(score2, 30.0)


class _DummyLandmark:
    def __init__(self, x, y, z=0.0, visibility=1.0):
        self.x = x
        self.y = y
        self.z = z
        self.visibility = visibility


def _make_pose_landmarks(
    cx=0.5, cy=0.6, span_x=0.30, rise_y=0.28,
    head_dx=0.0, sh_dy=0.0, nose_drop_y=0.02, scale=1.0
):
    """Helper to create 25 synthetic landmarks in 16:9 normalized space."""
    lms = [_DummyLandmark(cx, cy) for _ in range(25)]
    sx = (span_x * scale) / 2.0
    sy = (sh_dy * scale) / 2.0
    ry = rise_y * scale
    hdx = head_dx * scale

    # Shoulders (11, 12)
    lms[11] = _DummyLandmark(cx - sx, cy - sy)
    lms[12] = _DummyLandmark(cx + sx, cy + sy)
    # Ears (7, 8)
    ear_y = cy - ry
    lms[7] = _DummyLandmark(cx + hdx - 0.04 * scale, ear_y)
    lms[8] = _DummyLandmark(cx + hdx + 0.04 * scale, ear_y)
    # Nose (0)
    lms[0] = _DummyLandmark(cx + hdx, ear_y + nose_drop_y * scale)
    return lms


class TestPoseDetectorAccuracy(unittest.TestCase):
    def test_upright_vs_slouch_and_tilt(self):
        from core.pose_detector import PoseDetector
        det = PoseDetector(ema_alpha=1.0)  # disable EMA for single-frame unit test

        upright = _make_pose_landmarks(rise_y=0.29, sh_dy=0.0, nose_drop_y=0.01)
        res_up = det.calculate_angles(upright, 640, 360)
        self.assertIsNotNone(res_up)
        self.assertLess(res_up["neck_angle"], 8.0)
        self.assertLess(res_up["shoulder_angle"], 2.0)

        slouch = _make_pose_landmarks(rise_y=0.14, sh_dy=0.10, nose_drop_y=0.08)
        res_sl = det.calculate_angles(slouch, 640, 360)
        self.assertIsNotNone(res_sl)
        self.assertGreater(res_sl["neck_angle"], 25.0)
        self.assertGreater(res_sl["shoulder_angle"], 8.0)

    def test_distance_scale_invariance(self):
        """Near (1.4x) and far (0.45x) poses should produce identical angles."""
        from core.pose_detector import PoseDetector
        det = PoseDetector(ema_alpha=1.0)

        near_lms = _make_pose_landmarks(rise_y=0.18, head_dx=0.05, sh_dy=0.03, nose_drop_y=0.05, scale=1.4)
        far_lms = _make_pose_landmarks(rise_y=0.18, head_dx=0.05, sh_dy=0.03, nose_drop_y=0.05, scale=0.45)

        res_near = det.calculate_angles(near_lms, 640, 360)
        res_far = det.calculate_angles(far_lms, 640, 360)
        self.assertIsNotNone(res_near)
        self.assertIsNotNone(res_far)
        self.assertAlmostEqual(res_near["neck_angle"], res_far["neck_angle"], places=1)
        # shoulder_angle (magnitude) harus scale-invariant juga
        self.assertAlmostEqual(
            abs(res_near["shoulder_angle"]),
            abs(res_far["shoulder_angle"]),
            places=1,
        )


class TestBaselineCalibrator(unittest.TestCase):
    def test_calibration_and_deviation(self):
        calibrator = BaselineCalibrator(duration_seconds=0.05, min_samples=5)
        calibrator.start_calibration()

        # Feed samples of typical sitting neck posture (~14 deg)
        is_done = False
        for _ in range(25):
            done, prog, baseline = calibrator.process_frame(
                raw_neck=14.0,
                raw_shoulder_signed=1.0,    # ← (dari raw_shoulder)
            )
            if done:
                is_done = True
                break
            time.sleep(0.005)

        self.assertTrue(is_done)
        self.assertTrue(calibrator.is_calibrated)
        self.assertAlmostEqual(calibrator.baseline_neck, 14.0, places=1)
        self.assertAlmostEqual(calibrator.baseline_shoulder, 1.0, places=1)
        # Baseline signed juga tersimpan (backward compat: magnitude & signed sama)
        self.assertAlmostEqual(calibrator.baseline_shoulder_signed, 1.0, places=1)

        # When sitting at baseline, effective deviation should be ~0
        dev_n, dev_s = calibrator.get_effective_deviation(
            raw_neck=14.0,
            raw_shoulder_signed=1.0,        
        )
        self.assertAlmostEqual(dev_n, 0.0, places=1)
        self.assertAlmostEqual(dev_s, 0.0, places=1)

        # Slouch 28°: 28 - 14 - 2.5 (margin v6) = 11.5°
        dev_n_slouch, _ = calibrator.get_effective_deviation(
            raw_neck=28.0,
            raw_shoulder_signed=1.0,       
        )
        self.assertAlmostEqual(dev_n_slouch, 11.5, places=1)   # (dari 13.5)

    def test_signed_shoulder_is_symmetric(self):
        """Miring kiri dan kanan dari baseline harus kasih deviasi sama."""
        calibrator = BaselineCalibrator(duration_seconds=0.05, min_samples=5)
        calibrator.start_calibration()

        # Kalibrasi dengan bahu sedikit miring KIRI (-3°)
        for _ in range(25):
            done, _, _ = calibrator.process_frame(
                raw_neck=12.0, raw_shoulder_signed=-3.0
            )
            if done:
                break
            time.sleep(0.005)

        self.assertTrue(calibrator.is_calibrated)

        # Miring KANAN 8° dari netral = -3 → +8 = dev 11° - 2.0 margin = 9°
        _, dev_right = calibrator.get_effective_deviation(
            raw_neck=12.0, raw_shoulder_signed=8.0
        )
        # Miring KIRI 8° dari netral = -3 → -8 = dev 5° - 2.0 margin = 3°
        _, dev_left = calibrator.get_effective_deviation(
            raw_neck=12.0, raw_shoulder_signed=-8.0
        )
        # KIRI dari posisi -3 ke -8 hanya 5° swing fisik
        # KANAN dari posisi -3 ke +8 = 11° swing fisik
        # Sesuai ekspektasi: dev kanan (9) > dev kiri (3)
        self.assertGreater(dev_right, dev_left)
        self.assertAlmostEqual(dev_right, 9.0, places=1)
        self.assertAlmostEqual(dev_left, 3.0, places=1)


class TestDatabaseManager(unittest.TestCase):
    def setUp(self):
        self.test_db = "test_sierra.db"
        if os.path.exists(self.test_db):
            try:
                os.remove(self.test_db)
            except OSError:
                pass
        self.db = DatabaseManager(self.test_db)

    def tearDown(self):
        del self.db
        for suffix in ("", "-wal", "-shm"):
            p = self.test_db + suffix
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    def test_session_lifecycle(self):
        sess_id = self.db.start_session()
        self.assertIsNotNone(sess_id)

        self.db.update_session(
            session_id=sess_id,
            duration_sec=120,
            safe_sec=100,
            warning_sec=15,
            danger_sec=5,
            avg_neck=12.5,
            avg_shoulder=2.1
        )

        sessions = self.db.get_recent_sessions(limit=5)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["duration_seconds"], 120)
        self.assertGreater(sessions[0]["posture_score"], 80.0)

        stats = self.db.get_aggregate_stats()
        self.assertEqual(stats["total_sessions"], 1)
        self.assertEqual(stats["total_duration"], 120)

    def test_calibration_storage(self):
        self.db.save_calibration(13.5, 1.2)
        n, s = self.db.get_calibration()
        self.assertAlmostEqual(n, 13.5, places=1)
        self.assertAlmostEqual(s, 1.2, places=1)

    def test_delete_all_sessions(self):
        s1 = self.db.start_session()
        s2 = self.db.start_session()
        self.db.update_session(s1, 60, 40, 15, 5, 10.0, 2.0)
        self.db.update_session(s2, 90, 50, 20, 20, 15.0, 4.0)
        self.assertEqual(len(self.db.get_recent_sessions()), 2)

        deleted = self.db.delete_all_sessions()
        self.assertGreaterEqual(deleted, 2)
        self.assertEqual(len(self.db.get_recent_sessions()), 0)
        stats = self.db.get_aggregate_stats()
        self.assertEqual(stats["total_sessions"], 0)


class TestPrivacyResourceManager(unittest.TestCase):
    def test_ephemeral_frame_dropping_and_metrics(self):
        from core.privacy_resource_manager import PrivacyResourceManager
        mgr = PrivacyResourceManager(memory_cleanup_interval=5)

        # Fill dummy frame with non-zero pixels and verify in-place RAM zeroing
        dummy = np.full((240, 320, 3), 255, dtype=np.uint8)
        mgr.drop_frame(dummy)
        self.assertEqual(int(dummy.sum()), 0)

        metrics = mgr.get_resource_metrics()
        self.assertEqual(metrics["frames_dropped"], 1)
        self.assertGreater(metrics["ram_mb"], 0.0)
        self.assertLessEqual(metrics["cpu_percent"], 100.0)
        self.assertTrue(metrics["memory_zeroed"])
        self.assertTrue(metrics["cpu_only"])
        self.assertIn("Zero-Retention", metrics["privacy_status"])

        mgr.clean_memory()


if __name__ == "__main__":
    unittest.main()
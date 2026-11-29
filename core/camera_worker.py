import math
import time
import cv2
import numpy as np
from collections import deque
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QImage

from .pose_detector import PoseDetector
from .fuzzy_engine import MamdaniFuzzyEngine
from .calibrator import BaselineCalibrator
from .game_detector import GameModeDetector
from .privacy_resource_manager import PrivacyResourceManager
from .ar_renderer import ARRenderer


class CameraWorker(QThread):
    metrics_updated = pyqtSignal(dict)
    calibration_updated = pyqtSignal(dict)
    status_updated = pyqtSignal(str, bool)
    fps_updated = pyqtSignal(float)
    resource_metrics_updated = pyqtSignal(dict)
    frame_ready = pyqtSignal(object)

    CATEGORY_HYSTERESIS = 5.0
    CATEGORY_MIN_DWELL_SEC = 0.8
    RISK_EMA_ALPHA = 0.30

    CATEGORY_CONFIRM_UP_WASPADA = 4.0
    CATEGORY_CONFIRM_UP_BAHAYA = 3.0

    BYPASS_BAHAYA_SCORE = 72.0
    BYPASS_WASPADA_SCORE = 52.0

    BYPASS_BAHAYA_SHOULDER_ENTER = 13.0
    BYPASS_BAHAYA_SHOULDER_EXIT = 10.0
    BYPASS_WASPADA_SHOULDER_ENTER = 7.0
    BYPASS_BAHAYA_NECK_ENTER = 20.0
    BYPASS_BAHAYA_NECK_EXIT = 14.0
    BYPASS_WASPADA_NECK_ENTER = 9.0

    BAD_NECK_THRESHOLD = 10.0
    BAD_SHOULDER_THRESHOLD = 3.0
    GOOD_NECK_THRESHOLD = 6.0
    GOOD_SHOULDER_THRESHOLD = 2.5
    GOOD_RESET_GRACE_SEC = 1.0

    def __init__(self, camera_index: int = 0):
        super().__init__()
        self.camera_index = camera_index
        self.running = False
        self.simulation_mode = False
        self.simulation_scenario = "auto"

        self.manual_mode = False
        self.manual_neck = 10.0
        self.manual_shoulder = 0.0
        self.manual_norm_x = 0.5
        self.manual_norm_y = 0.5

        self.detector = PoseDetector()
        self.fuzzy_engine = MamdaniFuzzyEngine()
        self.calibrator = BaselineCalibrator(duration_seconds=10.0)
        self.game_detector = GameModeDetector()
        self.privacy_manager = PrivacyResourceManager(memory_cleanup_interval=120)

        self.posture_start_time = time.time()
        self.good_posture_since = None
        self.current_risk_category = "Aman"
        self.current_duration = 0.0
        self._in_bad_posture = False

        self._last_category = "Aman"
        self._category_changed_at = time.time()
        self._pending_category = None
        self._pending_since = None
        self._smoothed_risk = None
        self._risk_buf = deque(maxlen=5)

        self.game_mode_enabled = True
        self.preview_enabled = True
        self._last_game_check_at = 0.0
        self._cached_is_game = False

    def set_preview_enabled(self, enabled: bool):
        """Enables/disables AR HUD rendering & QImage emission when dashboard is hidden/minimized."""
        self.preview_enabled = bool(enabled)

    def set_camera_index(self, index: int):
        self.camera_index = index

    def set_manual_angles(
        self, neck: float, shoulder: float, norm_x: float = 0.5, norm_y: float = 0.5
    ):
        if not self.manual_mode:
            return
        self.manual_neck = float(neck)
        self.manual_shoulder = float(shoulder)
        self.manual_norm_x = float(norm_x)
        self.manual_norm_y = float(norm_y)
        now = time.time()
        if self.manual_neck >= 28.0 or abs(self.manual_shoulder) >= 9.0:
            self.posture_start_time = now - 65.0
        elif self.manual_neck >= 18.0 or abs(self.manual_shoulder) >= 4.0:
            self.posture_start_time = now - 24.0
        else:
            self.posture_start_time = now

    def set_simulation_mode(self, enabled: bool, scenario: str = "auto"):
        self.simulation_mode = enabled
        self.simulation_scenario = scenario
        self.manual_mode = scenario == "manual"
        self.posture_start_time = time.time()
        self.good_posture_since = None
        self._in_bad_posture = False
        self.detector.reset_smoothing()

        if self.manual_mode:
            self.manual_neck = 10.0
            self.manual_shoulder = 0.0
            self.manual_norm_x = 0.5
            self.manual_norm_y = 0.5

        scenario_labels = {
            "auto": "Siklus Otomatis (Normal → Sedang → Bahaya)",
            "manual": "Manual Interaktif (Geser Kursor)",
        }
        label = scenario_labels.get(scenario, scenario)
        if enabled:
            self.status_updated.emit(f"Mode Simulasi: {label}", False)
        else:
            self.status_updated.emit("Beralih ke Kamera Fisik (Webcam)...", False)

    def set_baseline(self, neck: float, shoulder: float):
        self.calibrator.baseline_neck = neck
        self.calibrator.baseline_shoulder = shoulder
        self.calibrator.baseline_shoulder_signed = shoulder
        self.calibrator.is_calibrated = True

    def start_calibration(self):
        self.detector.reset_smoothing()
        self.calibrator.start_calibration()
        self._in_bad_posture = False
        self.good_posture_since = None
        self.posture_start_time = time.time()
        self._last_category = "Aman"
        self._category_changed_at = time.time()
        self._pending_category = None
        self._pending_since = None
        self._smoothed_risk = None
        self._risk_buf.clear()

    def stop_worker(self):
        self.running = False
        self.wait(1500)

    def _compute_target(self, last, raw_score, eff_neck, eff_shoulder, H):
        if last == "Bahaya":
            if (
                eff_shoulder >= self.BYPASS_BAHAYA_SHOULDER_EXIT
                or eff_neck >= self.BYPASS_BAHAYA_NECK_EXIT
            ):
                return "Bahaya"
        elif last == "Waspada":
            if (
                eff_shoulder >= self.BYPASS_BAHAYA_SHOULDER_ENTER
                or eff_neck >= self.BYPASS_BAHAYA_NECK_ENTER
            ):
                return "Bahaya"
        else:  # Aman
            if (
                eff_shoulder >= self.BYPASS_BAHAYA_SHOULDER_ENTER
                or eff_neck >= self.BYPASS_BAHAYA_NECK_ENTER
            ):
                return "Bahaya"
            if (
                eff_shoulder >= self.BYPASS_WASPADA_SHOULDER_ENTER
                or eff_neck >= self.BYPASS_WASPADA_NECK_ENTER
            ):
                return "Waspada"

        if last == "Aman":
            if raw_score >= 65.0 + H:
                return "Bahaya"
            if raw_score >= 30.0 + H:
                return "Waspada"
            return "Aman"
        elif last == "Waspada":
            if raw_score >= 65.0 + H:
                return "Bahaya"
            if raw_score < 30.0 - H:
                return "Aman"
            return "Waspada"
        else:
            if raw_score < 30.0 - H:
                return "Aman"
            if raw_score < 65.0 - H:
                return "Waspada"
            return "Bahaya"

    def _is_bypass_upgrade(self, last, target, eff_neck, eff_shoulder, raw_score):
        if target == "Bahaya":
            if (
                eff_shoulder >= self.BYPASS_BAHAYA_SHOULDER_ENTER
                or eff_neck >= self.BYPASS_BAHAYA_NECK_ENTER
            ):
                return True
            if raw_score >= self.BYPASS_BAHAYA_SCORE:
                return True
        if target == "Waspada" and last == "Aman":
            if (
                eff_shoulder >= self.BYPASS_WASPADA_SHOULDER_ENTER
                or eff_neck >= self.BYPASS_WASPADA_NECK_ENTER
            ):
                return True
            if raw_score >= self.BYPASS_WASPADA_SCORE:
                return True
        return False

    def _apply_category_hysteresis(
        self, raw_score: float, eff_neck: float, eff_shoulder: float
    ) -> str:
        now = time.time()
        last = self._last_category
        H = self.CATEGORY_HYSTERESIS
        severity = {"Aman": 0, "Waspada": 1, "Bahaya": 2}

        target = self._compute_target(last, raw_score, eff_neck, eff_shoulder, H)
        if target == last:
            return last

        if (now - self._category_changed_at) < self.CATEGORY_MIN_DWELL_SEC:
            return last

        if severity[target] <= severity[last]:
            self._last_category = target
            self._category_changed_at = now
            self._pending_category = None
            self._pending_since = None
            return target

        if self._is_bypass_upgrade(last, target, eff_neck, eff_shoulder, raw_score):
            self._last_category = target
            self._category_changed_at = now
            self._pending_category = None
            self._pending_since = None
            return target

        if self._pending_category != target:
            self._pending_category = target
            self._pending_since = now
            return last

        required = (
            self.CATEGORY_CONFIRM_UP_WASPADA
            if target == "Waspada"
            else self.CATEGORY_CONFIRM_UP_BAHAYA
        )

        if (now - self._pending_since) >= required:
            self._last_category = target
            self._category_changed_at = now
            self._pending_category = None
            self._pending_since = None
            return target

        return last

    def _smooth_risk(self, raw: float) -> float:
        self._risk_buf.append(raw)
        if len(self._risk_buf) < 3:
            median_val = raw
        else:
            median_val = float(np.median(self._risk_buf))

        if self._smoothed_risk is None:
            self._smoothed_risk = median_val
        else:
            a = self.RISK_EMA_ALPHA
            self._smoothed_risk = a * median_val + (1.0 - a) * self._smoothed_risk
        return self._smoothed_risk

    def _update_duration(self, eff_neck: float, eff_shoulder: float):
        now = time.time()
        is_bad = (
            eff_neck >= self.BAD_NECK_THRESHOLD
            or eff_shoulder >= self.BAD_SHOULDER_THRESHOLD
        )
        is_good = (
            eff_neck < self.GOOD_NECK_THRESHOLD
            and eff_shoulder < self.GOOD_SHOULDER_THRESHOLD
        )

        if is_bad:
            self._in_bad_posture = True
            self.good_posture_since = None
            self.current_duration = now - self.posture_start_time
        elif is_good:
            if self.good_posture_since is None:
                self.good_posture_since = now
            if (now - self.good_posture_since) >= self.GOOD_RESET_GRACE_SEC:
                self._in_bad_posture = False
                self.current_duration = 0.0
                self.posture_start_time = now
            else:
                self.current_duration = now - self.posture_start_time
        else:
            if self._in_bad_posture:
                self.current_duration = now - self.posture_start_time
            else:
                self.current_duration = 0.0

    def _get_auto_simulation_angles(self, sim_elapsed: float):
        """
        Auto simulation: 3 fase cepat & jelas, cycle 12 detik (4s/fase).
        Normal → Waspada → Bahaya dengan gerakan yang TERLIHAT.
        """
        cycle_duration = 12.0
        cycle_t = sim_elapsed % cycle_duration

        # smoothstep: 3t² - 2t³ → ease-in-out, transisi mulus
        def _smooth(t):
            return t * t * (3.0 - 2.0 * t)

        if cycle_t < 4.0:
            # FASE 1: Normal — tegak, seimbang
            t = _smooth(cycle_t / 4.0)
            neck = 4.0 + t * 4.0            # 4 → 8
            shoulder = 0.0 + t * 2.0        # 0 → 2
            duration = t * 2.0              # 0 → 2
            label = "FASE: POSTUR NORMAL (Aman)"
        elif cycle_t < 8.0:
            # FASE 2: Waspada — mulai miring & nunduk
            t = _smooth((cycle_t - 4.0) / 4.0)
            neck = 8.0 + t * 12.0           # 8 → 20
            shoulder = 2.0 + t * 6.0        # 2 → 8
            duration = 2.0 + t * 18.0       # 2 → 20
            label = "FASE: POSTUR SEDANG (Waspada)"
        else:
            # FASE 3: Bahaya — miring parah & nunduk dalam
            t = _smooth((cycle_t - 8.0) / 4.0)
            neck = 20.0 + t * 18.0          # 20 → 38
            shoulder = 8.0 + t * 8.0        # 8 → 16
            duration = 20.0 + t * 40.0      # 20 → 60
            label = "FASE: POSTUR BAHAYA (Berbahaya)"

        return neck, shoulder, duration, label

    def run(self):
        self.running = True

        if not self.simulation_mode:
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.camera_index)

            if not cap.isOpened():
                self.status_updated.emit(
                    "Webcam tidak terdeteksi. Otomatis beralih ke Mode Simulasi (Demo)...",
                    False,
                )
                self.simulation_mode = True
                cap = None
            else:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv2.CAP_PROP_FPS, 30)
                self.status_updated.emit(
                    "Kamera fisik aktif. Pelacakan AR ergonomi berjalan...", False
                )
        else:
            cap = None
            self.status_updated.emit("Mode Simulasi (Demo) aktif.", False)

        frame_count = 0
        fps_start = time.time()
        sim_start_time = time.time()
        current_fps = 30.0

        try:
            while self.running:
                loop_start = time.time()

                # PATH A: SIMULATION (auto / manual)
                if self.simulation_mode or cap is None:
                    sim_elapsed = time.time() - sim_start_time
                    phase_label = ""

                    if self.manual_mode:
                        raw_neck = self.manual_neck
                        raw_shoulder_signed = self.manual_shoulder
                        now = time.time()
                        self.current_duration = max(0.0, now - self.posture_start_time)
                        proximity_ratio = 1.0
                    else:
                        raw_neck, raw_shoulder_signed, self.current_duration, phase_label = \
                            self._get_auto_simulation_angles(sim_elapsed)
                        proximity_ratio = 1.0

                    if self.calibrator.is_calibrating:
                        is_done, prog, baseline = self.calibrator.process_frame(
                            raw_neck, raw_shoulder_signed, 0.0, 0.0
                        )
                        self.calibration_updated.emit({
                            "is_calibrating": True, "progress": prog,
                            "is_done": is_done, "baseline": baseline,
                            "quality": self.calibrator.calibration_quality,
                            "warning": self.calibrator.calibration_warning,
                        })
                        eff_neck, eff_shoulder = raw_neck, abs(raw_shoulder_signed)
                    else:
                        eff_neck, eff_shoulder = self.calibrator.get_effective_deviation(
                            raw_neck, raw_shoulder_signed
                        )

                    raw_risk, _ = self.fuzzy_engine.evaluate(
                        neck_deg=eff_neck, shoulder_deg=eff_shoulder,
                        duration_sec=self.current_duration,
                        proximity_ratio=proximity_ratio,
                    )
                    risk_score = self._smooth_risk(raw_risk)
                    risk_cat = self._apply_category_hysteresis(
                        risk_score, eff_neck, eff_shoulder
                    )
                    self.current_risk_category = risk_cat

                    if self.preview_enabled:
                        if self.calibrator.is_calibrated:
                            synth_shoulder = (
                                raw_shoulder_signed
                                - self.calibrator.baseline_shoulder_signed
                            )
                        else:
                            synth_shoulder = raw_shoulder_signed

                        synth_mouse_pos = (
                            (self.manual_norm_x, self.manual_norm_y)
                            if self.manual_mode
                            else None
                        )

                        synth_frame, synth_coords = ARRenderer.generate_synthetic_frame(
                            neck_angle=eff_neck,
                            shoulder_angle=synth_shoulder,
                            phase=sim_elapsed,
                            mouse_norm_pos=synth_mouse_pos,
                            phase_label=phase_label,
                        )

                        ar_frame = ARRenderer.draw_ar_hud(
                            frame=synth_frame,
                            head_pt=synth_coords["head"],
                            shoulder_mid=synth_coords["shoulder_mid"],
                            left_sh=synth_coords["left_shoulder"],
                            right_sh=synth_coords["right_shoulder"],
                            neck_angle=eff_neck, shoulder_angle=eff_shoulder,
                            risk_score=risk_score, risk_cat=risk_cat,
                            fps=current_fps, is_simulation=True,
                            extra_coords=synth_coords,
                        )

                        rgb_ar = cv2.cvtColor(ar_frame, cv2.COLOR_BGR2RGB)
                        h, w, ch = rgb_ar.shape
                        q_img = QImage(rgb_ar.data, w, h, ch * w, QImage.Format_RGB888).copy()
                        self.frame_ready.emit(q_img)
                        self.privacy_manager.drop_frame(synth_frame, ar_frame, rgb_ar)
                        del synth_frame, ar_frame, rgb_ar
                    else:
                        synth_coords = {"head": (0.5, 0.3)}
                        self.privacy_manager.drop_frame()

                    self.metrics_updated.emit({
                        "raw_neck": round(raw_neck, 1),
                        "raw_shoulder": round(raw_shoulder_signed, 1),
                        "effective_neck": round(eff_neck, 1),
                        "effective_shoulder": round(eff_shoulder, 1),
                        "duration_sec": self.current_duration,
                        "risk_score": round(risk_score, 1),
                        "risk_category": risk_cat,
                        "skeleton": synth_coords,
                    })

                    frame_count += 1
                    if time.time() - fps_start >= 1.0:
                        current_fps = 30.0
                        self.fps_updated.emit(30.0)
                        self.resource_metrics_updated.emit(
                            self.privacy_manager.get_resource_metrics()
                        )
                        fps_start = time.time()

                    time.sleep(0.033)
                    continue

                # PATH B: REAL CAMERA
                ret, raw_frame = cap.read()
                if not ret or raw_frame is None:
                    time.sleep(0.03)
                    continue

                frame = cv2.flip(raw_frame, 1)

                frame_count += 1
                if time.time() - fps_start >= 1.0:
                    current_fps = frame_count / (time.time() - fps_start)
                    self.fps_updated.emit(round(current_fps, 1))
                    self.resource_metrics_updated.emit(
                        self.privacy_manager.get_resource_metrics()
                    )
                    frame_count = 0
                    fps_start = time.time()

                h_orig, w_orig = frame.shape[:2]
                MAX_DIM = 720
                if max(w_orig, h_orig) > MAX_DIM:
                    scale = MAX_DIM / float(max(w_orig, h_orig))
                    proc_frame = cv2.resize(
                        frame, (int(w_orig * scale), int(h_orig * scale)),
                        interpolation=cv2.INTER_AREA,
                    )
                else:
                    proc_frame = frame

                actual_h, actual_w = proc_frame.shape[:2]
                rgb_frame = cv2.cvtColor(proc_frame, cv2.COLOR_BGR2RGB)

                landmarks = self.detector.extract_landmarks(rgb_frame)
                angles = (
                    self.detector.calculate_angles(landmarks, actual_w, actual_h)
                    if landmarks is not None else None
                )

                ar_frame = None
                rgb_ar = None

                if angles is not None:
                    raw_neck = angles["neck_angle"]
                    raw_shoulder_signed = angles.get(
                        "shoulder_angle_signed", angles["shoulder_angle"]
                    )
                    shoulder_span_norm = angles.get("shoulder_span_norm", 0.0)
                    face_span_norm = angles.get("face_span_norm", 0.0)
                    eye_span_norm = angles.get("eye_span_norm", 0.0)

                    if self.calibrator.is_calibrating:
                        is_done, prog, baseline = self.calibrator.process_frame(
                            raw_neck, raw_shoulder_signed,
                            shoulder_span_norm, face_span_norm, eye_span_norm,
                        )
                        self.calibration_updated.emit({
                            "is_calibrating": True, "progress": prog,
                            "is_done": is_done, "baseline": baseline,
                            "quality": self.calibrator.calibration_quality,
                            "warning": self.calibrator.calibration_warning,
                        })
                        eff_neck = raw_neck
                        eff_shoulder = abs(raw_shoulder_signed)
                    else:
                        eff_neck, eff_shoulder = self.calibrator.get_effective_deviation(
                            raw_neck, raw_shoulder_signed
                        )

                    self._update_duration(eff_neck, eff_shoulder)
                    proximity_ratio = self.calibrator.get_proximity_ratio(
                        shoulder_span_norm, face_span_norm, eye_span_norm
                    )

                    raw_risk, _ = self.fuzzy_engine.evaluate(
                        neck_deg=eff_neck, shoulder_deg=eff_shoulder,
                        duration_sec=self.current_duration,
                        proximity_ratio=proximity_ratio,
                    )
                    risk_score = self._smooth_risk(raw_risk)
                    risk_cat = self._apply_category_hysteresis(
                        risk_score, eff_neck, eff_shoulder
                    )
                    self.current_risk_category = risk_cat

                    if self.preview_enabled:
                        extra = {}
                        for key in [
                            "left_elbow", "right_elbow", "left_wrist",
                            "right_wrist", "left_hip", "right_hip",
                        ]:
                            extra[key] = angles.get(key)

                        ar_frame = ARRenderer.draw_ar_hud(
                            frame=proc_frame,
                            head_pt=angles["head_point"],
                            shoulder_mid=angles["shoulder_mid"],
                            left_sh=angles["left_shoulder"],
                            right_sh=angles["right_shoulder"],
                            neck_angle=eff_neck, shoulder_angle=eff_shoulder,
                            risk_score=risk_score, risk_cat=risk_cat,
                            fps=current_fps, is_simulation=False,
                            extra_coords=extra,
                        )

                        rgb_ar = cv2.cvtColor(ar_frame, cv2.COLOR_BGR2RGB)
                        h, w, ch = rgb_ar.shape
                        q_img = QImage(rgb_ar.data, w, h, ch * w, QImage.Format_RGB888).copy()
                        self.frame_ready.emit(q_img)

                    self.metrics_updated.emit({
                        "raw_neck": raw_neck,
                        "raw_shoulder": raw_shoulder_signed,
                        "effective_neck": eff_neck,
                        "effective_shoulder": eff_shoulder,
                        "duration_sec": self.current_duration,
                        "risk_score": round(risk_score, 1),
                        "risk_category": risk_cat,
                        "proximity_ratio": round(proximity_ratio, 3),
                        "skeleton": {
                            "head": angles["head_point"],
                            "shoulder_mid": angles["shoulder_mid"],
                            "left_shoulder": angles["left_shoulder"],
                            "right_shoulder": angles["right_shoulder"],
                            "nose": angles["nose"],
                        },
                    })
                else:
                    if self.preview_enabled:
                        cv2.putText(
                            proc_frame, "MENUNGGU SUBJEK DI DEPAN KAMERA...",
                            (30, proc_frame.shape[0] // 2),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (148, 163, 184), 2, cv2.LINE_AA,
                        )
                        rgb_ar = cv2.cvtColor(proc_frame, cv2.COLOR_BGR2RGB)
                        h, w, ch = rgb_ar.shape
                        q_img = QImage(rgb_ar.data, w, h, ch * w, QImage.Format_RGB888).copy()
                        self.frame_ready.emit(q_img)

                    self.metrics_updated.emit({
                        "raw_neck": 0.0, "raw_shoulder": 0.0,
                        "effective_neck": 0.0, "effective_shoulder": 0.0,
                        "duration_sec": 0.0, "risk_score": 0.0,
                        "risk_category": "Tidak Terdeteksi", "skeleton": None,
                    })

                # Zero out and release all raw & intermediate camera buffers from RAM
                self.privacy_manager.drop_frame(raw_frame, frame, proc_frame, rgb_frame, ar_frame, rgb_ar)
                del raw_frame, frame, proc_frame, rgb_frame, ar_frame, rgb_ar

                target_fps = 30.0
                if self.game_mode_enabled:
                    now_gm = time.time()
                    if (now_gm - self._last_game_check_at) >= 0.5:
                        self._cached_is_game, _ = self.game_detector.is_fullscreen_or_game_running()
                        self._last_game_check_at = now_gm
                    if self._cached_is_game:
                        target_fps = 15.0

                elapsed = time.time() - loop_start
                sleep_time = max(0.001, (1.0 / target_fps) - elapsed)
                time.sleep(sleep_time)
        finally:
            if cap is not None:
                cap.release()
            self.detector.close()
            self.privacy_manager.clean_memory()
            self.status_updated.emit("Pemantauan dihentikan.", False)
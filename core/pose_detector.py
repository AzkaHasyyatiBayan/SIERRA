import os
import math
import urllib.request
import numpy as np
from collections import deque
from typing import Dict, Optional, Tuple, Any

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
MODEL_FILENAME = "pose_landmarker_lite.task"


class PoseDetector:
    def __init__(
        self,
        min_detection_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
        ema_alpha: float = 0.25,
        median_window: int = 5,
    ):
        self.min_detection_confidence = min_detection_confidence
        self.min_tracking_confidence = min_tracking_confidence
        self.ema_alpha = ema_alpha
        self.median_window = median_window
        self.mode = None
        self.landmarker = None
        self.solutions_pose = None

        self._smooth_neck: Optional[float] = None
        self._smooth_shoulder: Optional[float] = None
        self._neck_buf = deque(maxlen=median_window)
        self._shoulder_buf = deque(maxlen=median_window)

        self._init_detector()

    def reset_smoothing(self):
        self._smooth_neck = None
        self._smooth_shoulder = None
        self._neck_buf.clear()
        self._shoulder_buf.clear()

    def _get_model_path(self) -> str:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(current_dir)
        candidates = [
            os.path.join(project_root, MODEL_FILENAME),
            os.path.join(current_dir, MODEL_FILENAME),
            os.path.join(os.getcwd(), MODEL_FILENAME),
        ]
        for p in candidates:
            if os.path.exists(p):
                return p
        target_path = os.path.join(project_root, MODEL_FILENAME)
        tmp_path = target_path + ".tmp"
        try:
            if not MODEL_URL.startswith("https://"):
                raise ValueError("Insecure model URL scheme.")
            print(f"[PoseDetector] Downloading {MODEL_FILENAME}...")
            with urllib.request.urlopen(MODEL_URL, timeout=15) as resp, open(tmp_path, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
            if os.path.getsize(tmp_path) < 100_000:
                raise ValueError("Downloaded model file appears incomplete.")
            os.replace(tmp_path, target_path)
            return target_path
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            print(f"[PoseDetector] Failed to download model: {e}")
            return target_path

    def close(self):
        """Releases underlying MediaPipe C++ landmarker resources cleanly."""
        try:
            if self.landmarker is not None and hasattr(self.landmarker, "close"):
                self.landmarker.close()
        except Exception:
            pass
        try:
            if self.solutions_pose is not None and hasattr(self.solutions_pose, "close"):
                self.solutions_pose.close()
        except Exception:
            pass
        self.landmarker = None
        self.solutions_pose = None
        self.mode = None

    def _init_detector(self):
        import mediapipe as mp
        try:
            from mediapipe.tasks.python import vision
            from mediapipe.tasks.python.core import base_options
            model_path = self._get_model_path()
            if os.path.exists(model_path):
                options = vision.PoseLandmarkerOptions(
                    base_options=base_options.BaseOptions(model_asset_path=model_path),
                    running_mode=vision.RunningMode.IMAGE,
                    min_pose_detection_confidence=self.min_detection_confidence,
                    min_tracking_confidence=self.min_tracking_confidence,
                    output_segmentation_masks=False,
                )
                self.landmarker = vision.PoseLandmarker.create_from_options(options)
                self.mode = "tasks"
                return
        except Exception as e:
            print(f"[PoseDetector] Tasks API init skipped: {e}")

        try:
            if hasattr(mp, "solutions") and hasattr(mp.solutions, "pose"):
                self.mp_pose = mp.solutions.pose
                self.solutions_pose = self.mp_pose.Pose(
                    static_image_mode=False,
                    model_complexity=0,
                    smooth_landmarks=True,
                    enable_segmentation=False,
                    min_detection_confidence=self.min_detection_confidence,
                    min_tracking_confidence=self.min_tracking_confidence,
                )
                self.mode = "solutions"
                return
        except Exception as e:
            print(f"[PoseDetector] Solutions API init failed: {e}")

        print("[PoseDetector] Warning: Neither Tasks nor Solutions Pose could be initialized.")

    def extract_landmarks(self, rgb_frame: np.ndarray) -> Optional[Any]:
        if self.mode is None:
            self._init_detector()
        if self.mode == "tasks" and self.landmarker is not None:
            import mediapipe as mp
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
            result = self.landmarker.detect(mp_image)
            if result and result.pose_landmarks and len(result.pose_landmarks) > 0:
                return result.pose_landmarks[0]
            return None
        elif self.mode == "solutions" and self.solutions_pose is not None:
            results = self.solutions_pose.process(rgb_frame)
            if results and results.pose_landmarks:
                return results.pose_landmarks.landmark
            return None
        return None

    def _median_ema(self, buf: deque, ema_state: Optional[float], new_val: float) -> float:
        buf.append(new_val)
        if len(buf) < 3:
            median_val = new_val
        else:
            median_val = float(np.median(buf))
        if ema_state is None:
            return median_val
        a = self.ema_alpha
        return a * median_val + (1.0 - a) * ema_state

    def calculate_angles(
        self, landmarks, frame_w: int = 640, frame_h: int = 480
    ) -> Optional[Dict[str, Any]]:
        if landmarks is None or len(landmarks) < 25:
            return None

        left_shoulder = landmarks[11]
        right_shoulder = landmarks[12]
        nose = landmarks[0]

        def vis(pt):
            v = getattr(pt, "visibility", 1.0)
            return 1.0 if v is None else float(v)

        if vis(left_shoulder) < 0.30 and vis(right_shoulder) < 0.30:
            return None

        l_ear = np.array([landmarks[7].x, landmarks[7].y, landmarks[7].z])
        r_ear = np.array([landmarks[8].x, landmarks[8].y, landmarks[8].z])
        l_sh = np.array([left_shoulder.x, left_shoulder.y, left_shoulder.z])
        r_sh = np.array([right_shoulder.x, right_shoulder.y, right_shoulder.z])
        nose_pt = np.array([nose.x, nose.y, nose.z])

        ear_l_ok = vis(landmarks[7]) > 0.35
        ear_r_ok = vis(landmarks[8]) > 0.35
        nose_ok = vis(landmarks[0]) > 0.30

        if ear_l_ok and ear_r_ok:
            head_pt = (l_ear + r_ear) / 2.0
        elif nose_ok:
            head_pt = nose_pt
        else:
            return None

        shoulder_mid = (l_sh + r_sh) / 2.0

        l_sh_px = np.array([l_sh[0] * frame_w, l_sh[1] * frame_h])
        r_sh_px = np.array([r_sh[0] * frame_w, r_sh[1] * frame_h])
        sh_mid_px = (l_sh_px + r_sh_px) / 2.0
        head_px = np.array([head_pt[0] * frame_w, head_pt[1] * frame_h])
        nose_px = np.array([nose_pt[0] * frame_w, nose_pt[1] * frame_h])
        l_ear_px = np.array([l_ear[0] * frame_w, l_ear[1] * frame_h])
        r_ear_px = np.array([r_ear[0] * frame_w, r_ear[1] * frame_h])

        shoulder_span_px = math.hypot(r_sh_px[0] - l_sh_px[0], r_sh_px[1] - l_sh_px[1])
        if shoulder_span_px < max(15.0, frame_w * 0.04):
            return None

        # ===== NECK ANGLE =====
        if ear_l_ok and ear_r_ok:
            head_y_px = (l_ear_px[1] + r_ear_px[1]) / 2.0
        else:
            head_y_px = nose_px[1]
        rise_px = max(1.0, sh_mid_px[1] - head_y_px)

        nose_lateral_px = abs(nose_px[0] - sh_mid_px[0])

        frontal_lean_deg = math.degrees(
            math.atan2(nose_lateral_px * 1.7, rise_px)
        )
        frontal_lean_deg = min(70.0, frontal_lean_deg)

        ref_rise_px = shoulder_span_px * 0.55
        if rise_px <= 2.0:
            slouch_deg = 55.0
        else:
            slouch_ratio = rise_px / ref_rise_px
            drop_fraction = max(0.0, 1.0 - slouch_ratio)
            slouch_deg = math.degrees(math.atan(drop_fraction * 1.8))
            slouch_deg = min(65.0, slouch_deg)

        nose_forward_deg = 0.0
        if ear_l_ok and ear_r_ok and nose_ok:
            ear_mid_y_px = (l_ear_px[1] + r_ear_px[1]) / 2.0
            nose_drop_norm = (nose_px[1] - ear_mid_y_px) / shoulder_span_px
            if nose_drop_norm > 0.02:
                nose_forward_deg = min(25.0, (nose_drop_norm - 0.02) * 65.0)
            ear_mid_z = (l_ear[2] + r_ear[2]) / 2.0
            nose_z_forward = ear_mid_z - nose_pt[2]
            if nose_z_forward > 0.04:
                nose_forward_deg = max(
                    nose_forward_deg,
                    min(22.0, (nose_z_forward - 0.04) * 90.0),
                )

        raw_neck_angle = math.sqrt(
            (frontal_lean_deg * 1.0) ** 2
            + (slouch_deg * 1.4) ** 2
            + (nose_forward_deg * 1.5) ** 2
        )
        raw_neck_angle = max(0.0, min(80.0, raw_neck_angle))

        # ===== SHOULDER ANGLE (SIGNED) =====
        d_sh_x = r_sh_px[0] - l_sh_px[0]
        d_sh_y = r_sh_px[1] - l_sh_px[1]
        raw_shoulder_angle_signed = math.degrees(
            math.atan2(d_sh_y, max(1e-5, abs(d_sh_x)))
        )
        raw_shoulder_angle_signed = max(-45.0, min(45.0, raw_shoulder_angle_signed))

        self._smooth_neck = self._median_ema(
            self._neck_buf, self._smooth_neck, raw_neck_angle
        )
        self._smooth_shoulder = self._median_ema(
            self._shoulder_buf, self._smooth_shoulder, raw_shoulder_angle_signed
        )

        neck_angle = self._smooth_neck
        shoulder_angle_signed = self._smooth_shoulder
        shoulder_angle_magnitude = abs(shoulder_angle_signed)

        shoulder_span_norm = shoulder_span_px / float(frame_w)

        # face_span_norm = jarak antar-telinga di frame (proxy jarak muka→kamera)
        # Kalau muka maju ke kamera, telinga makin berjauhan di gambar → face_span naik.
        # Kalau user turn head sideways (ear visibility drop), fallback ke 0.0.
                # ===== FACE PROXIMITY SIGNALS =====
        # ear_span: bisa terhalang earcup headset gaming
        if ear_l_ok and ear_r_ok:
            ear_span_px = math.hypot(
                r_ear_px[0] - l_ear_px[0], r_ear_px[1] - l_ear_px[1]
            )
            face_span_norm = ear_span_px / float(frame_w)
        else:
            face_span_norm = 0.0

        # eye_span: jarak outer corner mata (landmark 3 & 6), TIDAK pernah terhalang headset
        # Kedua span ini scale 1:1 dengan jarak muka → kamera.
        # Rasio current/baseline dari keduanya bisa saling melengkapi.
        l_eye_outer = landmarks[3]
        r_eye_outer = landmarks[6]
        eye_l_ok = vis(l_eye_outer) > 0.35
        eye_r_ok = vis(r_eye_outer) > 0.35
        if eye_l_ok and eye_r_ok:
            l_eye_px = np.array([l_eye_outer.x * frame_w, l_eye_outer.y * frame_h])
            r_eye_px = np.array([r_eye_outer.x * frame_w, r_eye_outer.y * frame_h])
            eye_span_px = math.hypot(r_eye_px[0] - l_eye_px[0], r_eye_px[1] - l_eye_px[1])
            eye_span_norm = eye_span_px / float(frame_w)
        else:
            eye_span_norm = 0.0

        def get_pt(idx):
            pt = landmarks[idx]
            return (pt.x, pt.y) if vis(pt) > 0.2 else None

        return {
            "neck_angle": round(neck_angle, 1),
            "shoulder_angle": round(shoulder_angle_magnitude, 1),
            "shoulder_angle_signed": round(shoulder_angle_signed, 1),
            "head_point": (head_pt[0], head_pt[1]),
            "shoulder_mid": (shoulder_mid[0], shoulder_mid[1]),
            "left_shoulder": (l_sh[0], l_sh[1]),
            "right_shoulder": (r_sh[0], r_sh[1]),
            "nose": (nose_pt[0], nose_pt[1]),
            "shoulder_span_norm": round(shoulder_span_norm, 4),
            "face_span_norm": round(face_span_norm, 4),
            "eye_span_norm": round(eye_span_norm, 4),
            "left_elbow": get_pt(13),
            "right_elbow": get_pt(14),
            "left_wrist": get_pt(15),
            "right_wrist": get_pt(16),
            "left_hip": get_pt(23),
            "right_hip": get_pt(24),
        }
import time
import numpy as np
from typing import List, Optional, Tuple


class BaselineCalibrator:
    MIN_VALID_NECK = 3.0
    MAX_VALID_NECK = 30.0
    MIN_VALID_SHOULDER = -8.0
    MAX_VALID_SHOULDER = 8.0

    def __init__(self, duration_seconds: float = 10.0, min_samples: int = 15):
        self.duration_seconds = duration_seconds
        self.min_samples = min_samples
        self.is_calibrating = False
        self.start_time: Optional[float] = None
        self.neck_samples: List[float] = []
        self.shoulder_samples: List[float] = []
        self.shoulder_span_samples: List[float] = []
        self.face_span_samples: List[float] = []
        self.eye_span_samples: List[float] = []

        self.baseline_neck: float = 0.0
        self.baseline_shoulder: float = 0.0
        self.baseline_shoulder_signed: float = 0.0
        self.baseline_shoulder_span: float = 0.0
        self.baseline_face_span: float = 0.0
        self.baseline_eye_span: float = 0.0                 
        self.is_calibrated: bool = False

        self.calibration_quality: str = "unknown"
        self.calibration_warning: Optional[str] = None

    def start_calibration(self):
        self.neck_samples.clear()
        self.shoulder_samples.clear()
        self.shoulder_span_samples.clear()
        self.face_span_samples.clear()
        self.eye_span_samples.clear()                    
        self.start_time = time.time()
        self.is_calibrating = True
        self.calibration_quality = "unknown"
        self.calibration_warning = None

    def cancel_calibration(self):
        self.is_calibrating = False
        self.start_time = None
        self.neck_samples.clear()
        self.shoulder_samples.clear()
        self.shoulder_span_samples.clear()
        self.face_span_samples.clear()
        self.eye_span_samples.clear()                 

    def process_frame(
        self,
        raw_neck: float,
        raw_shoulder_signed: float,
        raw_shoulder_span: float = 0.0,
        raw_face_span: float = 0.0,
        raw_eye_span: float = 0.0,                         
    ) -> Tuple[bool, float, Optional[Tuple[float, float]]]:
        if not self.is_calibrating or self.start_time is None:
            return False, 0.0, None

        elapsed = time.time() - self.start_time
        progress = min(1.0, elapsed / self.duration_seconds)

        self.neck_samples.append(raw_neck)
        self.shoulder_samples.append(raw_shoulder_signed)
        self.shoulder_span_samples.append(raw_shoulder_span)
        self.face_span_samples.append(raw_face_span)   
        self.eye_span_samples.append(raw_eye_span)

        if elapsed >= self.duration_seconds:
            self.is_calibrating = False
            if len(self.neck_samples) >= self.min_samples:
                neck_arr = np.array(self.neck_samples)
                shoulder_arr = np.array(self.shoulder_samples)
                span_arr = np.array(self.shoulder_span_samples)
                face_arr = np.array(self.face_span_samples)
                eye_arr = np.array(self.eye_span_samples)

                p10_n, p90_n = np.percentile(neck_arr, [10, 90])
                p10_s, p90_s = np.percentile(shoulder_arr, [10, 90])

                filtered_neck = neck_arr[(neck_arr >= p10_n) & (neck_arr <= p90_n)]
                filtered_shoulder = shoulder_arr[(shoulder_arr >= p10_s) & (shoulder_arr <= p90_s)]

                raw_baseline_neck = (
                    float(np.mean(filtered_neck))
                    if len(filtered_neck) > 0
                    else float(np.mean(neck_arr))
                )
                raw_baseline_shoulder_signed = (
                    float(np.mean(filtered_shoulder))
                    if len(filtered_shoulder) > 0
                    else float(np.mean(shoulder_arr))
                )

                self.calibration_quality = "good"
                self.calibration_warning = None

                if raw_baseline_neck < self.MIN_VALID_NECK:
                    self.calibration_quality = "suspect_upright"
                    self.calibration_warning = (
                        f"Baseline leher terlalu kecil ({raw_baseline_neck:.1f}°). "
                        f"Apakah Anda melihat kamera saat kalibrasi? "
                        f"Coba ulangi sambil melihat ke layar seperti biasa."
                    )
                    raw_baseline_neck = max(self.MIN_VALID_NECK, raw_baseline_neck)

                if raw_baseline_neck > self.MAX_VALID_NECK:
                    self.calibration_quality = "suspect_slouch"
                    self.calibration_warning = (
                        f"Postur saat kalibrasi terdeteksi slouch ({raw_baseline_neck:.1f}°). "
                        f"Baseline dipangkas ke {self.MAX_VALID_NECK:.1f}° agar sistem tetap sensitif. "
                        f"Untuk akurasi terbaik, ulangi kalibrasi sambil duduk tegak natural."
                    )
                    raw_baseline_neck = self.MAX_VALID_NECK

                if abs(raw_baseline_shoulder_signed) > self.MAX_VALID_SHOULDER:
                    self.calibration_quality = "suspect_tilted"
                    self.calibration_warning = (
                        f"Bahu terdeteksi miring saat kalibrasi ({raw_baseline_shoulder_signed:.1f}°). "
                        f"Baseline dipangkas ke ±{self.MAX_VALID_SHOULDER:.1f}°. "
                        f"Coba ulangi kalibrasi dengan bahu serata mungkin."
                    )
                    raw_baseline_shoulder_signed = np.clip(
                        raw_baseline_shoulder_signed,
                        self.MIN_VALID_SHOULDER,
                        self.MAX_VALID_SHOULDER,
                    )

                self.baseline_neck = float(raw_baseline_neck)
                self.baseline_shoulder_signed = float(raw_baseline_shoulder_signed)
                self.baseline_shoulder = abs(self.baseline_shoulder_signed)

                valid_spans = span_arr[span_arr > 1e-4]
                self.baseline_shoulder_span = (
                    float(np.median(valid_spans)) if len(valid_spans) > 0 else 0.0
                )

                # baseline face_span
                valid_faces = face_arr[face_arr > 1e-4]
                self.baseline_face_span = (
                    float(np.median(valid_faces)) if len(valid_faces) > 0 else 0.0
                )
             # baseline eye_span
                valid_eyes = eye_arr[eye_arr > 1e-4]
                self.baseline_eye_span = (
                    float(np.median(valid_eyes)) if len(valid_eyes) > 0 else 0.0
                )

                self.is_calibrated = True
                return True, 1.0, (self.baseline_neck, self.baseline_shoulder)
            else:
                self.calibration_quality = "failed"
                self.calibration_warning = (
                    "Tidak cukup frame terdeteksi selama kalibrasi. "
                    "Pastikan wajah & bahu terlihat jelas di kamera."
                )
                return True, 1.0, None

        return False, progress, None

    def get_effective_deviation(
        self, raw_neck: float, raw_shoulder_signed: float
    ) -> Tuple[float, float]:
        if not self.is_calibrated:
            return raw_neck, abs(raw_shoulder_signed)

        neck_dev = max(0.0, raw_neck - self.baseline_neck - 2.5)
        shoulder_dev = max(
            0.0,
            abs(raw_shoulder_signed - self.baseline_shoulder_signed) - 2.0
        )
        return neck_dev, shoulder_dev

    def get_proximity_ratio(
        self,
        current_shoulder_span: float,
        current_face_span: Optional[float] = None,
        current_eye_span: Optional[float] = None,          
    ) -> float:
        """
        Rasio jarak user ke kamera vs baseline. Diambil MAX dari tiga sinyal:
          - shoulder_ratio: seluruh badan maju → bahu makin lebar
          - face_ratio: telinga makin berjauhan (bisa terhalang headset)
          - eye_ratio: outer-corner mata (SELALU terlihat, tidak terhalang headset)
        Yang mana yang lebih sensitif, itu yang dipakai.
        """
        if not self.is_calibrated:
            return 1.0

        shoulder_ratio = 1.0
        if self.baseline_shoulder_span > 1e-4 and current_shoulder_span > 1e-4:
            shoulder_ratio = current_shoulder_span / self.baseline_shoulder_span

        face_ratio = 1.0
        if (
            current_face_span is not None
            and self.baseline_face_span > 1e-4
            and current_face_span > 1e-4
        ):
            face_ratio = current_face_span / self.baseline_face_span

        eye_ratio = 1.0                                     
        if (                                               
            current_eye_span is not None                    
            and self.baseline_eye_span > 1e-4                
            and current_eye_span > 1e-4                      
        ):                                                   
            eye_ratio = current_eye_span / self.baseline_eye_span  

        return float(max(shoulder_ratio, face_ratio, eye_ratio))
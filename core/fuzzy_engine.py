import numpy as np
from typing import Dict, Tuple


def trimf(x: np.ndarray, params: list) -> np.ndarray:
    a, b, c = params
    y = np.zeros_like(x, dtype=float)
    if a != b:
        idx1 = np.logical_and(a <= x, x <= b)
        y[idx1] = (x[idx1] - a) / (b - a)
    else:
        y[x <= b] = 1.0
    if b != c:
        idx2 = np.logical_and(b <= x, x <= c)
        y[idx2] = (c - x[idx2]) / (c - b)
    else:
        y[x >= b] = 1.0
    y[x == b] = 1.0
    return np.clip(y, 0.0, 1.0)


def trapmf(x: np.ndarray, params: list) -> np.ndarray:
    a, b, c, d = params
    y = np.zeros_like(x, dtype=float)
    if a != b:
        idx1 = np.logical_and(a <= x, x < b)
        y[idx1] = (x[idx1] - a) / (b - a)
    else:
        y[x < b] = 1.0
    idx2 = np.logical_and(b <= x, x <= c)
    y[idx2] = 1.0
    if c != d:
        idx3 = np.logical_and(c < x, x <= d)
        y[idx3] = (d - x[idx3]) / (d - c)
    else:
        y[x > c] = 1.0
    return np.clip(y, 0.0, 1.0)


class MamdaniFuzzyEngine:
    def __init__(self):
        self.u_neck = np.linspace(0, 60, 601)
        self.u_shoulder = np.linspace(0, 40, 401)
        self.u_duration = np.linspace(0, 120, 1201)
        self.u_risk = np.linspace(0, 100, 1001)

        self.mf_risk_aman = trapmf(self.u_risk, [0, 0, 20, 32])
        self.mf_risk_waspada = trimf(self.u_risk, [25, 45, 65])
        self.mf_risk_bahaya = trapmf(self.u_risk, [58, 78, 100, 100])

    def fuzzify_neck(self, val: float) -> Dict[str, float]:
        val = float(np.clip(val, 0, 60))
        return {
            "ideal": float(trapmf(np.array([val]), [0, 0, 4, 10])[0]),
            "cukup": float(trimf(np.array([val]), [8, 12, 18])[0]),
            "tajam": float(trapmf(np.array([val]), [15, 21, 60, 60])[0]),
        }

    def fuzzify_shoulder(self, val: float) -> Dict[str, float]:
        val = float(np.clip(val, 0, 40))
        return {
            "simetris": float(trapmf(np.array([val]), [0, 0, 1.5, 4])[0]),
            "sedang": float(trimf(np.array([val]), [2, 5, 8])[0]),
            "berat": float(trapmf(np.array([val]), [6, 10, 40, 40])[0]),
        }

    def fuzzify_duration(self, val: float) -> Dict[str, float]:
        val = float(np.clip(val, 0, 120))
        return {
            "singkat": float(trapmf(np.array([val]), [0, 0, 4, 8])[0]),
            "sedang": float(trimf(np.array([val]), [5, 15, 25])[0]),
            "lama": float(trapmf(np.array([val]), [20, 35, 120, 120])[0]),
        }

    def evaluate(
        self,
        neck_deg: float,
        shoulder_deg: float,
        duration_sec: float,
        proximity_ratio: float = 1.0,
    ) -> Tuple[float, str]:
        n_mf = self.fuzzify_neck(neck_deg)
        s_mf = self.fuzzify_shoulder(shoulder_deg)
        d_mf = self.fuzzify_duration(duration_sec)

        # Aman
        r1 = min(n_mf["ideal"], s_mf["simetris"])
        r2 = min(n_mf["ideal"], s_mf["sedang"], d_mf["singkat"])

        # Waspada
        r3 = min(n_mf["ideal"], s_mf["sedang"], max(d_mf["sedang"], d_mf["lama"]))
        r4 = min(n_mf["cukup"], d_mf["singkat"])
        r5 = min(n_mf["cukup"], d_mf["sedang"])
        r6 = min(n_mf["cukup"], d_mf["lama"])
        r7 = min(n_mf["tajam"], d_mf["singkat"])
        r10 = min(s_mf["berat"], d_mf["singkat"])

        # Bahaya
        r8 = min(n_mf["tajam"], max(d_mf["sedang"], d_mf["lama"]))
        r9 = min(s_mf["berat"], max(d_mf["sedang"], d_mf["lama"]))

        rule_aman = max(r1, r2)
        rule_waspada = max(r3, r4, r5, r6, r7, r10)
        rule_bahaya = max(r8, r9)

        agg_risk = np.maximum(
            np.minimum(rule_aman, self.mf_risk_aman),
            np.maximum(
                np.minimum(rule_waspada, self.mf_risk_waspada),
                np.minimum(rule_bahaya, self.mf_risk_bahaya),
            ),
        )

        sum_agg = np.sum(agg_risk)
        crisp_score = (
            0.0 if sum_agg == 0
            else float(np.sum(agg_risk * self.u_risk) / sum_agg)
        )

        # Proximity boost (← v7: threshold 1.10, faktor 250 — lebih sensitif)
        if proximity_ratio is not None and proximity_ratio > 1.04:
            boost = min(85.0, (proximity_ratio - 1.10) * 420.0)
            crisp_score = min(100.0, crisp_score + boost)

        crisp_score = float(np.clip(crisp_score, 0.0, 100.0))

        if crisp_score < 30.0:
            category = "Aman"
        elif crisp_score < 65.0:
            category = "Waspada"
        else:
            category = "Bahaya"

        return round(crisp_score, 1), category
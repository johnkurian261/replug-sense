"""Mission F: Replug Sense V2 modular sensing engine & state machine.

Preserves V1 (sense.py) intact for direct A/B comparison.
Implements robust features (MAD, IQR, robust step, lag-1 autocorr, band energy),
adaptive EMA baseline for drift compensation, hysteresis + debounced state machine
with separate output states, and optional dual-radio fusion (Mission E).
"""
from collections import deque
import json
import math
import statistics as st
from pathlib import Path
from sense import ROOT, confirmed, key, signal, values

STATES = (
    "Quiet",
    "Motion detected",
    "Possible stationary occupancy",
    "Unknown",
    "Sensor unavailable",
    "Calibration required",
)

FEATURES_V2 = (
    "median",
    "mad_sigma",
    "iqr",
    "sd",
    "robust_step",
    "derivative_mean",
    "lag1_autocorr",
    "band_energy",
    "unique_count",
    "transition_hz",
)


def _quantile_sorted(s, q):
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def window_features_v2(times, values_seq):
    n = len(values_seq)
    sx = sorted(values_seq)
    med = st.median(sx)
    iqr = _quantile_sorted(sx, 0.75) - _quantile_sorted(sx, 0.25)
    mad_sigma = 1.4826 * st.median(abs(v - med) for v in values_seq)
    mu = st.mean(values_seq)
    var = st.pvariance(values_seq)
    sd = math.sqrt(var)
    half = n // 2
    robust_step = abs(st.median(values_seq[:half]) - st.median(values_seq[half:]))

    gaps = [max(b - a, 1e-6) for a, b in zip(times, times[1:])]
    deriv_mean = st.mean(abs(b - a) / dt for a, b, dt in zip(values_seq, values_seq[1:], gaps))
    transitions = sum(1 for a, b in zip(values_seq, values_seq[1:]) if abs(b - a) > 1e-9)
    span = max(times[-1] - times[0], 1e-6)
    transition_hz = transitions / span

    if var > 1e-12:
        num = sum((values_seq[i] - mu) * (values_seq[i + 1] - mu) for i in range(n - 1))
        denom = sum((v - mu) ** 2 for v in values_seq)
        lag1 = num / denom
    else:
        lag1 = 1.0

    energy = 0.0
    for freq in (0.5, 1.0):
        phases = [math.tau * freq * (t - times[0]) for t in times[1:]]
        weights = [dt * (v - mu) / span for dt, v in zip(gaps, values_seq[1:])]
        energy += sum(w * math.cos(p) for w, p in zip(weights, phases)) ** 2
        energy += sum(w * math.sin(p) for w, p in zip(weights, phases)) ** 2

    uniq = len({round(v, 6) for v in sx})
    return {
        "median": med,
        "mad_sigma": mad_sigma,
        "iqr": iqr,
        "sd": sd,
        "robust_step": robust_step,
        "derivative_mean": deriv_mean,
        "lag1_autocorr": lag1,
        "band_energy": energy,
        "unique_count": uniq,
        "transition_hz": transition_hz,
    }


def train_v2(paths):
    """Calibrate V2 model from confirmed empty training trials."""
    rows_feats = []
    context = None
    sessions = set()
    for path in paths:
        if not confirmed(path):
            continue
        w = WindowV2()
        for row in values(path):
            if row.get("split") != "train" or row.get("label") != "empty":
                continue
            f = w.add(row)
            if f is None:
                continue
            if not row.get("bssid") or not row.get("channel"):
                raise ValueError("Calibration needs a known AP and channel.")
            if context and context != w.key:
                raise ValueError("Select empty training trials from one placement, AP and signal source.")
            context = w.key
            sessions.add(row["session"])
            rows_feats.append(f)

    if len(rows_feats) < 100:
        raise ValueError("Need 100 valid rolling windows from confirmed empty training trials.")

    center = st.median(f["median"] for f in rows_feats)
    shifts = sorted(abs(f["median"] - center) for f in rows_feats)

    def p99(vals, floor):
        s = sorted(vals)
        return max(floor, s[int(0.99 * (len(s) - 1))])

    # Floors prevent hyper-flat near-router baselines (e.g. -37 dBm) from
    # triggering on 1 dB quantization toggles during stationary presence.
    limits = {
        "shift": p99(shifts, 1.5),
        "sd": p99([f["sd"] for f in rows_feats], 0.90),
        "mad_sigma": p99([f["mad_sigma"] for f in rows_feats], 1.10),
        "iqr": p99([f["iqr"] for f in rows_feats], 1.50),
        "robust_step": p99([f["robust_step"] for f in rows_feats], 1.25),
        "band_energy": p99([f["band_energy"] for f in rows_feats], 0.25),
    }
    return {
        "version": 2,
        "context": context,
        "center": center,
        "limits": limits,
        "sessions": sorted(sessions),
    }


class WindowV2:
    def __init__(self, window_s=4.0, min_samples=16, min_span=3.7, max_gap=0.55):
        self.samples = deque()
        self.key = None
        self.window_s = window_s
        self.min_samples = min_samples
        self.min_span = min_span
        self.max_gap = max_gap

    def add(self, row):
        val, _ = signal(row)
        t = row["t"]
        k = key(row)
        if self.key != k or (self.samples and not 0 < t - self.samples[-1][0] <= self.max_gap):
            self.samples.clear()
        self.key = k
        if val is None or row.get("state") != 1:
            self.samples.clear()
            return None
        self.samples.append((t, float(val)))
        while t - self.samples[0][0] > self.window_s + 0.1:
            self.samples.popleft()
        if len(self.samples) < self.min_samples or t - self.samples[0][0] < self.min_span:
            return None
        times, vals = zip(*self.samples)
        return window_features_v2(times, vals)


class DetectorV2:
    """Stateful V2 detector with hysteresis, debouncing, and adaptive drift baseline."""

    def __init__(
        self,
        model,
        enter_ratio=1.0,
        exit_ratio=0.75,
        enter_confirm=2,
        hangover_s=1.5,
        occupancy_hold_s=15.0,
        drift_alpha=0.015,
    ):
        self.model = model
        self.enter_ratio = enter_ratio
        self.exit_ratio = exit_ratio
        self.enter_confirm = enter_confirm
        self.hangover_s = hangover_s
        self.occupancy_hold_s = occupancy_hold_s
        self.drift_alpha = drift_alpha

        self.window = WindowV2()
        self.baseline = model["center"] if model else None
        self.motion_active = False
        self.consec_above = 0
        self.last_motion_t = None
        self.last_above_t = None

    def update(self, row):
        if row.get("state") != 1:
            self.window.add(row)
            self.motion_active = False
            self.consec_above = 0
            return "Sensor unavailable", 0.0, None

        if not self.model:
            self.window.add(row)
            return "Calibration required", 0.0, None

        f = self.window.add(row)
        if self.window.key != self.model["context"]:
            self.motion_active = False
            self.consec_above = 0
            return "Unknown", 0.0, None

        if f is None:
            return "Unknown", 0.0, None

        lim = self.model["limits"]
        t = row["t"]

        # Dynamic motion score: emphasizes sustained spread/energy/step rather than
        # raw 1-dB quantization derivative toggles.
        sd_r = f["sd"] / lim["sd"]
        iqr_r = f["iqr"] / lim["iqr"]
        step_r = f["robust_step"] / lim["robust_step"]
        energy_r = f["band_energy"] / lim["band_energy"]
        mad_r = f["mad_sigma"] / lim["mad_sigma"]

        # Require either strong spread (sd or iqr) or step+energy; lag1_autocorr < -0.35
        # indicates rapid 1-dB alternating toggle noise rather than coherent walking.
        toggle_penalty = 0.85 if f["lag1_autocorr"] < -0.35 else 1.0
        dyn_score = toggle_penalty * max(sd_r, 0.85 * step_r, 0.85 * energy_r, 0.5 * (mad_r + iqr_r))

        shift = abs(f["median"] - self.baseline)
        shift_r = shift / lim["shift"]

        if not self.motion_active:
            if dyn_score > self.enter_ratio:
                self.consec_above += 1
                if self.consec_above >= self.enter_confirm:
                    self.motion_active = True
                    self.last_above_t = t
                    self.last_motion_t = t
            else:
                self.consec_above = 0
        else:
            if dyn_score > self.exit_ratio:
                self.last_above_t = t
                self.last_motion_t = t
            elif self.last_above_t is not None and (t - self.last_above_t) > self.hangover_s:
                self.motion_active = False
                self.consec_above = 0

        # Slow adaptive baseline only when clearly quiet and not displaced
        if not self.motion_active and dyn_score < 0.6 and shift_r < 0.8:
            self.baseline = (1.0 - self.drift_alpha) * self.baseline + self.drift_alpha * f["median"]

        # Data-quality-aware confidence
        freshness_factor = min(1.0, max(0.3, f["transition_hz"] / 0.5)) if f["unique_count"] > 1 else 0.25

        if self.motion_active:
            conf = min(1.0, max(0.1, (dyn_score - self.exit_ratio) / 1.2) * freshness_factor)
            return "Motion detected", round(conf, 3), {"dyn_score": dyn_score, "shift_r": shift_r, **f}

        recent_motion = self.last_motion_t is not None and (t - self.last_motion_t) <= self.occupancy_hold_s
        if shift_r >= 1.0 or recent_motion:
            conf = min(0.85, max(0.15, 0.5 * min(shift_r, 1.5) * freshness_factor))
            return "Possible stationary occupancy", round(conf, 3), {"dyn_score": dyn_score, "shift_r": shift_r, **f}

        conf = min(1.0, max(0.2, (1.0 - dyn_score) * freshness_factor))
        return "Quiet", round(conf, 3), {"dyn_score": dyn_score, "shift_r": shift_r, **f}


def load_model_v2():
    path = ROOT / "calibration_v2.json"
    return json.loads(path.read_text()) if path.exists() else None


class DualRadioFusionV2:
    """Frozen V2 dual-radio fusion combining independent USB + internal detectors.

    Computes differential RSSI (usb - internal) for common-mode drift awareness
    and fuses per-radio dynamic scores with weighted confidence.
    """

    def __init__(self, model_usb, model_internal, w_usb=0.55, w_internal=0.45):
        self.det_usb = DetectorV2(model_usb) if model_usb else None
        self.det_int = DetectorV2(model_internal) if model_internal else None
        self.w_usb = w_usb
        self.w_int = w_internal
        self.diff_baseline = None
        self.motion_active = False
        self.consec_above = 0
        self.last_above_t = None
        self.last_motion_t = None

    def update(self, usb_row, int_row):
        su, cu, fu = self.det_usb.update(usb_row) if (self.det_usb and usb_row) else ("Sensor unavailable", 0.0, None)
        si, ci, fi = self.det_int.update(int_row) if (self.det_int and int_row) else ("Sensor unavailable", 0.0, None)

        avail_u = fu is not None
        avail_i = fi is not None
        if not avail_u and not avail_i:
            # Propagate unavailability / warmup / calibration state
            if "Calibration required" in (su, si):
                return "Calibration required", 0.0, {"usb": su, "internal": si}
            if "Unknown" in (su, si):
                return "Unknown", 0.0, {"usb": su, "internal": si}
            return "Sensor unavailable", 0.0, {"usb": su, "internal": si}

        # Fallback to single-radio if only one is scorable
        if avail_u and not avail_i:
            return su, cu, {"mode": "usb_fallback", "usb": fu}
        if avail_i and not avail_u:
            return si, ci, {"mode": "internal_fallback", "internal": fi}

        # Both radios scorable: fuse dynamic scores + differential RSSI
        t = usb_row["t"]
        du = fu["dyn_score"]
        di = fi["dyn_score"]
        both_active = (du > 1.0) and (di > 1.0)
        fused_dyn = (self.w_usb * du + self.w_int * di) * (1.15 if both_active else 1.0)
        # Allow strong single-link crossing if one link is clearly disturbed
        fused_dyn = max(fused_dyn, 0.85 * max(du, di))

        diff_med = fu["median"] - fi["median"]
        if self.diff_baseline is None:
            self.diff_baseline = diff_med
        diff_shift = abs(diff_med - self.diff_baseline)

        if not self.motion_active:
            if fused_dyn > 1.0:
                self.consec_above += 1
                if self.consec_above >= 2:
                    self.motion_active = True
                    self.last_above_t = t
                    self.last_motion_t = t
            else:
                self.consec_above = 0
        else:
            if fused_dyn > 0.75:
                self.last_above_t = t
                self.last_motion_t = t
            elif self.last_above_t is not None and (t - self.last_above_t) > 1.5:
                self.motion_active = False
                self.consec_above = 0

        if not self.motion_active and fused_dyn < 0.6:
            self.diff_baseline = 0.985 * self.diff_baseline + 0.015 * diff_med

        meta = {
            "mode": "dual_fusion",
            "fused_dyn": round(fused_dyn, 3),
            "usb_dyn": round(du, 3),
            "int_dyn": round(di, 3),
            "diff_shift": round(diff_shift, 3),
        }

        if self.motion_active:
            conf = min(1.0, max(0.2, 0.5 * (cu + ci) + (0.15 if both_active else 0.0)))
            return "Motion detected", round(conf, 3), meta

        recent = self.last_motion_t is not None and (t - self.last_motion_t) <= 15.0
        if su == "Possible stationary occupancy" or si == "Possible stationary occupancy" or diff_shift >= 1.5 or recent:
            conf = min(0.85, max(0.2, 0.5 * (cu + ci)))
            return "Possible stationary occupancy", round(conf, 3), meta

        return "Quiet", round(min(1.0, 0.5 * (cu + ci)), 3), meta


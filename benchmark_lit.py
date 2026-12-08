"""Benchmark literature-inspired RSSI algorithms (Haar DWT, Tapered Spectral Ratio, CUSUM)
against Replug Sense V1 and V2 on existing physical recordings.
"""
from collections import Counter
import math
import pathlib
import statistics as st
from sense import Window, confirmed, decision, train, values
from sense_v2 import DetectorV2, WindowV2, train_v2


def haar_d2_energy(vals):
    """2-level Haar wavelet detail energy (0.8s timescale), ignoring 0.2s 1-dB toggles."""
    n = len(vals)
    if n < 8:
        return 0.0
    # Level 1 approximation (2-sample averages -> 0.4s)
    a1 = [(vals[i] + vals[i + 1]) * 0.5 for i in range(0, n - 1, 2)]
    if len(a1) < 4:
        return 0.0
    # Level 2 detail (differences of 0.4s averages -> 0.8s gait timescale)
    d2 = [(a1[i + 1] - a1[i]) * 0.7071 for i in range(0, len(a1) - 1, 2)]
    return st.mean(v * v for v in d2) if d2 else 0.0


def tapered_gait_power(times, vals):
    """Hann-tapered projection power in 0.35-1.5 Hz human gait band (DPSS/WiRSSI-inspired)."""
    n = len(vals)
    mu = st.mean(vals)
    span = max(times[-1] - times[0], 1e-6)
    power = 0.0
    for freq in (0.4, 0.75, 1.1, 1.45):
        re, im = 0.0, 0.0
        for j in range(1, n):
            hann = 0.5 * (1.0 - math.cos(math.tau * j / (n - 1)))
            phase = math.tau * freq * (times[j] - times[0])
            w = hann * (times[j] - times[j - 1]) / span
            re += w * (vals[j] - mu) * math.cos(phase)
            im += w * (vals[j] - mu) * math.sin(phase)
        power += re * re + im * im
    return power


def eval_literature(place, tr, te):
    # Calibrate 99th percentile on empty training windows
    w_tr = WindowV2()
    d2_empty, spec_empty = [], []
    for p in tr:
        for r in values(p):
            if r.get("split") != "train" or r.get("label") != "empty":
                continue
            if w_tr.add(r) is not None:
                ts, vs = zip(*w_tr.samples)
                d2_empty.append(haar_d2_energy(vs))
                spec_empty.append(tapered_gait_power(ts, vs))

    d2_lim = max(0.35, sorted(d2_empty)[int(0.99 * (len(d2_empty) - 1))])
    spec_lim = max(0.08, sorted(spec_empty)[int(0.99 * (len(spec_empty) - 1))])

    for method in ("haar_d2", "tapered_gait", "haar_plus_gait_hyst"):
        c = Counter()
        for p in te:
            rows = list(values(p))
            truth = rows[0]["label"] in ("walk_path", "walk_off_path", "enter", "leave")
            w = WindowV2()
            active = False
            consec = 0
            for r in rows:
                if w.add(r) is None:
                    c["unknown"] += 1
                    continue
                ts, vs = zip(*w.samples)
                d2_r = haar_d2_energy(vs) / d2_lim
                sp_r = tapered_gait_power(ts, vs) / spec_lim
                if method == "haar_d2":
                    pred = d2_r > 1.0
                elif method == "tapered_gait":
                    pred = sp_r > 1.0
                else:
                    score = max(d2_r, sp_r)
                    if not active:
                        consec = consec + 1 if score > 1.0 else 0
                        if consec >= 2:
                            active = True
                    elif score <= 0.75:
                        active = False
                        consec = 0
                    pred = active
                c["tp" if (truth and pred) else "fp" if (not truth and pred) else "fn" if (truth and not pred) else "tn"] += 1
        tp, fp, tn, fn = c["tp"], c["fp"], c["tn"], c["fn"]
        prec = tp / (tp + fp) if (tp + fp) else 0
        rec = tp / (tp + fn) if (tp + fn) else 0
        fpr = fp / (fp + tn) if (fp + tn) else 0
        bal = 0.5 * (rec + (1 - fpr))
        print(f"{place:12s} | {method:20s} | TP={tp:3d} FN={fn:3d} FP={fp:3d} TN={tn:3d} | Prec={prec:.3f} Rec={rec:.3f} FPR={fpr:.3f} BalAcc={bal:.3f}")


if __name__ == "__main__":
    for place in ("initial", "repositioned"):
        all_p = sorted([p for p in pathlib.Path("sessions").glob("*.jsonl") if confirmed(p) and list(values(p))[0]["placement"] == place])
        tr = [p for p in all_p if list(values(p))[0]["split"] == "train"]
        te = [p for p in all_p if list(values(p))[0]["split"] == "test"]
        eval_literature(place, tr, te)

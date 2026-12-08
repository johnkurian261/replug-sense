"""Replug Sense V3 — Frozen 10-Method Comparison & Feature Ablation Evaluator.

Compares on the same Linux PHY recordings (separating CCK and OFDM/HT):
  1. V1 baseline logic (on RSSI)
  2. V2 signal processing (on RSSI)
  3. V3 Linux per-packet RSSI only
  4. V3 RSSI + AGC
  5. V3 RSSI + EVM (OFDM/HT only)
  6. V3 RSSI + SNR (OFDM/HT only)
  7. V3 RSSI + CFO (OFDM/HT only)
  8. V3 RSSI + scalar stream_csi (OFDM/HT only)
  9. V3 All validated PHY measurements
 10. V3 Hybrid PHY + Haar DWT + Tapered Gait spectral

Also computes Pearson correlation between RSSI and each PHY feature to test
whether AGC/EVM/SNR/CFO/scalar-CSI provide independent motion information.
"""
import argparse
from collections import Counter, deque
import json
import math
from pathlib import Path
import statistics as st

from sense import Window, confirmed, decision, values
from sense_v2 import DetectorV2, WindowV2
from benchmark_lit import haar_d2_energy, tapered_gait_power

POSITIVE = {"enter", "leave", "walk_path", "walk_off_path"}
QUIET = {"empty", "stand_still", "sit_still", "fan", "door"}

METHODS = (
    "1_V1_rssi",
    "2_V2_rssi",
    "3_V3_rssi_only",
    "4_V3_rssi_agc",
    "5_V3_rssi_evm",
    "6_V3_rssi_snr",
    "7_V3_rssi_cfo",
    "8_V3_rssi_csi_scalar",
    "9_V3_all_phy",
    "10_V3_hybrid_spectral_wavelet",
)


def _pearson(xs, ys):
    if len(xs) < 5 or len(xs) != len(ys):
        return None
    mx, my = st.mean(xs), st.mean(ys)
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    den = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    return round(sum(a * b for a, b in zip(dx, dy)) / den, 3) if den > 1e-12 else 0.0


def _phy_independence_report(rows):
    ofdm = [r for r in rows if r.get("modulation") == "OFDM/HT" and r.get("rssi_dbm") is not None]
    out = {"ofdm_count": len(ofdm), "pearson_vs_rssi": {}}
    rssi = [float(r["rssi_dbm"]) for r in ofdm]
    for fld in ("path_a_agc_gain", "rx_evm_db_raw", "rx_snr_raw", "cfo_tail_raw", "stream_csi_scalar"):
        pairs = [(float(r["rssi_dbm"]), float(r[fld])) for r in ofdm if r.get(fld) is not None]
        if len(pairs) >= 5:
            xs, ys = zip(*pairs)
            out["pearson_vs_rssi"][fld] = _pearson(xs, ys)
    return out


def _as_v1_row(r, t_mono):
    return {
        "t": t_mono,
        "state": 1,
        "guid": r.get("guid", "phy"),
        "bssid": r.get("addr2", "recorded-ap"),
        "channel": 6,
        "placement": r.get("placement", "v3"),
        "rssi_dbm": r["rssi_dbm"],
        "rssi_source": "linux_phy",
        "label": r.get("label"),
        "session": r.get("session"),
        "split": r.get("split"),
    }


def _train_models(train_paths):
    # Train V1, V2, and frozen V3 OFDM/HT models from confirmed empty training trials
    w1, f1_all = Window(), []
    w2, f2_all = WindowV2(), []
    ofdm_win = deque()
    v3_cols = {k: [] for k in ("rssi_sd", "rssi_step", "agc_sd", "evm_sd", "snr_sd", "cfo_sd", "csi_sd", "d2", "gait")}

    for p in train_paths:
        if not confirmed(p):
            continue
        last_t = -1.0
        for raw in values(p):
            if raw.get("split") != "train" or raw.get("label") != "empty" or raw.get("rssi_dbm") is None:
                continue
            t_mono = max(raw["t"], last_t + 1e-5)
            last_t = t_mono
            vr = _as_v1_row(raw, t_mono)
            f1 = w1.add(vr)
            if f1 is not None:
                f1_all.append(f1)
            f2 = w2.add(vr)
            if f2 is not None:
                f2_all.append(f2)

            if raw.get("modulation") == "OFDM/HT":
                t = raw["t"]
                ofdm_win.append(raw)
                while t - ofdm_win[0]["t"] > 4.1:
                    ofdm_win.popleft()
                if len(ofdm_win) >= 12 and (t - ofdm_win[0]["t"]) >= 3.5:
                    ts = [x["t"] for x in ofdm_win]
                    rs = [float(x["rssi_dbm"]) for x in ofdm_win]
                    half = len(rs) // 2
                    v3_cols["rssi_sd"].append(st.pstdev(rs))
                    v3_cols["rssi_step"].append(abs(st.median(rs[:half]) - st.median(rs[half:])))
                    v3_cols["d2"].append(haar_d2_energy(rs))
                    v3_cols["gait"].append(tapered_gait_power(ts, rs))
                    for src, dst in (
                        ("path_a_agc_gain", "agc_sd"),
                        ("rx_evm_db_raw", "evm_sd"),
                        ("rx_snr_raw", "snr_sd"),
                        ("cfo_tail_raw", "cfo_sd"),
                        ("stream_csi_scalar", "csi_sd"),
                    ):
                        vs = [float(x[src]) for x in ofdm_win if x.get(src) is not None]
                        if len(vs) >= 4:
                            v3_cols[dst].append(st.pstdev(vs))

    def p99(vals, floor):
        if not vals:
            return floor
        s = sorted(vals)
        return max(floor, s[int(0.99 * (len(s) - 1))])

    c1 = st.median(f[0] for f in f1_all)
    for f in f1_all:
        f[0] = abs(f[0] - c1)
    floors1 = (1, 1, 1, 0.5, 1, 1, 0.25)
    m1 = {"context": w1.key, "center": c1, "limits": [p99(col, fl) for fl, col in zip(floors1, zip(*f1_all))], "sessions": []}

    c2 = st.median(f["median"] for f in f2_all)
    m2 = {
        "version": 2, "context": w2.key, "center": c2, "sessions": [],
        "limits": {
            "shift": p99([abs(f["median"] - c2) for f in f2_all], 1.5),
            "sd": p99([f["sd"] for f in f2_all], 0.9),
            "mad_sigma": p99([f["mad_sigma"] for f in f2_all], 1.1),
            "iqr": p99([f["iqr"] for f in f2_all], 1.5),
            "robust_step": p99([f["robust_step"] for f in f2_all], 1.25),
            "band_energy": p99([f["band_energy"] for f in f2_all], 0.25),
        },
    }

    m3 = {
        "rssi_sd": p99(v3_cols["rssi_sd"], 0.9),
        "rssi_step": p99(v3_cols["rssi_step"], 1.25),
        "agc_sd": p99(v3_cols["agc_sd"], 0.8),
        "evm_sd": p99(v3_cols["evm_sd"], 2.0),
        "snr_sd": p99(v3_cols["snr_sd"], 2.0),
        "cfo_sd": p99(v3_cols["cfo_sd"], 0.6),
        "csi_sd": p99(v3_cols["csi_sd"], 2.0),
        "d2": p99(v3_cols["d2"], 0.35),
        "gait": p99(v3_cols["gait"], 0.08),
    }
    return m1, m2, m3


def evaluate_v3(train_paths, test_paths):
    m1, m2, m3 = _train_models(train_paths)
    all_test_rows = []
    agg = {m: {"c": Counter(), "starts": [], "stops": [], "qs": 0.0, "fas": 0, "ev_tot": 0, "ev_hit": 0, "stat_occ": 0, "eff_hz": []} for m in METHODS}

    for p in test_paths:
        if not confirmed(p):
            continue
        raw_rows = [r for r in values(p) if r.get("split") == "test" and r.get("rssi_dbm") is not None]
        if not raw_rows:
            continue
        all_test_rows.extend(raw_rows)
        lbl = raw_rows[0]["label"]
        if lbl not in POSITIVE | QUIET:
            continue
        truth = lbl in POSITIVE
        t0 = raw_rows[0]["t"]
        span = max(raw_rows[-1]["t"] - t0, 1e-6)

        for method in METHODS:
            if truth:
                agg[method]["ev_tot"] += 1
            w1 = Window()
            d2 = DetectorV2(m2)
            ofdm_win = deque()
            active, consec, last_above = False, 0, None
            first_trig, stop_lat, prev_pred, prev_t = None, None, None, None
            obs_scored = 0
            last_mono = -1.0

            for raw in raw_rows:
                t = raw["t"]
                t_mono = max(t, last_mono + 1e-5)
                last_mono = t_mono
                dt = t - prev_t if prev_t is not None else 0.0
                prev_t = t
                vr = _as_v1_row(raw, t_mono)

                if method == "1_V1_rssi":
                    st_name, _ = decision(w1.add(vr), w1.key, m1)
                    pred = None if st_name == "Unknown" else (st_name == "Motion detected")
                elif method == "2_V2_rssi":
                    st_name, _, _ = d2.update(vr)
                    if not truth and st_name == "Possible stationary occupancy":
                        agg[method]["stat_occ"] += 1
                    pred = None if st_name in ("Unknown", "Sensor unavailable", "Calibration required") else (st_name == "Motion detected")
                else:
                    if raw.get("modulation") != "OFDM/HT":
                        continue
                    ofdm_win.append(raw)
                    while t - ofdm_win[0]["t"] > 4.1:
                        ofdm_win.popleft()
                    if len(ofdm_win) < 12 or (t - ofdm_win[0]["t"]) < 3.5:
                        agg[method]["c"]["unknown"] += 1
                        prev_pred = None
                        continue
                    ts = [x["t"] for x in ofdm_win]
                    rs = [float(x["rssi_dbm"]) for x in ofdm_win]
                    half = len(rs) // 2
                    r_score = max(st.pstdev(rs) / m3["rssi_sd"], 0.85 * abs(st.median(rs[:half]) - st.median(rs[half:])) / m3["rssi_step"])

                    def f_sd(key, lim_key):
                        vs = [float(x[key]) for x in ofdm_win if x.get(key) is not None]
                        return (st.pstdev(vs) / m3[lim_key]) if len(vs) >= 4 else 0.0

                    if method == "3_V3_rssi_only":
                        score = r_score
                    elif method == "4_V3_rssi_agc":
                        score = max(r_score, 0.85 * f_sd("path_a_agc_gain", "agc_sd"))
                    elif method == "5_V3_rssi_evm":
                        score = max(r_score, 0.85 * f_sd("rx_evm_db_raw", "evm_sd"))
                    elif method == "6_V3_rssi_snr":
                        score = max(r_score, 0.85 * f_sd("rx_snr_raw", "snr_sd"))
                    elif method == "7_V3_rssi_cfo":
                        score = max(r_score, 0.85 * f_sd("cfo_tail_raw", "cfo_sd"))
                    elif method == "8_V3_rssi_csi_scalar":
                        score = max(r_score, 0.85 * f_sd("stream_csi_scalar", "csi_sd"))
                    elif method == "9_V3_all_phy":
                        score = max(
                            r_score,
                            0.85 * f_sd("path_a_agc_gain", "agc_sd"),
                            0.80 * f_sd("rx_evm_db_raw", "evm_sd"),
                            0.80 * f_sd("rx_snr_raw", "snr_sd"),
                            0.75 * f_sd("cfo_tail_raw", "cfo_sd"),
                            0.75 * f_sd("stream_csi_scalar", "csi_sd"),
                        )
                    else:
                        d2_r = haar_d2_energy(rs) / m3["d2"]
                        gt_r = tapered_gait_power(ts, rs) / m3["gait"]
                        phy_s = max(
                            r_score,
                            0.85 * f_sd("path_a_agc_gain", "agc_sd"),
                            0.80 * f_sd("rx_evm_db_raw", "evm_sd"),
                            0.80 * f_sd("rx_snr_raw", "snr_sd"),
                        )
                        boost = 1.12 if max(d2_r, gt_r) >= 0.75 else (0.88 if max(d2_r, gt_r) < 0.45 else 1.0)
                        score = phy_s * boost

                    if not active:
                        if score > 1.0:
                            consec += 1
                            if consec >= 2:
                                active = True
                                last_above = t
                        else:
                            consec = 0
                    else:
                        if score > 0.75:
                            last_above = t
                        elif last_above is not None and (t - last_above) > 1.5:
                            active = False
                            consec = 0
                    pred = active

                if pred is None:
                    agg[method]["c"]["unknown"] += 1
                    prev_pred = None
                    continue
                obs_scored += 1
                agg[method]["c"]["tp" if (truth and pred) else "fp" if (not truth and pred) else "fn" if (truth and not pred) else "tn"] += 1
                if truth and pred and first_trig is None:
                    first_trig = round(t - t0, 2)
                if not truth:
                    if 0 < dt <= 0.55 and prev_pred is not None:
                        agg[method]["qs"] += dt
                    if pred and prev_pred is not True:
                        agg[method]["fas"] += 1
                    if not pred and stop_lat is None and prev_pred is True:
                        stop_lat = round(t - t0, 2)
                prev_pred = pred

            agg[method]["eff_hz"].append(obs_scored / span)
            if truth and first_trig is not None:
                agg[method]["ev_hit"] += 1
                agg[method]["starts"].append(first_trig)
            if not truth and stop_lat is not None:
                agg[method]["stops"].append(stop_lat)

    print("PHY Independence:", json.dumps(_phy_independence_report(all_test_rows)))
    for m in METHODS:
        d = agg[m]
        c = d["c"]
        tp, fp, tn, fn = c["tp"], c["fp"], c["tn"], c["fn"]
        prec = tp / (tp + fp) if (tp + fp) else None
        rec = tp / (tp + fn) if (tp + fn) else None
        fpr = fp / (fp + tn) if (fp + tn) else None
        bal = 0.5 * (rec + (1 - fpr)) if (rec is not None and fpr is not None) else None
        fa_hr = (3600 * d["fas"] / d["qs"]) if d["qs"] > 0 else None
        print(json.dumps({
            "method": m, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "precision": round(prec, 4) if prec is not None else None,
            "recall": round(rec, 4) if rec is not None else None,
            "FPR": round(fpr, 4) if fpr is not None else None,
            "balanced_accuracy": round(bal, 4) if bal is not None else None,
            "false_alarms_per_hour": round(fa_hr, 1) if fa_hr is not None else None,
            "events_hit": f"{d['ev_hit']}/{d['ev_tot']}",
            "start_latencies_s": d["starts"],
            "stop_latencies_s": d["stops"],
            "eff_obs_hz": round(st.mean(d["eff_hz"]), 2) if d["eff_hz"] else 0.0,
        }))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--train", type=Path, nargs="+", required=True)
    p.add_argument("--test", type=Path, nargs="+", required=True)
    a = p.parse_args()
    evaluate_v3(a.train, a.test)


"""Mission 2: Latency Optimization Benchmark (V4 candidate vs Immutable V3 Baseline).

Evaluates shorter causal OFDM/HT RSSI + SNR windows (1.0s .. 3.5s) and
multi-timescale early-trigger + hysteresis on Session 1 (dev) and Session 2 (check).
"""
from collections import Counter, deque
import json
from pathlib import Path
import statistics as st

from sense import values
from evaluate_v3 import POSITIVE

ROOT = Path(__file__).resolve().parent


def fit_v4_bounds(cal_path, win_s, min_pkts=8):
    rows = [r for r in values(cal_path) if r.get("split") == "train" and r.get("label") == "empty" and r.get("modulation") == "OFDM/HT"]
    win = deque()
    sds, steps, snrs = [], [], []
    for r in rows:
        t = r["t"]
        win.append(r)
        while t - win[0]["t"] > win_s + 0.2:
            win.popleft()
        if len(win) < min_pkts or (t - win[0]["t"]) < win_s:
            continue
        rs = [float(x["rssi_dbm"]) for x in win]
        ss = [float(x["rx_snr_raw"]) for x in win if x.get("rx_snr_raw") is not None]
        half = len(rs) // 2
        sds.append(st.pstdev(rs))
        steps.append(abs(st.median(rs[:half]) - st.median(rs[half:])))
        if len(ss) >= 4:
            snrs.append(st.pstdev(ss))

    def p99(xs, fl):
        s = sorted(xs)
        return max(fl, s[int(0.99 * (len(s) - 1))]) if s else fl

    return {
        "rssi_sd": p99(sds, 0.9),
        "rssi_step": p99(steps, 1.25),
        "snr_sd": p99(snrs, 2.0),
    }


def eval_config(cal_path, test_paths, win_s, min_pkts=8, confirm_n=2, hangover_s=1.5):
    lim = fit_v4_bounds(cal_path, win_s, min_pkts=min_pkts)
    c = Counter()
    ev_tot, ev_hit = 0, 0
    starts = []
    for p in test_paths:
        rows = [r for r in values(p) if r.get("split") == "test" and r.get("modulation") == "OFDM/HT"]
        lbl = rows[0]["label"]
        truth = lbl in POSITIVE
        if truth:
            ev_tot += 1
        win = deque()
        active, consec, last_above = False, 0, None
        first_trig = None
        t0 = rows[0]["t"]

        for r in rows:
            t = r["t"]
            win.append(r)
            while t - win[0]["t"] > win_s + 0.2:
                win.popleft()
            if len(win) < min_pkts or (t - win[0]["t"]) < win_s:
                c["unknown"] += 1
                continue
            rs = [float(x["rssi_dbm"]) for x in win]
            ss = [float(x["rx_snr_raw"]) for x in win if x.get("rx_snr_raw") is not None]
            half = len(rs) // 2
            score = max(
                st.pstdev(rs) / lim["rssi_sd"],
                0.85 * abs(st.median(rs[:half]) - st.median(rs[half:])) / lim["rssi_step"],
                0.80 * (st.pstdev(ss) / lim["snr_sd"]) if len(ss) >= 4 else 0.0,
            )
            if not active:
                if score > 1.0:
                    consec += 1
                    if consec >= confirm_n:
                        active = True
                        last_above = t
                else:
                    consec = 0
            else:
                if score > 0.75:
                    last_above = t
                elif last_above is not None and (t - last_above) > hangover_s:
                    active = False
                    consec = 0
            pred = active
            c["tp" if (truth and pred) else "fp" if (not truth and pred) else "fn" if (truth and not pred) else "tn"] += 1
            if truth and pred and first_trig is None:
                first_trig = round(t - t0, 2)
        if truth and first_trig is not None:
            ev_hit += 1
            starts.append(first_trig)

    tp, fp, tn, fn = c["tp"], c["fp"], c["tn"], c["fn"]
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    bal = 0.5 * (rec + (1 - fpr))
    return {
        "win_s": win_s, "confirm": confirm_n,
        "prec": round(prec, 4), "rec": round(rec, 4), "fpr": round(fpr, 4),
        "bal_acc": round(bal, 4), "ev": f"{ev_hit}/{ev_tot}",
        "med_start_s": round(st.median(starts), 2) if starts else None,
        "starts": starts,
    }


def main():
    cal = ROOT / "sessions" / "v3-empty-cal.jsonl"
    s1 = sorted((ROOT / "sessions").glob("v3-v3-eval-01-*.jsonl"))
    s2 = sorted((ROOT / "sessions").glob("v3-v3-eval-02-*.jsonl"))
    for sname, paths in [("SESSION_1", s1), ("SESSION_2", s2)]:
        print(f"=== {sname} ===")
        for win_s, min_p, conf in [(1.0, 6, 3), (1.5, 8, 3), (2.0, 10, 2), (2.5, 10, 2), (3.5, 12, 2)]:
            print(json.dumps(eval_config(cal, paths, win_s, min_pkts=min_p, confirm_n=conf)))


if __name__ == "__main__":
    main()

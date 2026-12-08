"""Frozen Mission 2 decision rule, replayed on a separate empty reliability capture."""
import argparse
from collections import deque
import hashlib,json,math,statistics as st,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from v4_latency_bench import fit_v4_bounds
from sense import values

CONFIG=((2.,10),(2.5,10),(3.5,12))
def fingerprint(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def replay(path,seconds,minimum,bounds):
    win=deque()
    scored=active_s=maxgap=0.
    alarms=consecutive=n=valid=0
    previous=last_above=None
    active=previous_valid=False
    for row in values(path):
        if row.get("split")!="test" or row.get("label")!="empty":raise ValueError("Expected a held-out empty run")
        if row["modulation"]!="OFDM/HT" or row.get("rx_snr_raw") is None:continue
        t=row["t"]
        gap=t-previous if previous is not None else 0.
        maxgap=max(maxgap,gap)
        if gap<0:raise ValueError("Nonmonotonic host capture time")
        if gap>.5:
            win.clear()
            previous_valid=active=False
            consecutive=0
            last_above=None
        n+=1
        win.append((t,row["rssi_dbm"],row["rx_snr_raw"]))
        while t-win[0][0]>seconds+.2:win.popleft()
        if len(win)>=minimum and t-win[0][0]>=seconds:
            if previous_valid:
                scored+=gap
                if active:active_s+=gap
            r=[v[1] for v in win]
            s=[v[2] for v in win]
            h=len(r)//2
            score=max(st.pstdev(r)/bounds["rssi_sd"],.85*abs(st.median(r[:h])-st.median(r[h:]))/bounds["rssi_step"],.8*st.pstdev(s)/bounds["snr_sd"])
            if active:
                if score>.75:last_above=t
                elif t-last_above>1.5:active=False;consecutive=0
            else:
                consecutive=consecutive+1 if score>1 else 0
                if consecutive>=2:active=True;alarms+=1;last_above=t
            previous_valid=True
            valid+=1
        else:previous_valid=False
        previous=t
    return dict(seconds=seconds,bounds=bounds,ofdm=n,scored_decisions=valid,scored_seconds=scored,
        active_seconds=active_s,active_time_fraction=active_s/scored if scored else None,max_gap=maxgap,
        alarm_episodes=alarms,alarms_per_hour=3600*alarms/scored if scored else None,
        zero_alarm_95pct_upper_per_hour=-math.log(.05)*3600/scored if scored and alarms==0 else None)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("directory",type=Path)
    a=parser.parse_args()
    cal=a.directory/"calibration.jsonl"
    test=a.directory/"reliability.jsonl"
    for p in (cal,test):
        if not p.with_suffix(".confirmed").exists() or p.with_suffix(".invalid").exists():
            raise ValueError("Participant confirmation of both empty intervals is required")
    train={r["session"] for r in values(cal)}
    hold={r["session"] for r in values(test)}
    if len(train)!=1 or len(hold)!=1 or train&hold:raise ValueError("Expected independent captures")
    result={"cal_sha256":fingerprint(cal),"test_sha256":fingerprint(test),"windows":[]}
    for seconds,minimum in CONFIG:
        bounds=fit_v4_bounds(cal,seconds,minimum)
        result["windows"].append(replay(test,seconds,minimum,bounds))
    (a.directory/"window-comparison.json").write_text(json.dumps(result,indent=2))
if __name__=="__main__":main()


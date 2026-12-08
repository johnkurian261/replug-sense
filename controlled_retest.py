"""Score confirmed cue intervals in Windows clock time. Keep development and evaluation separate."""
import argparse,bisect,datetime as dt,json,statistics as st,struct
from pathlib import Path
from phy_status_poc import parse_rtl8188eu_phy_status
from sense import values

def seconds(s):return dt.datetime.fromisoformat(s).timestamp()

def summarize(d):
    events=list(values(d/"events.jsonl"))
    cues=[r for r in events if r["event"]=="spoken_cue"]
    if not cues or cues[-1]["action"]!="done":raise ValueError("Guided session incomplete")
    result=[]
    fs=[r for r in values(d/"features.jsonl") if r["phase"]=="live" and r["score"] is not None]
    for c,z in zip(cues,cues[1:]):
        if not c.get("rep"):continue
        start,end=c["utc"],z["utc"]
        rows=[r for r in fs if start<=r["arrival_utc"]<end]
        onsets=[e for e in events if e["event"]=="motion_start" and start<=e["utc"]<end]
        result.append(dict(rep=c["rep"],action=c["action"],windows=len(rows),duration=seconds(end)-seconds(start),
            active_fraction=st.mean(r["active"] for r in rows) if rows else None,starts=len(onsets),
            cue_latency_s=seconds(onsets[0]["utc"])-seconds(start) if onsets else None,
            peaks=[max((r["weighted_scores"][i] for r in rows),default=None) for i in range(3)]))
    return result

def extraction(path):
    n=bad=0
    for r in values(path):
        rec=struct.unpack("<QibBBBH6s24s32s",bytes.fromhex(r["phy_record_hex"]))
        seq,tsf,sig,mcs,flags,ds,fc,ap,desc,phy=rec
        parsed=parse_rtl8188eu_phy_status(phy,not(flags&1) and mcs<4)
        bad+=not(seq==r["seq"] and sig==r["rssi_dbm"] and parsed["modulation"]==r["modulation"] and parsed.get("rx_snr_raw")==r.get("rx_snr_raw"))
        n+=1
    return dict(packets=n,mismatches=bad)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("folder",type=Path);d=p.parse_args().folder
    if not (d/"actions.confirmed").exists():raise ValueError("Confirm cue adherence before evaluation")
    result=dict(intervals=summarize(d),calibration_extraction=extraction(d/"calibration.jsonl"))
    (d/"controlled-results.json").write_text(json.dumps(result,indent=2))
    print(json.dumps(result))


"""Instrument the original evaluator in memory; preserve original files and packet order."""
import inspect,io,json,statistics as st
from collections import Counter
from contextlib import redirect_stdout
import evaluate_v3 as ref
from live_demo import V3,ROOT
from sense import values
D=ROOT/"live_runs"/"demo-live-06"
OLD=ROOT/"sessions"
NAME="6_V3_rssi_snr"

def distribution(x):
    m=st.median(x)
    return dict(median=m,range=[min(x),max(x)],p10_p90=[st.quantiles(x,n=10)[i] for i in (0,8)],
                variance=st.pvariance(x),mad=st.median(abs(v-m) for v in x))

def describe(rows):
    of=[r for r in rows if r["modulation"]=="OFDM/HT"]
    return dict(n=len(rows),ofdm=len(of),hz=len(of)/(rows[-1]["t"]-rows[0]["t"]),
      rssi=distribution([r["rssi_dbm"] for r in of]),snr=distribution([r["rx_snr_raw"] for r in of]),
      modulation=dict(Counter(r["modulation"] for r in rows)),rate_idx=dict(Counter(r["rx_rate_idx"] for r in of)),
      missing_snr=sum(r.get("rx_snr_raw") is None for r in of))

def replay(cal,paths):
    # The reference uses only the first label as a file-level eligibility/metrics switch.
    # Admit the unlabelled continuous stream for tracing only; discard aggregate metrics.
    limits=ref._train_models([cal])[2]
    keys=("rssi_sd","rssi_step","snr_sd")
    bounds=[limits[k] for k in keys]
    traces={}
    source=inspect.getsource(ref.evaluate_v3)
    target="                    pred = active"
    assert source.count(target)==1
    source=source.replace(target,target+"\n                    traces[(p, raw['seq'])]=(score,pred,consec,len(ofdm_win),ofdm_win[0]['seq'])")
    ns=dict(vars(ref),METHODS=(NAME,),traces=traces,_train_models=lambda _: (None,None,limits),
            confirmed=lambda p:p==D/"live.jsonl" or ref.confirmed(p),QUIET=ref.QUIET|{"unlabelled"})
    exec(compile(source,str(ref.__file__), "exec"),ns)
    with redirect_stdout(io.StringIO()):ns["evaluate_v3"]([cal],paths)
    result={}
    transitions=[]
    for p in paths:
        model=V3(bounds);prev=False;last=None;counts=Counter()
        peaks={}
        cues=[r for r in values(D/"events.jsonl") if r["event"]=="spoken_cue"]
        for r in values(p):
            if r["modulation"]!="OFDM/HT":counts["filtered"]+=1;continue
            if p==D/"live.jsonl" and last is not None and r["t"]-last>1:
                model=V3(bounds);counts["gap_resets"]+=1
            last=r["t"]
            a=model.sample(r);b=traces.get((p,r["seq"]))
            counts["ofdm"]+=1
            if (a is None)!=(b is None):counts["eligibility_differences"]+=1
            if a and b:
                counts["both_scored"]+=1
                if a[1]!=b[0]:
                    counts["score_differences"]+=1
                    counts["max_score_error"]=max(counts["max_score_error"],abs(a[1]-b[0]))
                if (a[0],model.count,len(model.win),model.win[0]["seq"])!=(b[1],b[2],b[3],b[4]):counts["state_or_window_differences"]+=1
            if a:
                if a[0]!=prev:
                    transitions.append([p.name,r["t"],a[0],a[1]])
                    prev=a[0]
                if a[0]:counts["active"]+=1
                if p==D/"live.jsonl":
                    for c,z in zip(cues,cues[1:]):
                        if c["utc"]<=r["utc"]<z["utc"]:
                            name=c["action"]
                            item=peaks.setdefault(name,dict(n=0,live=0,offline=0))
                            item["n"]+=1;item["live"]=max(item["live"],a[1])
                            if b:item["offline"]=max(item["offline"],b[0])
        result[p.name]=dict(counts=counts,peaks=peaks)
    return dict(limits=bounds,files=result,transitions=transitions)

if __name__=="__main__":
    oldcal=OLD/"v3-empty-cal.jsonl"
    paths=[p for p in sorted(OLD.glob("v3-v3-eval-*.jsonl")) if ref.confirmed(p)]
    new=replay(D/"calibration.jsonl",[D/"live.jsonl"])
    old=replay(oldcal,paths)
    logged=[(r["t"],r["event"]=="motion_start",r["score"]) for r in values(D/"events.jsonl") if r["event"] in ("motion_start","motion_stop")]
    tr=[tuple(r[1:]) for r in new["transitions"]]
    stats={p.name:describe(list(values(p))) for p in [oldcal,D/"calibration.jsonl",*paths]}
    report=dict(live=new,old=old,calibration_and_trials=stats,logged_transitions=logged,transition_match=logged==tr,
                saved_limits=json.loads((D/"v3-limits.json").read_text()))
    (ROOT/"live-failure-audit.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({k:new[k] for k in ("limits","files")}),len(logged),len(tr),logged==tr)
    print("calibrations",stats[oldcal.name],stats["calibration.jsonl"])


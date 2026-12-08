"""Candidate trained only on a participant-confirmed development session.
Rate-conditioned RSSI/SNR residuals and trailing changes, regularized linear classifier.
"""
import argparse,hashlib,json,math,statistics as st
from collections import defaultdict,deque
from pathlib import Path
from controlled_retest import seconds
from sense import values

def calibration(path):
    bins=defaultdict(list)
    for r in values(path):
        if r["modulation"]=="OFDM/HT":
            pair=(r["rssi_dbm"],r["rx_snr_raw"])
            bins["all"].append(pair)
            bins[str(r["rx_rate_idx"])].append(pair)
    if len(bins["all"])<100:raise ValueError("Insufficient empty calibration")
    return {k:[st.median(x) for x in zip(*v)] for k,v in bins.items() if len(v)>=25}

class Features:
    def __init__(self,base):
        self.base=base
        self.window=deque()
    def update(self,r):
        if r["modulation"]!="OFDM/HT":return
        t=r["t"]
        w=self.window
        if w and t-w[-1][0]>1:w.clear()
        a,b=self.base.get(str(r["rx_rate_idx"]),self.base["all"])
        w.append((t,r["rssi_dbm"]-a,r["rx_snr_raw"]-b))
        while t-w[0][0]>2.4:w.popleft()
        if len(w)<12 or t-w[0][0]<2:return
        f=[]
        for j in (1,2):
            x=[p[j] for p in w]
            h=len(x)//2
            f.extend([st.pstdev(x),abs(st.median(x)),abs(st.median(x[:h])-st.median(x[h:])),
                      st.mean(abs(b-a) for a,b in zip(x,x[1:]))])
        return f

def train(d):
    if not (d/"actions.confirmed").exists() or not (d/"calibration.confirmed").exists():raise ValueError("Need confirmed development recordings")
    if not d.name.startswith("diagnostic-dev-"):raise ValueError("Training requires an explicit development session")
    cues=[e for e in values(d/"events.jsonl") if e["event"]=="spoken_cue"]
    if not cues or cues[-1]["action"]!="done":raise ValueError("Incomplete cue sequence")
    # Align with host feature-arrival timestamps to avoid cross-clock cue assignment.
    times={r["seq"]:seconds(r["arrival_utc"]) for r in values(d/"features.jsonl") if r["phase"]=="live"}
    ranges=[(seconds(c["utc"]),seconds(z["utc"]),c["action"]) for c,z in zip(cues,cues[1:]) if c.get("rep")]
    feat=Features(calibration(d/"calibration.jsonl"))
    groups=[[],[]];last=-1e9
    for r in values(d/"live.jsonl"):
        x=feat.update(r)
        if x is None or r["t"]-last<2.4 or r["seq"] not in times:continue
        for start,end,label in ranges:
            # Speech and reaction at onset are uncertain; omit the first three seconds.
            if start+3<=times[r["seq"]]<end-1:
                groups[int(label in ("enter","walk_path","leave"))].append(x)
                last=r["t"]
                break
    if min(map(len,groups))<10:raise ValueError("Too few disjoint labelled examples")
    mu=[[st.mean(v) for v in zip(*g)] for g in groups]
    # Per-class equal weighting; shrink variances with a one-unit ridge.
    var=[1+(st.pvariance(a)+st.pvariance(b))/2 for a,b in zip(zip(*groups[0]),zip(*groups[1]))]
    w=[(b-a)/v for a,b,v in zip(*mu,var)]
    return dict(weights=w,midpoint=[(a+b)/2 for a,b in zip(*mu)],counts=list(map(len,groups)),
                development=d.name,sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())

class Candidate:
    def __init__(self,model,base):
        self.f=Features(base);self.model=model;self.active=False;self.since=None
    def update(self,r):
        if r["modulation"]!="OFDM/HT":return
        if self.f.window and r["t"]-self.f.window[-1][0]>1:self.active=False;self.since=None
        x=self.f.update(r)
        if x is None:return
        score=sum(a*(v-b) for a,b,v in zip(self.model["weights"],self.model["midpoint"],x))
        switch=score<-.25 if self.active else score>.25
        if switch:
            if self.since is None:self.since=r["t"]
            if r["t"]-self.since>=(1.2 if self.active else .4):
                self.active=not self.active;self.since=None
        else:self.since=None
        return self.active,score

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("folder",type=Path);d=p.parse_args().folder
    model=train(d)
    with (d/"candidate-frozen.json").open("x") as f:json.dump(model,f,indent=2)


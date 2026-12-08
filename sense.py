import ctypes as C
import json
import math
import os
import statistics as st
from pathlib import Path
from collections import deque

ROOT=Path(__file__).resolve().parent
FEATURES=("mean_shift","variance","sd","mad","derivative","step","band_energy")
floors=(1,1,1,.5,1,1,.25)
try:
    dll=C.CDLL(str(ROOT/"engine.dll")) if os.environ.get("REPLUG_RUST")=="1" else None
except OSError:
    dll=None
if dll:
    dll.features.argtypes=[C.POINTER(C.c_double),C.POINTER(C.c_double),C.c_size_t,C.POINTER(C.c_double)]
    dll.features.restype=None

def window_features(times,values):
    if dll:
        arr=C.c_double*len(times)
        out=(C.c_double*7)()
        dll.features(arr(*times),arr(*values),len(times),out)
        return list(out)
    center=st.mean(values)
    mid=st.median(values)
    half=len(times)//2
    gaps=[b-a for a,b in zip(times,times[1:])]
    span=times[-1]-times[0]
    energy=0
    for freq in (.5,1.0):
        phases=[math.tau*freq*(t-times[0]) for t in times[1:]]
        weights=[dt*(v-center)/span for dt,v in zip(gaps,values[1:])]
        energy+=sum(w*math.cos(p) for w,p in zip(weights,phases))**2
        energy+=sum(w*math.sin(p) for w,p in zip(weights,phases))**2
    return [center,st.pvariance(values),st.pstdev(values),st.median(abs(v-mid) for v in values),
            st.mean(abs(b-a)/dt for a,b,dt in zip(values,values[1:],gaps)),
            abs(st.mean(values[:half])-st.mean(values[half:])),energy]

def signal(row):
    if row.get("rssi_dbm") is not None:
        return row["rssi_dbm"],row["rssi_source"]
    return row.get("quality"),"quality_percent"

def key(row):
    return [row.get("guid"),row.get("bssid"),row.get("channel"),row.get("placement"),signal(row)[1]]

class Window:
    def __init__(self):
        self.samples=deque()
        self.key=None

    def add(self,row):
        value,_=signal(row)
        t=row["t"]
        if self.key!=key(row) or (self.samples and not 0<t-self.samples[-1][0]<=.55):
            self.samples.clear()
        self.key=key(row)
        if value is None or row["state"]!=1:
            self.samples.clear()
            return
        self.samples.append((t,value))
        while t-self.samples[0][0]>4.1:
            self.samples.popleft()
        if len(self.samples)<16 or t-self.samples[0][0]<3.7:
            return
        times,values=zip(*self.samples)
        return window_features(times,values)

def values(path):
    with path.open(encoding="utf8") as f:
        for line in f:
            yield json.loads(line)

def confirmed(path):
    return path.with_suffix(".confirmed").exists() and not path.with_suffix(".invalid").exists()

def train(paths):
    windows=[]
    context=None
    sessions=set()
    for path in paths:
        if not confirmed(path):
            continue
        w=Window()
        for row in values(path):
            if row["split"]!="train" or row["label"]!="empty":
                continue
            f=w.add(row)
            if f is None:
                continue
            if not row.get("bssid") or not row.get("channel"):
                raise ValueError("Calibration needs a known AP and channel.")
            if context and context!=w.key:
                raise ValueError("Select empty training trials from one placement, AP and signal source.")
            context=w.key
            sessions.add(row["session"])
            windows.append(f)
    if len(windows)<100:
        raise ValueError("Need 100 valid rolling windows from confirmed empty training trials.")
    center=st.median(f[0] for f in windows)
    for f in windows:
        f[0]=abs(f[0]-center)
    limits=[max(floor,sorted(col)[int(.99*(len(col)-1))]) for floor,col in zip(floors,zip(*windows))]
    return dict(context=context,center=center,limits=limits,sessions=sorted(sessions))

def ratios(f,model):
    features=[abs(f[0]-model["center"]),*f[1:]]
    return [v/limit for v,limit in zip(features,model["limits"])]

def decision(f,k,model):
    if f is None or not model or k!=model["context"]:
        return "Unknown",None
    scores=ratios(f,model)
    # A level offset alone can persist after furniture or link conditions change.
    score=max(scores[2],scores[4],scores[5])
    return ("Motion detected" if score>1 else "No motion detected"),score

def load_model():
    path=ROOT/"calibration.json"
    return json.loads(path.read_text()) if path.exists() else None


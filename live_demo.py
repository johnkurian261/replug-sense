"""Windows live demonstration of evaluate_v3.py method 6, using the real Kali reader."""
import argparse
from collections import deque
from datetime import datetime, timezone
import json, os, statistics as st, subprocess, threading, time, uuid
from pathlib import Path
import tkinter as tk
from tkinter import ttk
import winsound
from live_demo_vm import ROOT,Guest

def utc():return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

class V3:
    def __init__(self,limits=None):
        self.win=deque()
        self.limits=limits
        self.active=False
        self.count=0
        self.last_above=None
        self.columns=[[],[],[]]
        self.features=None
        self.components=None
    def sample(self,row):
        self.features=self.components=None
        if row.get("modulation")!="OFDM/HT" or row.get("rx_snr_raw") is None:return
        w=self.win
        t=row["t"]
        w.append(row)
        while t-w[0]["t"]>4.1:w.popleft()
        if len(w)<12 or t-w[0]["t"]<3.5:return
        r=[x["rssi_dbm"] for x in w]
        h=len(r)//2
        f=[st.pstdev(r),abs(st.median(r[:h])-st.median(r[h:])),st.pstdev(x["rx_snr_raw"] for x in w)]
        self.features=f
        if self.limits is None:
            for col,v in zip(self.columns,f):col.append(v)
            return
        sd,step,snr=(v/l for v,l in zip(f,self.limits))
        self.components=[sd,.85*step,.85*snr]
        score=max(sd,.85*step,.85*snr)
        if not self.active:
            self.count=self.count+1 if score>1 else 0
            if self.count>=2:self.active=True;self.last_above=t
        elif score>.75:self.last_above=t
        elif t-self.last_above>1.5:self.active=False;self.count=0
        return self.active,score
    def bounds(self):
        if len(self.columns[0])<100:raise ValueError("Insufficient calibration observations")
        return [max(floor,sorted(c)[int(.99*(len(c)-1))]) for c,floor in zip(self.columns,(.9,1.25,2.))]

def tail(path,proc,stop,callback):
    start=time.monotonic()
    while not path.exists():
        if stop.is_set():return
        if proc.poll() is not None or time.monotonic()-start>30:raise RuntimeError("Guest did not open the PHY recording")
        time.sleep(.1)
    with path.open("rb") as f:
        pending=b""
        while not stop.is_set():
            chunk=f.read(131072)
            if chunk:
                lines=(pending+chunk).split(b"\n")
                pending=lines.pop()
                for line in lines:callback(json.loads(line))
            elif proc.poll() is not None:
                if proc.returncode or pending:raise RuntimeError("Guest capture ended incomplete")
                return
            else:time.sleep(.04)

class Demo:
    def __init__(self,root,folder,candidate_path=None):
        self.root=root
        self.folder=folder
        self.folder.mkdir(parents=True,exist_ok=False)
        self.vm=Guest(folder)
        self.status="Restoring Kali receiver"
        self.detail=""
        self.stop=threading.Event()
        self.finished=False
        self.last=None
        self.proc=None
        self.phase="setup"
        self.lock=threading.Lock()
        self.count=0
        self.trial=False
        self.live_start=None
        self.candidate_path=candidate_path
        root.title("Replug Sense · Live V3 motion")
        frame=ttk.Frame(root,padding=22);frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="Replug Sense   /   Linux PHY",font=("Segoe UI",16)).pack(anchor="w")
        self.heading=ttk.Label(frame,font=("Segoe UI",26,"bold"));self.heading.pack(anchor="w",pady=10)
        self.metrics=ttk.Label(frame,font=("Segoe UI",11),wraplength=680);self.metrics.pack(anchor="w")
        self.buttons=ttk.Frame(frame);self.buttons.pack(anchor="w",pady=14)
        for label,name in [("Start exit countdown","start"),("Confirm room was empty","confirm"),("Test four actions","test")]:
            ttk.Button(self.buttons,text=label,command=lambda n=name:self.signal(n)).pack(side="left",padx=2)
        ttk.Button(frame,text="Stop demo and restore Wi-Fi 2",command=self.close).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW",self.close)
        threading.Thread(target=self.work,daemon=True).start()
        self.refresh()
    def signal(self,name):
        expected={"start":"ready","confirm":"confirm","test":"live"}
        if self.phase==expected[name]:(self.folder/(name+".request")).touch()
    def log(self,kind,**data):
        with self.lock:
            with (self.folder/"events.jsonl").open("a",encoding="utf8") as f:f.write(json.dumps(dict(utc=utc(),event=kind,**data))+"\n")
    def wait_for(self,name):
        while not (self.folder/(name+".request")).exists():
            if self.stop.wait(.15):raise InterruptedError
    def refresh(self):
        stale=self.phase=="live" and (self.last is None or time.monotonic()-self.last>1)
        self.heading.config(text="Sensor unavailable" if stale else self.status)
        self.metrics.config(text=self.detail+("\nWaiting for fresh OFDM/HT packets" if stale else ""))
        if (self.folder/"stop.request").exists() and not self.stop.is_set():self.close()
        if self.phase=="live" and (self.folder/"test.request").exists() and not self.trial:
            self.trial=True
            threading.Thread(target=self.guide,daemon=True).start()
        if self.finished and self.stop.is_set():self.root.destroy();return
        self.root.after(150,self.refresh)
    def close(self):
        self.stop.set()
        self.vm.stop_requested=True
        self.status="Restoring Windows receiver"
    def guide(self):
        phases=[(0,"prepare","Please wait outside. The test starts in fifteen seconds.",15)]
        for rep in range(1,6):
            phases.extend((rep,*phase) for phase in [("enter",f"Round {rep}. Enter the room now.",8),("stand_still","Stand still now.",14),("walk_path","Walk across the router to receiver path and back.",12),("stand_after_walk","Stop and stand still now.",12),("leave","Leave the room now.",8),("empty","Stay outside.",12)])
        phases.append((5,"done","Test complete. You can return.",0))
        for rep,name,words,duration in phases:
            if self.stop.is_set():return
            self.log("spoken_cue",action=name,rep=rep)
            subprocess.run(["powershell.exe","-NoProfile","-Command",f"(New-Object -ComObject SAPI.SpVoice).Speak('{words}') | Out-Null"],creationflags=subprocess.CREATE_NO_WINDOW)
            if self.stop.wait(duration):return
    def work(self):
        trace=None
        try:
            self.vm.prepare()
            self.phase="ready";self.status="Ready for empty-room calibration"
            self.detail="Start the countdown, then leave the room. Two low tones mark the end of calibration."
            self.log("receiver_ready")
            self.wait_for("start")
            self.phase="countdown"
            for i in range(60,0,-1):
                self.status=f"Leave room · {i} s"
                if self.stop.wait(1):raise InterruptedError
            cal=V3()
            first=last=None
            trace=(self.folder/"features.jsonl").open("x",encoding="utf8",buffering=1)
            def calibrate(r):
                nonlocal first,last
                if r["modulation"]=="OFDM/HT" and r.get("rx_snr_raw") is not None:
                    first=r["t"] if first is None else first
                    last=r["t"];cal.sample(r)
                    trace.write(json.dumps(dict(phase="calibration",seq=r["seq"],t=last,n=len(cal.win),features=cal.features))+"\n")
                    self.status=f"Empty-room calibration · {max(0,120-int(last))} s"
            self.phase="cal"
            self.proc=self.vm.record("calibration","empty","train",120)
            tail(self.folder/"calibration.jsonl",self.proc,self.stop,calibrate)
            if self.stop.is_set():raise InterruptedError
            if first is None or last-first<118:raise RuntimeError("Insufficient fresh PHY calibration coverage")
            limits=cal.bounds()
            spread=[round(st.median(col),2) for col in cal.columns]
            stability=f"Calibration median / p99-floor limits (SD, step, SNR SD): {spread} / {[round(x,2) for x in limits]}"
            self.phase="confirm";self.status="Calibration captured"
            self.detail="Confirm the room was empty throughout to enable the live detector."
            self.log("calibration_captured")
            for _ in range(2):winsound.Beep(540,500);time.sleep(.15)
            self.wait_for("confirm")
            (self.folder/"calibration.confirmed").touch()
            (self.folder/"v3-limits.json").write_text(json.dumps(dict(rssi_sd=limits[0],rssi_step=limits[1],snr_sd=limits[2]),indent=2))
            model=V3(limits);previous=False;last_packet=None
            candidate=None
            if self.candidate_path:
                import hashlib
                import development_detector as dev
                frozen=json.loads(self.candidate_path.read_text())
                if frozen["development"]==self.folder.name or frozen["sha256"]!=hashlib.sha256(Path(dev.__file__).read_bytes()).hexdigest():
                    raise ValueError("Candidate session or frozen source mismatch")
                candidate=dev.Candidate(frozen,dev.calibration(self.folder/"calibration.jsonl"))
                (self.folder/"candidate-used.json").write_text(json.dumps(frozen,indent=2))
            self.proc=self.vm.record("live","unlabelled","test",86400)
            self.phase="live";self.status="Warming up"
            self.log("live_started")
            def update(r):
                nonlocal model,previous,last_packet
                if r["modulation"]!="OFDM/HT" or r.get("rx_snr_raw") is None:return
                now=time.monotonic()
                if last_packet is not None and r["t"]-last_packet>1:
                    self.log("sensor_gap",duration_s=r["t"]-last_packet)
                    model=V3(limits)
                    # Keep alert latched until fresh data actually establishes quiet.
                last_packet=r["t"];self.last=now
                answer=model.sample(r)
                output=candidate.update(r) if candidate else answer
                trace.write(json.dumps(dict(phase="live",packet_utc=r["utc"],arrival_utc=utc(),seq=r["seq"],t=r["t"],window_first_seq=model.win[0]["seq"],n=len(model.win),features=model.features,weighted_scores=model.components,limits=limits,score=answer[1] if answer else None,active=model.active if answer else None,candidate=output if candidate else None,consecutive=model.count,last_above=model.last_above))+"\n")
                if output is None:self.status="Warming up";return
                active,score=output
                if active!=previous:
                    self.log("motion_start" if active else "motion_stop",packet_utc=r["utc"],score=score,t=r["t"])
                    if active:
                        self.count+=1
                        threading.Thread(target=winsound.Beep,args=(1050,200),daemon=True).start()
                    previous=active
                self.status="Motion detected" if active else "Quiet"
                elapsed_ms=(time.monotonic()-now)*1000
                hz=(len(model.win)-1)/(r["t"]-model.win[0]["t"])
                signal_text=f"Candidate margin {score:.3f} · start > 0.25 for 0.4 s" if candidate else f"V3 score {score:.3f} × trigger threshold"
                self.detail=(f"RSSI {r['rssi_dbm']} dBm     SNR {r['rx_snr_raw']} raw     {hz:.1f} OFDM packets/s\n"
                             f"V3 RSSI SD / RSSI step / SNR SD: {' / '.join(format(v,'.3f') for v in model.components) if model.components else 'warming up'}     Trigger > 1.000 twice\n{stability}\n"
                             f"{signal_text} (uncalibrated)\n"
                             f"Decision processing {elapsed_ms:.1f} ms     Historical cue latency 3.56 s\n"
                             f"Sensor receiving · configured AP · 25 probes/s     Motion starts {self.count}")
            tail(self.folder/"live.jsonl",self.proc,self.stop,update)
        except InterruptedError:pass
        except Exception as exc:
            self.status="Demo stopped";self.detail=str(exc);self.log("error",reason=str(exc))
        finally:
            if trace:trace.close()
            self.phase="stopped"
            if self.proc and self.proc.poll() is None:self.proc.terminate()
            try:self.vm.close();self.log("receiver_released")
            except Exception as exc:self.detail=str(exc);self.log("restore_error",reason=str(exc))
            self.finished=True

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--session",default="demo-"+uuid.uuid4().hex[:12])
    p.add_argument("--candidate",type=Path)
    a=p.parse_args()
    folder=ROOT/"live_runs"/Path(a.session).name
    root=tk.Tk()
    Demo(root,folder,a.candidate)
    root.mainloop()



"""Windows transport worker. Independent of the UI and scoring processes."""
import argparse,json,queue,subprocess,sys,threading,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from live_demo_vm import Guest,VB,VM,ROOT,auth,box,guest
def run(folder,seconds):
    folder.mkdir(parents=True,exist_ok=False)
    machine=Guest(folder);done=threading.Event();proc=None
    def clock_sync():
        with (folder/"clock.jsonl").open("x",buffering=1) as f:
            while not done.is_set():
                token=uuid.uuid4().hex
                t0=time.monotonic()
                req=folder/"sync.host.tmp"
                try:
                    req.write_text(token)
                    req.replace(folder/"sync.req")
                except OSError as e:
                    with (folder/"clock-retries.jsonl").open("a") as errors:
                        print(json.dumps(dict(host=t0,error=str(e))),file=errors)
                    done.wait(.05)
                    continue
                while time.monotonic()-t0<2 and not done.wait(.01):
                    try:
                        got,g1,g2=json.loads((folder/"sync.ack").read_text())
                        if got==token:
                            t3=time.monotonic()
                            print(json.dumps(dict(host0=t0,guest1=g1,guest2=g2,host3=t3,offset_low=t0-g1,offset_high=t3-g2)),file=f)
                            break
                    except (ValueError,OSError):pass
                done.wait(3)
    try:
        machine.prepare()
        box("guestcontrol",VM,"copyto",*auth(),str(Path(__file__).with_name("stream.py")),"/tmp/")
        start_epoch=time.time()
        cmd=f"python3 -u /tmp/stream.py {seconds} --bssid {machine.bssid} --gateway {machine.gateway}"
        with (folder/"stderr.txt").open("x") as err,(folder/"batches.jsonl").open("x",buffering=1) as f:
            proc=subprocess.Popen([VB,"guestcontrol",VM,"run",*auth(),"--","/bin/bash","-c",cmd],stdout=subprocess.PIPE,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
            last_delivery=time.monotonic()
            def watch_stream():
                while not done.wait(1):
                    if proc.poll() is not None:return
                    if time.monotonic()-last_delivery>30:
                        (folder/"stall.txt").write_text("No guest heartbeat received by Windows for 30 seconds")
                        proc.terminate()
                        return
            threading.Thread(target=watch_stream,daemon=True).start()
            threading.Thread(target=clock_sync,daemon=True).start()
            for line in proc.stdout:
                arrival=time.monotonic()
                last_delivery=arrival
                r=json.loads(line);r.update(host_receive=arrival,host_utc=time.time())
                print(json.dumps(r,separators=(",",":")),file=f)
            if proc.wait()!=0:raise RuntimeError("Guest stream stopped unexpectedly; see stderr.txt")
        log=guest(f"journalctl -k --since '@{int(start_epoch)-10}' --no-pager | grep -Ei 'soft lockup|watchdog|rtl8xxxu|usb [0-9]|reset.*USB|disconnect' || true")
        (folder/"kernel.txt").write_text(log)
    except Exception as e:
        (folder/"error.txt").write_text(str(e));raise
    finally:
        done.set()
        if proc and proc.poll() is None:proc.terminate()
        if machine.started and 'VMState="poweroff"' in box("showvminfo",VM,"--machinereadable"):
            machine.started=False
        machine.close()
        (folder/"closed").touch()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("name");p.add_argument("seconds",type=int)
    a=p.parse_args();run(ROOT/"v5"/"runs"/a.name,a.seconds)

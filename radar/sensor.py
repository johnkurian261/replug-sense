"""Persistent RTL8188EU acquisition and the original V3 scoring engine."""
import json
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "v5")]
from live_demo import V3, utc
from monitor import last
from transport_report import packets

GAP = .5


class Sensor:
    def __init__(self, folder, on_alert):
        self.folder = folder
        self.on_alert = on_alert
        self.commands = queue.SimpleQueue()
        self.view = {"status": "CONNECTING", "detail": "Starting the Kali PHY receiver"}
        self.history = ()
        self.events = ()
        self.finished = threading.Event()
        self.folder.mkdir(parents=True)
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        (self.folder / "stop.request").touch()
        self.commands.put(("stop", None))

    def run(self):
        try:
            with (self.folder / "receiver.log").open("w") as log:
                collector = subprocess.Popen(
                    [sys.executable, "-u", "-c",
                     "from pathlib import Path; from collect import run; import sys; run(Path(sys.argv[1]), 28800)",
                     str(self.folder / "phy")], cwd=ROOT / "v5", stdout=log,
                    stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
                self.process(collector)
        except Exception as exc:
            self.view = {"status": "SENSOR UNAVAILABLE", "detail": str(exc)}
        finally:
            self.finished.set()

    def process(self, collector):
        phy = self.folder / "phy"
        source = phy / "batches.jsonl"
        stop = self.folder / "stop.request"
        while not source.exists() and collector.poll() is None:
            if stop.exists() and phy.exists():
                (phy / "stop.request").touch()
            time.sleep(.05)
        if not source.exists():
            raise RuntimeError("Receiver setup failed. See receiver.log.")

        trace = deque(maxlen=660)
        event_log = []
        rates = deque()
        state = {}
        base = None
        engine = None
        calibration = None
        pending = None
        setting = 1.0
        episode = False
        last_guest = last_rx = None
        last_point = 0
        clock = None
        last_clock_check = 0
        start_time = time.monotonic()
        self.view = {"status": "SENSOR UNAVAILABLE", "detail": "Waiting for eligible OFDM / HT frames"}

        with source.open("rb") as data, (self.folder / "scores.jsonl").open("w", buffering=1) as scores, (
            self.folder / "events.jsonl").open("w", buffering=1) as events:
            while collector.poll() is None:
                now = time.monotonic()
                while not self.commands.empty():
                    command, value = self.commands.get()
                    if command == "calibrate" and last_rx is not None and now - last_rx <= GAP:
                        calibration = (now + 60, now + 180, V3())
                        pending = None
                        base = engine = None
                        episode = False
                        state["score"] = None
                    elif command == "confirm" and pending is not None:
                        if value:
                            base = pending
                            engine = V3([limit * setting for limit in base])
                            (self.folder / "calibration.confirmed").write_text(json.dumps(base))
                        else:
                            (self.folder / "calibration.invalid").touch()
                        pending = None
                    elif command == "sensitivity":
                        setting = value
                        if base is not None:
                            engine = V3([limit * setting for limit in base])
                            state["score"] = None
                if stop.exists():
                    (phy / "stop.request").touch()
                    self.view = {"status": "RESTORING WI-FI 2", "detail": "Closing the receiver and releasing USB"}
                    time.sleep(.15)
                    continue

                position = data.tell()
                line = data.readline()
                if line.endswith(b"\n"):
                    batch = json.loads(line)
                    rx = batch["host_receive"]
                    guest = batch["read1"]
                    if now - last_clock_check >= .5:
                        last_clock_check = now
                        clock = last(phy / "clock.jsonl")
                    valid = now - rx <= GAP
                    if clock and 0 <= clock["offset_high"] - clock["offset_low"] <= .1:
                        if abs(guest - clock["guest1"]) < 10:
                            valid = valid and now - (guest + clock["offset_low"]) <= GAP
                    rows = [row for row in packets(batch) if row["modulation"] == "OFDM/HT" and not row["error"]]
                    if rows and valid:
                        gap = guest - last_guest if last_guest is not None else None
                        if gap is not None and gap > GAP and base is not None:
                            engine = V3([limit * setting for limit in base])
                            trace.append((now, None, None, None))
                        last_guest, last_rx = guest, rx
                        rates.append((rx, len(rows)))
                        for row in rows:
                            result = None
                            began = time.perf_counter()
                            if calibration and calibration[0] <= rx < calibration[1]:
                                calibration[2].sample(row)
                            elif engine:
                                result = engine.sample(row)
                            processing_ms = (time.perf_counter() - began) * 1000
                            state.update(rssi=row["rssi_dbm"], snr=row["rx_snr_raw"], score=None,
                                         latency=processing_ms if result else None, rx=rx)
                            if gap is not None and gap > GAP:
                                state["gap"] = gap
                            if result:
                                active, score = result
                                state.update(score=score, active=active)
                                scores.write(json.dumps(dict(utc=utc(), guest=guest, host=rx, seq=row["seq"],
                                    score=score, active=active, processing_ms=processing_ms, sensitivity_scale=setting,
                                    features=engine.features)) + "\n")
                                if active and not episode:
                                    motion = dict(utc=utc(), monotonic=time.monotonic(), score=score)
                                    events.write(json.dumps(motion) + "\n")
                                    event_log.append(motion)
                                    self.events = tuple(event_log)
                                    self.on_alert()
                                episode = active
                            elif engine:
                                state["score"] = None
                        if rx - last_point >= .095:
                            trace.append((rx, state["rssi"], state["snr"], state["score"]))
                            self.history = tuple(trace)
                            last_point = rx
                else:
                    data.seek(position)
                    time.sleep(.012)

                while rates and rates[0][0] < now - 2:
                    rates.popleft()
                detail = ""
                fresh = last_rx is not None and now - last_rx <= GAP
                if calibration and now >= calibration[1]:
                    try:
                        pending = calibration[2].bounds()
                    except ValueError:
                        state["cal_error"] = "Too few calibration observations. Check the link and retry."
                    calibration = None
                if not fresh:
                    status, detail = "SENSOR UNAVAILABLE", "Waiting for fresh OFDM / HT frames"
                elif calibration:
                    status = "EXIT COUNTDOWN" if now < calibration[0] else "CALIBRATING"
                    until = calibration[0] if now < calibration[0] else calibration[1]
                    detail = f"{max(1, int(until - now + .999))} s remaining · keep the room clear during calibration"
                elif pending:
                    status, detail = "CONFIRM CALIBRATION", "Confirm the room stayed empty throughout the capture"
                elif base is None:
                    status, detail = "CALIBRATION REQUIRED", state.get("cal_error", "Start a fresh empty-room calibration")
                elif state.get("score") is None:
                    status, detail = "SENSOR UNAVAILABLE", "Collecting a complete V3 window"
                else:
                    status = "MOTION DETECTED" if state["active"] else "QUIET"
                    detail = "V3 RSSI + SNR · live OFDM / HT"
                self.view = dict(state, status=status, detail=detail, fresh=fresh, pending=pending is not None,
                                 calibrating=calibration is not None,
                                 rate=sum(count for _, count in rates) / min(2, max(.04, now - start_time)),
                                 gap_open=now-last_rx if last_rx is not None and not fresh else None)

        error = phy / "error.txt"
        released = (phy / "closed").exists()
        self.view = {
            "status": "STANDBY" if released and collector.returncode == 0 else "SENSOR UNAVAILABLE",
            "detail": ("Wi-Fi 2 released to Windows" if released and collector.returncode == 0 else
                       error.read_text() if error.exists() else "Receiver stopped. Check receiver.log for USB release."),
        }

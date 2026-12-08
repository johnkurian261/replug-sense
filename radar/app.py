"""Windows motion radar. Tk draws snapshots while the receiver and speaker work independently."""
import argparse
import io
import math
import queue
import struct
import sys
import threading
import time
import tkinter as tk
import wave
import winsound
from datetime import datetime, timezone
from tkinter import filedialog, messagebox
from zipfile import ZipFile, ZIP_DEFLATED

from sensor import ROOT, Sensor

BG = "#080D12"
PANEL = "#0D151E"
LINE = "#203242"
TEXT = "#E7F3FA"
MUTED = "#8EA8BB"
BLUE = "#49B9FF"
GREEN = "#42F2A1"
ORANGE = "#F8A662"
FONT = "Segoe UI"
MONO = "Consolas"


def blend(a, b, ratio):
    channels = (round(int(a[i:i+2], 16) * (1-ratio) + int(b[i:i+2], 16) * ratio)
                for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(channels)


class Speaker:
    def __init__(self):
        self.settings = (True, .65)
        self.jobs = queue.SimpleQueue()
        self.error = ""
        threading.Thread(target=self.work, daemon=True).start()

    def request(self, test=False):
        enabled, volume = self.settings
        if (enabled or test) and volume:
            self.jobs.put((time.monotonic(), volume))

    def work(self):
        while True:
            requested, volume = self.jobs.get()
            if time.monotonic() - requested > .5:
                continue
            blob = io.BytesIO()
            with wave.open(blob, "wb") as sample:
                sample.setparams((1, 2, 22050, 0, "NONE", ""))
                sample.writeframes(b"".join(
                    struct.pack("<h", int(13000 * volume * math.sin(2*math.pi*1320*i/22050)
                                          * min(1, i/150, (3072-i)/400)))
                    for i in range(3072)))
            try:
                winsound.PlaySound(blob.getvalue(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
                self.error = ""
            except RuntimeError as exc:
                self.error = str(exc)


class Radar:
    def __init__(self, root, start=False):
        self.root = root
        self.sensor = None
        self.speaker = Speaker()
        self.fullscreen = False
        self.closing = False
        self.setting = tk.StringVar(value="V3 original")
        self.volume = tk.IntVar(value=65)
        self.sound = tk.BooleanVar(value=True)
        root.title("Replug Sense | Motion Radar")
        root.geometry("1180x800")
        root.minsize(810, 640)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F11>", lambda _: self.full())
        root.bind("<Escape>", lambda _: self.full(False))
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=25, pady=(17, 9))
        tk.Label(header, text="REPLUG / SENSE", bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(side="left")
        tk.Label(header, text="WIRELESS MOTION RADAR", bg=BG, fg=MUTED, font=(MONO, 10)).pack(side="right")
        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=23)
        controls = tk.Frame(root, bg=BG)
        controls.pack(fill="x", padx=23, pady=(10, 14))
        top = tk.Frame(controls, bg=BG)
        top.pack(fill="x", pady=(0, 7))
        self.start_button = self.button(top, "Start sensing", self.start, True)
        self.stop_button = self.button(top, "Stop sensing", self.stop)
        self.cal_button = self.button(top, "Empty-room calibration", self.calibrate)
        self.button(top, "Restore Wi-Fi 2", self.stop)
        self.button(top, "Fullscreen  F11", self.full)
        bottom = tk.Frame(controls, bg=BG)
        bottom.pack(fill="x")
        self.button(bottom, "Event history", self.show_events)
        self.button(bottom, "Export recording", self.export)
        tk.Checkbutton(bottom, text="Sound alerts", variable=self.sound, command=self.sound_settings,
                       bg=BG, fg=TEXT, selectcolor=PANEL, activebackground=BG, activeforeground=TEXT,
                       font=(FONT, 9)).pack(side="left", padx=(6, 0))
        tk.Scale(bottom, from_=0, to=100, orient="horizontal", variable=self.volume,
                 command=self.sound_settings, showvalue=False, label=None, length=65, bg=BG,
                 fg=TEXT, troughcolor=LINE, highlightthickness=0).pack(side="left")
        self.button(bottom, "Test sound", lambda: self.speaker.request(test=True))
        sensitivity = tk.OptionMenu(bottom, self.setting, "V3 original", "Experimental · higher",
                                    "Experimental · lower", command=self.sensitivity)
        sensitivity.configure(bg=PANEL, fg=TEXT, activebackground=LINE, highlightthickness=0, font=(FONT, 9))
        sensitivity["menu"].configure(bg=PANEL, fg=TEXT, activebackground=LINE)
        sensitivity.pack(side="right")
        if start:
            root.after(300, self.start)
        self.animate()

    def button(self, parent, label, action, accent=False):
        button = tk.Button(parent, text=label, command=action, font=(FONT, 9, "bold"),
                           bg=BLUE if accent else PANEL, fg=BG if accent else TEXT,
                           activebackground=LINE, activeforeground=TEXT, disabledforeground=MUTED,
                           bd=0, padx=10, pady=5, cursor="hand2")
        button.pack(side="left", padx=(0, 5))
        return button

    def start(self):
        if self.sensor and not self.sensor.finished.is_set():
            return
        self.setting.set("V3 original")
        name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        self.sensor = Sensor(ROOT / "radar" / "runs" / name, self.speaker.request)

    def stop(self):
        if self.sensor and not self.sensor.finished.is_set():
            self.sensor.stop()

    def close(self):
        if self.sensor and not self.sensor.finished.is_set():
            self.closing = True
            self.stop()
        else:
            self.root.destroy()

    def full(self, enabled=None):
        self.fullscreen = not self.fullscreen if enabled is None else enabled
        self.root.attributes("-fullscreen", self.fullscreen)

    def calibrate(self):
        if self.sensor.view.get("pending"):
            answer = messagebox.askyesno("Confirm calibration", "Was the room empty for the entire two-minute capture?")
            self.sensor.commands.put(("confirm", answer))
        elif messagebox.askokcancel("Empty-room calibration",
                                    "You will have 60 seconds to leave, followed by two minutes of capture."):
            self.sensor.commands.put(("calibrate", None))

    def sound_settings(self, *_):
        self.speaker.settings = (self.sound.get(), self.volume.get() / 100)

    def sensitivity(self, name):
        if self.sensor:
            self.sensor.commands.put(("sensitivity", {"V3 original": 1., "Experimental · higher": .9,
                                                       "Experimental · lower": 1.1}[name]))

    def show_events(self):
        window = tk.Toplevel(self.root, bg=BG)
        window.title("Motion event history")
        view = tk.Text(window, bg=PANEL, fg=TEXT, font=(MONO, 11), padx=14, pady=14, width=54, height=18)
        view.pack(fill="both", expand=True)
        def refresh():
            if not window.winfo_exists():
                return
            events = self.sensor.events if self.sensor else ()
            view.configure(state="normal")
            view.delete("1.0", "end")
            view.insert("1.0", "\n".join(f"{e['utc']}  {e['score']:.3f}" for e in reversed(events))
                        or "No motion episodes recorded.")
            view.configure(state="disabled")
            window.after(1000, refresh)
        refresh()

    def export(self):
        if not self.sensor:
            messagebox.showinfo("Export recording", "Start sensing to create a recording.")
            return
        filename = filedialog.asksaveasfilename(defaultextension=".zip", filetypes=[("ZIP recording", "*.zip")])
        if filename:
            threading.Thread(target=self.write_export, args=(filename, self.sensor.folder), daemon=True).start()

    def write_export(self, filename, folder):
        try:
            with ZipFile(filename, "w", ZIP_DEFLATED) as archive:
                for name in ("scores.jsonl", "events.jsonl", "phy/batches.jsonl", "phy/clock.jsonl",
                             "calibration.confirmed", "calibration.invalid"):
                    path = folder / name
                    if path.is_file():
                        # Take a complete-line snapshot even while workers are writing.
                        data = path.read_bytes()
                        if name.endswith(".jsonl") and not data.endswith(b"\n"):
                            end = data.rfind(b"\n")
                            data = data[:end+1]
                        archive.writestr(name, data)
            self.export_result = "Recording exported"
        except OSError as exc:
            self.export_result = f"Export failed · {exc}"

    def label(self, x, y, text, color=MUTED, size=10, anchor="w", font=MONO):
        self.canvas.create_text(x, y, text=text, fill=color, font=(font, size), anchor=anchor)

    def draw(self, now, view, history, events):
        c = self.canvas
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        split = width * .61
        margin = 16
        c.create_rectangle(1, 1, split-8, height-1, fill=PANEL, outline=LINE)
        c.create_rectangle(split+4, 1, width-1, height-1, fill=PANEL, outline=LINE)
        self.label(margin, 24, "SIGNAL FIELD", BLUE)
        self.label(split+20, 24, "LIVE TELEMETRY", BLUE)
        self.label(split-23, 24, "2.4 GHz  /  RTL8188EU", anchor="e")
        status = view["status"]
        motion, quiet = status == "MOTION DETECTED", status == "QUIET"
        accent = GREEN if motion else BLUE if quiet or status == "STANDBY" else ORANGE
        self.label(split/2, 59, status, accent, 25, "center", FONT)
        self.label(split/2, 85, view["detail"].splitlines()[0][:85], MUTED, 9, "center")
        radius = max(40, min(split*.40, (height-174)*.5))
        x, y = split*.50, (height+53)*.5
        for fraction in (.2, .4, .6, .8, 1):
            r = radius*fraction
            c.create_oval(x-r, y-r, x+r, y+r, outline=LINE)
        for angle in range(0, 360, 15):
            a = math.radians(angle)
            dx, dy = math.cos(a), math.sin(a)
            c.create_line(x+dx*(radius-4), y+dy*(radius-4), x+dx*(radius+4), y+dy*(radius+4), fill=MUTED)
            if angle % 45 == 0:
                c.create_line(x+dx*10, y+dy*10, x+dx*(radius-8), y+dy*(radius-8), fill=LINE)
        if motion or quiet:
            strength = min(1, (view.get("score") or 0) / 2)
            sweep = (now % 4.5) / 4.5 * 360
            for step in range(14, 0, -1):
                c.create_arc(x-radius, y-radius, x+radius, y+radius, start=sweep-step*3, extent=3.5,
                             fill=blend(PANEL, accent, (.02+.18*(1-step/15))*(.7+.6*strength)), outline="")
            a = math.radians(sweep)
            c.create_line(x, y, x+radius*math.cos(a), y-radius*math.sin(a), fill=accent)
            for i in range(3 if motion else 1):
                phase = ((now*.58+i/3) % 1 if motion else (.5+.5*math.sin(now*1.4))*.6)
                r = radius*(.1+phase*.9)
                fade = (1-phase)*(.30+.55*strength)
                c.create_oval(x-r, y-r, x+r, y+r, outline=blend(PANEL, accent, fade), width=2 if motion else 1)
        c.create_oval(x-4, y-4, x+4, y+4, fill=accent, outline="")
        footer = getattr(self, "export_result", "") or ("Audio device error" if self.speaker.error else
                                                         "RF activity visualization · no position or tracking")
        self.label(split/2, height-25, footer, MUTED, 9, "center")
        left, right = split+20, width-18
        rx = view.get("rx")
        fresh = view.get("fresh") and rx is not None and now-rx <= .5
        self.label(left, 50, "SENSOR HEALTH")
        self.label(right, 50, "PHY ONLINE" if fresh else "UNAVAILABLE", BLUE if fresh else ORANGE, 9, "e")
        slot = (height-194)/3
        fields = (("RSSI", "dBm", "rssi", BLUE), ("SNR", "raw", "snr", "#82C5FF"),
                  ("MOTION SCORE", "", "score", GREEN))
        for index, (name, units, key, color) in enumerate(fields):
            value = view.get(key) if fresh else None
            display = "—" if value is None else (f"{value:.2f}" if index == 2 else f"{value:g} {units}")
            top = 70+index*slot
            self.label(left, top+12, name)
            self.label(right, top+12, display, TEXT, 13, "e")
            self.plot(left, top+29, right, top+slot-7, index+1, history, now, color)
        start = height-110
        gap = view.get("gap")
        current_gap = view.get("gap_open")
        latency = view.get("latency") if fresh else None
        age = now-events[-1]["monotonic"] if events else None
        rows = [("OFDM / HT rate", f"{view.get('rate', 0):.1f} pkt/s" if fresh else "—"),
                ("Open PHY gap" if current_gap is not None else "Last gap > 0.5 s",
                 f"{current_gap:.2f} s" if current_gap is not None else f"{gap:.2f} s" if gap is not None else "—"),
                ("Detector compute", f"{latency:.2f} ms" if latency is not None else "—"),
                ("Since last motion", f"{age:.0f} s" if age is not None else "—"),
                ("Detected episodes", str(len(events)))]
        for index, (label, value) in enumerate(rows):
            self.label(left, start+index*19, label)
            self.label(right, start+index*19, value, TEXT, anchor="e")

    def plot(self, x1, y1, x2, y2, column, history, now, color):
        c = self.canvas
        c.create_rectangle(x1, y1, x2, y2, outline=LINE, fill=BG)
        points = [(row[0], row[column]) for row in history if now-row[0] < 60]
        values = [v for _, v in points if v is not None]
        if column == 3:
            low, high = 0, max(1.2, max(values, default=0)*1.1)
        else:
            low, high = min(values, default=0)-2, max(values, default=1)+2
        def vertical(v):
            return y2 - (y2-y1)*(v-low)/(high-low)
        if column == 3:
            y = vertical(1)
            c.create_line(x1, y, x2, y, fill=ORANGE, dash=(4, 4))
            self.label(x1+6, y-1, "1.00 TRIGGER", ORANGE, 8, "sw")
        segment = []
        last = None
        for stamp, value in points:
            if value is None or (last is not None and stamp-last > .5):
                if len(segment) >= 4:
                    c.create_line(*segment, fill=color, width=1.5)
                segment.clear()
            if value is not None:
                segment.extend((x2-(now-stamp)*(x2-x1)/60, vertical(value)))
            last = stamp
        if len(segment) >= 4:
            c.create_line(*segment, fill=color, width=1.5)

    def animate(self):
        now = time.monotonic()
        sensor = self.sensor
        view = sensor.view if sensor else {"status": "STANDBY", "detail": "Start sensing to connect the PHY receiver"}
        if view.get("fresh") and now-view["rx"] > .5:
            view = dict(view, status="SENSOR UNAVAILABLE", detail="Waiting for fresh OFDM / HT frames", fresh=False)
        running = bool(sensor and not sensor.finished.is_set())
        self.start_button["state"] = "disabled" if running else "normal"
        self.stop_button["state"] = "normal" if running else "disabled"
        self.cal_button.configure(text="Confirm empty room" if view.get("pending") else "Empty-room calibration",
                                  state="normal" if running and (view.get("pending") or
                                      (view.get("fresh") and not view.get("calibrating"))) else "disabled")
        if self.closing and not running:
            self.root.destroy()
            return
        self.draw(now, view, sensor.history if sensor else (), sensor.events if sensor else ())
        self.root.after(16, self.animate)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--start", action="store_true")
    app = tk.Tk()
    Radar(app, cli.parse_args().start)
    app.mainloop()

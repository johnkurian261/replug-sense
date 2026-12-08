"""VirtualBox transport for the installed, kernel-matched Replug receiver."""
import os
import ipaddress
import shlex
import re
import subprocess
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
VB=r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
VM="kali-linux-2026.1-virtualbox-amd64"
def auth():
    return ["--username", os.environ["REPLUG_GUEST_USER"], "--passwordfile", os.environ["REPLUG_GUEST_PASSWORD_FILE"]]

def admin(command):
    return guest("bash -ec " + shlex.quote(command))
def box(*args,timeout=90):
    try:
        run=subprocess.run([VB,*args],capture_output=True,text=True,timeout=timeout,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"VirtualBox {args[0]} timed out after {timeout} seconds") from None
    if run.returncode:raise RuntimeError((run.stderr or run.stdout).strip())
    return run.stdout

def guest(command,timeout=90):
    return box("guestcontrol",VM,"run",*auth(),"--","/bin/bash","-c",command,timeout=timeout)

class Guest:
    def __init__(self,folder):
        self.folder=folder
        self.started=False
        self.controller=False
        self.old_cpus=None
        self.usb=None
        self.share=False
        self.stop_requested=False

    def prepare(self):
        auth()
        self.profile=os.environ["REPLUG_WIFI_PROFILE"]
        self.bssid=os.environ["REPLUG_BSSID"].lower()
        self.gateway=str(ipaddress.IPv4Address(os.environ["REPLUG_GATEWAY"]))
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",self.bssid):
            raise ValueError("Invalid REPLUG_BSSID")
        state=box("showvminfo",VM,"--machinereadable")
        if 'VMState="poweroff"' not in state:raise RuntimeError("Kali is already in use. Close the existing demo or shut down Kali before starting another.")
        if 'xhci="off"' in state:
            box("modifyvm",VM,"--usb-xhci","on")
            self.controller=True
        cpus=int(re.search(r"(?m)^cpus=(\d+)",state)[1])
        if cpus>2:
            box("modifyvm",VM,"--cpus","2")
            self.old_cpus=cpus
        box("startvm",VM,"--type","headless")
        self.started=True
        for _ in range(90):
            if self.stop_requested:raise RuntimeError("Stopped")
            try:
                kernel=guest("uname -r",8).strip()
                break
            except (RuntimeError,subprocess.TimeoutExpired):time.sleep(2)
        else:raise RuntimeError("Guest service did not become ready")
        if kernel!="7.2.15+kali-amd64":raise RuntimeError("Kernel mismatch: "+kernel)
        devices=[s for s in re.split(r"\r?\n\s*\r?\n",box("list","usbhost")) if "0x8179" in s and "0x0bda" in s.lower()]
        if len(devices)!=1:raise RuntimeError("Expected exactly one RTL8188EU")
        uid=re.search(r"UUID:\s*([\w-]+)",devices[0])[1]

        box("sharedfolder","add",VM,"--name","replug_demo","--hostpath",str(self.folder),"--transient")
        self.share=True
        for p in [ROOT/"linux_v3"/"rtl8xxxu-7.2.15+kali-amd64.ko",ROOT/"linux_v3"/"v3_trial.py",ROOT/"phy_status_poc.py"]:
            box("guestcontrol",VM,"copyto",*auth(),str(p),"/tmp/")
        admin("mkdir -p /mnt/replug_demo; mount -t vboxsf replug_demo /mnt/replug_demo; modprobe -r rtl8xxxu; modprobe mac80211; insmod /tmp/rtl8xxxu-7.2.15+kali-amd64.ko")
        box("controlvm",VM,"usbattach",uid)
        self.usb=uid
        time.sleep(5)
        admin(f"udevadm settle; nmcli radio wifi on; for i in {{1..12}}; do nmcli device set wlan0 managed yes || true; nmcli -w 15 connection up {shlex.quote(self.profile)} ifname wlan0 && break; sleep 3; done; iw dev wlan0 link | grep -Fiq {self.bssid}; test -n \"$(find /sys/kernel/debug/ieee80211 -name phy_log -print -quit)\"")
    def record(self,name,label,split,seconds):
        # Each session folder is new. stdout and the return status are monitored by the UI.
        cmd=f"env PYTHONPATH=/tmp python3 -B /tmp/v3_trial.py {label} --bssid {self.bssid} --gateway {self.gateway} --pps 25 --seconds {seconds} --session {self.folder.name}-{name} --split {split} --out /mnt/replug_demo/{name}.jsonl"
        return subprocess.Popen([VB,"guestcontrol",VM,"run",*auth(),"--","/bin/bash","-c",cmd],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    def close(self):
        if self.started:
            if self.usb:box("controlvm",VM,"usbdetach",self.usb)
            box("controlvm",VM,"acpipowerbutton")
            for _ in range(60):
                try:
                    if 'VMState="poweroff"' in box("showvminfo",VM,"--machinereadable"):break
                except RuntimeError:pass
                time.sleep(1)
            else:raise RuntimeError("Guest shutdown pending")
        if self.old_cpus:box("modifyvm",VM,"--cpus",str(self.old_cpus))
        if self.controller:box("modifyvm",VM,"--usb-xhci","off","--usb-ohci","on")









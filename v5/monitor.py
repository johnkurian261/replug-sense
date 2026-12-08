"""Read-only Windows status panel; never holds an acquisition or scoring lock."""
import json,sys,time,tkinter as tk
from pathlib import Path
def last(path):
    try:
        with path.open("rb") as f:
            f.seek(0,2);f.seek(max(0,f.tell()-65536))
            lines=f.read().split(b"\n")[:-1]
        return json.loads(lines[-1]) if lines else None
    except (OSError,IndexError,ValueError):return None
def main(folder):
    root=tk.Tk();root.title("Replug Sense V5")
    label=tk.Label(root,font=("Segoe UI",15),justify="left",padx=18,pady=16);label.pack()
    def update():
        now=time.monotonic()
        b=last(folder/"batches.jsonl");s=last(folder/"scores.jsonl")
        if (folder/"closed").exists():msg="Receiver released"
        elif not b or now-b["host_receive"]>1:msg="Unknown · waiting for acquisition"
        elif not s or now-s["decision"]>.5 or s["stale"]:msg="Unknown · waiting for fresh scored OFDM"
        else:
            msg="\n".join(f"{k}    "+("Unknown" if v is None else "Motion" if v["active"] else "Quiet") for k,v in s["states"].items())
        label.config(text=msg);root.after(250,update)
    update();root.mainloop()
if __name__=="__main__":main(Path(sys.argv[1]))

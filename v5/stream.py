"""Kali: persistent stdout transport, nonblocking receiver, one message per 25 Hz tick."""
import argparse,base64,json,os,queue,socket,struct,sys,threading,time
from pathlib import Path
R=struct.Struct("<QibBBBH6s24s32s")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("seconds",type=float)
    p.add_argument("--bssid",required=True)
    p.add_argument("--gateway",required=True)
    args=p.parse_args()
    ap=bytes.fromhex(args.bssid.replace(":",""))
    outgoing=queue.Queue(512)
    def sender():
        for msg in iter(outgoing.get,None):
            msg["send"]=time.monotonic()
            print(json.dumps(msg,separators=(",",":")),flush=True)
    writer=threading.Thread(target=sender,daemon=True);writer.start()
    share=Path("/mnt/replug_demo")
    stop=threading.Event()
    def sync():
        old=""
        while True:
            try:
                if (share/"stop.request").exists():
                    stop.set()
                    return
                token=(share/"sync.req").read_text()
                tick=time.monotonic()
                if token and token!=old:
                    tmp=share/"sync.tmp"
                    tmp.write_text(json.dumps([token,tick,time.monotonic()]))
                    tmp.replace(share/"sync.ack");old=token
            except (OSError,ValueError):pass
            time.sleep(.02)
    threading.Thread(target=sync,daemon=True).start()
    fd=os.open(next(Path("/sys/kernel/debug/ieee80211").glob("*/rtl8xxxu/phy_log")),os.O_RDONLY)
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,b"wlan0")
    s.connect((args.gateway,53));s.setblocking(False)
    start=time.monotonic();due=start;prev=None;lost=0
    while os.read(fd,80*512):pass
    i=0
    while time.monotonic()-start<args.seconds and not stop.is_set():
        begin=time.monotonic();err=None;replies=0
        try:
            while s.recv(512):replies+=1
        except BlockingIOError:pass
        except OSError as e:err=e.errno
        try:s.send(struct.pack(">H",i%65536)+bytes.fromhex("0000 0001 0000 0000 0000 00 0002 0001"))
        except OSError as e:err=e.errno
        before=time.monotonic();raw=os.read(fd,80*512);after=time.monotonic()
        rows=[];gaps=0
        for off in range(0,len(raw),80):
            seq,ts,sig,mcs,flags,size,fc,addr,desc,phy=R.unpack_from(raw,off)
            if prev is not None:gaps+=int(seq!=prev+1)
            prev=seq
            if addr==ap and flags&4 and size>=28:rows.append(base64.b64encode(raw[off:off+80]).decode())
        msg=dict(i=i,begin=begin,due=due,read0=before,read1=after,elapsed=after-start,cpu=time.process_time(),
                 ring_n=len(raw)//80,seq_discontinuities=gaps,queue_lost=lost,probe_errno=err,replies=replies,rows=rows)
        try:outgoing.put_nowait(msg)
        except queue.Full:lost+=1
        i+=1;due=max(due+.04,after);time.sleep(max(0,due-time.monotonic()))
    outgoing.put(None);writer.join();s.close();os.close(fd)
if __name__=="__main__":main()

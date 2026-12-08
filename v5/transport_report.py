import argparse,base64,bisect,json,statistics as st,struct
from pathlib import Path

def load(path):
    return [json.loads(line) for line in path.read_bytes().split(b"\n")[:-1]]

RECORD=struct.Struct("<QibBBBH6s24s32s")
def packets(batch):
    for encoded in batch["rows"]:
        seq,ts,sig,rate,flags,size,fc,addr,desc,phy=RECORD.unpack(base64.b64decode(encoded))
        yield dict(seq=seq,tsf=ts%2**32,t=batch["read1"],host=batch["host_receive"],rssi_dbm=sig,
            rx_rate_idx=rate,rx_snr_raw=phy[15],modulation="OFDM/HT" if flags&1 or rate>=4 else "CCK",
            error=bool(flags&8),fc=fc)
def summary(x):
    x=sorted(x)
    return dict(n=len(x),median=st.median(x),p95=x[__import__("math").ceil(.95*len(x))-1],max=max(x)) if x else {}
def transport(folder):
    batches=load(folder/"batches.jsonl")
    clocks=load(folder/"clock.jsonl")
    if not batches:raise ValueError("No guest batches received")
    clocks=[c for c in clocks if 0<=c["offset_high"]-c["offset_low"]<=.1]
    clocks.sort(key=lambda c:c["guest1"])
    stamps=[c["guest1"] for c in clocks]
    delivery=[];unc=[];live_bounds=0
    for b in batches:
        last_seen=bisect.bisect_right(stamps,b["read1"])-1
        if last_seen>=0 and b["read1"]-stamps[last_seen]<=10:
            live_bounds+=1
        j=bisect.bisect_left(stamps,b["send"])
        near=clocks[max(j-1,0):j+1]
        if near:
            c=min(near,key=lambda c:abs(c["guest1"]-b["send"]))
            if abs(c["guest1"]-b["send"])<6:
                est=(c["offset_low"]+c["offset_high"])/2
                delivery.append(1000*(b["host_receive"]-b["send"]-est))
                unc.append(500*(c["offset_high"]-c["offset_low"]))
    pk=[r for b in batches for r in packets(b)]
    indices=[i for i,r in enumerate(pk) if r["modulation"]=="OFDM/HT" and not r["error"]]
    of=[pk[i] for i in indices]
    outages=[]
    for i,j in zip(indices,indices[1:]):
        first,last=pk[i],pk[j]
        if last["t"]-first["t"]>1:
            intervening=pk[i+1:j]
            outages.append(dict(after_seq=first["seq"],gap_s=last["t"]-first["t"],
                hardware_gap_s=((last["tsf"]-first["tsf"])%2**32)/1e6,
                cck_frames=sum(r["modulation"]=="CCK" for r in intervening),
                errored_frames=sum(r["error"] for r in intervening)))
    def gaps(rows,key):return [b[key]-a[key] for a,b in zip(rows,rows[1:])]
    gs=gaps(of,"t")
    return dict(duration_s=batches[-1]["elapsed"],ticks=len(batches),accepted_frames=len(pk),ofdm=len(of),
        ofdm_rssi_dbm=summary([r["rssi_dbm"] for r in of]),outages=outages,
        guest_tick_gap_s=summary(gaps(batches,"begin")),host_batch_gap_s=summary(gaps(batches,"host_receive")),
        ofdm_gap_s=summary(gs),ofdm_gaps_over_1s=[x for x in gs if x>1],
        all_frame_gap_s=summary(gaps(pk,"t")),debugfs_ms=summary([1000*(b["read1"]-b["read0"]) for b in batches]),
        ring_discontinuities=sum(b["seq_discontinuities"] for b in batches),guest_queue_drops=batches[-1]["queue_lost"],
        host_missing_ticks=sum(max(b["i"]-a["i"]-1,0) for a,b in zip(batches,batches[1:])),
        probe_errors=sum(b["probe_errno"] is not None for b in batches),replies=sum(b["replies"] for b in batches),
        schedule_late_ms=summary([max(0,1000*(b["begin"]-b["due"])) for b in batches]),
        ticks_with_recent_guest_clock_bracket=live_bounds,
        transport_estimate_ms=summary(delivery),clock_halfwidth_ms=summary(unc),
        queue_delay_ms=summary([1000*(b["send"]-b["read1"]) for b in batches]))
if __name__=="__main__":
    import sys
    folder=Path(sys.argv[1]);report=transport(folder)
    (folder/"transport-report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

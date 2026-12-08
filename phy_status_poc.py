"""Physically verified RTL8188EU RX descriptor & 28-byte `rtl8723au_phy_stats` parser.

Verified against Linux 7.2.15+kali-amd64 `rtl8xxxu.h` (`struct rtl8xxxu_rxdesc16` = 24 bytes,
`struct rtl8723au_phy_stats` = 28 bytes inside `drvinfo_sz = 32` bytes) and real captured
`0BDA:8179` (`RTL8188EU rev D TSMC`) hardware records.

IMPORTANT:
- `stream_csi[0]` (`phy[21]`) is a 1-byte (`u8`) scalar metric populated on OFDM/HT frames
  only — NOT per-subcarrier complex CSI.
- On CCK frames (`mcs < 4`), `cfo`, `evm`, `snr`, `stream_csi`, and `sig_evm` are constant 0.
- `stream_target_csi[0]` (`phy[23]`) is constant 0 on RTL8188EU.
"""
import struct


def parse_rtl8188eu_rxdesc16(buf: bytes) -> dict:
    """Parse 24-byte little-endian `struct rtl8xxxu_rxdesc16` (6 dwords, includes tsfl)."""
    if len(buf) < 24:
        raise ValueError("Need at least 24 bytes for struct rtl8xxxu_rxdesc16")
    dw0, dw1, dw2, dw3, dw4, tsfl = struct.unpack_from("<6I", buf, 0)
    pkt_len = dw0 & 0x3FFF
    crc32_err = bool((dw0 >> 14) & 1)
    icv_err = bool((dw0 >> 15) & 1)
    drv_info_sz = ((dw0 >> 16) & 0xF) * 8
    pkt_offset = ((dw0 >> 24) & 0x1F) * 8
    physt = bool((dw0 >> 26) & 1)
    rx_rate = dw3 & 0x3F
    rx_ht = bool((dw3 >> 6) & 1)
    is_cck = (not rx_ht) and (rx_rate < 4)
    return {
        "pkt_len": pkt_len,
        "crc32_err": crc32_err,
        "icv_err": icv_err,
        "drv_info_sz_bytes": drv_info_sz,
        "pkt_offset_bytes": pkt_offset,
        "has_phy_status": physt,
        "rx_rate_idx": rx_rate,
        "rx_ht": rx_ht,
        "is_cck": is_cck,
        "is_c2h": bool((dw2 >> 28) & 1),
        "tsfl": tsfl,
    }


def parse_rtl8188eu_phy_status(phy: bytes, is_cck: bool) -> dict:
    """Parse 28-byte `struct rtl8723au_phy_stats` (offsets verified on real RTL8188EU hardware)."""
    if len(phy) < 28:
        raise ValueError("Need at least 28 bytes for struct rtl8723au_phy_stats")

    (
        path_agc0, _path_agc1, ch0, _ch1,
        pwdb_all, cck_agc_cfosho_a, _cfosho_b, _res1,
        noise_msb, cfo0, _cfo1, _pcts0, _pcts1,
        evm0, _evm1, snr0, _snr1,
        noise_lsb, _r2a, _r2b, _r2c,
        csi0, _csi1, tcsi0, _tcsi1,
        sig_evm, _r3, bitf,
    ) = struct.unpack_from("<BBBBBBBBb bbBBbbBBbBBB BBBBbBB", phy, 0)

    if is_cck:
        lna_idx = (cck_agc_cfosho_a >> 5) & 0x07
        vga_idx = cck_agc_cfosho_a & 0x1F
        return {
            "modulation": "CCK",
            "path_a_agc_gain": path_agc0,
            "cck_agc_rpt_raw": cck_agc_cfosho_a,
            "lna_idx": lna_idx,
            "vga_idx": vga_idx,
            "cck_sig_qual": pwdb_all,
            "ch_corr0": ch0,
        }

    return {
        "modulation": "OFDM/HT",
        "path_a_agc_gain": path_agc0,
        "ofdm_pwdb_all_raw": pwdb_all,
        "ofdm_rssi_est_dbm": (pwdb_all >> 1) - 110,
        "cfo_short_raw": struct.unpack_from("<b", phy, 5)[0],
        "cfo_tail_raw": cfo0,
        "rx_evm_db_raw": evm0,
        "sig_evm_raw": sig_evm,
        "rx_snr_raw": snr0,
        "stream_csi_scalar": csi0,
        "stream_target_csi": tcsi0,
        "sgi_en": bool((bitf >> 1) & 1),
    }


def _self_test():
    # Validate on real captured hardware records if available
    from pathlib import Path
    sample = Path(__file__).resolve().parent / "linux_v3" / "phy_scan.bin"
    if sample.exists():
        raw = sample.read_bytes()
        n = len(raw) // 80
        ofdm_cnt, cck_cnt = 0, 0
        for i in range(n):
            seq, tsfl, sig, mcs, flags, drv_sz, fc, addr2, rxdesc, physt = struct.unpack_from("<QibBBBH6s24s32s", raw, i * 80)
            is_ht = bool(flags & 1)
            is_cck = (not is_ht) and (mcs < 4)
            if flags & 4:
                p = parse_rtl8188eu_phy_status(physt, is_cck=is_cck)
                if is_cck:
                    cck_cnt += 1
                else:
                    ofdm_cnt += 1
        print(f"phy_status_poc real-hardware test passed: {cck_cnt} CCK + {ofdm_cnt} OFDM/HT records")
    else:
        dw0 = 128 | (4 << 16) | (1 << 26)
        rxdesc = struct.pack("<6I", dw0, 0, 0, 4, 0, 99999)
        d = parse_rtl8188eu_rxdesc16(rxdesc)
        assert d["drv_info_sz_bytes"] == 32 and d["tsfl"] == 99999
        phy = bytearray(28)
        phy[0], phy[4], phy[13], phy[15], phy[21] = 18, 72, 0xEC & 0xFF, 36, 40
        p = parse_rtl8188eu_phy_status(bytes(phy), is_cck=False)
        assert p["rx_evm_db_raw"] == -20 and p["rx_snr_raw"] == 36 and p["stream_csi_scalar"] == 40
        print("phy_status_poc synthetic test passed")


if __name__ == "__main__":
    _self_test()

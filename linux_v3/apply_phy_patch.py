# SPDX-License-Identifier: GPL-2.0-only
"""Apply minimal, bounded read-only debugfs PHY ring-buffer patch to ~/rtl_build."""
from pathlib import Path

BUILD = Path.home() / "rtl_build"

H_ADD = """
#define REPLUG_PHY_LOG_CAP 4096
struct replug_phy_rec {
\t__le64 seq;
\t__le32 tsfl;
\t__s8   signal_dbm;
\t__u8   rxmcs;
\t__u8   flags;
\t__u8   drvinfo_sz;
\t__le16 frame_ctrl;
\t__u8   addr2[6];
\t__u8   rxdesc[24];
\t__u8   physt[32];
} __packed;
"""

PRIV_ADD = """\tspinlock_t phy_log_lock;
\tstruct replug_phy_rec *phy_log_buf;
\tu64 phy_log_head;
\tu64 phy_log_tail;
"""

C_FUNCS = """
static void replug_phy_log_push(struct rtl8xxxu_priv *priv,
\t\t\t\tconst struct rtl8xxxu_rxdesc16 *rx_desc,
\t\t\t\tconst struct rtl8723au_phy_stats *phy_stats,
\t\t\t\tconst struct ieee80211_rx_status *rx_status,
\t\t\t\tint drvinfo_sz, const struct ieee80211_hdr *hdr)
{
\tstruct replug_phy_rec rec;
\tunsigned long flags;
\tsize_t plen;

\tif (!priv->phy_log_buf)
\t\treturn;

\tmemset(&rec, 0, sizeof(rec));
\trec.tsfl = cpu_to_le32(rx_desc->tsfl);
\trec.signal_dbm = rx_status->signal;
\trec.rxmcs = rx_desc->rxmcs;
\trec.flags = (rx_desc->rxht ? 1 : 0) |
\t\t    (rx_desc->bw ? 2 : 0) |
\t\t    (rx_desc->phy_stats ? 4 : 0) |
\t\t    ((rx_desc->crc32 || rx_desc->icverr) ? 8 : 0) |
\t\t    (phy_stats && rx_desc->phy_stats && phy_stats->sgi_en ? 16 : 0);
\trec.drvinfo_sz = clamp_t(int, drvinfo_sz, 0, 255);
\tif (hdr) {
\t\trec.frame_ctrl = hdr->frame_control;
\t\tmemcpy(rec.addr2, hdr->addr2, ETH_ALEN);
\t}
\tmemcpy(rec.rxdesc, rx_desc, min_t(size_t, sizeof(*rx_desc), sizeof(rec.rxdesc)));
\tif (rx_desc->phy_stats && phy_stats && drvinfo_sz > 0) {
\t\tplen = min_t(size_t, (size_t)drvinfo_sz, sizeof(rec.physt));
\t\tmemcpy(rec.physt, phy_stats, plen);
\t}

\tspin_lock_irqsave(&priv->phy_log_lock, flags);
\trec.seq = cpu_to_le64(priv->phy_log_head);
\tpriv->phy_log_buf[priv->phy_log_head & (REPLUG_PHY_LOG_CAP - 1)] = rec;
\tpriv->phy_log_head++;
\tif (priv->phy_log_head - priv->phy_log_tail > REPLUG_PHY_LOG_CAP)
\t\tpriv->phy_log_tail = priv->phy_log_head - REPLUG_PHY_LOG_CAP;
\tspin_unlock_irqrestore(&priv->phy_log_lock, flags);
}

static ssize_t replug_phy_log_read(struct file *file, char __user *ubuf,
\t\t\t\t   size_t count, loff_t *ppos)
{
\tstruct rtl8xxxu_priv *priv = file->private_data;
\tsize_t max_recs = count / sizeof(struct replug_phy_rec);
\tstruct replug_phy_rec *tmp;
\tunsigned long flags;
\tu64 avail, n, i;

\tif (!priv->phy_log_buf || max_recs == 0)
\t\treturn 0;

\ttmp = kvcalloc(min_t(size_t, max_recs, REPLUG_PHY_LOG_CAP),
\t\t       sizeof(struct replug_phy_rec), GFP_KERNEL);
\tif (!tmp)
\t\treturn -ENOMEM;

\tspin_lock_irqsave(&priv->phy_log_lock, flags);
\tavail = priv->phy_log_head - priv->phy_log_tail;
\tn = min_t(u64, avail, min_t(size_t, max_recs, REPLUG_PHY_LOG_CAP));
\tfor (i = 0; i < n; i++) {
\t\ttmp[i] = priv->phy_log_buf[(priv->phy_log_tail + i) & (REPLUG_PHY_LOG_CAP - 1)];
\t}
\tpriv->phy_log_tail += n;
\tspin_unlock_irqrestore(&priv->phy_log_lock, flags);

\tif (n && copy_to_user(ubuf, tmp, n * sizeof(struct replug_phy_rec))) {
\t\tkvfree(tmp);
\t\treturn -EFAULT;
\t}
\tkvfree(tmp);
\treturn n * sizeof(struct replug_phy_rec);
}

static const struct file_operations fops_replug_phy_log = {
\t.open = simple_open,
\t.read = replug_phy_log_read,
\t.llseek = noop_llseek,
};
"""


def main():
    h_path = BUILD / "rtl8xxxu.h"
    h_txt = h_path.read_text()
    if "REPLUG_PHY_LOG_CAP" not in h_txt:
        target = "DECLARE_BITMAP(cam_map, RTL8XXXU_MAX_SEC_CAM_NUM);\n};"
        assert target in h_txt, "Missing rtl8xxxu_priv end"
        h_txt = h_txt.replace(target, f"DECLARE_BITMAP(cam_map, RTL8XXXU_MAX_SEC_CAM_NUM);\n{PRIV_ADD}}};\n{H_ADD}", 1)
        h_path.write_text(h_txt)

    c_path = BUILD / "core.c"
    c_txt = c_path.read_text()
    if "replug_phy_log_push" not in c_txt:
        dbg_target = 'debugfs_create_file("efuse", 0400, phydir, priv, &fops_efuse);'
        assert dbg_target in c_txt, "Missing debugfs_init target"
        dbg_repl = (
            dbg_target + "\n"
            "\tspin_lock_init(&priv->phy_log_lock);\n"
            "\tpriv->phy_log_buf = kvcalloc(REPLUG_PHY_LOG_CAP, sizeof(struct replug_phy_rec), GFP_KERNEL);\n"
            "\tpriv->phy_log_head = 0;\n"
            "\tpriv->phy_log_tail = 0;\n"
            '\tdebugfs_create_file("phy_log", 0444, phydir, priv, &fops_replug_phy_log);'
        )
        c_txt = c_txt.replace("static void rtl8xxxu_debugfs_init", C_FUNCS + "\nstatic void rtl8xxxu_debugfs_init", 1)
        c_txt = c_txt.replace(dbg_target, dbg_repl, 1)

        # Hook in rtl8xxxu_parse_rxdesc16 right after rx_status->mactime = rx_desc->tsfl;
        rx_target = "rx_status->mactime = rx_desc->tsfl;\n\t\t\trx_status->flag |= RX_FLAG_MACTIME_START;"
        assert rx_target in c_txt, "Missing rx_status->mactime target"
        # Save a stack copy of rx_desc before skb_pull modifies skb->data? No, rx_desc is already converted to CPU endianness and sits before skb_pull!
        # Wait: skb_pull advances skb->data, so rx_desc pointer still points to the headroom in skb->head!
        rx_repl = rx_target + "\n\t\t\treplug_phy_log_push(priv, rx_desc, phy_stats, rx_status, drvinfo_sz, hdr);"
        c_txt = c_txt.replace(rx_target, rx_repl, 1)

        disc_target = "rtl8xxxu_deinit_led(priv);"
        assert disc_target in c_txt, "Missing disconnect target"
        c_txt = c_txt.replace(disc_target, disc_target + "\n\tkvfree(priv->phy_log_buf);\n\tpriv->phy_log_buf = NULL;", 1)
        c_path.write_text(c_txt)
    print("Patched rtl8xxxu.h and core.c cleanly.")


if __name__ == "__main__":
    main()

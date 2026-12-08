# RTL8188EU respiration feasibility

The first experiment did not demonstrate respiration measurement. The TP-Link TL-WN725N captured real per-packet RSSI and raw receiver SNR through the existing Linux rtl8xxxu PHY instrumentation. The experiment used a fixed Wi-Fi link, 25 local probes per second, and no full CSI.

## Physical trial

The first development session included a three-minute nominal empty-room baseline and a separate three-minute seated interval with a participant-counted reference. The RF results were saved before the count was reported. Empty-room occupancy and fan status were not explicitly confirmed for this session. Previously confirmed empty-room recordings were screened separately as additional negative controls.

| Observation | Result |
| --- | --- |
| Participant-counted mean over the seated interval | 24.3 breaths/min |
| Primary fused RSSI and SNR peak in the seated interval | 7.05 cycles/min |
| Primary peak minus the count-derived rate | −17.28 cycles/min |
| Eligible OFDM/HT frames | 4,515 in the nominal baseline and 4,324 seated |
| Seated time-bin coverage after baseline rate matching and artifact rejection | 55.8% |
| Exploratory coverage with within-condition rate centering | 95.1%, with a peak at 7.95 cycles/min |

The seated RF peak failed the preset coverage, peak-strength and repeatability checks. It was also close to a packet-rate peak. The dominant PHY rate groups shifted between the baseline and seated intervals. Relaxing the rate-centering procedure recovered coverage without recovering agreement with the reference. Archived confirmed empty rooms also showed periodic peaks within the search band.

## Analysis

The offline analysis compared tapered FFT, Welch spectra, bandpass autocorrelation, floating-mean Lomb–Scargle on irregular packet timestamps, Haar wavelet denoising, and RSSI/SNR spectral fusion. It screened abrupt changes, used empty-room medians by PHY rate, and examined packet availability and rate composition as controls. A spectral peak is a frequency candidate. Identifying breathing requires reproducibility and agreement with an independent reference.

Patwari et al. combined RSS measurements from multiple links and found that individual links could perform poorly. Yiğitler et al. showed how geometry affects sensitivity and how harmonics can dominate some placements. These findings motivate testing multiple positions and orientations with matching controls. [Patwari et al., DOI 10.1109/TMC.2013.117](https://doi.org/10.1109/TMC.2013.117) · [Yiğitler et al., DOI 10.1109/TMC.2019.2897682](https://doi.org/10.1109/TMC.2019.2897682)

Further trials are paused. Sideways and alternate seated positions, standing, ordinary movement, an empty-room fan control, and independent replication remain pending. The radar has no breathing waveform or rate display.

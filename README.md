# Replug Sense

[![MIT for project application code and docs](https://img.shields.io/badge/MIT-project%20application%20code%20and%20docs-blue)](#license)

Replug Sense is an offline experiment in detecting movement from a Wi-Fi link. A TP-Link TL-WN725N (Realtek RTL8188EU, USB ID `0bda:8179`) receives frames from a local access point. A patched Linux driver exports per-packet PHY metadata. A Windows dashboard displays the detector state and sounds one alert when it changes from quiet to motion. The person being sensed carries no transmitter.

## Windows Motion Radar

The new Windows dashboard displays real RSSI, raw SNR, motion score, the 1.00 trigger line, packet rate and gaps. Its sweep and pulses visualize RF activity. Position and tracking are outside the scope of this sensor.

![Replug Sense Motion Radar displaying a live V3 motion episode](docs/screenshots/motion-radar.png)

![Live RSSI, SNR and motion score with a visible gap in the plots](docs/screenshots/live-telemetry.png)

Follow the hardware and configuration steps below, then open **Start Motion Radar.cmd**. Select **Start sensing** and complete the two-minute empty-room calibration after the exit countdown. The radar uses a persistent Kali guest stream at 25 probes per second and defaults to the original V3 detector. Its controls include adjustable sound, fullscreen, event history, recording export and USB release. See [the radar guide](radar/README.md) for details.

In one guided hardware check, V3 recorded an onset 1.54 seconds after the entry instruction ended and 1.96 seconds after the exit instruction ended. Another onset occurred during the walking instruction. The participant confirmed following the cues and hearing beeps. Those times measure cue-to-detector delay and include reaction time. V3 remained active during parts of the stationary intervals, so the trial does not establish reliable rearming or repeatable accuracy.

## What the experiments established

| Measurement | Result |
|---|---|
| Earlier two evaluation sessions | Six of six movement intervals detected over 12 confirmed trials |
| Earlier per-packet decisions | 1,677 true positives, 6 false negatives, 1,982 true negatives, 0 false positives. Adjacent decisions share most of their data. |
| Earlier non-overlapping four-second blocks | 88.6% balanced accuracy across 39 blocks |
| Later live demonstration | Missed entry, walking and exit. Peak scores were 0.926, 0.926 and 0.973. The following empty interval peaked at 0.983. |
| Live versus offline replay | Identical scores and states on all 7,472 mutually scored packets from the failed demo. Two pre-entry packet gaps produced 49 extra warm-up decisions in the live implementation. |
| Follow-up at a different link condition | The user reported that the beep worked. Uncued alerts showed rearming. Entry recall and false-alarm rate require labelled repetitions. |

The successful calibration had median RSSI of −57 dBm and median raw SNR of 55. The failed live calibration measured −75 dBm and 34. The follow-up measured −58 dBm and 57. Placement and rate adaptation changed together. These experiments support motion sensing under some conditions and leave reliable entry detection, stationary occupancy and long-term false-alarm performance open.

## Experimental respiration sensing

The first RTL8188EU trial did not demonstrate respiration measurement. The participant-counted average was 24.3 breaths/min and the blind radio peak was 7.05 cycles/min. The radio peak also failed quality checks. [Trial findings and limitations](docs/respiration-feasibility.md)

## Detector and latency

V3 filters to OFDM/HT frames. It measures RSSI standard deviation, a half-window RSSI median step, and the standard deviation of the receiver’s raw SNR field. Empty-room calibration fits a 99th percentile and a floor for each feature. Scoring uses up to 4.1 seconds of history, at least 3.5 seconds of span and 12 packets. Two scores above 1.0 initiate motion. The detector rearms after its release condition persists for 1.5 seconds. Only detector state transitions generate motion beeps. Spoken cues and calibration tones serve separate purposes.

The score indicates evidence relative to the threshold. It has no calibrated probability interpretation. The live dashboard resets its window after gaps longer than one second. Historical cue latency was about 3.56 seconds on short test files. The shorter-window benchmark reached 2.56 seconds with a 2.5-second window but produced a 12.3% false-positive rate in one session. The default demonstration retains the validated V3 parameters.

## Running the Windows and Linux demonstration

This hardware-specific prototype expects Windows, Python 3.12 with Tk, VirtualBox with USB passthrough and Guest Additions, and the prepared Kali guest named `kali-linux-2026.1-virtualbox-amd64`. The recorded setup used kernel `7.2.15+kali-amd64`, guest interface `wlan0`, and a VirtualBox shared folder. The radar streams measurements over a persistent guest-control connection and uses the shared folder for clock exchange and shutdown signaling. Run only against your own access point with informed participants.

1. Prepare matching Linux kernel sources and headers. The driver patcher in `linux_v3/apply_phy_patch.py` targets a working copy of the matching rtl8xxxu sources under `~/rtl_build`. Build the custom module for the guest kernel and place it at `linux_v3/rtl8xxxu-7.2.15+kali-amd64.ko` locally. The existing experimental installation can use its already built module. The binary is excluded from Git.
2. Configure `REPLUG_GUEST_USER`, `REPLUG_GUEST_PASSWORD_FILE`, `REPLUG_WIFI_PROFILE`, `REPLUG_BSSID` and `REPLUG_GATEWAY` in the host environment. The password-file variable points to a private file outside this checkout. The exported launcher expects a guest account already authorized to perform the module, mount and interface operations directly. The guest must have a saved Wi-Fi profile for your AP. The host internal Wi-Fi remains available while the dongle belongs to Kali.
3. With the guest powered off, run `Start Motion Demo.cmd`. Start the exit countdown, leave for the two-minute calibration and confirm that the room remained empty. The receiver sends 25 local probes per second. Use the dashboard to start the spoken test or stop acquisition and release the USB device.

The export externalizes the original lab configuration. Source compilation and replay checks are documented with the release; a new physical installation requires its own end-to-end check.

## Source map

- `phy_status_poc.py`, `linux_v3/` — descriptor parsing, driver instrumentation and capture. The stream includes scalar RSSI and SNR. No complex subcarrier CSI is used.
- `evaluate_v3.py`, `v4_latency_bench.py` — reference evaluation and window-length comparison.
- `live_demo.py`, `live_demo_vm.py` — Windows display, state transitions, audio and guest lifecycle.
- `failure_audit.py`, `controlled_retest.py` — packet-by-packet parity and labelled cue diagnostics. The parity script expects the historical files in their original local layout.
- `development_detector.py` — separate development candidate. Independent validation is pending.
- `mission3/reliability.py` — empty-room reliability analysis. The hour-long run is pending.

Experiments write private packet traces and event timestamps locally. The repository contains source and aggregate findings. For performance claims, keep calibration, development and held-out evaluation sessions distinct and record participant-confirmed action intervals.

## License

The original Replug Sense application, user-space capture and analysis code, launchers, and written documentation identified in the license scope are available under the [MIT License](LICENSE), copyright © 2026 John Kurian.

The [rtl8xxxu patcher](linux_v3/apply_phy_patch.py) is separately licensed under [GPL-2.0-only](LICENSES/GPL-2.0-only.txt). The repository supplies the patcher as source. Build the modified module locally using matching Linux sources and headers. For the full file scope, screenshot exclusions, external dependencies, and driver redistribution requirements, see [Third-party notices](THIRD_PARTY_NOTICES.md).

## Contributing

Create a feature branch and open a pull request against `main`. Include the changes you made, the checks you ran, and the origins and licenses of any external material you added. See the [contribution guide](CONTRIBUTING.md) for review and hardware-data handling.

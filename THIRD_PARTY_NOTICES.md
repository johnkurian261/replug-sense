# License scope and third-party notices

## MIT scope

Copyright © 2026 John Kurian. The [root MIT License](LICENSE) applies to the original project material in the following tracked paths. A more specific notice governs any separately licensed material added in the future.

| Components | Paths |
| --- | --- |
| Detectors and research tools | `sense.py`, `sense_v2.py`, `benchmark_lit.py`, `controlled_retest.py`, `development_detector.py`, `evaluate_v3.py`, `failure_audit.py`, `v4_latency_bench.py`, `mission3/reliability.py` |
| User-space capture and parsing | `linux_v3/v3_trial.py`, `phy_status_poc.py`, `v5/collect.py`, `v5/monitor.py`, `v5/stream.py`, `v5/transport_report.py` |
| Windows application and launchers | `live_demo.py`, `live_demo_vm.py`, `radar/app.py`, `radar/sensor.py`, `Start Motion Demo.cmd`, `Start Motion Radar.cmd` |
| Project text and configuration | `.gitignore`, `README.md`, `radar/README.md`, `docs/respiration-feasibility.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md` |

The documentation screenshots in `docs/screenshots/` are outside the MIT grant. They capture the project interface inside Windows and can contain third-party interface elements. Third-party trademarks and other separately owned assets retain their existing rights.

## Linux kernel instrumentation

`linux_v3/apply_phy_patch.py` contains kernel instrumentation and target-code snippets for the Linux `rtl8xxxu` driver. The script is marked `GPL-2.0-only`, with the [full license text](LICENSES/GPL-2.0-only.txt) provided in this repository. Upstream `core.c` and `rtl8xxxu.h` specify GPL-2.0-only. Their notices credit Jes Sorensen and, for portions of the driver, Realtek Corporation. Preserve the original file headers and all notices when applying the patch. The MIT grant covers the original user-space capture and parser code listed above. Its use of the driver’s record format leaves the kernel source under its own license. [Upstream core.c](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtl8xxxu/core.c) · [Upstream rtl8xxxu.h](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtl8xxxu/rtl8xxxu.h) · [Kernel licensing rules](https://www.kernel.org/doc/html/latest/process/license-rules.html)

The GitHub repository contains the patcher source. The patched driver tree, compiled `.ko`, firmware, and guest VM image are outside this distribution. Build the module locally from matching kernel sources. Before distributing a patched module, verify the exact upstream or downstream source revision and prepare the complete corresponding source, including the modifications and build scripts required by GPLv2. Preserve applicable copyright and license notices, mark modified files and dates, and satisfy GPLv2 §3 for any object-code distribution. Keep compiled modules out of repository commits and GitHub release assets until that work is complete. The corresponding-source package for the local lab binary has not been assembled or verified. [GPLv2 text](LICENSES/GPL-2.0-only.txt)

## External runtime dependencies

The tracked Python programs use the Python standard library and local project modules. The repository vendors no Python packages or runtime binaries. The following are separately installed.

| Dependency | Applicable terms |
| --- | --- |
| CPython 3.12 and its standard library | The Python Software Foundation license and bundled component notices apply. [Python license](https://docs.python.org/3.12/license.html) |
| Tcl/Tk, used by `tkinter` | The Tcl/Tk license terms and individual component notices apply. [Tcl/Tk licenses](https://www.tcl-lang.org/software/tcltk/license.html) |
| Oracle VirtualBox base package and Guest Additions | Oracle identifies these as GPLv3 distributions. Consult the notices for the installed release. The optional Extension Pack has separate terms and is not redistributed by this project. [VirtualBox licensing FAQ](https://github.com/VirtualBox/virtualbox-website/blob/main/wiki/Licensing_FAQ.md) |
| Kali Linux guest, kernel, guest commands and firmware | Terms vary by package and firmware image. Check the exact package’s `debian/copyright` or installed `/usr/share/doc/<package>/copyright`. [Kali Linux Open Source Policy](https://www.kali.org/docs/policy/kali-linux-open-source-policy/) |
| Microsoft Windows and its system APIs | Windows and its system components remain subject to their vendor terms. The repository provides project scripts that call installed components. |

## Research implementations and audit limits

`benchmark_lit.py` and the evaluation tools implement literature-inspired Haar, spectral, and change-detection methods in project code. The tracked inventory and source review found no vendored external research implementation. The respiration report cites publications as research references. Their code, figures, and datasets are outside the project’s MIT grant. Cite prior work and document applicable terms if importing an implementation, figure, or dataset.

The audit covered tracked files and reachable history, the driver patcher, imports and external runtime calls, the local lab’s separate driver artifacts, and GitHub tags and release assets. A source review can identify visible provenance and licensing signals. Authorship or permission for a future contribution remains the contributor’s responsibility.

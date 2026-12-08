# Contributing to Replug Sense

1. Start from the latest `main` and create a feature branch such as `docs/clarify-setup` or `fix/receiver-status`.
2. Keep each pull request focused. Describe the behavior affected, the tests you ran, and any hardware or operating-system assumptions. For hardware tests, report whether measurements came from live hardware, recorded data, or synthetic fixtures.
3. Run `git diff --check` and `python -m compileall -q .`. For changes to the PHY parser, also run `python phy_status_poc.py`. Keep credentials, private recordings, binaries, and VM images out of the commit.
4. Open a pull request against `main` and request a maintainer review. Address feedback on the same branch and update the test notes after changes. Ask the maintainer to review any changes to licensing, driver instrumentation, or artifacts before merge.

Submit material you have the right to contribute under the license for the component it changes. Original application, analysis, and documentation changes use the [MIT License](LICENSE). Changes to the GPL-2.0-only driver patcher follow its [GPLv2 terms](LICENSES/GPL-2.0-only.txt). For third-party code, assets, and research implementations, identify the source and exact version, include the applicable license and notices, and explain any distribution conditions in the pull request. See [Third-party notices](THIRD_PARTY_NOTICES.md) for the file scope and driver redistribution requirements.

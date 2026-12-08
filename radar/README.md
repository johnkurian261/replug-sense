# Replug Sense Motion Radar

Complete the [hardware and guest setup](../README.md#running-the-windows-and-linux-demonstration). Open **Start Motion Radar.cmd** and select **Start sensing**. The receiver starts Kali and attaches the TP-Link RTL8188EU. The session uses one persistent guest stream at 25 router probes per second. Keep the laptop and router fixed once calibration begins.

Select **Empty-room calibration**, leave during the 60-second countdown, and keep the room empty for the following two minutes. Return when **Confirm calibration** appears and confirm only if the full capture was empty. An expired or interrupted data stream is shown as **Sensor unavailable**. A complete V3 window is required for a live Quiet or Motion detected state.

The radar shows radio signal activity. The sweep and pulse rings represent detector activity and score. The graphs show the most recent 60 seconds, with blank sections for gaps. SNR is reported in raw PHY units. The packet rate counts accepted OFDM/HT frames received in a two-second interval. The compute timer measures host time inside the scoring call. A physical onset-to-alert measurement requires a separately timed reference action.

**V3 original** uses the original features, calibration bounds, trigger score of 1.00, and motion hysteresis. The two explicitly experimental presets multiply the feature bounds by 0.90 or 1.10, respectively. The original preset is selected when a session starts.

Sound alerts occur once per observed motion episode. Sound test is a separate manual action. Volume changes affect the application's generated tone. Event history displays UTC timestamps for the current session. Export creates a ZIP snapshot of raw batches, clock sync measurements, scores, events and calibration state. Original recordings remain under radar/runs.

**Stop sensing** and **Restore Wi-Fi 2** both close the stream and return the dongle to Windows. Wait for the release confirmation before restarting. F11 toggles fullscreen and Escape exits it.

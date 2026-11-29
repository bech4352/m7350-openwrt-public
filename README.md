# OpenWrt for the TP-Link M7350(EU) v5.3

Run OpenWrt 25.12.6 on the **M7350(EU), Ver: 5.3** with **EU firmware Build 181220**. Check the model and hardware version on the label under the battery, and the firmware build on the TP-Link dashboard.

![M7350 front display showing OpenWrt colour bars, then an LTE connection with two signal bars, estimated battery level and two Wi-Fi clients](docs/m7350-display.png)

*The boot colour test (left) and the LTE status screen with example readings (right).*

## What's working

- **4G internet over USB.** With an active data SIM, OpenWrt starts a 4G connection (IPv4) automatically using the modem's default settings. In testing, a Windows PC browsed the internet over a USB data cable with the hotspot's Wi-Fi off.
- **Wi-Fi hotspot.** Share the same 4G connection with phones and laptops over 2.4 GHz Wi-Fi. Wi-Fi starts off. In **Network → Wireless**, choose a network name and set a WPA2 password before turning it on.
- **Carrier settings.** Open **Network → Mobile Network** to see whether your SIM is ready and 4G is connected. The page refreshes every 10 seconds. Enter your provider's access point name (APN), username and password if needed. Use **Reconnect LTE** to try the connection again.
- **Front screen.** See signal bars, an estimated battery percentage, charging status and how many devices are on Wi-Fi. The screen sleeps after 45 seconds of inactivity. Tap the power button to wake it.
- **Saved settings and storage.** Once installed, OpenWrt starts on its own and keeps your settings across restarts. The optional storage expansion gave the tested hotspot **126.7 MiB total**, with **116.9 MiB free**.
- **Return to TP-Link.** Restoring the test unit from its own backup brought back the factory dashboard and its saved Wi-Fi network. [Back-to-stock guide](docs/back-to-stock-v5.3.md)

To open the OpenWrt dashboard in your browser, go to `http://192.168.1.1` over USB or `http://192.168.2.1` over Wi-Fi. Set your dashboard password under **System → Administration**.

## Install

Download the release ZIP and extract it. From the folder containing `prepare.py`, run one command on your computer. It downloads TP-Link's factory update and the pinned OpenWrt packages, checks their SHA-256 hashes, and assembles all three boot images. This step works without a connected hotspot. [Download v0.1.0](https://github.com/bech4352/m7350-openwrt-public/releases/download/v0.1.0/m7350-v5.3-install.zip)

| Computer | Prepare the images |
| --- | --- |
| Windows PowerShell | `py -3 prepare.py` |
| Linux or macOS | `python3 prepare.py` |

Use Python 3.9 or newer. Open **install/START-HERE.md** for the USB backup, RAM trial, permanent install and optional storage expansion. Keep the two backup folders on your computer for recovery. [Installation guide](docs/install-v5.3.md)

## Source and verification

During the port we traced how TP-Link starts LTE, what happens behind the charging logo and how its software detects a USB connection. We also found an extra page in the factory boot image that matters when restoring stock. [Firmware findings from the port](docs/firmware-findings.md) · [Hardware and flash layout](docs/device-internals.md)

The board programs and OpenWrt configuration are in `device/`. Image assembly, backup, restore and their tests are in `scripts/`. The release contains the port's source and compiled ARM helpers. The original Linux 3.18.20 kernel, Wi-Fi driver and stock userspace come from TP-Link's factory download on the user's computer. Each boot image must match the hardware-tested SHA-256 before the install folder is published. [Build and verification details](docs/build.md)

The port code is GPL-2.0-only. Upstream components retain their own licenses. [License](LICENSE) · [OpenWrt source](https://github.com/openwrt/openwrt/tree/v25.12.6) · [TP-Link GPL source](https://static.tp-link.com/resources/gpl/M7350v5_en_gpl.tar.gz)

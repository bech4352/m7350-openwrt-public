# OpenWrt for the TP-Link M7350(EU) v5.3

Run OpenWrt 25.12.6 on the **M7350(EU), Ver: 5.3** with **EU firmware Build 181220**. Check both the label under the battery and the firmware version on the TP-Link dashboard. This community port uses the board's original Linux 3.18.20 kernel.

![M7350 front display showing OpenWrt colour bars, then an LTE connection with two signal bars, estimated battery level and two Wi-Fi clients](docs/m7350-display.png)

*The boot colour test (left) and the LTE status screen with example readings (right).*

## Install

Download the release ZIP and extract it. From the folder containing `prepare.py`, run one command on your computer. It downloads TP-Link's factory update and the pinned OpenWrt packages, checks their SHA-256 hashes, and assembles all three boot images. This step works without a connected hotspot. [Download v0.1.0](https://github.com/bech4352/m7350-openwrt-public/releases/download/v0.1.0/m7350-v5.3-install.zip)

| Computer | Prepare the images |
| --- | --- |
| Windows PowerShell | `py -3 prepare.py` |
| Linux or macOS | `python3 prepare.py` |

Use Python 3.9 or newer. Open **install/START-HERE.md** for the USB backup, RAM trial, permanent install and optional storage expansion. Keep the two backup folders on your computer for recovery. [Installation guide](docs/install-v5.3.md) · [Return to TP-Link stock](docs/back-to-stock-v5.3.md)

## Using the hotspot

- **LTE and USB tethering.** IPv4 starts automatically with the modem's default profile. In LuCI, open **Network → Mobile Network** to set your carrier's APN, authentication, username and password.
- **Wi-Fi.** The radio starts off. Set a Wi-Fi password under **Network → Wireless** before enabling the hotspot. Open LuCI at `192.168.1.1` over USB or `192.168.2.1` over Wi-Fi. Set the OpenWrt root password under **System → Administration**.
- **Display.** The front screen shows LTE signal bars and dBm, battery status and the Wi-Fi client count.
- **Storage.** The tested unit reported a 126.7 MiB writable root after expansion, with 116.9 MiB available. The persistent root and LTE survived a normal reboot.

The return-to-stock test verified the full boot partition and all three factory volumes against the original backup. The unit then booted on battery with its saved Wi-Fi name and TP-Link dashboard.

## Source and verification

The board programs and OpenWrt configuration are in `device/`. Image assembly, backup, restore and their tests are in `scripts/`. The release contains the port's source and compiled ARM helpers. The model-wide kernel, Wi-Fi driver and stock userspace come from TP-Link's factory download on the user's computer. Each boot image must match the hardware-tested SHA-256 before the install folder is published. [Build and verification details](docs/build.md)

The port code is GPL-2.0-only. Upstream components retain their own licenses. [License](LICENSE) · [OpenWrt source](https://github.com/openwrt/openwrt/tree/v25.12.6) · [TP-Link GPL source](https://static.tp-link.com/resources/gpl/M7350v5_en_gpl.tar.gz)

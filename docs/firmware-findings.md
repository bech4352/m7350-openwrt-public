# What we found inside the M7350 firmware

These are findings from porting the M7350(EU) v5.3. The program names and code locations refer to **TP-Link EU Build 181220**. They come from the `system/` directory inside the factory update’s inner `_User.zip`. [TP-Link firmware download](https://www.tp-link.com/pt/support/download/m7350/v5/)

## Two stock programs have to agree before LTE carries traffic

Our early RAM image could read the SIM and register on LTE. Even with the kernel’s `BAM_RMNT` driver bound, Linux had no mobile network interface. We traced two TP-Link programs to find the missing handoff.

| Stock program | What we found in Build 181220 |
| --- | --- |
| `usr/bin/mobile` | Its `OpenModemPorts` routine opens the internal port `DATA5_CNTL` with the modem’s Data Port Mapper. The request includes both a control port and a hardware data port. This is what prompts the kernel to create `rmnet0`. |
| `usr/bin/net_manager` | It waits for `rmnet0`, opens it in raw-IP mode and creates the virtual network interface in slot **0**. It connects that interface, `rmnet_data0`, to modem channel **1**. The factory configuration in `etc/default_config/netmanager` names it as the internet interface. |
| `usr/bin/mobile` | It reads the endpoint number from the driver, negotiates Qualcomm’s QMAP packet format in both directions and binds the modem’s data service to channel **1**. Slot 0 and channel 1 belong to different numbering systems. |

The first data call on the test unit reached this point and returned `NO_SERVICE` (type 3, reason 2001). In the same RAM session, the modem then reported registered and attached on LTE. Retrying brought up IPv4, and the hotspot fetched the Microsoft Connect Test response through `rmnet_data0`. That sequence informed the port’s startup logic. It waits for packet attachment, keeps the modem connection open and passes the assigned address, gateway and DNS servers to OpenWrt. [Data-call implementation](../device/lte/m7350-data.c) · [Network interface setup](../device/ramboot-lte-overlay/lib/netifd/m7350-data-link)

## Linux is already running behind the stock charging logo

When we booted the saved stock image with USB plugged in, the TP-Link logo gave way to a battery icon. The dashboard became available after holding Power for about three seconds. Two programs in the factory image explain the timing.

`usr/bin/state_ctrl` reads `/sys/spmi/pon_trigger`. A value of `5` identifies a USB-charge startup and can put the device in a state named `off_chg`. Meanwhile, the long-press handler in `usr/bin/key_detect` calls `sleep(3)` before sending a Power event to `state_ctrl`. Once its battery and temperature checks pass, the state controller switches to normal operation. The three-second delay is in the running TP-Link system. [Stock boot observations in the restore guide](back-to-stock-v5.3.md#3-flash-stock-boot-and-verify-it)

## How TP-Link counts Wi-Fi clients and estimates charge

**Wi-Fi clients.** We found that `usr/bin/wlanmgr` reads the Realtek driver’s station table at `/proc/wlan0/sta_info`. Its header gives the number of devices currently associated with the access point. OpenWrt’s front screen reads just that header. An explicit zero shows **0 CLIENTS**. If the access point is up but the table is unreadable, it shows **-- CLIENTS**. [Display status code](../device/ramboot-display-overlay/usr/share/ucode/m7350/display.uc)

**Battery percentage.** The factory `usr/bin/charge` program sorts ten voltage samples and picks the **sixth** in ascending order. Its `M7350 5.0` profile contains voltage curves for 0, 25, 40 and 60 °C. This explained why converting a single voltage reading could give noticeably different percentages during USB tethering. OpenWrt uses those curves with its own sampling schedule. The screen and dashboard share one voltage sample per ten-second interval when queried, and use the median of up to five intervals. [Battery estimator](../device/ramboot-lte-auto-overlay/usr/share/ucode/m7350/power.uc)

## How LTE survived removal of the factory OS

The early RAM port borrowed TP-Link’s modem tools by mounting the whole factory root filesystem. To reclaim that space, we put the required vendor tools and libraries in the OpenWrt filesystem. The radio firmware itself still comes from the separate, read-only modem volume.

One easily missed detail was `/etc/init.d/fw`. When present, the port reads its **contents** as the name of a firmware variant and looks for that variant’s `modem.mdt`. During installation it carries this selector and the modem communication rules in `/etc/sec_config` across from the hotspot when they exist. After the factory OS volume was reclaimed, the unit booted normally and fetched the internet test response over LTE again. [Installer](../device/persistent/stage-root.sh) · [Firmware selection](../device/m7350-modem-test.sh) · [Persistent image builder](../scripts/persistent.py)

## Why our first persistence check failed on a working install

After the first successful start from writable flash, both `df` and OpenWrt’s board status still called the root filesystem `rootfs`. Our original checker treated that label as evidence of a RAM boot and stopped. The kernel’s mount table showed that `/` came from the directory `/m7350-openwrt` on the writable UBIFS volume `ubi0:cachefs`.

We changed the checker to inspect the root mount in `/proc/self/mountinfo`. On the next boot it found a new kernel boot ID, the saved marker and the same SSH host key. A subsequent normal power-on passed both the persistence check and the LTE internet test. [Persistence checker](../scripts/tests/m7350-persistence-check) · [Root selection at startup](../device/persistent/init)

<details>
<summary>Where to find the stock routines in Build 181220</summary>

These are virtual addresses in the named ARM executables.

| Executable | Location | What to look for |
| --- | --- | --- |
| `mobile` | `0x206a0` | The port-opening request in `OpenModemPorts`. |
| `net_manager` | `0xa690` | Setup of the raw-IP transport and virtual network interface. |
| `mobile` | `0x205a0`, `0x204b4` | The data-format request and the binding to modem channel 1. |
| `key_detect` | `0x997c`–`0x99c4` | The three-second sleep and the call that sends the long-press event. |
| `charge` | `0x8a58`–`0x8ac0` | Collection and sorting of voltage readings, followed by selection of sample six. |

</details>

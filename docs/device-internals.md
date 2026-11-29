# Inside the M7350(EU) v5.3

These findings come from the EU Build 181220 firmware, TP-Link’s kernel source and tests on a physical v5.3 hotspot. [TP-Link firmware downloads](https://www.tp-link.com/pt/support/download/m7350/v5/) · [TP-Link v5 kernel source](https://static.tp-link.com/resources/gpl/M7350v5_en_gpl.tar.gz)

For the original software investigation, including the stock routines we traced and what the hotspot did in testing, see [Firmware findings from the port](firmware-findings.md).

## Why fastboot says MDM9607

The hotspot identifies its chip as a Qualcomm **MDM9207** at runtime (chip model ID 297). Qualcomm uses the **MDM9607** name for the wider family in its board software, which explains the name in fastboot and on OpenWrt’s status page. Linux has about **60 MiB of RAM** available on this model. The **256 MiB of flash** is separate storage that keeps its contents when you switch the hotspot off. [Startup model check](../device/persistent/init) · [Install guide](install-v5.3.md)

## How the modem gets an internet connection

In the first tests, the modem registered on 4G and answered status requests, but Linux still had no interface for internet traffic. TP-Link’s software opens an internal modem port called `DATA5_CNTL`. That lets the kernel create `rmnet0`. The stock network manager then connects the first logical data channel (mux 1) to `rmnet_data0`.

OpenWrt follows that sequence, starts the IPv4 data call and uses the address, gateway and DNS servers supplied by the modem. A web request from the hotspot confirmed that traffic actually crossed that channel. Wi-Fi uses a separate **Realtek RTL8192ES** chip connected over SDIO. The port uses TP-Link’s driver for that chip to share the cellular connection over 2.4 GHz. [Modem setup](../device/lte/m7350-data.c) · [Network interface setup](../device/ramboot-lte-overlay/lib/netifd/m7350-data-link) · [Wi-Fi driver integration](../device/ramboot-overlay/lib/netifd/wireless/rtl8192cd.sh)

## Where OpenWrt lives

| Flash partition | What it holds |
| --- | --- |
| `boot` | A 7.875 MiB slot for the kernel and startup files. The installed image starts OpenWrt from the writable filesystem. |
| `system` | A 149 MiB partition. TP-Link divides it into volumes for the factory OS (`rootfs`), settings (`usrfs`) and update cache (`cachefs`). The port starts by putting OpenWrt in the cache volume. |
| `modem` | The firmware the cellular radio loads at startup. This is the read-only `ubi1:modem` entry that appears in the OpenWrt storage list. |
| `recovery` and `recoveryfs` | TP-Link’s separate recovery kernel and filesystem. The tested return to stock uses the backups made during installation. |

The factory cache filesystem had a built-in size limit. Freeing the space assigned to the factory OS and settings alone would still leave that limit in place. The expansion tool rebuilds the filesystem with a higher limit and verifies the copied files. On the tested hotspot, total filesystem size grew from **67.6 MiB to 126.7 MiB**. [Storage migration](../device/storage/m7350-storage) · [Return to stock](back-to-stock-v5.3.md)

## What the screen and battery can tell you

The front panel is **128 × 128 pixels**. OpenWrt writes the pixels into display memory, then sends a command to refresh the panel. It can switch the backlight on independently, which lets it draw the first frame before lighting the screen. Rayhunter’s work on the same framebuffer helped identify how to send that update. [Display service](../device/display/m7350-display.c) · [Rayhunter’s framebuffer code](https://raw.githubusercontent.com/EFForg/rayhunter/5f80d6c502b11364cfa54acd9139314fdbc0a1d6/daemon/src/display/tplink_framebuffer.rs)

The **MP2617** charger driver reports battery voltage, temperature and charging state. The percentage shown on this model is an estimate. A burst of radio activity can pull the voltage down and make a single reading look like a sudden loss of charge. OpenWrt takes the median of up to five recent voltage readings and applies TP-Link’s temperature-dependent battery curves. The front screen and web dashboard share that estimate. [Battery calculation](../device/ramboot-lte-auto-overlay/usr/share/ucode/m7350/power.uc)

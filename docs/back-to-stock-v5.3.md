# Return the M7350(EU) v5.3 to TP-Link stock

This restores EU **Build 181220** and the settings saved before installation, including your Wi-Fi name and password. It replaces the installed OpenWrt system and its settings. If you only tried OpenWrt with `fastboot boot` and never staged or flashed it, a normal reboot already returns you to stock.

## 1. Prepare your backup

Use the prepared `install` folder from the installation. For a fresh copy, extract the public kit and run `py -3 prepare.py` on Windows or `python3 prepare.py` on Linux or macOS. Keep the hotspot's **original** `m7350-backup-…` and `m7350-storage-backup` folders beside `BACK-TO-STOCK.md` inside `install`. The restore tool checks both local backups against the connected unit. Allow 160 MiB of extra space for the restored files. [Download the release ZIP](https://github.com/bech4352/m7350-openwrt-public/releases/download/v0.1.0/m7350-v5.3-install.zip)

Open a terminal in that folder. Set up the shortcut for your computer once.

**Windows PowerShell**

```powershell
function stock { powershell -NoProfile -ep Bypass -File m7350-stock-test.ps1 @args }
```

**Linux or macOS · Bash or zsh with Python 3**

```sh
stock() { python3 m7350-install.py stock "$@"; }
```

Run `stock Prepare`. Continue after the **PASS** for the clean stock set. This step runs entirely on your computer. If it finds several raw backups, use `stock Prepare -RawDir "your-backup-folder"`.

If you stopped **before expanding** and have only the raw backup, start maintenance as shown below and run the **Back up** command in step 4 of `START-HERE.md`. Then run `stock Prepare` and continue in the same RAM session.

## 2. Restore the factory files and settings

To start maintenance, connect one charged hotspot by USB. Run `fastboot oem fastboot` and reboot OpenWrt from **System → Reboot** while it waits. After **OKAY**, start maintenance in RAM.

```sh
fastboot boot m7350-v5.3-storage-ram.img
```

Wait for USB Ethernet at `192.168.3.1`. The TP-Link logo may stay on screen. Disconnect Wi-Fi if it uses the same subnet. On a Mac without USB Ethernet, use a Linux VM with USB passthrough or another computer for the network steps.

**This command removes OpenWrt's installed files.** Keep power connected until **PASS: factory volumes restored from original raw backup**. If the transfer stops, repeat the command in maintenance with the same backups.

```sh
stock RestoreStock
```

If a fresh maintenance boot reports a changed SSH key, confirm the direct USB connection, run `ssh-keygen -R m7350-storage-ram`, then retry.

## 3. Flash stock boot and verify it

<details>
<summary>Using separate computers for fastboot and USB Ethernet</summary>

Copy the prepared `m7350-stock-test-data/stock/boot.img` to the same path on the fastboot computer. After the factory-volume PASS, power off maintenance with the SSH poweroff command below. Start `fastboot oem fastboot` on the fastboot computer before connecting USB and powering on. Continue at the product check after **OKAY**. After **Booting OKAY**, keep the battery in and move USB back to the computer running `stock`.

</details>

Run `fastboot oem fastboot` again. While it waits, reboot maintenance from a **second terminal**.

```sh
ssh -o HostKeyAlias=m7350-storage-ram root@192.168.3.1 reboot
```

Back in the first terminal, run `fastboot getvar product`. Continue only for **MDM9607**. Write the stock boot image to the hotspot.

```sh
fastboot flash boot m7350-stock-test-data/stock/boot.img
```

After **Writing 'boot' OKAY**, the hotspot stays in fastboot. Run this next command to start maintenance once in RAM so you can check the stock image you just wrote.

```sh
fastboot boot m7350-v5.3-storage-ram.img
```

After **Booting OKAY**, wait for USB Ethernet to return. Run `stock CheckStockBoot` to read back the full boot partition and all three factory volumes. If it reports an error, keep maintenance running. After **PASS: CheckStockBoot full mtd6**, shut down.

```sh
ssh -o HostKeyAlias=m7350-storage-ram root@192.168.3.1 poweroff
```

Disconnect USB and start normally on battery. Join your saved Wi-Fi and open the TP-Link dashboard at `http://192.168.0.1` (or your saved LAN address). If USB power shows the charging screen, hold Power for about three seconds.

**Hardware test.** A hotspot with an expanded 126.7 MiB OpenWrt root returned to TP-Link. The boot partition and all three factory volumes matched the pre-install backup. The hotspot started on battery and served the stock dashboard over its saved Wi-Fi network.

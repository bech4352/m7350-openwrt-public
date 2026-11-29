# Install OpenWrt on a stock TP-Link M7350 and get 126.7 MiB of storage

Use this guide if the label under the battery says **M7350(EU), Ver: 5.3** and the stock page at `192.168.0.1` says **Build 181220**. Expansion replaces TP-Link's OS and settings.

Use a charged battery, a USB data cable, about 600 MiB of free space, Python 3.9 or newer, and `fastboot`, `ssh` and `scp` on your computer. [Get fastboot](https://developer.android.com/tools/releases/platform-tools)

Download and extract the release ZIP into Downloads. Open a terminal in the folder containing `prepare.py`. Run the commands for your computer. Preparation downloads the checksum-verified TP-Link and OpenWrt inputs and creates the install kit locally. If you already have the prepared kit, open its `install` folder and continue below. [Download the release ZIP](https://github.com/bech4352/m7350-openwrt-public/releases/download/v0.1.0/m7350-v5.3-install.zip)

**Windows PowerShell**

```powershell
py -3 prepare.py
cd install
powershell -NoProfile -ep Bypass
```

**Linux or macOS**

```sh
python3 prepare.py
cd install
```

If your Mac sees fastboot but lacks USB Ethernet, use a Linux VM with USB passthrough or a Linux or Windows computer for the network steps.

**Enter fastboot** means connect USB, run `fastboot oem fastboot`, then reboot the hotspot while it waits. On stock, use **Advanced → Device → Shutdown → Reboot**. On OpenWrt, use **System → Reboot** at `192.168.1.1`. Wait for `OKAY`.

## 1. Back up TP-Link

Enter fastboot. Check that `fastboot getvar product` says **MDM9607**, then start OpenWrt in RAM.

```sh
fastboot boot m7350-v5.3-lte-compact.img
```

Wait for USB Ethernet. If Wi-Fi also uses `192.168.1.x` or `192.168.3.x`, disconnect it. Accept the first SSH key over USB.

**Linux or macOS**

```sh
python3 m7350-install.py backup-stock
```

Wait for **PASS: 13/13 readable partitions verified**.

**Windows**

```powershell
./backup-m7350.ps1
./check-stock-boot.ps1 (Resolve-Path m7350-backup-*/mtd6.bin).Path
ssh root@192.168.1.1 'cat /sys/class/mtd/mtd6/bad_blocks'
```

Look for **13/13 readable**, **MATCH: the full … dump**, and **0** bad boot blocks. Keep your backup folder. Stop if a check fails.

## 2. Copy OpenWrt onto the hotspot

```sh
scp -O m7350-stage-root.sh root@192.168.1.1:/tmp/
```

Send the filesystem and wait for **OpenWrt root staged**.

**Linux or macOS**

```sh
ssh -T root@192.168.1.1 sh /tmp/m7350-stage-root.sh --stdin < m7350-openwrt-root.tar.gz
```

**Windows**

```powershell
cmd /d /c "ssh -T root@192.168.1.1 sh /tmp/m7350-stage-root.sh --stdin < m7350-openwrt-root.tar.gz"
```

## 3. Test it, then make it permanent

Enter fastboot. Run the first line, then wait for USB Ethernet before running the second.

```sh
fastboot boot m7350-v5.3-openwrt-boot.img
ssh -o HostKeyAlias=m7350-openwrt root@192.168.1.1 m7350-persistence-check
```

After **Writable UBIFS root confirmed** and **Saved the first boot marker**, enter fastboot again and flash the same image.

```sh
fastboot flash boot m7350-v5.3-openwrt-boot.img
```

After **Writing 'boot' OKAY**, run `fastboot reboot`. A `fetch:super` warning can precede that line. When USB returns, repeat the SSH check. Look for **PASS: OpenWrt kept the saved marker and SSH host key**.

## 4. Expand the disk

Enter fastboot and start maintenance in RAM.

```sh
fastboot boot m7350-v5.3-storage-ram.img
```

The TP-Link logo can stay on screen. When USB returns, run **Back up**. Wait for **three logical volume backups verified**, keep the `m7350-storage-backup` folder, then run **Expand**.

| Computer | Back up | Expand |
| --- | --- | --- |
| Linux or macOS | `python3 m7350-install.py backup-storage` | `python3 m7350-install.py reclaim` |
| Windows | `./m7350-storage.ps1 Backup` | `./m7350-storage.ps1 Reclaim` |

**Keep power and USB connected until `PASS: 1148 blocks`.** Then reboot.

```sh
ssh -o HostKeyAlias=m7350-storage-ram root@192.168.3.1 reboot
```

Open `http://192.168.1.1` over USB. **Status → Overview → Disk space** showed **126.7 MiB total, 116.9 MiB available** on the tested unit. Wi-Fi starts off. Set your carrier APN under **Network → Mobile Network**.

Keep both backup folders private. To return to the saved TP-Link software and settings, open **BACK-TO-STOCK.md** beside the images. [Return to stock](https://github.com/bech4352/m7350-openwrt-public/blob/v0.1.0/docs/back-to-stock-v5.3.md)

If fastboot keeps waiting, check that USB tethering works with the same cable and computer. If a maintenance RAM boot reports a changed SSH key, confirm the connection uses the hotspot's USB adapter, then run `ssh-keygen -R m7350-storage-ram` and retry. If expansion stops mid-write, keep the backups and use the restore guide.

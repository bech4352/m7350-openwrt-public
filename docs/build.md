# Build and verify v0.1.0

`prepare.py` uses the Python standard library to assemble the boot images on Windows, Linux and macOS. The release includes four stripped ARM helpers and their source. It downloads the generic TP-Link EU 181220 update, the OpenWrt 25.12.6 armsr/armv7 root filesystem, three wireless packages and three storage packages. Each input has a pinned SHA-256. [TP-Link firmware](https://www.tp-link.com/pt/support/download/m7350/v5/) · [TP-Link GPL source](https://static.tp-link.com/resources/gpl/M7350v5_en_gpl.tar.gz) · [OpenWrt release](https://downloads.openwrt.org/releases/25.12.6/)

Preparation fetches the OpenWrt inputs from the Academic Computer Club's mirror at Umeå University and falls back to OpenWrt's download server if the mirror is unavailable. Both sources must match the same pinned hashes. [OpenWrt mirror](https://mirror.accum.se/mirror/openwrt.org/)

The recipe in `scripts/image-inputs.json` lists the port files, their guest permissions and the files to read from upstream packages. The image builder handles Unix paths, symlinks and device entries in memory. It runs on an ordinary account. It reads the hashed build inputs and writes the completed kit into a new directory.

| File | Purpose | SHA-256 |
| --- | --- | --- |
| `m7350-v5.3-lte-compact.img` | First USB RAM boot and stock backup | `80508083b980e169bb041fc78c14e4adb3fed74601a8c4430cb03e2c06094b28` |
| `m7350-v5.3-openwrt-boot.img` | Tested loader for the persistent OpenWrt root | `edb4553d157ffd24187e8b35586056f6e418addfb0e75d7be9e471ce696d9b2d` |
| `m7350-v5.3-storage-ram.img` | USB RAM maintenance for backup, expansion and restore | `872ccc014d671e92697062f7ee184a5c0fcffa825672c865667655997dd6ebce` |

The uncompressed persistent root tar has SHA-256 `a7e8b85bfbd783166403ac454ed0da80ae6de71862a9e96b576b6cba9338a688`. Preparation also generates the staging script with checksums for the local compressed archive and each extraction batch. The finished directory includes a `SHA256SUMS` file.

To repeat the assembly with previously downloaded inputs, run the following from the source directory. Use `py -3` for Python on Windows.

```sh
python3 prepare.py --offline --cache work/inputs --output work/second-install
```

## Rebuild the board programs

Use a Linux build environment with Python. Zig 0.17.1 reproduces the compatibility library from `device/compat`. Zig 0.14.1 reproduces the data-call, modem-status and display programs from `device/lte` and `device/display`. Run these commands in a Python virtual environment.

```sh
python3 -m pip install ziglang==0.17.1
bash scripts/build-compat.sh
python3 -m pip install ziglang==0.14.1
bash scripts/build-wds-status.sh
bash scripts/build-lte-data.sh
bash scripts/build-display.sh
```

## Test the backup clients

After preparation, run the following tests on Linux. Both use generated test data. Set `PWSH` to your PowerShell executable or install `pwsh` on your path to exercise both host clients.

```sh
python3 scripts/tests/test_backup_capture.py work/inputs/M7350_EU_V5_181220.zip
python3 scripts/tests/test_backup_identity.py work/inputs/M7350_EU_V5_181220.zip
```

Run `python3 scripts/tests/check_release.py` to inspect the three unpacked RAM filesystems and the persistent root for provisioned SSH keys, wireless profiles and changed password databases. For a local audit, `--deny-file PATH` additionally checks for private values supplied by the operator.

New stock backups store a local digest of the unit identifier together with the verified raw system hash. Restore checks this record against the maintenance backup for the connected hotspot. Earlier backups can be paired when their settings volumes match. Keep backup folders private.

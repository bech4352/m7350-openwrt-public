#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Run by hand on the M7350 v5 OpenWrt initramfs. No boot-time hooks.
set -eu
fail() { echo "$*" >&2; exit 1; }
volumes=/sys/class/ubi
base=/tmp/m7350-modem-test
stock=$base/stock
firmware=$base/firmware

# Select an already attached volume by both its parent MTD and volume name.
volume_for() {
	for entry in "$volumes"/ubi*_*/name; do
		[ -r "$entry" ] || continue
		[ "$(cat "$entry")" = "$2" ] || continue
		dev=${entry%/name}
		dev=${dev##*/}
		parent=${dev%_*}
		[ "$(cat "$volumes/$parent/mtd_num")" = "$1" ] || continue
		echo "$parent:$2"
		return 0
	done
	return 1
}

partition() {
	awk -v label="\"$1\"" '$4 == label { sub(/^mtd/, "", $1); sub(/:$/, "", $1); print $1 }' /proc/mtd
}

mount_readonly() {
	src=$1 dest=$2
	mkdir -p "$dest"
	if awk -v d="$dest" '$2 == d {found=1} END {exit !found}' /proc/mounts; then
		awk -v s="$src" -v d="$dest" '$1==s && $2==d && $3=="ubifs" && $4 ~ /(^|,)ro(,|$)/ {ok=1} END {exit !ok}' /proc/mounts ||
			fail "Unexpected mount at $dest"
	else
		mount -t ubifs -o ro "$src" "$dest"
	fi
}

[ -r /etc/openwrt_release ] && [ -x /usr/sbin/m7350-wds-status ] ||
	fail "Run on the M7350 OpenWrt test image"
if [ "${1:-}" = hold ]; then
	"$0" prepare
fi
case ${1:-check} in
	check|prepare) action=${1:-check} ;;
	start|registration|diagnose|online|hold)
		for manifest in mba.mdt modem.mdt; do
			[ -s "/lib/firmware/$manifest" ] || fail "Run prepare first: missing $manifest"
		done
		[ -c /dev/subsys_modem ] || fail "No /dev/subsys_modem on this kernel"
		[ -x "$stock/usr/bin/irsc_util" ] || fail "Run prepare first: missing stock IPC initializer"
		LD_PRELOAD= chroot "$stock" /usr/bin/irsc_util /etc/sec_config
		echo "Requesting modem startup; holding the device open during the probe."
		exec 3</dev/subsys_modem
		# WDS registration can finish after subsystem power-up returns.
		i=0
		while ! /usr/sbin/m7350-lte-status; do
			i=$((i + 1))
			[ "$i" -lt 5 ] || exit 1
			sleep 2
		done
		if [ "$1" != start ]; then
			# The live tools bundle puts its updated probe beside this script.
			probe=$(dirname "$0")/m7350-wds-status
			[ -x "$probe" ] || probe=/usr/sbin/m7350-wds-status
			echo "Kernel network interfaces:"
			ls -1 /sys/class/net
			if [ "$1" = hold ]; then
				sleep 10
				"$probe" --try-online
				echo "Keeping the modem powered until the service stops"
				exec tail -f /dev/null
			fi
			if [ "$1" = online ]; then
				sleep 10
				rc=0
				"$probe" --try-online || rc=$?
				for delay in 5 25 30; do
					sleep "$delay"
					"$probe" --radio-status || echo "One or more status queries unavailable"
					ls -1 /sys/class/net
				done
				exit "$rc"
			fi
			if [ "$1" = diagnose ]; then
				echo "BAM-DMUX platform devices and bound drivers:"
				for dev in /sys/bus/platform/devices/*dmux*; do
					[ -e "$dev" ] || continue
					driver=$(readlink "$dev/driver") || driver=unbound
					echo "${dev##*/} ${driver##*/}"
				done
				sleep 10
				"$probe" --radio-status
				exit $?
			fi
			# Give a freshly powered modem time to search while fd 3 stays open.
			sleep 5
			"$probe" --registration || echo "First NAS query unavailable"
			sleep 15
			"$probe" --registration
		fi
		exit 0 ;;
	*) fail "Usage: sh $0 [check|prepare|start|registration|diagnose|online]" ;;
esac

[ "$(cat /sys/devices/soc0/soc_id)" = 297 ] || fail "Expected MDM9207 (297)"
system_mtd=$(partition system)
modem_mtd=$(partition modem)
case $system_mtd in ''|*[!0-9]*) fail "Cannot identify system MTD";; esac
case $modem_mtd in ''|*[!0-9]*) fail "Cannot identify modem MTD";; esac
mkdir -p "$base"
system_vol=$(volume_for "$system_mtd" rootfs) || fail "Stock rootfs is not attached"
mount_readonly "$system_vol" "$stock"
loader=$stock/lib/ld-linux.so.3
attach=$stock/usr/sbin/ubiattach
[ -x "$loader" ] && [ -r "$attach" ] || fail "Missing stock loader or ubiattach"
echo "Stock rootfs mounted read-only; modem partition is mtd$modem_mtd"
if ! modem_vol=$(volume_for "$modem_mtd" modem); then
	[ "$action" = prepare ] || { echo "Modem volume needs UBI attach"; exit 0; }
	# Attach uses the kernel's UBI maintenance policy. Mount UBIFS read-only.
	LD_PRELOAD= "$loader" --library-path "$stock/lib:$stock/usr/lib" "$attach" /dev/ubi_ctrl -m "$modem_mtd" ||
		fail "Attaching modem MTD failed"
	modem_vol=$(volume_for "$modem_mtd" modem) || fail "No modem volume after UBI attach"
fi
echo "Found $modem_vol"
[ "$action" = prepare ] || exit 0
mount_readonly "$modem_vol" "$firmware"
images=$firmware/image
if [ -s "$stock/etc/init.d/fw" ]; then
	variant=$(cat "$stock/etc/init.d/fw")
	case "$variant" in *[!A-Za-z0-9_-]*|'') ;; *) [ ! -s "$images/$variant/modem.mdt" ] || images=$images/$variant ;; esac
fi
for manifest in mba.mdt modem.mdt; do
	[ -s "$images/$manifest" ] || fail "Missing $images/$manifest"
done
mkdir -p /lib/firmware
for file in "$images"/mba.* "$images"/modem.*; do
	dest=/lib/firmware/${file##*/}
	[ "$(readlink "$dest" 2>/dev/null || true)" = "$file" ] && continue
	ln -s "$file" "$dest" || fail "Could not link $dest"
done
echo "Installed RAM-only links to the stock firmware at $images"

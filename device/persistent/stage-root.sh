#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# EU v5.3 compact OpenWrt. With --stdin the PC supplies the gzip over USB.
set -eu
fail() { echo "$*" >&2; exit 1; }
digest=@ROOT_SHA256@
plan=@PLAN_ID@
total=@BATCH_COUNT@
version=m7350-eu-v53-ubifs-1
source=${1:-/tmp/m7350-openwrt-root.tar.gz}
[ "$#" -le 1 ] || fail 'Usage: sh m7350-stage-root.sh [--stdin | root.tar.gz]'
[ -f /etc/openwrt_release ] && [ "$(cat /sys/devices/soc0/soc_id)" = 297 ] ||
	fail 'Expected OpenWrt on the v5.3 MDM9207'
[ "$(cat /sys/class/mtd/mtd14/name)" = system ] &&
	[ "$(cat /sys/class/mtd/mtd14/size)" = 156237824 ] &&
	[ "$(cat /sys/class/ubi/ubi0/mtd_num)" = 14 ] &&
	[ "$(cat /sys/class/ubi/ubi0_2/name)" = cachefs ] || fail 'Unexpected internal storage layout'

if [ "$source" != --stdin ]; then
	printf '%s  %s\n' "$digest" "$source" | sha256sum -c - || fail 'Root archive checksum mismatch'
fi
exec 9>/tmp/m7350-stage-root.lock
flock -n 9 || fail 'Another root installation is running'
if [ -f /etc/m7350-root-version ] && [ "$(cat /etc/m7350-root-version)" = "$version" ] &&
	awk '$4=="/m7350-openwrt" && $5=="/" && $(NF-2)=="ubifs" && $(NF-1)=="ubi0:cachefs" {ok=1}
	     END{exit !ok}' /proc/self/mountinfo; then
	echo 'OpenWrt is running from the staged root.'
	exit 0
fi

base=$(mktemp -d)
cache=$base/cache
stock=$base/stock
mkdir "$cache" "$stock"
producer=
cleanup() {
	if [ -n "$producer" ]; then
		kill "$producer" 2>/dev/null || :
		wait "$producer" 2>/dev/null || :
	fi
	umount "$stock" 2>/dev/null || :
	umount "$cache" 2>/dev/null || :
	rm -f "$base/chunk" "$base/pipe" "$base/dd.log"
	rmdir "$stock" "$cache" "$base" 2>/dev/null || :
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

dest=$cache/m7350-openwrt
work=$cache/.m7350-openwrt-staging
tree=$work/.stream-root
state=$work/.stream-checkpoint
exists() { [ -e "$1" ] || [ -L "$1" ]; }
owned_work() {
	[ -d "$work" ] && [ ! -L "$work" ] && [ -f "$work/.installing" ] &&
		[ ! -L "$work/.installing" ] && [ "$(cat "$work/.installing")" = "$digest" ]
}
valid_dest() {
	[ -d "$dest" ] && [ ! -L "$dest" ] && [ "$(cat "$dest/etc/m7350-root-version")" = "$version" ] &&
		[ -x "$dest/sbin/init" ] && [ -x "$dest/bin/busybox" ]
}
cleanup_pending() {
	owned_work && [ ! -e "$tree" ] && [ ! -L "$tree" ] && [ -f "$state" ] &&
		[ ! -L "$state" ] && [ "$(cat "$state")" = "$plan $total" ]
}
mount -t ubifs -o ro ubi0:cachefs "$cache"
if exists "$dest"; then
	valid_dest || fail 'Existing m7350-openwrt directory is unrecognized'
	if ! cleanup_pending; then
		echo 'OpenWrt root already staged. Existing settings retained.'
		exit 0
	fi
elif exists "$work" && ! owned_work; then
	[ -d "$work" ] && [ ! -L "$work" ] && [ -z "$(ls -A "$work")" ] ||
		fail 'Unrecognized staging directory; keeping its contents'
fi
umount "$cache"
echo 'Opening cachefs for staging.'
mount -t ubifs -o rw ubi0:cachefs "$cache"
if exists "$dest"; then
	valid_dest || fail 'Staging destination changed'
	cleanup_pending || fail 'Staging work directory changed'
	rm -rf "$work"
	sync
	echo 'OpenWrt root already staged. Removed its completed work directory.'
	exit 0
fi
if ! owned_work; then
	if exists "$work"; then rmdir "$work" || fail 'Unexpected staging path'; fi
	mkdir -m 700 "$work"
	echo "$digest" > "$work/.installing"
	sync
fi

save_checkpoint() {
	checkpoint=$(mktemp "$work/.checkpoint.XXXXXX") || return 1
	printf '%s %s\n' "$plan" "$1" > "$checkpoint" && mv "$checkpoint" "$state" && sync
}
done_count=0
if exists "$state"; then
	[ -f "$state" ] && [ ! -L "$state" ] || fail 'Invalid staging checkpoint'
	read -r saved_plan done_count < "$state" || fail 'Unreadable staging checkpoint'
	[ "$saved_plan" = "$plan" ] || fail 'The checkpoint belongs to a different installer'
	case $done_count in ''|*[!0-9]*) fail 'Invalid staged batch count';; esac
	[ "$done_count" -le "$total" ] && [ -d "$tree" ] && [ ! -L "$tree" ] ||
		fail 'Incomplete staging state'
else
	# A reset may have left the empty directory before the initial checkpoint.
	if exists "$tree"; then rmdir "$tree" || fail 'Unexpected unfinished stream directory'; fi
	mkdir -m 700 "$tree"
	save_checkpoint 0
fi

index=0
batch() {
	index=$((index + 1))
	blocks=$1 expected=$2
	# fullblock is required on a pipe, where even a 512-byte read can be short.
	dd bs=512 iflag=fullblock count="$blocks" of="$base/chunk" <&4 2>"$base/dd.log" ||
		{ cat "$base/dd.log" >&2; fail "Could not receive batch $index/$total"; }
	printf '%s  %s\n' "$expected" "$base/chunk" | sha256sum -cs - ||
		fail "Batch $index/$total is incomplete or damaged. Re-send the archive."
	if [ "$index" -le "$done_count" ]; then
		echo "Batch $index/$total already synced."
	else
		echo "Extracting batch $index/$total."
		# Each authenticated slice starts at a tar member boundary. Supply the tar terminator.
		dd if=/dev/zero bs=512 count=2 >> "$base/chunk" 2>/dev/null
		tar -xf "$base/chunk" -C "$tree" || fail "Extraction failed in batch $index/$total"
		sync
		save_checkpoint "$index"
		echo "Synced batch $index/$total."
	fi
	rm -f "$base/chunk"
}

mkfifo "$base/pipe"
if [ "$source" = --stdin ]; then exec 3<&0; else exec 3<"$source"; fi
gzip -dc <&3 > "$base/pipe" &
producer=$!
exec 3<&-
exec 4<"$base/pipe"
@BATCH_COMMANDS@
# Require EOF and a valid gzip trailer before publishing even the last verified batch.
dd bs=1 count=1 of="$base/chunk" <&4 2>"$base/dd.log" || fail 'Could not finish reading the stream'
[ ! -s "$base/chunk" ] || fail 'Unexpected trailing data in the root archive'
exec 4<&-
wait "$producer" || fail 'Incomplete gzip stream'
producer=

echo 'Copying unit-specific modem configuration.'
mount -t ubifs -o ro ubi0:rootfs "$stock"
vendor=$tree/usr/lib/m7350/vendor
for file in etc/sec_config etc/init.d/fw; do
	if exists "$stock/$file"; then
		[ -f "$stock/$file" ] || fail "Unreadable stock hardware configuration: $file"
		cp -pL "$stock/$file" "$vendor/$file"
	fi
done
[ "$(cat "$tree/etc/m7350-root-version")" = "$version" ] && [ -x "$tree/sbin/init" ] &&
	[ -c "$tree/dev/null" ] && [ -x "$vendor/usr/bin/rmnetcli" ] &&
	[ -f "$tree/www/luci-static/resources/xhr.js" ] || fail 'Incomplete root extraction'
chmod 755 "$tree"
sync
echo 'Publishing the verified OpenWrt root.'
mv "$tree" "$dest"
sync
rm -rf "$work"
sync
echo 'OpenWrt root staged on ubi0:cachefs. Ready for the fastboot RAM trial.'

#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# netifd wireless handler for the Realtek RTL8192ES (vendor rtl8192cd driver,
# TP-Link's rtl8192es.ko). The driver has no cfg80211/nl80211 support; it is
# configured with "iwpriv wlan0 set_mib name=value" while the interface is
# down, and does WPA/WPA2-PSK itself (no hostapd). Values follow TP-Link's
# own scripts (usr/bin/wifi/script/wlan_8192c.sh, default_setting.sh).
#
# Supported: one AP interface on 2.4 GHz, encryption none / psk / psk2 /
# psk-mixed with +ccmp, +tkip or +tkip+ccmp, hidden, isolate, channel
# 1-13 or auto, htmode HT20 / HT40 / HT40+ / HT40- / NOHT, country.

. /lib/netifd/netifd-wireless.sh

init_wireless_driver "$@"

RTL_MODULE=/lib/modules/3.18.20/rtl8192es.ko
RTL_IF=wlan0

drv_rtl8192cd_init_device_config() {
	config_add_string country macaddr
}

drv_rtl8192cd_init_iface_config() {
	config_add_boolean hidden isolate
}

drv_rtl8192cd_init_vlan_config() { :; }
drv_rtl8192cd_init_station_config() { :; }
drv_rtl8192cd_cleanup() { :; }

rtl_mib() {
	iwpriv "$RTL_IF" set_mib "$1" >/dev/null 2>&1 || echo "rtl8192cd: set_mib $1 failed"
}

rtl_load() {
	local i=0
	[ -d "/sys/class/net/$RTL_IF" ] && return 0
	[ -e "$RTL_MODULE" ] || return 1
	grep -q '^rtl8192es ' /proc/modules || insmod "$RTL_MODULE" || return 1
	while [ $i -lt 50 ]; do
		[ -d "/sys/class/net/$RTL_IF" ] && return 0
		sleep 0.1
		i=$((i + 1))
	done
	return 1
}

# The chip's efuse holds no MAC address (TP-Link keeps it in its own
# config) and the driver then uses 00:00:00:00:00:00, which never beacons.
# Use option macaddr if set, else a stable locally administered address
# derived from the SoC serial number.
rtl_set_mac() {
	local mac="$1" cur
	cur="$(cat "/sys/class/net/$RTL_IF/address" 2>/dev/null)"
	if [ -z "$mac" ]; then
		[ "$cur" = 00:00:00:00:00:00 ] || return 0
		mac="$(cat /sys/devices/soc0/serial_number 2>/dev/null | md5sum |
			sed 's/^\(..\)\(..\)\(..\)\(..\)\(..\).*/02:\1:\2:\3:\4:\5/')"
	fi
	[ "$mac" = "$cur" ] || ip link set "$RTL_IF" address "$mac"
}

# cipher name -> rtl8192cd cipher bits (2 = TKIP, 8 = CCMP)
rtl_cipher() {
	case "$1" in
		*tkip+ccmp*|*tkip+aes*) echo 10 ;;
		*tkip*) echo 2 ;;
		*) echo 8 ;;
	esac
}

rtl_setup_vif() {
	local name="$1"
	local ssid encryption key hidden isolate cipher

	if [ -n "$RTL_VIF" ]; then
		wireless_setup_vif_failed "ONLY_ONE_AP_SUPPORTED"
		return
	fi

	json_select config
	json_get_vars ssid encryption key hidden isolate
	json_select ..

	cipher="$(rtl_cipher "$encryption")"
	case "$encryption" in
		""|none)
			rtl_mib authtype=2
			rtl_mib encmode=0
			rtl_mib 802_1x=0
			rtl_mib psk_enable=0
			;;
		psk2*|psk-mixed*|psk|psk+*)
			case "${#key}" in
				8|9|[1-5][0-9]|6[0-4]) ;;
				*) wireless_setup_vif_failed "INVALID_WPA_PSK"; return ;;
			esac
			rtl_mib authtype=2
			rtl_mib encmode=2
			rtl_mib 802_1x=1
			case "$encryption" in
				psk2*)
					rtl_mib psk_enable=2
					rtl_mib wpa_cipher=0
					rtl_mib wpa2_cipher="$cipher"
					;;
				psk-mixed*)
					rtl_mib psk_enable=3
					rtl_mib wpa_cipher="$cipher"
					rtl_mib wpa2_cipher="$cipher"
					;;
				*)
					rtl_mib psk_enable=1
					rtl_mib wpa_cipher="$cipher"
					rtl_mib wpa2_cipher=0
					;;
			esac
			rtl_mib passphrase="$key"
			rtl_mib gk_rekey=86400
			;;
		*)
			wireless_setup_vif_failed "UNSUPPORTED_ENCRYPTION"
			return
			;;
	esac

	rtl_mib ssid="$ssid"
	rtl_mib hiddenAP="${hidden:-0}"
	rtl_mib block_relay="${isolate:-0}"
	rtl_mib aclmode=0
	rtl_mib aclnum=0
	RTL_VIF="$name"
}

drv_rtl8192cd_setup() {
	local country macaddr regdomain use40m=0 offset=0 bandbits=11

	json_select config
	json_get_vars country macaddr
	json_select ..

	if [ "$band" != 2g ]; then
		wireless_setup_failed "UNSUPPORTED_BAND"
		return 1
	fi
	if ! rtl_load; then
		wireless_setup_failed "DRIVER_NOT_LOADED"
		return 1
	fi
	ip link set "$RTL_IF" down
	rtl_set_mac "$macaddr"

	case "$country" in
		US|CA|TW|PR|MX) regdomain=1 ;;  # FCC, channels 1-11
		JP) regdomain=6 ;;              # MKK, channels 1-14
		*) regdomain=3 ;;               # ETSI, channels 1-13 (stock EU default)
	esac
	case "$htmode" in
		NOHT) bandbits=3 ;;
		HT40+) use40m=1; offset=2 ;;
		HT40-) use40m=1; offset=1 ;;
		HT40) use40m=1; if [ "$channel" -le 7 ]; then offset=2; else offset=1; fi ;;
	esac

	rtl_mib wsc_enable=0
	rtl_mib opmode=16
	rtl_mib regdomain="$regdomain"
	rtl_mib channel="$channel"
	rtl_mib ch_hi=0
	rtl_mib ch_low=0
	rtl_mib led_type=0
	rtl_mib MIMO_TR_mode=3
	rtl_mib tssi1=0
	rtl_mib tssi2=0
	rtl_mib ther=0
	rtl_mib trswitch=0
	rtl_mib xcap=0
	rtl_mib rfe_type=0
	rtl_mib basicrates=15
	rtl_mib oprates=4095
	rtl_mib autorate=1
	rtl_mib rtsthres=2347
	rtl_mib fragthres=2346
	rtl_mib bcnint=100
	rtl_mib dtimperiod=1
	rtl_mib preamble=0
	rtl_mib stanum=0
	rtl_mib deny_legacy=0
	rtl_mib band="$bandbits"
	if [ "$bandbits" = 11 ]; then
		rtl_mib use40M="$use40m"
		rtl_mib 2ndchoffset="$offset"
		rtl_mib shortGI20M=1
		rtl_mib shortGI40M=1
		rtl_mib ampdu=1
		rtl_mib amsdu=0
		rtl_mib stbc=1
		rtl_mib coexist=0
	fi
	rtl_mib nat25_disable=0
	rtl_mib macclone_enable=0
	rtl_mib disable_protection=1
	rtl_mib groupID=0
	rtl_mib wifi_specific=2
	rtl_mib qos_enable=1
	rtl_mib guest_access=0

	RTL_VIF=
	for_each_interface "ap" rtl_setup_vif
	[ -n "$RTL_VIF" ] || return 0

	if ! ip link set "$RTL_IF" up; then
		wireless_setup_failed "IFUP_ERROR"
		return 1
	fi
	wireless_add_vif "$RTL_VIF" "$RTL_IF"
	wireless_set_up
}

drv_rtl8192cd_teardown() {
	[ -d "/sys/class/net/$RTL_IF" ] && ip link set "$RTL_IF" down
	return 0
}

add_driver rtl8192cd

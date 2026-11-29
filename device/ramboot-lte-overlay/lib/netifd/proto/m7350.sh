#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# shellcheck disable=SC1091,SC2034,SC3043  # netifd sources, handler globals, ash local
[ -n "$INCLUDE_ONLY" ] || {
	. /lib/functions.sh
	. /lib/netifd/netifd-proto.sh
	init_proto "$@"
}

proto_m7350_init_config() {
	no_device=1
	available=1
	proto_config_add_string apn
	proto_config_add_string auth
	proto_config_add_string username
	proto_config_add_string password
	proto_config_add_boolean sharing
	proto_config_add_defaults
}

proto_m7350_setup() {
	local apn auth username password peerdns defaultroute auto sharing
	json_get_vars apn auth username password peerdns defaultroute auto sharing
	proto_export "LTE_APN=$apn"
	proto_export "LTE_AUTH=${auth:-auto}"
	proto_export "LTE_USER=$username"
	proto_export "LTE_PASS=$password"
	proto_export "LTE_PEERDNS=$peerdns"
	proto_export "LTE_DEFAULTROUTE=$defaultroute"
	proto_export "LTE_WAIT_FOR_ATTACH=${auto:-1}"
	proto_export "LTE_SHARING=${sharing:-0}"
	proto_run_command "$1" /usr/sbin/m7350-data "$1"
}

proto_m7350_teardown() {
	local auto
	json_get_var auto auto
	if [ -n "$ERROR" ] && [ "$ERROR" != 0 ]; then
		if [ "$ERROR" = 2 ]; then
			proto_notify_error "$1" INVALID_PROFILE
			proto_block_restart "$1"
		else
			proto_notify_error "$1" DATA_CALL_FAILED
			[ "${auto:-1}" != 0 ] || proto_block_restart "$1"
		fi
	fi
	proto_kill_command "$1"
}

[ -n "$INCLUDE_ONLY" ] || add_protocol m7350

// SPDX-License-Identifier: GPL-2.0-only
import { readfile } from 'fs';

function measured_signal(metric, dbm, thresholds) {
	let bars = 1;
	for (let threshold in thresholds)
		if (dbm >= threshold) bars++;
	return { text: sprintf('%s %d dBm', metric, dbm), bars };
}

function signal_reading(radio) {
	let rsrp = radio?.rsrp, rssi = radio?.rssi;
	if (type(rsrp) == 'int' && rsrp >= -140 && rsrp <= -44)
		return measured_signal('RSRP', rsrp, [-110, -100, -90]);
	if (type(rssi) == 'int' && rssi >= -125 && rssi < 0)
		return measured_signal('RSSI', rssi, [-85, -75, -65]);
	return { text: 'SIGNAL --', bars: 0 };
}

function wifi_line(radio, station_file) {
	if (radio?.up !== true) {
		if (radio?.pending) return 'WI-FI STARTING';
		if (radio?.up === false) return sprintf('%-9s%11s', 'WI-FI OFF', '0 CLIENTS');
		return 'WI-FI --';
	}

	// rtl8192cd prints the current total in the header, ahead of per-station details.
	let data = readfile(station_file, 64) ?? '';
	let header = match(data, /^-- STA info table -- \(active: ([0-9]{1,3})\)(\r?\n|$)/);
	let clients = '-- CLIENTS';
	if (header) {
		let count = int(header[1], 10);
		clients = sprintf('%d %s', count, count == 1 ? 'CLIENT' : 'CLIENTS');
	}
	return sprintf('%-9s%11s', 'WI-FI ON', clients);
}

export { signal_reading, wifi_line };

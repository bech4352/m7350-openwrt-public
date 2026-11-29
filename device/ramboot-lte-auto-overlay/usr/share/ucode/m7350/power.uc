// SPDX-License-Identifier: GPL-2.0-only
import { open, readfile } from 'fs';

// M7350 5.0 profile in the EU v5 build 181220 charge utility (mV).
const levels = [100,99,95,90,85,80,75,70,65,60,55,50,45,40,35,30,25,20,15,10,5,1,0];
const temperatures = [0, 25, 40, 60];
const curves = [
	[3956,3872,3813,3767,3730,3697,3666,3640,3613,3591,3569,3550,3533,3517,3501,3486,3471,3456,3441,3427,3412,3402,3400],
	[4070,4058,4014,3968,3931,3874,3841,3810,3779,3749,3724,3703,3684,3668,3656,3644,3630,3612,3586,3552,3517,3441,3400],
	[4071,4062,4022,3976,3933,3883,3853,3819,3784,3751,3724,3702,3684,3668,3656,3644,3630,3612,3587,3554,3536,3451,3400],
	[4071,4062,4022,3976,3933,3893,3856,3822,3788,3754,3725,3702,3684,3669,3656,3644,3630,3612,3588,3554,3536,3451,3400]
];

function interpolate(x, x0, x1, y0, y1) {
	return y0 + 1.0 * (x - x0) * (y1 - y0) / (x1 - x0);
}

function at_voltage(curve, mv) {
	if (mv >= curve[0]) return 100;
	for (let i = 1; i < length(curve); i++)
		if (mv >= curve[i])
			return interpolate(mv, curve[i-1], curve[i], levels[i-1], levels[i]);
	return 0;
}

function estimate(mv, temp) {
	let level = at_voltage(curves[0], mv);
	for (let i = 1; i < length(curves) && temp > temperatures[i-1]; i++) {
		let upper = at_voltage(curves[i], mv);
		if (temp < temperatures[i])
			return int(0.5 + interpolate(temp, temperatures[i-1], temperatures[i], level, upper));
		level = upper;
	}
	return int(0.5 + level);
}

// LuCI and the LCD invoke separate RPC processes. Give each ten-second slot
// one vote, regardless of how many clients request status during that slot.
function recent_voltage(path, now, usb, mv) {
	let file = open(path, mv == null ? 'r+' : 'a+', 0600);
	if (!file) return mv;
	if (!file.lock('x')) {
		file.close();
		return mv;
	}
	if (mv == null) {
		file.truncate(0);
		file.close();
		return null;
	}

	file.seek(0);
	let raw = file.read(512), saved;
	if (raw) {
		try { saved = json(raw); } catch (e) {}
	}
	let slot = int((now ?? clock(true)[0]) / 10), samples = {};
	if (saved?.usb === usb && type(saved?.samples) == 'object') {
		for (let i = slot - 4; i <= slot; i++) {
			let v = saved.samples[i];
			if (type(v) == 'int' && v >= 2500 && v <= 5000) samples[i] = v;
		}
	}
	samples[slot] ??= mv;
	let next = sprintf('%J', { usb, samples });
	if (next !== raw) {
		file.seek(0);
		if (file.truncate(0)) file.write(next);
	}
	file.close();
	let sorted = sort(values(samples), (a, b) => a - b);
	let mid = int(length(sorted) / 2);
	return length(sorted) % 2 ? sorted[mid] : int((sorted[mid-1] + sorted[mid] + 1) / 2);
}

function power(root, history, now) {
	function attr(path) {
		let raw = readfile(root + '/' + path, 128);
		return raw == null ? null : trim(raw);
	}
	function number(path, low, high) {
		let s = attr(path);
		if (s == null || !match(s, /^-?[0-9]+$/)) return null;
		let n = int(s, 10);
		return (n >= low && n <= high) ? n : null;
	}

	let usb = number('usb/present', 0, 1) ?? number('usb/online', 0, 1);
	let present = number('battery/present', 0, 1);
	let p = { usb, present };
	let vendor = present !== 0 && attr('battery/model_name') == 'MP2617';
	let capacity = present === 0 ? null : number('battery/capacity', 0, 100);
	let mv = vendor ? number('battery/voltage_now', 2500, 5000) : null;
	let estimate_mv = recent_voltage(history ?? '/var/run/m7350-battery-history', now, usb,
	                                capacity == null ? mv : null);
	if (present === 0) return p;
	if (mv != null) p.mv = mv;
	if (capacity != null) {
		p.percent = capacity;
		p.estimated = false;
	} else if (mv != null) {
		let temp = number('battery/temp', -40, 80);
		if (temp != null) p.temp_c = temp;
		p.estimate_mv = estimate_mv;
		p.percent = estimate(estimate_mv, temp ?? 25);
		p.estimated = true;
	}

	let state = attr('battery/status');
	if (state in ['Charging', 'Discharging', 'Full', 'Not charging'])
		p.state = state;
	else if (usb === 0 && (present === 1 || capacity != null || mv != null))
		p.state = 'Discharging';
	else if (usb === 1 && vendor) {
		let enabled = number('battery/charging_enabled', 0, 1);
		let pin = number('battery/chg_ok', 0, 1);
		if (enabled === 0 || pin === 1) p.state = 'Not charging';
		else if (enabled === 1 && pin === 0) p.state = 'Charging';
	}
	return p;
}

export { power };

// SPDX-License-Identifier: GPL-2.0-only

function read_profile(uci) {
	return {
		apn: uci.get('network', 'lte', 'apn') ?? '',
		auth: uci.get('network', 'lte', 'auth') ?? 'auto',
		username: uci.get('network', 'lte', 'username') ?? '',
		has_password: !!length(uci.get('network', 'lte', 'password'))
	};
}

function validate_profile(patch) {
	if ('apn' in patch) {
		let apn = patch.apn;
		if (type(apn) != 'string' || length(apn) > 100)
			return 'invalid';
		for (let label in (length(apn) ? split(apn, '.') : [])) {
			let matched = match(label, /^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$/);
			if (!length(label) || length(label) > 63 || matched?.[0] !== label)
				return 'invalid';
		}
	}
	if ('auth' in patch && !(patch.auth in ['auto', 'none', 'pap', 'chap']))
		return 'auth';
	for (let key in ['username', 'password']) {
		if (!(key in patch)) continue;
		let value = patch[key];
		// WDS accepts up to 127 bytes per credential. UCI stores a single line.
		if (type(value) != 'string' || length(value) > 127 ||
		    match(value, /^[^[:cntrl:]]*$/)?.[0] !== value)
			return 'credential';
	}
	return ('apn' in patch || 'auth' in patch || 'username' in patch || 'password' in patch) ? null : 'empty';
}

function save_profile(uci, patch) {
	if (uci.get('network', 'lte', 'proto') != 'm7350') return 'save';
	let auth = patch.auth ?? uci.get('network', 'lte', 'auth') ?? 'auto';
	if (auth == 'none' && (length(patch.username) || length(patch.password))) return 'auth_credentials';
	if (patch.auth == 'none') patch = { ...patch, username: '', password: '' };
	let changed = false;
	for (let key in ['apn', 'auth', 'username', 'password']) {
		if (!(key in patch)) continue;
		let value = patch[key];
		if (value === (uci.get('network', 'lte', key) ?? '')) continue;
		// Omitted fields stay intact. An explicit empty credential removes the option.
		if (value === '') {
			if (!uci.delete('network', 'lte', key)) return 'save';
		} else if (!uci.set('network', 'lte', key, value)) {
			return 'save';
		}
		changed = true;
	}
	return (!changed || uci.commit('network')) ? null : 'save';
}

export { read_profile, validate_profile, save_profile };

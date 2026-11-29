'use strict';
'require view';
'require rpc';
'require poll';

const status = rpc.declare({ object: 'm7350', method: 'status', expect: { '': {} }, reject: true });
const getProfile = rpc.declare({ object: 'm7350', method: 'getProfile', expect: { '': {} }, reject: true });
const setProfile = rpc.declare({ object: 'm7350', method: 'setProfile',
	params: { apn: '', auth: '', username: '', password: '' }, expect: { '': {} }, reject: true });
const reconnect = rpc.declare({ object: 'm7350', method: 'reconnect', expect: { '': {} }, reject: true });
const unknown = _('Unavailable');

function row(label, value) {
	return E('div', { 'class': 'cbi-value' }, [
		E('div', { 'class': 'cbi-value-title' }, label),
		E('div', { 'class': 'cbi-value-field' }, value)
	]);
}

function describe(s) {
	const r = s.radio || {}, p = s.power || {};
	const reg = [_('Not registered'), _('Registered'), _('Searching'), _('Registration denied')][r.registration];
	const rate = { 1: 'CDMA 1x', 2: 'EV-DO', 4: 'GSM', 5: 'UMTS', 8: 'LTE', 9: 'TD-SCDMA' };
	const app = [null, _('Detected'), _('PIN required'), _('PUK required'), _('Personalization check'),
		_('Blocked'), _('Illegal SIM'), _('Ready')][r.sim];
	const charge = { 'Charging': _('Charging'), 'Discharging': _('Discharging'),
		'Not charging': _('Not charging'), 'Full': _('Full') };
	return {
		connection: s.up && s.ipv4 ? _('Data connected') : reg || (s.pending ? _('Waiting for modem') : unknown),
		registration: reg, attachment: [null, _('Attached'), _('Detached')][r.attachment],
		radio: rate[r.rat], sim: r.card === 0 ? _('Absent') : r.card === 2 ? _('Card error') : app,
		rsrp: r.rsrp != null ? _('%d dBm').format(r.rsrp) : null,
		rssi: r.rssi != null ? _('%d dBm').format(r.rssi) : null,
		ipv4: s.ipv4, apn: s.apn === '' ? _('Modem default') : s.apn,
		error: s.last_error || s.net_error || (s.power ? _('None recorded this boot') : null),
		power: p.usb === 1 ? _('USB power') : p.usb === 0 && (p.present === 1 || p.percent != null) ? _('Battery') : null,
		level: p.present === 0 ? _('Battery absent') : p.percent == null ? null :
			p.estimated ? _('%d%% (estimated)').format(p.percent) : _('%d%%').format(p.percent),
		charging: charge[p.state], voltage: p.mv != null ? _('%s V').format((p.mv / 1000).toFixed(3)) : null
	};
}

return view.extend({
	load: function() {
		return Promise.all([status().catch(() => ({})),
			L.hasViewPermission() ? getProfile().catch(() => null) : null]);
	},

	render: function([initial, initialProfile]) {
		const fields = {}, writable = L.hasViewPermission();
		let busy = false, profile = null;
		const apn = E('input', { id: 'mobile-apn', type: 'text', 'class': 'cbi-input-text', maxlength: 100,
			autocapitalize: 'none', spellcheck: 'false', placeholder: _('Use modem default'), value: initial.apn || '' });
		const auth = E('select', { id: 'mobile-auth', 'class': 'cbi-input-select' }, [
			E('option', { value: 'auto' }, _('Automatic')), E('option', { value: 'none' }, _('None')),
			E('option', { value: 'pap' }, 'PAP'), E('option', { value: 'chap' }, 'CHAP')
		]);
		const user = E('input', { id: 'mobile-user', type: 'text', 'class': 'cbi-input-text', maxlength: 127,
			autocapitalize: 'none', spellcheck: 'false', autocomplete: 'off', placeholder: _('Optional') });
		const pass = E('input', { id: 'mobile-pass', type: 'password', 'class': 'cbi-input-password', maxlength: 127,
			autocomplete: 'new-password' });
		const clear = E('input', { type: 'checkbox', id: 'mobile-clear' });
		const clearLabel = E('label', { 'for': 'mobile-clear' }, [clear, ' ', _('Remove saved password')]);
		const authHint = E('div', { 'class': 'cbi-value-description' }, _('Applying None removes the saved credentials.'));
		const feedback = E('div', { 'role': 'status', 'class': 'cbi-value-description' });
		const save = E('button', { type: 'button', 'class': 'cbi-button cbi-button-apply' }, _('Apply profile'));
		const retry = E('button', { type: 'button', 'class': 'cbi-button cbi-button-action' }, _('Reconnect LTE'));

		function changes() {
			const patch = {};
			if (!profile) return patch;
			if (apn.value !== profile.apn) patch.apn = apn.value;
			if (auth.value !== profile.auth) patch.auth = auth.value;
			if (auth.value !== 'none') {
				if (user.value !== profile.username) patch.username = user.value;
				if (clear.checked) patch.password = '';
				else if (pass.value) patch.password = pass.value;
			}
			return patch;
		}
		function controls() {
			const disabled = !writable || !profile || busy;
			const none = auth.value === 'none';
			apn.disabled = auth.disabled = disabled;
			user.disabled = clear.disabled = disabled || none;
			pass.disabled = user.disabled || clear.checked;
			clearLabel.hidden = !profile?.has_password || none;
			authHint.hidden = !none;
			save.disabled = disabled || !Object.keys(changes()).length;
			retry.disabled = !writable || busy;
		}
		function showProfile(p) {
			if (!p || typeof p.apn !== 'string') return;
			profile = p;
			apn.value = p.apn;
			auth.value = p.auth;
			user.value = p.username;
			pass.value = '';
			pass.placeholder = p.has_password ? _('Leave blank to keep saved password') : _('Optional');
			clear.checked = false;
			controls();
		}
		function section(title, items) {
			return E('div', { 'class': 'cbi-section' }, [E('h3', {}, title)].concat(items.map(([key, label]) => {
				fields[key] = E('span');
				return row(label, fields[key]);
			})));
		}
		function update(s) {
			const values = describe(s);
			for (const key of Object.keys(fields))
				fields[key].textContent = values[key] || unknown;
			if (!writable && typeof s.apn === 'string') apn.value = s.apn;
			controls();
		}
		function refresh() {
			const readings = status().then(update, () => update({}));
			if (writable && !profile)
				return Promise.all([readings, getProfile().then(p => { showProfile(p); feedback.textContent = ''; }, () => {})]);
			return readings;
		}
		async function act(apply) {
			if (busy || !writable) return;
			const patch = apply ? changes() : {};
			if (patch.apn && (patch.apn.length > 100 || patch.apn.split('.').some(label =>
				label.length > 63 || !/^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/i.test(label)))) {
				feedback.textContent = _('Enter a valid APN or leave it blank to use the modem default.');
				apn.focus();
				return;
			}
			for (const key of ['username', 'password']) {
				if (patch[key] && (new TextEncoder().encode(patch[key]).length > 127 || /[\x00-\x1f\x7f]/.test(patch[key]))) {
					feedback.textContent = _('Each credential must fit in 127 bytes and contain no control characters.');
					(key === 'username' ? user : pass).focus();
					return;
				}
			}
			busy = true;
			controls();
			feedback.textContent = _('Contacting the hotspot…');
			try {
				const result = await (apply ? setProfile(patch) : reconnect());
				if (!result.ok) {
					const errors = { invalid: _('Invalid APN.'), busy: _('Another LTE change is in progress.'),
						credential: _('Invalid username or password format.'), auth: _('Invalid authentication method.'),
						auth_credentials: _('Select an authentication method to use carrier credentials.'),
						staged: _('Apply or revert the pending network configuration changes first.'),
						save: _('The hotspot could not save the carrier profile.'),
						reload: _('Profile saved. Netifd could not reload it. Apply the profile again to retry.') };
					throw new Error(errors[result.error] || _('The hotspot could not start the LTE connection.'));
				}
				if (apply) showProfile(result.profile);
				feedback.textContent = apply ? _('Carrier profile applied.') : _('LTE reconnect requested.');
				await refresh();
			} catch (e) {
				feedback.textContent = e.message || _('Could not reach the hotspot.');
			} finally {
				busy = false;
				controls();
			}
		}
		for (const input of [apn, user, pass]) input.addEventListener('input', controls);
		auth.addEventListener('change', controls);
		clear.addEventListener('change', controls);
		save.addEventListener('click', () => act(true));
		retry.addEventListener('click', () => act(false));
		const page = E('div', { 'class': 'cbi-map' }, [
			E('h2', {}, _('Mobile Network')),
			section(_('LTE connection'), [
				['connection', _('Connection')], ['registration', _('Registration')], ['attachment', _('Packet service')],
				['radio', _('Radio technology')], ['sim', _('SIM')], ['rsrp', _('LTE signal (RSRP)')],
				['rssi', _('Received power (RSSI)')], ['ipv4', _('IPv4 address')], ['apn', _('Configured APN')],
				['error', _('Last data call error')]
			]),
			section(_('Battery and power'), [
				['power', _('Power source')], ['level', _('Battery level')], ['charging', _('Charging state')],
				['voltage', _('Battery voltage')]
			]),
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, _('Connection settings')),
				row(E('label', { 'for': 'mobile-apn' }, _('Access point name (APN)')), apn),
				writable ? row(E('label', { 'for': 'mobile-auth' }, _('Authentication')), [auth, authHint]) : '',
				writable ? row(E('label', { 'for': 'mobile-user' }, _('Username')), user) : '',
				writable ? row(E('label', { 'for': 'mobile-pass' }, _('Password')), [pass, ' ', clearLabel]) : '',
				row('', [save, ' ', retry]),
				row('', _('Applying a profile or reconnecting briefly interrupts LTE for connected clients.')),
				row('', feedback)
			])
		]);
		showProfile(initialProfile);
		if (writable && !profile) feedback.textContent = _('Carrier settings unavailable. Retrying…');
		update(initial);
		poll.add(refresh, 10);
		return page;
	},
	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});

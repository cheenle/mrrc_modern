/*
 * P2P direct transport for the browser UI.
 *
 * Page/HTTP stay on the entry origin (relay). Real-time WebSockets prefer the
 * direct URL from GET /api/p2p (hub-verified), falling back to the current
 * origin immediately when direct fails. The browser cannot set Authorization
 * on a WebSocket, and the auth cookie is host-only on the entry host, so
 * direct WS carries the token in Sec-WebSocket-Protocol: mrrc-token.<token>
 * (the server echoes it; the token never enters a URL or access log).
 *
 * Spec: mrrc_hub/docs/superpowers/specs/2026-12-21-p2p-direct-link-design.md §7.1.
 */
(function () {
	const state = {
		urls: [],
		fetchedAt: 0,
		cooldownUntil: 0,
		inFlight: null,
	};
	const DIRECT_TIMEOUT_MS = 3000;
	const ENTRY_TIMEOUT_MS = 6000;
	const COOLDOWN_MS = 60000;
	const REFRESH_STALE_MS = 30000;

	function basePath() {
		if (window.FT710Settings && FT710Settings.basePath)
			return FT710Settings.basePath();
		try {
			if (typeof URL_BASE === "string") return URL_BASE;
		} catch (e) {}
		return "";
	}

	function authToken() {
		const m = document.cookie.match(/(?:^|;\s*)mrrc_auth=([^;]*)/);
		return m ? m[1] : "";
	}

	function entryUrl(path) {
		const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
		return proto + "//" + window.location.host + basePath() + path;
	}

	function fetchP2P() {
		const now = Date.now();
		if (state.fetchedAt && now - state.fetchedAt < REFRESH_STALE_MS)
			return Promise.resolve(state.urls);
		if (state.inFlight) return state.inFlight;
		const url = basePath() + "/api/p2p";
		state.inFlight = fetch(url, { credentials: "same-origin" })
			.then((r) => (r.ok ? r.json() : { urls: [] }))
			.then((j) => {
				state.urls = Array.isArray(j && j.urls)
					? j.urls.filter(
							(u) => typeof u === "string" && u.startsWith("https://"),
						)
					: [];
				state.fetchedAt = Date.now();
				return state.urls;
			})
			.catch(() => {
				state.urls = [];
				state.fetchedAt = Date.now();
				return [];
			})
			.finally(() => {
				state.inFlight = null;
			});
		return state.inFlight;
	}

	function candidateList(path, urls) {
		const out = [];
		const now = Date.now();
		const tok = authToken();
		if (tok && now >= state.cooldownUntil) {
			for (const base of urls) {
				out.push({
					url: base.replace(/\/+$/, "") + path,
					protocols: ["mrrc-token." + tok],
					direct: true,
				});
			}
		}
		out.push({ url: entryUrl(path), protocols: undefined, direct: false });
		return out;
	}

	function open(path, opts) {
		opts = opts || {};
		const proxy = {
			binaryType: opts.binaryType || "arraybuffer",
			onopen: null,
			onmessage: null,
			onclose: null,
			onerror: null,
			get readyState() {
				return current ? current.readyState : WebSocket.CONNECTING;
			},
			get bufferedAmount() {
				return current ? current.bufferedAmount : 0;
			},
			send(data) {
				if (current && current.readyState === WebSocket.OPEN)
					current.send(data);
			},
			close(code, reason) {
				closedByUs = true;
				if (current) current.close(code, reason);
			},
		};

		let current = null;
		let closedByUs = false;
		let list = [];
		let index = 0;
		let openTimer = null;
		let finished = false;

		function emitClose(ev) {
			if (proxy.onclose) proxy.onclose(ev || { code: 1006, reason: "" });
		}

		function startNext() {
			if (closedByUs) return;
			if (index >= list.length) {
				finished = true;
				emitClose({ code: 1006, reason: "p2p transport failed" });
				return;
			}
			const cand = list[index++];
			let sock;
			try {
				sock =
					cand.protocols !== undefined
						? new WebSocket(cand.url, cand.protocols)
						: new WebSocket(cand.url);
			} catch (e) {
				startNext();
				return;
			}
			current = sock;
			sock.binaryType = proxy.binaryType;
			let opened = false;
			let settled = false;

			function fail() {
				// A failed attempt closes its own socket; the async onclose of
				// that same socket must not call fail()/startNext() a second
				// time (that used to eat the relay fallback channel).
				if (opened || closedByUs || settled) return;
				settled = true;
				clearTimeout(openTimer);
				try {
					sock.close();
				} catch (e) {}
				if (cand.direct) state.cooldownUntil = Date.now() + COOLDOWN_MS;
				startNext();
			}

			openTimer = setTimeout(
				fail,
				cand.direct ? DIRECT_TIMEOUT_MS : ENTRY_TIMEOUT_MS,
			);
			sock.onopen = (ev) => {
				opened = true;
				settled = true;
				clearTimeout(openTimer);
				if (cand.direct) state.cooldownUntil = 0;
				if (proxy.onopen) proxy.onopen(ev);
			};
			sock.onmessage = (ev) => {
				if (proxy.onmessage) proxy.onmessage(ev);
			};
			sock.onerror = (ev) => {
				if (opened && proxy.onerror) proxy.onerror(ev);
			};
			sock.onclose = (ev) => {
				if (!opened) {
					fail();
					return;
				}
				if (closedByUs || finished) return;
				if (
					cand.direct &&
					ev &&
					(ev.code === 1006 || ev.code === 1001 || ev.code === 1011)
				)
					state.cooldownUntil = Date.now() + COOLDOWN_MS;
				emitClose(ev);
			};
		}

		fetchP2P().then((urls) => {
			if (closedByUs) return;
			list = candidateList(path, urls);
			startNext();
		});
		return proxy;
	}

	window.MRRCP2P = {
		open: open,
		refresh: fetchP2P,
		reset() {
			state.urls = [];
			state.fetchedAt = 0;
			state.cooldownUntil = 0;
		},
		state: state,
	};
})();

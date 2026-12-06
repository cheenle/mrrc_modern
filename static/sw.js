// MRRC Service Worker — basic offline cache (multi-radio)
const CACHE = 'mrrc-v70';
const ASSETS = [
    '/',
    '/index.html',
    '/ft710.css?v=28',
    '/ft710_main.js?v=47',
    '/ft710_ui.js?v=53',
    '/modules/ptt_manager.js?v=17',
    '/modules/settings_manager.js?v=16',
    '/modules/atr1000.js?v=5',
    '/modules/cloud_hub.js?v=4',
    '/modules/power_switch.js?v=1',
    '/modules/connection_settings.js?v=20261116',
    '/modules/first_run_banner.js?v=20261108',
    '/i18n_en.js?v=1',
    '/manifest.json',
];
// '/i18n.js' is deliberately not pre-cached: the server prepends the MRRC_UI_LANG
// default to it, so it must come from the network (it is small and no-cache).

self.addEventListener('install', (e) => {
    e.waitUntil(
        caches
            .open(CACHE)
            .then((cache) => cache.addAll(ASSETS))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (e) => {
    e.waitUntil(
        caches
            .keys()
            .then((keys) =>
                Promise.all(
                    keys.map((key) => {
                        if (key !== CACHE) return caches.delete(key);
                    })
                )
            )
            .then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (e) => {
    e.respondWith(
        caches
            .open(CACHE)
            .then((cache) => cache.match(e.request).then((resp) => resp || fetch(e.request)))
    );
});

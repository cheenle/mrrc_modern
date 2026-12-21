// MRRC Service Worker — basic offline cache (multi-radio)
const CACHE = 'mrrc-v73';
const ASSETS = [
    '/',
    '/index.html',
    '/ft710.css?v=29',
    '/ft710_main.js?v=49',
    '/ft710_ui.js?v=60',
    '/modules/ptt_manager.js?v=17',
    '/modules/settings_manager.js?v=16',
    '/modules/atr1000.js?v=6',
    '/modules/p2p_transport.js?v=1',
    '/modules/cloud_hub.js?v=4',
    '/modules/power_switch.js?v=1',
    '/modules/connection_settings.js?v=20261116',
    '/modules/first_run_banner.js?v=20261108',
    '/manifest.json',
];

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

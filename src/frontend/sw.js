// Minimal service worker: makes the app installable (and so selectable in the Android share sheet).
// It deliberately caches nothing - financial data must always come fresh from the server.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});

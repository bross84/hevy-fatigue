// Lets the browser treat the site as an installable app. It caches nothing: every request goes straight to the network.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  if (event.request.cache === "only-if-cached" && event.request.mode !== "same-origin") return;
  event.respondWith(fetch(event.request));
});

self.addEventListener("push", event => {
  let message;
  try { message = event.data?.json(); } catch { /* An empty push still needs a notification. */ }
  event.waitUntil(self.registration.showNotification(message?.title || "Rest's up", {
    body: message?.body || "", tag: message?.test ? "rest-test" : "rest", renotify: true
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const url = new URL("log", self.registration.scope);
    const windows = await self.clients.matchAll({type: "window", includeUncontrolled: true});
    const logger = windows.find(client => {
      const current = new URL(client.url);
      return current.origin === url.origin && current.pathname === url.pathname;
    });
    if (logger) return logger.focus();
    return self.clients.openWindow(url.href);
  })());
});

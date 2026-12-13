(() => {
  const storageKey = "training.restAlertEndpoint";
  let queue = Promise.resolve();
  let pending = null;
  function endpoint() {
    try { return localStorage.getItem(storageKey); } catch { return null; }
  }
  async function request(route, method, payload) {
    const response = await fetch(trainingUrl("/api/push/" + route), {
      method, headers: {"Content-Type": "application/json"},
      body: payload ? JSON.stringify(payload) : undefined,
      signal: AbortSignal.timeout(8000)
    });
    if (!response.ok) throw Object.assign(new Error("Rest alert request failed"), {status: response.status});
    return response;
  }
  function sync(end, exercise) {
    // Capture the timer at the tap. Serialize requests so a skip cannot lose to a slower start.
    const device = endpoint();
    pending = null;
    if (!device) return;
    // Rest restoration can run before the deferred sound controls load.
    let automatic = false;
    try {
      const sound = JSON.parse(localStorage.getItem("training.restBeeps"));
      automatic = sound?.enabled === true && sound.both !== true;
    } catch {}
    const ticket = {end, device, id: null};
    if (automatic && end !== null) pending = ticket;
    const working = (exercise?.sets || []).filter(set => set.type !== "warmup");
    const next = working.findIndex(set => !set.done);
    const exercise_title = exercise?.title || "";
    const next_set_label = next < 0 ? "" : "set " + (next + 1) + " of " + working.length;
    queue = queue.then(async () => {
      const seconds = Math.ceil((end - Date.now()) / 1000);
      if (end === null) return request("rest-alert", "DELETE", {endpoint: device});
      if (seconds > 0) {
        const response = await request("rest-alert", "PUT", {
          endpoint: device, remaining_seconds: seconds, exercise_title, next_set_label, automatic
        });
        if (automatic) ticket.id = Number(response.headers.get("X-Rest-Alert-Id"));
      }
    }).catch(error => {
      // 404 means the server no longer has this phone's subscription, so "on" would be a lie.
      if (error?.status !== 404 || end === null || endpoint() !== device) return;
      try { localStorage.removeItem(storageKey); } catch { /* storage unavailable */ }
      try { api.onLost?.(); } catch { /* the message is best effort */ }
    });
  }
  async function claim(end, ready) {
    const ticket = pending;
    if (!ticket || ticket.end !== end) return false;
    await queue;
    if (ticket !== pending || !ticket.id || !ready()) return false;
    try {
      const response = await request("claim", "POST", {endpoint: ticket.device, alert_id: ticket.id});
      const result = await response.json();
      return result.claimed === true && pending === ticket;
    } catch { return false; }
  }
  function describe() {
    const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (ios && !navigator.standalone && !matchMedia("(display-mode: standalone)").matches)
      return {label: "Rest alerts need the Home Screen app — Share, then Add to Home Screen", disabled: true};
    if (globalThis.Notification?.permission === "denied")
      return {label: "Turn on rest alerts", desc: "Allow notifications for this app in Settings → Notifications.", disabled: true};
    if (endpoint() && globalThis.Notification?.permission === "granted")
      return {label: "Rest alerts on ✓", desc: "Tap to turn off on this device", enabled: true};
    return {label: "Turn on rest alerts", desc: "Push notifications aren’t available in this browser.",
      disabled: !("PushManager" in globalThis && "Notification" in globalThis && navigator.serviceWorker)};
  }
  function render(button, state) {
    button.textContent = state.label;
    if (state.desc) {
      const hint = document.createElement("small");
      hint.textContent = state.desc;
      button.append(hint);
    }
    button.disabled = !!state.disabled;
  }
  async function setPush(enabled) {
      if (!enabled) {
        if (!endpoint()) return;
        await queue;
        await request("subscription", "DELETE", {endpoint: endpoint()});
        localStorage.removeItem(storageKey);
        pending = null;
        try {
          const registration = await navigator.serviceWorker.getRegistration();
          const subscription = await registration?.pushManager.getSubscription();
          if (subscription) await subscription.unsubscribe();
        } catch { /* Server already removed this device. */ }
      } else {
        if (endpoint() && Notification.permission === "granted") return;
        // iOS requires the permission prompt directly in the tap handler.
        if (await Notification.requestPermission() === "granted") {
          const registration = await Promise.race([navigator.serviceWorker.ready,
            new Promise((_, reject) => setTimeout(() => reject(Error("Worker unavailable")), 8000))]);
          let subscription = await registration.pushManager.getSubscription();
          if (!subscription) {
            const response = await request("vapid-public-key", "GET");
            const {public_key} = await response.json();
            const bytes = atob(public_key.replace(/-/g, "+").replace(/_/g, "/"));
            subscription = await registration.pushManager.subscribe({
              userVisibleOnly: true, applicationServerKey: Uint8Array.from(bytes, c => c.charCodeAt(0))
            });
          }
          await request("subscription", "POST", subscription.toJSON());
          localStorage.setItem(storageKey, subscription.endpoint);
        } else throw Error("Notifications unavailable");
      }
  }
  async function test(button) {
    const device = endpoint();
    render(button, {label: "Sending test…", disabled: true});
    let desc;
    try {
      const response = await request("test", "POST", {endpoint: device});
      const {status, code} = await response.json();
      if (status === "preview") desc = "Preview only. No notification was sent.";
      else if (status === "accepted") desc = "Push service accepted the test. Check your notifications.";
      else if (status === "missing") desc = "Subscription expired. Turn rest alerts off and back on.";
      else desc = code ? "Push service returned HTTP " + code + ". Try turning alerts off and back on."
                       : "Server couldn’t send the test. Check the server logs.";
    } catch {
      desc = "Couldn’t confirm the test. Check your connection and try again.";
    }
    render(button, {label: "Send test alert", desc});
  }
  const api = {sync, describe, claim, setPush, subscribed: () => !!endpoint(), test, onLost: null};
  globalThis.RestAlerts = api;
})();

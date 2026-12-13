// Foreground only. Never request exclusive playback or use a silent media loop.
(() => {
  const key = "training.restBeeps";
  const tones = {timer: 880, high: 1320, low: 550};
  let prefs = {enabled: false, warning: true, tone: "timer", volume: 50};
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (saved && Object.hasOwn(tones, saved.tone) && Number.isFinite(saved.volume))
      prefs = {...prefs, enabled: saved.enabled === true, warning: saved.warning === true,
        tone: saved.tone, volume: Math.max(5, Math.min(100, saved.volume))};
  } catch { /* Default to silent. */ }

  let context, releaseTimer, deadline = null, warned = false, previousType;
  const apple = /iPhone|iPad|iPod|Macintosh/.test(navigator.userAgent);
  function release() {
    clearTimeout(releaseTimer);
    releaseTimer = null;
    const old = context;
    context = null;
    try { old?.close().catch(() => {}); } catch {}
    try {
      if (previousType && navigator.audioSession?.type === "ambient")
        navigator.audioSession.type = previousType;
    } catch {}
    previousType = undefined;
  }
  function stop() {
    deadline = null;
    release();
  }
  async function arm() {
    if (document.hidden) return false;
    let current;
    try {
      const session = navigator.audioSession;
      if (apple && !session) return false;
      if (session && session.type !== "ambient") {
        previousType = session.type;
        session.type = "ambient";
        if (session.type !== "ambient") throw Error("Mixing unavailable");
      }
      context ??= new AudioContext();
      current = context;
      if (current.state !== "running") {
        await Promise.race([current.resume(), new Promise(resolve => setTimeout(resolve, 1500))]);
        if (current === context && current.state !== "running") release();
      }
      return context === current && current.state === "running";
    } catch {
      if (!current || current === context) release();
      return false;
    }
  }
  function play(settings, count) {
    try {
      if (document.hidden || context?.state !== "running" ||
          (navigator.audioSession && navigator.audioSession.type !== "ambient")) return false;
      const base = context.currentTime + .015;
      for (let i = 0; i < count; i++) {
        const tone = context.createOscillator(), gain = context.createGain();
        const at = base + .25 * i;
        const end = at + (count === 3 && i === 2 ? .3 : .14);
        tone.frequency.value = tones[settings.tone] * (count === 2 ? .75 : 1);
        gain.gain.setValueAtTime(0, at);
        gain.gain.linearRampToValueAtTime(.35 * settings.volume / 100, at + .01);
        gain.gain.setValueAtTime(.35 * settings.volume / 100, end - .02);
        gain.gain.linearRampToValueAtTime(0, end);
        tone.connect(gain).connect(context.destination);
        tone.start(at);
        tone.stop(end);
      }
      return true;
    } catch { return false; }
  }
  function start(end) {
    if (releaseTimer) release();
    deadline = end;
    warned = end - Date.now() <= 15000;
    if (prefs.enabled) void arm();
  }
  function tick(end, now) {
    if (end !== deadline) return;
    const left = end - now;
    if (left <= 0) {
      deadline = null;
      if (prefs.enabled && left > -1500 && play(prefs, 3))
        releaseTimer = setTimeout(release, 950);
      else release();
    } else if (!warned && left <= 15000) {
      warned = true;
      if (prefs.enabled && prefs.warning && left > 13500) play(prefs, 2);
    }
  }
  function label() { return "Rest beeps · " + (prefs.enabled ? "On" : "Off"); }
  function open(button) {
    const dialog = document.getElementById("beepDialog");
    const form = dialog.querySelector("form"), fields = form.elements;
    const status = dialog.querySelector('[role="status"]');
    status.textContent = "Test with music playing before enabling. Silent mode may mute the beeps.";
    fields.enabled.checked = prefs.enabled;
    fields.warning.checked = prefs.warning;
    fields.tone.value = prefs.tone;
    fields.volume.value = prefs.volume;
    const read = () => ({enabled: fields.enabled.checked, warning: fields.warning.checked,
      tone: fields.tone.value, volume: Number(fields.volume.value)});
    const unavailable = "Can’t play mixed audio. Check browser support and Silent mode.";
    document.getElementById("beepTest").onclick = async () => {
      status.textContent = "Testing…";
      const ok = await arm() && dialog.open && play(read(), 3);
      status.textContent = ok ? "Did you hear three beeps with the music still playing?" : unavailable;
      clearTimeout(releaseTimer);
      if (!prefs.enabled || !deadline) releaseTimer = setTimeout(release, 950);
    };
    document.getElementById("beepCancel").onclick = () => dialog.close();
    form.onsubmit = async event => {
      event.preventDefault();
      const next = read();
      if (next.enabled && !await arm()) { status.textContent = unavailable; return; }
      if (!dialog.open) { if (!prefs.enabled || !deadline) release(); return; }
      try { localStorage.setItem(key, JSON.stringify(next)); }
      catch { status.textContent = "Couldn’t save sound settings on this device."; release(); return; }
      prefs = next;
      if (prefs.enabled && deadline) { clearTimeout(releaseTimer); releaseTimer = null; }
      else release();
      button.textContent = label();
      dialog.close();
    };
    dialog.showModal();
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) release();
    else if (prefs.enabled && deadline > Date.now()) void arm();
  });
  // A restored rest may need the first user gesture to unlock Web Audio.
  document.addEventListener("click", () => {
    if (prefs.enabled && deadline > Date.now() && context?.state !== "running") void arm();
  }, true);
  globalThis.RestBeeps = {start, tick, stop, open, label};
  if (typeof restEnd === "number") {
    deadline = restEnd;
    warned = restEnd - Date.now() <= 15000;
  }
})();

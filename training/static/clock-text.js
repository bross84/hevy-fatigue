/* Clock and rest-time text for the logger. Pure formatting: no timers, page, draft or storage access. */
const ClockText = (() => {
  // The rest lengths offered, in seconds; 0 is "Off".
  const REST_OPTIONS = Object.freeze([0, 60, 90, 120, 150, 180, 240, 300]);

  // Total workout time: m:ss, then h:mm:ss after an hour.
  function clock(secs) {
    const h = Math.floor(secs / 3600), m = Math.floor(secs / 60) % 60, sec = String(secs % 60).padStart(2, "0");
    return h ? h + ":" + String(m).padStart(2, "0") + ":" + sec : m + ":" + sec;
  }

  // A rest length or countdown: minutes:seconds, minutes not capped at an hour.
  const mmss = (secs) => Math.floor(secs / 60) + ":" + String(secs % 60).padStart(2, "0");
  const restLabel = (secs) => (secs ? mmss(secs) : "Off");

  return Object.freeze({ REST_OPTIONS, clock, mmss, restLabel });
})();

/* The app's own exercise pictures (#192): which exercises have them, the start-to-finish loop, and the
 * browser-side resizing, and the slots for adding pictures on the Exercises page. All requests go through trainingUrl. */
const ExercisePictures = (() => {
  const FULL = 720, CARD = 320, PROBE = 180, SOURCE_MAX = 2160, QUALITY = 0.85;
  const DIFFERENCE = 24, MARGIN = 0.04;
  let pictures = {}, used = {}, loaded = false;
  const listeners = [];   // told the exercise id after its pictures were saved or removed

  // Never throws: without an answer the pages keep what they had, or look as they did before pictures.
  async function load() {
    try {
      const response = await fetch(trainingUrl("/exercise-pictures"), { cache: "no-store" });
      if (!response.ok) return;
      const body = await response.json();
      pictures = body.pictures || {}; used = body.usage || {}; loaded = true;
    } catch (e) { /* keep the last index */ }
  }

  const has = (id) => Object.prototype.hasOwnProperty.call(pictures, id);
  const usage = (id) => used[id] || 0;
  const bundled = (id) => !!pictures[id]?.bundled;   // shipped with the app, so there is nothing here to remove
  const address = (id) => trainingUrl("/exercise-pictures/" + encodeURIComponent(id));
  const url = (id, which) => address(id) + "/" + which + "?v=" + encodeURIComponent(pictures[id]?.v || "");

  // The finish picture fades in and out over the start picture. With only a finish picture there is no animation.
  function loopOf(startSrc, finishSrc, title) {
    const box = document.createElement("div");
    box.className = startSrc ? "ex-loop two" : "ex-loop";
    for (const [src, name] of [[startSrc, "start"], [finishSrc, "finish"]]) {
      if (!src) continue;
      const img = document.createElement("img");
      img.className = name;
      img.alt = title + ", " + name + " position";
      img.addEventListener("error", () => box.remove());
      img.src = src;
      box.append(img);
    }
    return box;
  }

  function loop(id, title) {
    if (!has(id)) return null;
    return loopOf(pictures[id].loop ? url(id, "start") : null, url(id, "finish"), title);
  }

  // The square around the drawn figure, in pixels of a size×size RGBA picture whose top-left pixel is background.
  function figureBox(pixels, size) {
    let left = size, top = size, right = -1, bottom = -1;
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const i = (y * size + x) * 4;
      if (Math.abs(pixels[i] - pixels[0]) > DIFFERENCE || Math.abs(pixels[i + 1] - pixels[1]) > DIFFERENCE
          || Math.abs(pixels[i + 2] - pixels[2]) > DIFFERENCE) {
        left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
      }
    }
    if (right < 0) return { x: 0, y: 0, side: size };
    const margin = size * MARGIN;
    const side = Math.min(size, Math.max(right + 1 - left, bottom + 1 - top) + margin * 2);
    const place = (from, to) => Math.min(size - side, Math.max(0, (from + to) / 2 - side / 2));
    return { x: place(left, right + 1), y: place(top, bottom + 1), side };
  }

  function canvasOf(size) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    const ctx = canvas.getContext("2d", { willReadFrequently: size === PROBE });
    ctx.imageSmoothingQuality = "high";
    return [canvas, ctx];
  }
  const jpeg = (canvas) => canvas.toDataURL("image/jpeg", QUALITY).split(",")[1];
  function scaled(source, size, x = 0, y = 0, side = source.width) {
    const [canvas, ctx] = canvasOf(size);
    ctx.drawImage(source, x, y, side, side, 0, 0, size, size);
    return canvas;
  }

  // A picture padded to a square with its own top-left colour, centred and never cropped.
  async function square(file) {
    let bitmap;
    try { bitmap = await createImageBitmap(file); }
    catch (e) { throw new Error("That file isn't a picture this browser can open."); }
    const { width, height } = bitmap;
    const shrink = Math.min(1, SOURCE_MAX / Math.max(width, height));
    const w = Math.max(1, Math.round(width * shrink)), h = Math.max(1, Math.round(height * shrink));
    const size = Math.max(w, h);
    const [corner, cornerCtx] = canvasOf(1);
    cornerCtx.fillStyle = "#fff"; cornerCtx.fillRect(0, 0, 1, 1);   // see-through corners become white
    cornerCtx.drawImage(bitmap, 0, 0, 1, 1, 0, 0, 1, 1);
    const [r, g, b] = cornerCtx.getImageData(0, 0, 1, 1).data;
    const [canvas, ctx] = canvasOf(size);
    ctx.fillStyle = "rgb(" + r + "," + g + "," + b + ")"; ctx.fillRect(0, 0, size, size);
    ctx.drawImage(bitmap, Math.floor((size - w) / 2), Math.floor((size - h) / 2), w, h);
    bitmap.close?.();
    return { canvas, shape: width / height };
  }

  // The three stored pictures as base64 JPEG. Start is optional.
  async function prepare(startFile, finishFile) {
    const start = startFile ? await square(startFile) : null;
    const finish = await square(finishFile);
    const probe = scaled(finish.canvas, PROBE);
    const box = figureBox(probe.getContext("2d").getImageData(0, 0, PROBE, PROBE).data, PROBE);
    const ratio = finish.canvas.width / PROBE;
    return {
      start: start ? jpeg(scaled(start.canvas, FULL)) : null,
      finish: jpeg(scaled(finish.canvas, FULL)),
      card: jpeg(scaled(finish.canvas, CARD, box.x * ratio, box.y * ratio, box.side * ratio)),
      mismatch: Boolean(start) && Math.abs(start.shape / finish.shape - 1) > 0.01,
    };
  }

  // The stored pictures of one exercise, as they are, so a removal can be undone.
  async function download(id) {
    const fetchOne = async (which) => {
      const response = await fetch(url(id, which), { cache: "no-store" });
      if (!response.ok) throw new Error("The current pictures could not be read, so nothing was changed.");
      const bytes = new Uint8Array(await response.arrayBuffer());
      let text = "";
      for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return btoa(text);
    };
    return { start: pictures[id].loop ? await fetchOne("start") : null, finish: await fetchOne("finish"), card: await fetchOne("card") };
  }

  async function send(id, method, body) {
    const options = { method };
    if (body) { options.headers = { "Content-Type": "application/json" }; options.body = JSON.stringify(body); }
    const response = await fetch(address(id), options);
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "The server refused those pictures (" + response.status + ").");
    return answer;
  }
  async function save(id, images) {
    pictures[id] = await send(id, "PUT", { start: images.start, finish: images.finish, card: images.card });
    for (const tell of listeners) tell(id);
  }
  async function remove(id) {
    await send(id, "DELETE");
    delete pictures[id];
    await load();   // a shipped picture comes back once the upload over it is gone
    for (const tell of listeners) tell(id);
  }

  // ── The slots on the Exercises page ───────────────────────────────────────
  // What someone is in the middle of, by exercise id. It is kept here because searching rebuilds the list around them.
  const edits = new Map();
  const editOf = (id) => {
    if (!edits.has(id)) edits.set(id, { start: null, changing: false, busy: false, error: "", note: "", removed: null });
    return edits.get(id);
  };
  const node = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const press = (cls, text, action) => {
    const b = node("button", cls, text); b.type = "button"; b.addEventListener("click", action); return b;
  };
  function dropStart(edit) {
    if (edit.start) URL.revokeObjectURL(edit.start.src);
    edit.start = null;
  }

  // The JPEGs to store after a choice. Whatever was not chosen again keeps its stored picture, byte for byte.
  async function combine(id, start, finish) {
    const stored = has(id) ? await download(id) : null;
    if (finish) {
      const images = await prepare(start, finish);
      if (!start && stored) images.start = stored.start;
      return images;
    }
    return { ...stored, start: jpeg(scaled((await square(start)).canvas, FULL)), mismatch: false };
  }

  // Two files fill both slots: names with "start" and "finish" decide, otherwise the order given.
  function sortFiles(slot, files) {
    if (files.length < 2) return { [slot]: files[0] };
    const [a, b] = files, reversed = /finish/i.test(a.name) || /start/i.test(b.name);
    return reversed ? { start: b, finish: a } : { start: a, finish: b };
  }

  // Saves as soon as there is a finish picture. A start picture chosen first waits for it.
  async function choose(id, slot, files) {
    const edit = editOf(id);
    if (!files.length || edit.busy) return;
    const chosen = sortFiles(slot, files);
    edit.busy = true; edit.error = edit.note = ""; draw(id);
    try {
      if (chosen.start && !chosen.finish && !has(id)) {
        await square(chosen.start);   // refuse a file that is not a picture now, not at the finish picture
        dropStart(edit);
        edit.start = { file: chosen.start, src: URL.createObjectURL(chosen.start) };
      } else {
        const images = await combine(id, chosen.start || edit.start?.file || null, chosen.finish || null);
        await save(id, images);
        dropStart(edit);
        edit.changing = false; edit.removed = null;
        if (images.mismatch) edit.note = "These two pictures have different shapes, so the loop may jump.";
      }
    } catch (e) { edit.error = e.message; }
    edit.busy = false; draw(id);
  }

  async function takeAway(id) {
    const edit = editOf(id);
    if (edit.busy) return;
    edit.busy = true; edit.error = edit.note = ""; draw(id);
    try {
      const images = await download(id);
      await remove(id);
      edit.removed = images; edit.changing = false;
    } catch (e) { edit.error = e.message; }
    edit.busy = false; draw(id);
  }

  async function putBack(id) {
    const edit = editOf(id);
    if (edit.busy) return;
    edit.busy = true; edit.error = ""; draw(id);
    try { await save(id, edit.removed); edit.removed = null; dropStart(edit); }
    catch (e) { edit.error = e.message; }
    edit.busy = false; draw(id);
  }

  function pickButton(id, slot, cls, label) {
    const edit = editOf(id), wrap = node("div", "ex-pick");
    const input = node("input"); input.type = "file"; input.accept = "image/*"; input.multiple = true; input.hidden = true;
    input.addEventListener("change", () => choose(id, slot, [...input.files].slice(0, 2)));
    const b = press(cls, label, () => input.click());
    b.disabled = edit.busy;
    b.addEventListener("dragover", (e) => { e.preventDefault(); b.classList.add("over"); });
    b.addEventListener("dragleave", () => b.classList.remove("over"));
    b.addEventListener("drop", (e) => {
      e.preventDefault(); b.classList.remove("over");
      choose(id, slot, [...e.dataTransfer.files].slice(0, 2));
    });
    wrap.append(b, input);
    return [wrap, b];
  }

  function slotOf(id, slot, hint) {
    const edit = editOf(id);
    const src = slot === "start" && edit.start ? edit.start.src
      : has(id) && (slot === "finish" || pictures[id].loop) ? url(id, slot) : null;
    const [wrap, b] = pickButton(id, slot, "ex-slot", null);
    if (src) { const img = node("img"); img.alt = ""; img.src = src; b.append(img); }
    b.append(node("span", "ex-slot-name", (src ? "Replace " : "+ Add ") + slot), node("span", "ex-slot-hint", hint));
    return wrap;
  }

  function fill(box, id) {
    const edit = editOf(id), parts = [], actions = node("div", "ex-pic-actions");
    if (has(id) && !edit.changing) {
      parts.push(loop(id, box.dataset.title));
      if (!pictures[id].loop) actions.append(pickButton(id, "start", "ex-pic-btn", "Add start")[0]);
      const change = press("ex-pic-btn", "Change pictures", () => { edit.changing = true; edit.note = edit.error = ""; draw(id); });
      change.disabled = edit.busy;
      actions.append(change);
    } else {
      const slots = node("div", "ex-slots");
      slots.append(slotOf(id, "finish", "hard position"), slotOf(id, "start", "optional"));
      parts.push(slots);
      if (has(id)) {
        if (!bundled(id)) actions.append(press("ex-pic-btn", "Remove", () => takeAway(id)));
        actions.append(press("ex-pic-btn", "Cancel", () => { edit.changing = false; edit.error = ""; draw(id); }));
        for (const b of actions.children) b.disabled = edit.busy;
      }
    }
    const status = node("p", "ex-pic-note"); status.setAttribute("role", "status");
    if (edit.busy) status.textContent = "Saving…";
    else if (edit.removed) status.append("Pictures removed. ", press("ex-pic-undo", "Undo", () => putBack(id)));
    else if (edit.start) status.textContent = "Add the finish picture to save both.";
    else status.textContent = edit.note;
    const failed = node("p", "ex-pic-note ex-pic-error", edit.error); failed.setAttribute("role", "alert");
    box.replaceChildren(...parts, actions, status, failed);
  }

  function draw(id) {
    for (const box of document.querySelectorAll(".ex-pics")) {
      if (box.dataset.id !== id) continue;
      const focused = box.contains(document.activeElement);
      fill(box, id);
      if (focused) box.querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
    }
  }

  // An exercise's pictures, or empty slots to add them. Nothing until the index has loaded: empty slots would then
  // invite someone to replace pictures they already have.
  function editor(id, title) {
    if (!id || !loaded) return null;
    const box = node("div", "ex-pics");
    box.dataset.id = id; box.dataset.title = title;
    fill(box, id);
    return box;
  }

  return Object.freeze({ load, has, bundled, usage, url, loop, loopOf, figureBox, prepare, download, save, remove, editor,
    ready: () => loaded, onChange: (tell) => { listeners.push(tell); } });
})();

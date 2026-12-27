/* The app's own exercise pictures (#192): which exercises have them, the start-to-finish loop, and the
 * browser-side resizing for the upload page. All requests go through trainingUrl. */
const ExercisePictures = (() => {
  const FULL = 720, CARD = 320, PROBE = 180, SOURCE_MAX = 2160, QUALITY = 0.85;
  const DIFFERENCE = 24, MARGIN = 0.04;
  let pictures = {}, used = {};

  // Never throws: without an answer the pages keep what they had, or look as they did before pictures.
  async function load() {
    try {
      const response = await fetch(trainingUrl("/exercise-pictures"), { cache: "no-store" });
      if (!response.ok) return;
      const body = await response.json();
      pictures = body.pictures || {}; used = body.usage || {};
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
      if (!response.ok) throw new Error("The pictures could not be copied first, so nothing was removed.");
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
  }
  async function remove(id) {
    await send(id, "DELETE");
    delete pictures[id];
    await load();   // a shipped picture comes back once the upload over it is gone
  }

  return Object.freeze({ load, has, bundled, usage, url, loop, loopOf, figureBox, prepare, download, save, remove });
})();

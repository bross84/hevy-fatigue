/* Muscle-group icons for exercise cards (#192). A small body figure drawn here, with the primary muscle
 * highlighted; back muscles show the figure from behind. The drawing belongs to the app, so it needs no
 * image source and works for every exercise with a muscle group. Pure markup: no page, storage or network. */
const MuscleIcon = (() => {
  const VIEWBOX = "0 0 60 96";
  const SHARED = {
    head: '<circle cx="30" cy="8" r="6"/>', neck: '<rect x="27" y="13" width="6" height="5" rx="1.5"/>',
    deltL: '<circle cx="18.5" cy="23" r="5"/>', deltR: '<circle cx="41.5" cy="23" r="5"/>',
    armL: '<rect x="12" y="25" width="6" height="15" rx="3"/>', armR: '<rect x="42" y="25" width="6" height="15" rx="3"/>',
    foreL: '<rect x="10" y="41" width="6" height="14" rx="3"/>', foreR: '<rect x="44" y="41" width="6" height="14" rx="3"/>',
    thighL: '<rect x="21" y="55" width="8.5" height="20" rx="4"/>', thighR: '<rect x="30.5" y="55" width="8.5" height="20" rx="4"/>',
    shinL: '<rect x="22" y="77" width="7" height="17" rx="3"/>', shinR: '<rect x="31" y="77" width="7" height="17" rx="3"/>',
  };
  // The front shows chest and abs; the back shows one torso with the glutes below it, so the two read differently.
  const FRONT = Object.assign({}, SHARED, {
    chestL: '<rect x="20" y="19" width="9.5" height="12" rx="3"/>', chestR: '<rect x="30.5" y="19" width="9.5" height="12" rx="3"/>',
    abs: '<rect x="22" y="32" width="16" height="15" rx="3"/>', pelvis: '<rect x="21" y="48" width="18" height="7" rx="3"/>',
    addL: '<rect x="25.5" y="56" width="4" height="14" rx="2"/>', addR: '<rect x="30.5" y="56" width="4" height="14" rx="2"/>',
    abdL: '<rect x="19.5" y="49" width="4" height="14" rx="2"/>', abdR: '<rect x="36.5" y="49" width="4" height="14" rx="2"/>',
  });
  const BACK = Object.assign({}, SHARED, {
    torso: '<rect x="20" y="19" width="20" height="29" rx="4"/>',
    gluteL: '<rect x="21" y="48" width="8.5" height="10" rx="4"/>', gluteR: '<rect x="30.5" y="48" width="8.5" height="10" rx="4"/>',
    traps: '<path d="M24 16 L36 16 L42 21 L30 28 L18 21 Z"/>', upper: '<rect x="21.5" y="24" width="17" height="10" rx="3"/>',
    latL: '<path d="M20 25 L27 31 L27 45 L22 42 Z"/>', latR: '<path d="M40 25 L33 31 L33 45 L38 42 Z"/>',
    lower: '<rect x="25" y="38" width="10" height="9" rx="2.5"/>',
    tricL: '<rect x="12" y="26" width="3.5" height="13" rx="1.75"/>', tricR: '<rect x="44.5" y="26" width="3.5" height="13" rx="1.75"/>',
  });
  const FRONT_BODY = ["head", "neck", "deltL", "deltR", "chestL", "chestR", "abs", "armL", "armR", "foreL", "foreR",
    "pelvis", "thighL", "thighR", "shinL", "shinR"];
  const BACK_BODY = ["head", "neck", "deltL", "deltR", "torso", "armL", "armR", "foreL", "foreR",
    "gluteL", "gluteR", "thighL", "thighR", "shinL", "shinR"];
  // Hevy's muscle-group names, also used by exercises made here.
  const MUSCLES = Object.freeze({
    chest: ["front", ["chestL", "chestR"]], shoulders: ["front", ["deltL", "deltR"]], biceps: ["front", ["armL", "armR"]],
    forearms: ["front", ["foreL", "foreR"]], abdominals: ["front", ["abs"]], quadriceps: ["front", ["thighL", "thighR"]],
    adductors: ["front", ["addL", "addR"]], abductors: ["front", ["abdL", "abdR"]], neck: ["front", ["neck"]],
    triceps: ["back", ["tricL", "tricR"]], lats: ["back", ["latL", "latR"]], upper_back: ["back", ["upper"]],
    traps: ["back", ["traps"]], lower_back: ["back", ["lower"]], glutes: ["back", ["gluteL", "gluteR"]],
    hamstrings: ["back", ["thighL", "thighR"]], calves: ["back", ["shinL", "shinR"]],
    full_body: ["front", FRONT_BODY.filter((k) => k !== "head")],
  });
  const HEART = '<path d="M30 44 C22 37 17 32 17 27 C17 23 20 20 23.5 20 C26.5 20 28.5 22 30 24 C31.5 22 33.5 20 '
    + '36.5 20 C40 20 43 23 43 27 C43 32 38 37 30 44Z"/>';

  const key = (muscle) => String(muscle || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  const group = (cls, parts, shapes) => parts.map((p) => '<g class="' + cls + '">' + shapes[p] + "</g>").join("");

  // SVG markup for a muscle group. An unknown or missing group gets the plain figure; cardio gets a heart.
  function svg(muscle) {
    const k = key(muscle), m = MUSCLES[k];
    const back = m && m[0] === "back", shapes = back ? BACK : FRONT;
    let body = group("mi-body", back ? BACK_BODY : FRONT_BODY, shapes);
    if (m) body += group("mi-hi", m[1], shapes);
    else if (k === "cardio") body += '<g class="mi-hi">' + HEART + "</g>";
    return '<svg class="mi" viewBox="' + VIEWBOX + '" aria-hidden="true" focusable="false" data-view="'
      + (back ? "back" : "front") + '">' + body + "</svg>";
  }

  return Object.freeze({ MUSCLES, svg, key });
})();

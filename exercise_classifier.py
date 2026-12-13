from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from database import ExerciseMapping

# ---------------------------------------------------------------------------
# Explicit pre-seeded mappings
# Handles edge cases where keyword rules would misclassify
# Format: { exercise_title_lowercase: (quad, posterior, push, pull, is_conditioning) }
# Arms isolation work is listed in ARMS_EXPLICIT below.
# ---------------------------------------------------------------------------
EXPLICIT_MAPPINGS = {
    # Quad dominant — squat patterns
    "leg press":                    (1.0, 0.0, 0.0, 0.0, False),
    "hack squat":                   (1.0, 0.0, 0.0, 0.0, False),
    "leg extension":                (1.0, 0.0, 0.0, 0.0, False),
    "sissy squat":                  (1.0, 0.0, 0.0, 0.0, False),
    "safety bar squat":             (1.0, 0.0, 0.0, 0.0, False),
    "ssb squat":                    (1.0, 0.0, 0.0, 0.0, False),
    "box squat":                    (1.0, 0.0, 0.0, 0.0, False),  # auto default — user should review
    "front squat":                  (1.0, 0.0, 0.0, 0.0, False),
    "goblet squat":                 (1.0, 0.0, 0.0, 0.0, False),
    "bulgarian split squat":        (1.0, 0.0, 0.0, 0.0, False),
    "step up":                      (1.0, 0.0, 0.0, 0.0, False),

    # Posterior chain — hip hinge patterns
    "leg curl":                     (0.0, 1.0, 0.0, 0.0, False),
    "lying leg curl":               (0.0, 1.0, 0.0, 0.0, False),
    "seated leg curl":              (0.0, 1.0, 0.0, 0.0, False),
    "nordic curl":                  (0.0, 1.0, 0.0, 0.0, False),
    "pull through":                 (0.0, 1.0, 0.0, 0.0, False),
    "hip extension":                (0.0, 1.0, 0.0, 0.0, False),
    "back extension":               (0.0, 1.0, 0.0, 0.0, False),
    "reverse hyperextension":       (0.0, 1.0, 0.0, 0.0, False),
    "reverse hyper":                (0.0, 1.0, 0.0, 0.0, False),
    "glute bridge":                 (0.0, 1.0, 0.0, 0.0, False),
    "hip thrust":                   (0.0, 1.0, 0.0, 0.0, False),
    "kettlebell swing":             (0.0, 1.0, 0.0, 0.0, False),
    "kb swing":                     (0.0, 1.0, 0.0, 0.0, False),
    "good morning":                 (0.0, 1.0, 0.0, 0.0, False),
    "safety bar good morning":      (0.0, 1.0, 0.0, 0.0, False),
    "romanian deadlift":            (0.0, 1.0, 0.0, 0.0, False),
    "rdl":                          (0.0, 1.0, 0.0, 0.0, False),
    "stiff leg deadlift":           (0.0, 1.0, 0.0, 0.0, False),
    "straight leg deadlift":        (0.0, 1.0, 0.0, 0.0, False),
    "suitcase deadlift":            (0.0, 1.0, 0.0, 0.0, False),
    "trap bar deadlift":            (0.2, 0.8, 0.0, 0.0, False),
    "conventional deadlift":        (0.2, 0.8, 0.0, 0.0, False),
    "sumo deadlift":                (0.3, 0.7, 0.0, 0.0, False),
    "mid shin rack pull":           (0.1, 0.9, 0.0, 0.0, False),
    "rack pull":                    (0.1, 0.9, 0.0, 0.0, False),

    # Upper push
    "jm press":                     (0.0, 0.0, 1.0, 0.0, False),
    "floor press":                  (0.0, 0.0, 1.0, 0.0, False),
    "board press":                  (0.0, 0.0, 1.0, 0.0, False),
    "close grip bench press":       (0.0, 0.0, 1.0, 0.0, False),
    "pin press":                    (0.0, 0.0, 1.0, 0.0, False),
    "push up":                      (0.0, 0.0, 1.0, 0.0, False),
    "dip":                          (0.0, 0.0, 1.0, 0.0, False),

    # Upper pull
    "pull up":                      (0.0, 0.0, 0.0, 1.0, False),
    "pullup":                       (0.0, 0.0, 0.0, 1.0, False),
    "chin up":                      (0.0, 0.0, 0.0, 1.0, False),
    "chinup":                       (0.0, 0.0, 0.0, 1.0, False),
    "lat pulldown":                 (0.0, 0.0, 0.0, 1.0, False),
    "face pull":                    (0.0, 0.0, 0.0, 1.0, False),
    "rear delt fly":                (0.0, 0.0, 0.0, 1.0, False),
    "rear delt raise":              (0.0, 0.0, 0.0, 1.0, False),
    "t-bar row":                    (0.0, 0.0, 0.0, 1.0, False),

    # Full-body mixed patterns
    "burpee":                       (0.30, 0.30, 0.20, 0.20, False),
    "burpees":                      (0.30, 0.30, 0.20, 0.20, False),
    "thruster":                     (0.30, 0.30, 0.20, 0.20, False),
    "barbell thruster":             (0.30, 0.30, 0.20, 0.20, False),
    "dumbbell thruster":            (0.30, 0.30, 0.20, 0.20, False),
    "box jump":                     (0.30, 0.30, 0.20, 0.20, False),
    "box jumps":                    (0.30, 0.30, 0.20, 0.20, False),

    # Conditioning — excluded from pattern stress calculations
    "rowing machine":               (0.0, 0.0, 0.0, 0.0, True),
    "assault bike":                 (0.0, 0.0, 0.0, 0.0, True),
    "air bike":                     (0.0, 0.0, 0.0, 0.0, True),
    "ski erg":                      (0.0, 0.0, 0.0, 0.0, True),
    "treadmill":                    (0.0, 0.0, 0.0, 0.0, True),
    "double under":                 (0.0, 0.0, 0.0, 0.0, True),
    "jump rope":                    (0.0, 0.0, 0.0, 0.0, True),
}

# ---------------------------------------------------------------------------
# Arms (#253): biceps/triceps isolation work. Compound pressing and pulling
# (dips, close-grip bench, JM press, rows, chin-ups) stay in push/pull.
ARMS_EXPLICIT = {"tricep pushdown", "tricep extension", "skull crusher", "overhead tricep extension",
                 "bicep curl", "hammer curl", "preacher curl"}

# ---------------------------------------------------------------------------
# Keyword rules — applied when no explicit mapping exists
# More specific patterns checked before general ones
# ---------------------------------------------------------------------------
QUAD_KEYWORDS    = ["squat", "lunge", "bulgarian", "step-up", "step up", "leg press",
                    "hack", "sissy", "leg extension"]

POSTERIOR_KEYWORDS = ["deadlift", "rdl", "romanian", "good morning", "hip thrust",
                      "glute", "hamstring", "leg curl", "back extension", "hyperextension",
                      "reverse hyper", "pull through", "nordic", "swing", "suitcase",
                      "rack pull"]

PUSH_KEYWORDS    = ["bench", "overhead press", "ohp", "incline press", "decline press",
                    "shoulder press", "military press", "dip", "fly", "flye",
                    "chest press", "push up", "pushup", "floor press", "board press",
                    "pin press", "jm press"]

PULL_KEYWORDS    = ["row", "pulldown", "pull-down", "pullup", "pull-up", "chinup",
                    "chin-up", "lat ", "face pull", "rear delt",
                    "shrug", "t-bar", "cable pull"]

# Checked after quad/posterior (so leg, nordic and hamstring curls stay hip) and before
# push/pull; anything with "dip" stays push.
ARMS_KEYWORDS    = ["curl", "bicep", "tricep", "pushdown", "push down", "push-down",
                    "skull crusher", "skullcrusher"]

CONDITIONING_KEYWORDS = ["bike", "run", "ski", "row machine", "rowing machine", "treadmill",
                          "jump rope", "double under",
                          "metcon", "conditioning", "wod", "amrap", "emom"]

def _matches(title_lower, keywords):
    return any(kw in title_lower for kw in keywords)

def _result(quad=0.0, posterior=0.0, push=0.0, pull=0.0, arms=0.0, conditioning=False) -> dict:
    return {"pct_quad_dom": quad, "pct_posterior": posterior, "pct_upper_push": push,
            "pct_upper_pull": pull, "pct_arms": arms, "is_conditioning": conditioning, "source": "auto"}


def classify_exercise(title: str) -> dict:
    """
    Classify an exercise title into movement pattern percentages.

    Returns a dict with keys:
        pct_quad_dom, pct_posterior, pct_upper_push, pct_upper_pull, pct_arms,
        is_conditioning, source
    """
    t = title.lower().strip()

    # Check explicit mappings first
    if t in ARMS_EXPLICIT:
        return _result(arms=1.0)
    if t in EXPLICIT_MAPPINGS:
        q, po, pu, pl, cond = EXPLICIT_MAPPINGS[t]
        return _result(q, po, pu, pl, conditioning=cond)

    # Conditioning check before strength keywords
    if _matches(t, CONDITIONING_KEYWORDS):
        return _result(conditioning=True)

    # Leg curl / leg press — check before generic curl/press rules
    if "leg curl" in t:
        return _result(posterior=1.0)
    if "leg press" in t:
        return _result(quad=1.0)

    # Standard keyword matching
    if _matches(t, QUAD_KEYWORDS):
        return _result(quad=1.0)
    if _matches(t, POSTERIOR_KEYWORDS):
        return _result(posterior=1.0)
    if _matches(t, ARMS_KEYWORDS) and "dip" not in t:
        return _result(arms=1.0)
    if _matches(t, PUSH_KEYWORDS):
        return _result(push=1.0)
    if _matches(t, PULL_KEYWORDS):
        return _result(pull=1.0)

    # Nothing matched — unassigned, needs user review
    return _result()


def adopt_arms_group(db) -> int:
    """One-time move of unreviewed auto-classified arm isolation work into Arms (#253).

    Mappings reviewed by hand are never changed. Returns how many mappings moved."""
    moved = 0
    for m in db.query(ExerciseMapping).filter(ExerciseMapping.is_reviewed.is_(False),
                                              ExerciseMapping.is_conditioning.is_(False)).all():
        if (m.pct_arms or 0.0) > 0:
            continue
        if classify_exercise(m.exercise_title)["pct_arms"] == 1.0:
            m.pct_quad_dom = m.pct_posterior = m.pct_upper_push = m.pct_upper_pull = 0.0
            m.pct_arms = 1.0
            moved += 1
    return moved

# ---------------------------------------------------------------------------
# Ensure an exercise is in the mapping table — called during import
# ---------------------------------------------------------------------------
def ensure_exercise_mapped(title: str, db) -> None:
    """
    Check if an exercise already has a mapping. If not, auto-classify
    and insert it as unreviewed. Existing user-defined mappings are never overwritten.
    """
    exists = db.query(ExerciseMapping).filter(
        ExerciseMapping.exercise_title == title
    ).first()

    if exists:
        return  # Already mapped — don't overwrite

    classification = classify_exercise(title)
    stmt = sqlite_insert(ExerciseMapping).values(
        exercise_title=title,
        pct_quad_dom=classification["pct_quad_dom"],
        pct_posterior=classification["pct_posterior"],
        pct_upper_push=classification["pct_upper_push"],
        pct_upper_pull=classification["pct_upper_pull"],
        pct_arms=classification["pct_arms"],
        is_conditioning=classification["is_conditioning"],
        source=classification["source"],
        is_reviewed=False
    ).on_conflict_do_nothing()
    db.execute(stmt)

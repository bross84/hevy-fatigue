"""Body weight in volume and estimated max for bodyweight exercises (#392, #396).

Pull-ups, chin-ups and dips count by default (the title rule in `kind`). The athlete can add any other bodyweight
exercise or remove any of those in Settings; only the differences are stored, by exercise ID. A chosen exercise
counts full body weight, plus added weight or minus assistance.
Worked out when a page is read: nothing stored about a set changes. The dashboard's stress never uses body weight;
the training stress index does, by the rules in StressKinds (#394).
One rule for every workout (#401), the same one training stress uses: the 7-day average on the latest weigh-in
on or before the workout day, at most 15 days old. It is used automatically and nothing is asked. With no such
weigh-in the set keeps no body weight. A weigh-in dated after the workout is never used.
"""
import re

import database as host_database
import training_integration
from training.bodyweight_stress import MAX_AGE_DAYS
from training.strength_score import smooth_body_weight, weight_on

LB_PER_KG = 2.20462
ENABLED_SETTING = 'bodyweight_lifts_enabled'   # missing means on; '0' means off
_LIFT = re.compile(r'\b(?:pull|chin)[\s-]*ups?\b|\bdips?\b', re.I)
_NOT = re.compile(r'\b(?:bands?|banded|machine|scapular|muscle|bench|floor|burpees?)\b', re.I)
_ASSISTED = re.compile(r'\bassisted\b', re.I)


def kind(title):
    """'added' or 'assisted' for a lift that moves body weight, else None."""
    if not title or not _LIFT.search(title) or _NOT.search(title):
        return None
    return 'assisted' if _ASSISTED.search(title) else 'added'


class Loads:
    def __init__(self, measurements, enabled, picks=None):
        """measurements: raw weigh-ins; picks: {upper-case exercise ID: 'added', 'assisted' or 'off'}."""
        self.smoothed = smooth_body_weight(measurements)
        self.active = bool(enabled and measurements)
        self.picks = picks or {}
        self._states = {}

    def kind(self, title, exercise_id=None):
        """The athlete's pick for this exercise when there is one, else the title rule."""
        pick = self.picks.get(exercise_id.upper()) if exercise_id else None
        if pick is None:
            return kind(title)
        return None if pick == 'off' else pick

    def applies(self, title, exercise_id=None):
        return self.active and self.kind(title, exercise_id) is not None

    def state(self, day):
        if day not in self._states:
            kg = weight_on(self.smoothed, str(day), MAX_AGE_DAYS)
            self._states[day] = ({'status': 'unavailable', 'weight_lbs': None} if kg is None
                                 else {'status': 'included', 'weight_lbs': kg * LB_PER_KG})
        return dict(self._states[day])

    def load(self, title, weight_lbs, day, exercise_id=None):
        """The weight a set counts as: the logged weight, or body weight plus or minus it; None when unknown."""
        if not self.applies(title, exercise_id):
            return weight_lbs
        state = self.state(day)
        if state['status'] != 'included':
            return None
        sign = -1 if self.kind(title, exercise_id) == 'assisted' else 1
        total = state['weight_lbs'] + sign * (weight_lbs or 0)
        return total if total > 0 else None


class StressKinds:
    """Which training-stress rule an exercise follows (#394)."""
    def __init__(self, loads, titles):
        self.loads, self.titles = loads, titles

    def kind(self, title, exercise_id=None):
        chosen = self.loads.kind(title, exercise_id)
        if chosen and self.loads.active:
            return chosen
        known = exercise_id and exercise_id.upper() in self.titles
        return 'partial' if chosen or known or kind(title) else None


def stress_kinds(db):
    return StressKinds(current(db), training_integration.bodyweight_titles())


def enabled(db):
    row = db.query(host_database.AppSetting).filter(host_database.AppSetting.key == ENABLED_SETTING).first()
    return row is None or row.value != '0'


def current(db):
    """Today's weigh-ins and switch. Build once per request."""
    return Loads(training_integration.weigh_ins(), enabled(db), _picks(db))


def _picks(db):
    return {row.exercise_id: row.counts for row in db.query(host_database.BodyweightExercise).all()}


def _logged(db):
    """{upper-case exercise ID: (ID, latest logged title)} for every exercise with a set."""
    log = host_database.WorkoutLog
    rows = (db.query(log.exercise_id, log.exercise_title)
            .filter(log.exercise_id.isnot(None))
            .order_by(log.date, log.id).all())
    return {row.exercise_id.upper(): (row.exercise_id, row.exercise_title) for row in rows if row.exercise_id}


def _title_order(item):
    return item['title'].casefold()


def exercises(db):
    """Every bodyweight exercise in the library, plus logged ones that count but have left it (so they can be removed)."""
    picks, logged = _picks(db), _logged(db)
    book = Loads([], False, picks)
    items = [{'id': e['id'], 'title': e['title'], 'on': book.kind(e['title'], e['id']) is not None,
              'logged': e['id'].upper() in logged} for e in training_integration.bodyweight_exercises()]
    listed = {item['id'].upper() for item in items}
    for key, (exercise_id, title) in logged.items():
        if key not in listed and title and book.kind(title, key) is not None:
            items.append({'id': exercise_id, 'title': title, 'on': True, 'logged': True})
    return sorted(items, key=_title_order)


def choose(db, exercise_id, on):
    """Turn one exercise on or off. Only a difference from the title rule is stored. LookupError if not listed."""
    key = exercise_id.upper()
    item = next((i for i in exercises(db) if i['id'].upper() == key), None)
    if item is None:
        raise LookupError('No bodyweight exercise with that ID.')
    default = kind(item['title'])
    counts = None
    if on and default is None:
        entry = next((e for e in training_integration.bodyweight_exercises() if e['id'].upper() == key), None)
        assisted = bool(entry and entry['assisted']) or bool(_ASSISTED.search(item['title']))
        counts = 'assisted' if assisted else 'added'
    elif not on and default is not None:
        counts = 'off'
    row = db.get(host_database.BodyweightExercise, key)
    if counts is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(host_database.BodyweightExercise(exercise_id=key, counts=counts))
    else:
        row.counts = counts
    db.commit()
    return {**item, 'on': on}

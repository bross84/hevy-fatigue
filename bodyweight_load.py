"""Body weight in volume and estimated max for bodyweight exercises (#392, #396).

Pull-ups, chin-ups and dips count by default (the title rule in `kind`). The athlete can add any other bodyweight
exercise or remove any of those in Settings; only the differences are stored, by exercise ID. A chosen exercise
counts full body weight, plus added weight or minus assistance.
Worked out when a page is read: nothing stored about a set changes. The dashboard's stress never uses body weight;
the training stress index does, by the rules in StressKinds (#394).
Which weigh-in counts for a workout, in order:
1. one dated the workout day (the 7-day average), automatically;
2. for workouts before the `bodyweight_sets_start` day, the 7-day average at most 60 days old;
3. a saved Yes or No for that workout;
4. otherwise, if there is a weigh-in from the last 60 days, the athlete is asked.
A weigh-in dated after the workout is never used.
"""
import re
from datetime import date, datetime

import database as host_database
import session_scoring
import training_integration
from training.strength_score import smooth_body_weight

MAX_AGE_DAYS = 60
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


def _state(status, weight_lbs=None, days_old=None, answered=False):
    return {'status': status, 'weight_lbs': weight_lbs, 'days_old': days_old, 'answered': answered}


class Loads:
    def __init__(self, measurements, answers, enabled, start, picks=None):
        """measurements: raw weigh-ins; answers: {workout_id: saved choice}; start: the day asking begins;
        picks: {upper-case exercise ID: 'added', 'assisted' or 'off'}."""
        self.raw = sorted((date.fromisoformat(m['date'][:10]), m['weight_kg']) for m in measurements)
        self.smoothed = [(date.fromisoformat(row['date']), row['weight_kg'])
                         for row in smooth_body_weight([{'date': str(d), 'weight_kg': kg} for d, kg in self.raw])]
        self.answers = answers
        self.start = start
        self.active = bool(enabled and self.raw)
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

    def state(self, day, workout_id):
        key = (day, workout_id)
        if key not in self._states:
            self._states[key] = self._work_out(day, workout_id)
        return dict(self._states[key])

    def _work_out(self, day, workout_id):
        earlier = [(d, kg) for d, kg in self.smoothed if d <= day]
        if earlier and earlier[-1][0] == day:
            return _state('included', earlier[-1][1] * LB_PER_KG, 0)
        if self.start is None or day < self.start:
            if earlier and (day - earlier[-1][0]).days <= MAX_AGE_DAYS:
                return _state('included', earlier[-1][1] * LB_PER_KG, (day - earlier[-1][0]).days)
            return _state('unavailable')
        choice = self.answers.get(workout_id)
        if choice is not None:
            return _state('included' if choice.use else 'declined', choice.weight_lbs,
                          (day - choice.weighed_on).days, True)
        before = [(d, kg) for d, kg in self.raw if d < day]
        if before and (day - before[-1][0]).days <= MAX_AGE_DAYS:
            # Rounded as shown, so "Yes" uses exactly the number in the question.
            return _state('ask', round(before[-1][1] * LB_PER_KG, 1), (day - before[-1][0]).days)
        return _state('unavailable')

    def load(self, title, weight_lbs, day, workout_id, exercise_id=None):
        """The weight a set counts as: the logged weight, or body weight plus or minus it; None when unknown."""
        if not self.applies(title, exercise_id):
            return weight_lbs
        state = self.state(day, workout_id)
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
    """Today's weigh-ins, answers and switch. Build once per request."""
    answers = {row.workout_id: row for row in db.query(host_database.BodyweightChoice).all()}
    start = session_scoring.start_date(db, host_database, session_scoring.BODYWEIGHT_START_SETTING)
    return Loads(training_integration.weigh_ins(), answers, enabled(db), start, _picks(db))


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
    book = Loads([], {}, False, None, picks)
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


def answer(db, workout_id, use):
    """Save Yes or No for one workout, with the weight and date the server is offering. Returns the new state."""
    session = (db.query(host_database.WorkoutSession)
               .filter(host_database.WorkoutSession.hevy_workout_id == workout_id).first())
    loads = current(db)
    state = loads.state(session.workout_date, workout_id) if session is not None and loads.active else None
    if state is None or not (state['status'] == 'ask' or state['answered']):
        raise ValueError('There is no body weight to answer about for this workout.')
    row = loads.answers.get(workout_id)
    if row is None:
        weighed_on = max(d for d, _ in loads.raw if d < session.workout_date)
        row = host_database.BodyweightChoice(workout_id=workout_id, weight_lbs=state['weight_lbs'], weighed_on=weighed_on)
        db.add(row)
    row.use = use
    row.answered_at = datetime.utcnow()
    db.commit()
    return current(db).state(session.workout_date, workout_id)

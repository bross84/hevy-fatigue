"""Body weight in volume and estimated max for pull-ups, chin-ups and dips (#392).

Worked out when a page is read: nothing stored about a set changes, and stress never uses body weight.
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
    def __init__(self, measurements, answers, enabled, start):
        """measurements: raw weigh-ins; answers: {workout_id: saved choice}; start: the day asking begins."""
        self.raw = sorted((date.fromisoformat(m['date'][:10]), m['weight_kg']) for m in measurements)
        self.smoothed = [(date.fromisoformat(row['date']), row['weight_kg'])
                         for row in smooth_body_weight([{'date': str(d), 'weight_kg': kg} for d, kg in self.raw])]
        self.answers = answers
        self.start = start
        self.active = bool(enabled and self.raw)
        self._states = {}

    def applies(self, title):
        return self.active and kind(title) is not None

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

    def load(self, title, weight_lbs, day, workout_id):
        """The weight a set counts as: the logged weight, or body weight plus or minus it; None when unknown."""
        if not self.applies(title):
            return weight_lbs
        state = self.state(day, workout_id)
        if state['status'] != 'included':
            return None
        sign = -1 if kind(title) == 'assisted' else 1
        total = state['weight_lbs'] + sign * (weight_lbs or 0)
        return total if total > 0 else None


def enabled(db):
    row = db.query(host_database.AppSetting).filter(host_database.AppSetting.key == ENABLED_SETTING).first()
    return row is None or row.value != '0'


def current(db):
    """Today's weigh-ins, answers and switch. Build once per request."""
    answers = {row.workout_id: row for row in db.query(host_database.BodyweightChoice).all()}
    start = session_scoring.start_date(db, host_database, session_scoring.BODYWEIGHT_START_SETTING)
    return Loads(training_integration.weigh_ins(), answers, enabled(db), start)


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

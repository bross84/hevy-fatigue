"""A stand-in for the dashboard's Hevy-only history (host_history.py), shared by route tests (ADR 0003, Phase 3).
History and Recent now read this server's own data, so tests feed `history` / `items` here instead of mocking Hevy."""
import copy


class FakeHost:
    def __init__(self, workouts=()):
        self.items = list(workouts)
        self.history = []
        self.asked = []
        self.kind = None

    def workouts(self, limit):
        return sorted(copy.deepcopy(self.items), key=lambda w: w['start_time'], reverse=True)[:limit]

    def exercise_history(self, ids):
        self.asked.append(list(ids))
        return copy.deepcopy(self.history)

    def bodyweight_kind(self, ids, title):
        return self.kind


def register(test, host=None):
    """Register a fake host for one test and unregister it afterwards."""
    from training import host_reader
    host = host or FakeHost()
    host_reader.register(host)
    test.addCleanup(host_reader.register, None)
    return host

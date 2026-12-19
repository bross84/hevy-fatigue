"""Program setup (#316): real temporary SQLite, no Hevy calls."""
import os
import shutil
import tempfile
import unittest

os.environ.setdefault('RACKBOOK_DB_PATH', os.path.join(tempfile.mkdtemp(), 'import.db'))
from fastapi.testclient import TestClient
from rackbook import main
from rackbook import program_setup


def plan(cycle, micro, days=('a', 'b')):
    return {'name': f'KBR{cycle}.{micro}', 'program_name': 'KBR', 'cycle': cycle, 'week': micro,
            'weeks': [{'name': 'Week', 'sessions': [{'id': d, 'name': d, 'exercises': []} for d in days]}]}


def conjugate(anchor=None, loop_length=3):
    """Squat and bench take turns on ME and RE; both DE every microcycle."""
    loop = []
    for i in range(loop_length):
        heavy, repeat = ('squat', 'bench') if i % 2 == 0 else ('bench', 'squat')
        loop.append({'ME': {heavy: [1]}, 'DE': {'squat': [3], 'bench': [3]}, 'RE': {repeat: [2]}})
    body = {'style': 'conjugate', 'day_count': 4, 'rows': ['ME', 'DE', 'RE'], 'loop': loop,
            'lifts': [{'exercise_template_id': 'squat', 'title': 'Squat (Barbell)'},
                      {'exercise_template_id': 'bench', 'title': 'Bench Press (Barbell)'}]}
    if anchor:
        body['anchor'] = anchor
    return body


class ProgramSetupCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.environ['RACKBOOK_DB_PATH'] = os.path.join(self.tmp, 'test.db')
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def save_plan(self, cycle, micro, done=()):
        saved = self.client.post('/api/mesocycles', json=plan(cycle, micro)).json()
        for session_id in done:
            self.assertEqual(200, self.client.post(
                f"/api/mesocycles/{saved['id']}/sessions/{session_id}/complete").status_code)
        return saved

    def put(self, body):
        return self.client.put('/api/program-setup', json=body)

    def test_nothing_saved_reads_as_empty(self):
        data = self.client.get('/api/program-setup').json()
        self.assertIsNone(data['setup'])
        self.assertEqual({'latest': None, 'next': {'cycle': 1, 'micro': 1}, 'ask': False}, data['position'])

    def test_new_athlete_saves_without_an_answer_and_starts_at_the_first_microcycle(self):
        response = self.put(conjugate())
        self.assertEqual(200, response.status_code, response.text)
        data = response.json()
        self.assertEqual({'cycle': 1, 'micro': 1, 'grid': 1, 'day': None}, data['setup']['anchor'])
        self.assertEqual({'cycle': 1, 'micro': 1, 'grid': 1}, data['position']['next'])
        self.assertTrue(data['saved_at'])

    def test_first_save_mid_program_must_say_where_you_are(self):
        self.save_plan(1, 6)
        response = self.put(conjugate())
        self.assertEqual(422, response.status_code)
        self.assertIn('latest microcycle', response.json()['detail'])
        response = self.put(conjugate({'cycle': 1, 'micro': 6, 'grid': 2}))
        self.assertEqual(200, response.status_code, response.text)
        where = response.json()['position']
        self.assertEqual(dict(cycle=1, micro=6, name='KBR1.6', finished=False, next_day=1, grid=2, day=1), where['latest'])
        self.assertEqual({'cycle': 1, 'micro': 7, 'grid': 3}, where['next'])
        self.assertFalse(where['ask'])

    def test_the_day_you_say_moves_on_as_you_log(self):
        saved = self.client.post('/api/mesocycles', json=plan(1, 6, days=('a', 'b', 'c', 'd'))).json()
        where = self.put(conjugate({'cycle': 1, 'micro': 6, 'grid': 2, 'day': 3})).json()['position']
        self.assertEqual(3, where['latest']['day'], 'days 1 and 2 were trained but not logged here')
        for session_id in ('a', 'b', 'c'):
            self.client.post(f"/api/mesocycles/{saved['id']}/sessions/{session_id}/complete")
        where = self.client.get('/api/program-setup').json()['position']
        self.assertEqual((4, 4), (where['latest']['next_day'], where['latest']['day']))
        self.client.post(f"/api/mesocycles/{saved['id']}/sessions/d/complete")
        where = self.client.get('/api/program-setup').json()['position']
        self.assertEqual((True, None), (where['latest']['finished'], where['latest']['day']))

    def test_the_loop_counts_forward_and_wraps(self):
        setup = conjugate({'cycle': 1, 'micro': 6, 'grid': 2})
        setup = program_setup.SetupInput.model_validate(setup).model_dump()
        self.assertEqual([2, 3, 1, 2], [program_setup.grid_for(setup, 1, m) for m in (6, 7, 8, 9)])
        self.assertEqual(1, program_setup.grid_for(setup, 1, 5), 'earlier microcycles count back')
        # A new cycle restarts the loop at the first microcycle until the athlete says otherwise.
        self.assertEqual([1, 2, 3, 1], [program_setup.grid_for(setup, 2, m) for m in (1, 2, 3, 4)])

    def test_a_new_cycle_asks_again_and_the_answer_keeps_the_grid(self):
        self.put(conjugate())
        self.save_plan(1, 1)
        self.assertFalse(self.client.get('/api/program-setup').json()['position']['ask'])
        self.save_plan(2, 1)
        where = self.client.get('/api/program-setup').json()['position']
        self.assertTrue(where['ask'])
        self.assertEqual(1, where['latest']['grid'])
        response = self.client.put('/api/program-setup/anchor', json={'cycle': 2, 'micro': 1, 'grid': 3})
        self.assertEqual(200, response.status_code, response.text)
        data = response.json()
        self.assertFalse(data['position']['ask'])
        self.assertEqual(3, data['position']['latest']['grid'])
        self.assertEqual(conjugate()['loop'][0], data['setup']['loop'][0])

    def test_answer_needs_a_setup_and_a_grid_in_the_loop(self):
        self.assertEqual(404, self.client.put('/api/program-setup/anchor',
                                              json={'cycle': 1, 'micro': 1, 'grid': 1}).status_code)
        self.put(conjugate())
        self.assertEqual(422, self.client.put('/api/program-setup/anchor',
                                              json={'cycle': 1, 'micro': 1, 'grid': 4}).status_code)

    def test_invalid_setups_are_refused(self):
        cases = {
            'day outside the microcycle': lambda b: b['loop'][0]['ME'].update(squat=[5]),
            'unknown row': lambda b: b['loop'][0].update(XX={'squat': [1]}),
            'unknown movement': lambda b: b['loop'][0]['ME'].update(deadlift=[1]),
            'duplicate movement': lambda b: b['lifts'].append(dict(b['lifts'][0])),
            'duplicate row': lambda b: b.update(rows=['ME', 'me', 'RE']),
            'empty row name': lambda b: b.update(rows=['ME', ' ', 'RE']),
            'nothing ticked': lambda b: b.update(loop=[{'ME': {}, 'DE': {}, 'RE': {}}]),
            'anchor past the loop': lambda b: b.update(anchor={'cycle': 1, 'micro': 1, 'grid': 9}),
            'day past the microcycle': lambda b: b.update(anchor={'cycle': 1, 'micro': 1, 'grid': 1, 'day': 5}),
            'unknown style': lambda b: b.update(style='wave'),
            'one day': lambda b: b.update(day_count=1),
        }
        for name, change in cases.items():
            with self.subTest(name):
                body = conjugate()
                change(body)
                self.assertEqual(422, self.put(body).status_code)
        self.assertIsNone(self.client.get('/api/program-setup').json()['setup'])

    def test_a_rotation_can_name_many_movements_but_ten_in_one_microcycle(self):
        lifts = [{'exercise_template_id': f'v{i}', 'title': f'Variation {i}'} for i in range(40)]
        loop = [{'ME': {f'v{m * 10 + i}': [1 + i % 4] for i in range(10)}} for m in range(4)]
        body = {'style': 'conjugate', 'day_count': 4, 'rows': ['ME'], 'lifts': lifts, 'loop': loop}
        self.assertEqual(200, self.put(body).status_code)
        self.assertEqual(422, self.put(dict(body, lifts=lifts + [{'exercise_template_id': 'v40', 'title': 'One more'}])).status_code)
        crowded = [{'ME': dict(loop[0]['ME'], v10=[3])}] + loop[1:]
        response = self.put(dict(body, loop=crowded))
        self.assertEqual(422, response.status_code)
        self.assertIn('Up to 10 movements in one microcycle', response.text)

    def test_saving_cleans_the_grid(self):
        body = conjugate()
        body['rows'] = ['  ME ', 'DE', 'RE']
        body['loop'][0]['ME']['squat'] = [3, 1, 1]
        body['loop'][0]['RE']['bench'] = []
        saved = self.put(body).json()['setup']
        self.assertEqual('ME', saved['rows'][0])
        self.assertEqual([1, 3], saved['loop'][0]['ME']['squat'])
        self.assertNotIn('bench', saved['loop'][0]['RE'])

    def test_switching_style_replaces_everything(self):
        self.put(conjugate())
        linear = {'style': 'linear', 'day_count': 3, 'rows': ['Lifts'],
                  'lifts': [{'exercise_template_id': 'dl', 'title': 'Deadlift'}], 'loop': [{'Lifts': {'dl': [2]}}]}
        saved = self.put(linear).json()['setup']
        self.assertEqual('linear', saved['style'])
        self.assertEqual(['Lifts'], saved['rows'])
        self.assertEqual([{'Lifts': {'dl': [2]}}], saved['loop'])

    def test_coach_facts_describe_the_latest_and_next_microcycle(self):
        import sqlite3
        self.save_plan(1, 3, done=('a', 'b'))
        self.put(conjugate({'cycle': 1, 'micro': 3, 'grid': 3}))
        with sqlite3.connect(os.environ['RACKBOOK_DB_PATH']) as conn:
            conn.row_factory = sqlite3.Row
            facts = program_setup.facts(conn)
        self.assertEqual('Conjugate', facts['style_name'])
        latest, nxt = facts['microcycles']
        self.assertEqual(('latest', 1, 3, 'KBR1.3', 'finished', 3), (latest['role'], latest['cycle'], latest['micro'],
                                                                     latest['plan_name'], latest['state'], latest['grid']))
        self.assertEqual([{'lift': 'Squat (Barbell)', 'work': [{'row': 'ME', 'days': [1]}, {'row': 'DE', 'days': [3]}]},
                          {'lift': 'Bench Press (Barbell)', 'work': [{'row': 'DE', 'days': [3]}, {'row': 'RE', 'days': [2]}]}],
                         latest['lineup'])
        self.assertEqual(('next', 1, 4, 1), (nxt['role'], nxt['cycle'], nxt['micro'], nxt['grid']))
        self.assertTrue(facts['loop_finished'], 'the last loop microcycle is finished')
        self.assertFalse(facts['anchor_pending'])

    def test_coach_facts_say_the_day_you_are_on(self):
        import sqlite3
        self.save_plan(1, 6)
        self.put(conjugate({'cycle': 1, 'micro': 6, 'grid': 2, 'day': 2}))
        with sqlite3.connect(os.environ['RACKBOOK_DB_PATH']) as conn:
            conn.row_factory = sqlite3.Row
            self.assertEqual('in progress, on day 2', program_setup.facts(conn)['microcycles'][0]['state'])

    def test_loop_is_not_finished_mid_loop_in_progress_or_for_a_one_microcycle_loop(self):
        import sqlite3
        self.save_plan(1, 3, done=('a',))
        self.put(conjugate({'cycle': 1, 'micro': 3, 'grid': 3}))
        with sqlite3.connect(os.environ['RACKBOOK_DB_PATH']) as conn:
            conn.row_factory = sqlite3.Row
            self.assertFalse(program_setup.facts(conn)['loop_finished'], 'in progress')
            self.put(conjugate({'cycle': 1, 'micro': 3, 'grid': 1}, loop_length=1))
            self.client.post(f"/api/mesocycles/{self.client.get('/api/mesocycles').json()[0]['id']}/sessions/b/complete")
            self.assertFalse(program_setup.facts(conn)['loop_finished'], 'a one-microcycle loop never asks')

    def test_coach_facts_are_none_without_a_setup_or_table(self):
        import sqlite3
        with sqlite3.connect(':memory:') as conn:
            conn.row_factory = sqlite3.Row
            self.assertIsNone(program_setup.facts(conn))
        self.assertIsNone(program_setup.coach_facts())


if __name__ == '__main__':
    unittest.main()

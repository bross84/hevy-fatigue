"""Describe your program, and the AI fills in the program setup (#323). Mocked provider only; nothing is saved."""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coaching_provider
import main
import program_setup_draft as draft
from database import Base
from training import storage as logger

ENDPOINT = dict(label='TestAI', url='https://provider.test/v1/chat/completions', saved_model='test/model')
CONJUGATE = {
    'style': 'conjugate', 'day_count': 4, 'rows': ['ME', 'DE', 'RE'],
    'microcycles': [
        {'days': {'1': {'ME': ['Squat, Safety Bar, Box']}, '2': {'ME': ['Floor Press'], 'RE': ['Pull Up']},
                  '3': {'DE': ['Box Squat', 'Deadlift (Barbell)']}, '4': {'DE': ['Bench Press (Barbell)'], 'RE': ['Pull Up']}}},
        {'days': {'1': {'ME': ['Deficit Deadlift']}, '2': {'ME': ['2-Board Press'], 'RE': ['pull up']},
                  '3': {'DE': ['Box Squat', 'Deadlift (Barbell)']}, '4': {'DE': ['Bench Press (Barbell)'], 'RE': ['Pull Up']}}},
    ]}


class ParseTests(TestCase):
    def test_a_rotation_is_read_day_by_day_into_the_setup_shape(self):
        result = draft.parse(json.dumps(CONJUGATE))
        self.assertEqual(('conjugate', 4, ['ME', 'DE', 'RE'], False),
                         (result['style'], result['day_count'], result['rows'], result['trimmed']))
        self.assertEqual(2, len(result['loop']))
        self.assertEqual({'Squat, Safety Bar, Box': [1], 'Floor Press': [2]}, result['loop'][0]['ME'])
        self.assertEqual({'Pull Up': [2, 4]}, result['loop'][1]['RE'], 'one spelling per movement, days merged')
        self.assertEqual({'Box Squat': [3], 'Deadlift (Barbell)': [3], 'Bench Press (Barbell)': [4]}, result['loop'][1]['DE'])

    def test_a_code_fence_or_a_sentence_around_the_answer_is_allowed(self):
        reply = 'Here is your setup:\n```json\n' + json.dumps(CONJUGATE) + '\n```'
        self.assertEqual('conjugate', draft.parse(reply)['style'])

    def test_rows_of_its_own_make_the_setup_custom(self):
        value = dict(CONJUGATE, style='conjugate', rows=['Heavy singles', 'Speed'],
                     microcycles=[{'days': {'1': {'Heavy singles': ['Squat']}, '2': {'speed': ['Bench']}}}])
        result = draft.parse(json.dumps(value))
        self.assertEqual(('custom', ['Heavy singles', 'Speed']), (result['style'], result['rows']))
        self.assertEqual({'Heavy singles': {'Squat': [1]}, 'Speed': {'Bench': [2]}}, result['loop'][0])
        self.assertEqual(['ME', 'DE', 'RE'], draft.parse(json.dumps(dict(CONJUGATE, rows=['me', 'de', 're'])))['rows'])

    def test_what_does_not_fit_is_left_out_and_said(self):
        crowded = {str(d): {'ME': [f'Variation {d}-{i}' for i in range(4)]} for d in range(1, 5)}
        value = dict(CONJUGATE, microcycles=[{'days': dict(crowded, **{'9': {'ME': ['Day nine']}, '2': {'XX': ['Nope']}})}])
        result = draft.parse(json.dumps(value))
        self.assertTrue(result['trimmed'])
        names = {n for cells in result['loop'][0].values() for n in cells}
        self.assertEqual(10, len(names), 'day 2 went to an unknown row; days 1, 3 and 4 offer 12, capped at 10')
        many = dict(CONJUGATE, microcycles=[{'days': {'1': {'ME': [f'M{m}-{i}' for i in range(10)]}}} for m in range(5)])
        result = draft.parse(json.dumps(many))
        self.assertEqual(40, len({n for micro in result['loop'] for cells in micro.values() for n in cells}))
        self.assertTrue(result['trimmed'])
        self.assertTrue(draft.parse(json.dumps(dict(CONJUGATE, microcycles=CONJUGATE['microcycles'] * 13)))['trimmed'])

    def test_unreadable_answers_say_what_to_do(self):
        for reply, words in (('I cannot help with that.', 'didn’t answer'), ('{"style": "linear", "day_count": 9}', 'how many training days'),
                             ('{"style": "linear", "day_count": 3, "microcycles": []}', 'No movements'), ('{broken', 'didn’t answer')):
            with self.subTest(reply=reply), self.assertRaises(draft.DraftError) as caught:
                draft.parse(reply)
            self.assertIn(words, str(caught.exception))

    def test_the_request_carries_the_rules_the_library_and_the_description(self):
        sent = draft.messages('  Conjugate, 4 days.  ', ['Squat (Barbell)', 'Squat (Barbell)', '  ', 'Floor Press'])
        self.assertEqual(['system', 'user'], [m['role'] for m in sent])
        self.assertEqual('Conjugate, 4 days.', sent[1]['content'])
        self.assertIn('Squat (Barbell)\nFloor Press', sent[0]['content'])
        self.assertIn('never assume weeks', sent[0]['content'])
        self.assertIn('Up to 10 different movements in one microcycle and 40 in total', sent[0]['content'])


class ProviderTests(TestCase):
    def client(self, handler):
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_a_whole_reply_is_read_from_the_first_choice(self):
        seen = []
        def handler(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok": 1}'}}]})
        with self.client(handler) as c:
            self.assertEqual('{"ok": 1}', coaching_provider.complete(c, ENDPOINT, 'mock-only', 'test/model', [{'role': 'user', 'content': 'x'}], str))
        self.assertEqual(False, seen[0]['stream'])

    def test_refusals_and_unreadable_replies_raise(self):
        with self.client(lambda r: httpx.Response(401, json={'error': {'message': 'bad key'}})) as c:
            with self.assertRaises(coaching_provider.ProviderRequestError) as caught:
                coaching_provider.complete(c, ENDPOINT, 'k', 'm', [], lambda r: r.json()['error']['message'])
        self.assertEqual((401, 'TestAI rejected your API key. Check it in Settings → AI Settings. (TestAI said: "bad key")'),
                         (caught.exception.status, str(caught.exception)))
        with self.client(lambda r: httpx.Response(200, text='not json')) as c:
            with self.assertRaises(coaching_provider.ProviderRequestError):
                coaching_provider.complete(c, ENDPOINT, 'k', 'm', [], str)


class RouteTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(self.temp.name) / 'logging.db'))
        self.env.start()
        logger.init_db()
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        sessions = sessionmaker(bind=self.engine)
        def dependency():
            with sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        self.engine.dispose()
        self.env.stop()
        self.temp.cleanup()

    def post(self, reply=None, error=None, key='mock-only', endpoint=ENDPOINT, text='Conjugate, 4 days.'):
        def complete(client, endpoint_, api_key, model, messages, extract):
            self.sent = dict(model=model, messages=messages)
            if error:
                raise error
            return reply
        with patch.object(main, '_get_ai_api_key', return_value=key), patch.object(main, '_ai_endpoint', return_value=endpoint), \
                patch.object(coaching_provider, 'complete', side_effect=complete) as called:
            response = self.client.post('/api/ai/program-setup/draft', json=dict(text=text, titles=['Floor Press']))
        self.called = called.called
        return response

    def test_the_description_comes_back_as_a_setup_and_nothing_is_saved(self):
        response = self.post(json.dumps(CONJUGATE))
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('conjugate', response.json()['style'])
        self.assertEqual('test/model', self.sent['model'])
        self.assertIn('Floor Press', self.sent['messages'][0]['content'])
        with logger.get_db() as conn:
            program_setup_rows = conn.execute("SELECT name FROM sqlite_master WHERE name = 'program_setup'").fetchall()
            saved = conn.execute('SELECT COUNT(*) FROM program_setup').fetchone()[0] if program_setup_rows else 0
        self.assertEqual(0, saved)

    def test_settings_must_be_ready_and_failures_are_explained(self):
        self.assertEqual(422, self.post(key=None).status_code)
        self.assertFalse(self.called)
        self.assertIn('Choose a model', self.post(endpoint=dict(ENDPOINT, saved_model='')).json()['detail'])
        refused = self.post(error=coaching_provider.ProviderRequestError('TestAI error: no credit', 402))
        self.assertEqual((502, 'TestAI error: no credit'), (refused.status_code, refused.json()['detail']))
        unreadable = self.post('I am not sure.')
        self.assertEqual(422, unreadable.status_code)
        self.assertEqual(422, self.post(text='   ').status_code)
        self.assertEqual(422, self.post(text='x' * 4001).status_code)

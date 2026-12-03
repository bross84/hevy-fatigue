"""AI provider, address and model saved on the server; the key is never returned. No real API calls."""
from unittest import TestCase
from unittest.mock import patch, MagicMock

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import ai_provider
import main
from database import Base

KEY = 'sk-test-0000-5048'


class AISettingsTests(TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)

        def dependency():
            with sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        # The real key file is never touched: encryption is replaced with a reversible stand-in.
        self.patches = [patch.object(main, '_encrypt', lambda text: 'enc:' + text),
                        patch.object(main, '_decrypt', lambda text: text.removeprefix('enc:'))]
        for item in self.patches:
            item.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        for item in self.patches:
            item.stop()
        main.app.dependency_overrides.clear()

    def save(self, **body):
        return self.client.put('/api/settings/ai', json=body)

    def test_defaults_before_anything_is_saved(self):
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['configured'], view['provider'], view['model'], view['default_model']),
                         (False, 'openrouter', '', ''))
        ids = [p['id'] for p in view['providers']]
        self.assertEqual((ids[0], ids[-1]), ('openrouter', 'other'))

    def test_old_ai_model_rows_from_earlier_versions_are_ignored(self):
        db = next(main.app.dependency_overrides[main.get_db]())
        main._set_setting_value(db, 'ai_model', 'openai/gpt-4o-mini')
        main._set_setting_value(db, 'ai_provider', 'groq')
        db.commit()
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['provider'], view['model']), ('openrouter', ''))

    def test_provider_model_and_key_are_saved_and_the_key_is_never_returned(self):
        result = self.save(api_key=KEY, provider='groq', model='  llama/some-model ')
        self.assertEqual(result.status_code, 200, result.text)
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['configured'], view['provider'], view['model'], view['api_key_preview']),
                         (True, 'groq', 'llama/some-model', '···5048'))
        self.assertNotIn(KEY, result.text + str(view))

    def test_a_blank_key_keeps_the_saved_key_and_omitted_fields_are_kept(self):
        self.save(api_key=KEY, provider='mistral', model='mistral/small')
        self.assertEqual(self.save(api_key='  ', model='mistral/large').status_code, 200)
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['configured'], view['provider'], view['model']), (True, 'mistral', 'mistral/large'))
        self.assertEqual(main._get_ai_api_key(next(main.app.dependency_overrides[main.get_db]())), KEY)

    def test_remove_clears_only_the_key(self):
        self.save(api_key=KEY, provider='openai', model='gpt/x')
        view = self.client.delete('/api/settings/ai/key').json()
        self.assertEqual((view['configured'], view['api_key_preview'], view['provider'], view['model']),
                         (False, None, 'openai', 'gpt/x'))

    def test_bad_settings_are_refused_and_nothing_is_half_saved(self):
        self.save(provider='openai', model='gpt/x')
        for body in (dict(provider='nope'), dict(provider='other'), dict(provider='other', base_url='ftp://x'),
                     dict(provider='other', base_url='http://user:pw@host/v1'), dict(model='has space'),
                     dict(model='x' * 201), dict(provider='groq', model='two words')):
            self.assertEqual(self.save(**body).status_code, 422, body)
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['provider'], view['model']), ('openai', 'gpt/x'))

    def test_switching_provider_clears_the_model_unless_a_new_one_is_sent(self):
        self.save(provider='openai', model='gpt/x')
        self.save(provider='openai')
        self.assertEqual(self.client.get('/api/settings/ai').json()['model'], 'gpt/x')
        self.save(provider='groq')
        self.assertEqual(self.client.get('/api/settings/ai').json()['model'], '')
        self.save(provider='mistral', model='mistral/small')
        self.assertEqual(self.client.get('/api/settings/ai').json()['model'], 'mistral/small')

    def test_test_button_needs_a_model(self):
        self.save(api_key=KEY, provider='openai')
        with patch.object(ai_provider.httpx, 'post') as post:
            result = self.client.post('/api/settings/ai/test').json()
        post.assert_not_called()
        self.assertEqual(result, dict(ok=False, detail='Enter a model first.'))

    def test_chat_without_a_saved_model_asks_for_one(self):
        self.save(api_key=KEY)
        result = self.client.post('/api/ai/chat', json=dict(message='hi'))
        self.assertEqual((result.status_code, result.json()['detail']), (422, 'Choose a model in Settings first.'))

    def test_other_address_becomes_a_chat_completions_address(self):
        self.save(provider='other', base_url='http://192.168.1.20:1234/v1/', model='local/model')
        view = self.client.get('/api/settings/ai').json()
        self.assertEqual((view['provider'], view['base_url']), ('other', 'http://192.168.1.20:1234/v1/'))
        self.assertEqual(ai_provider.chat_url('http://host:1/v1/'), 'http://host:1/v1/chat/completions')
        self.assertEqual(ai_provider.chat_url('https://h/v1/chat/completions'), 'https://h/v1/chat/completions')

    def test_test_button_reports_success_and_the_providers_own_error(self):
        self.assertEqual(self.client.post('/api/settings/ai/test').json(), dict(ok=False, detail='Save an API key first.'))
        self.save(api_key=KEY, provider='groq', model='llama/x')
        good = MagicMock(status_code=200)
        with patch.object(ai_provider.httpx, 'post', return_value=good) as post:
            result = self.client.post('/api/settings/ai/test').json()
        self.assertEqual(result, dict(ok=True, detail='Groq accepted llama/x.'))
        self.assertEqual(post.call_args.args[0], ai_provider.PROVIDERS['groq'][1])
        self.assertEqual(post.call_args.kwargs['json']['model'], 'llama/x')
        bad = MagicMock(status_code=401, text='')
        bad.json.return_value = dict(error=dict(message='Invalid API key'))
        with patch.object(ai_provider.httpx, 'post', return_value=bad):
            result = self.client.post('/api/settings/ai/test').json()
        self.assertEqual(result, dict(ok=False, detail='Groq error: Invalid API key'))
        with patch.object(ai_provider.httpx, 'post', side_effect=httpx.ConnectError('refused 10.0.0.5')):
            result = self.client.post('/api/settings/ai/test').json()
        self.assertEqual(result, dict(ok=False, detail='Could not reach Groq. Check the address and the connection.'))
        with patch.object(ai_provider.httpx, 'post', side_effect=httpx.ReadTimeout('slow 10.0.0.5')):
            result = self.client.post('/api/settings/ai/test').json()
        self.assertEqual(result, dict(ok=False, detail='Groq did not answer in time. Try again.'))
        self.assertNotIn(KEY, str(result))

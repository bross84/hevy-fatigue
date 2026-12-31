"""The provider request with and without lookups: tests/test_coaching_provider.py.

A mocked HTTP client only; nothing reaches a real provider. Replies are read through the same recorder
(coaching_stream.relay) the chat route uses.
"""
import asyncio
import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

import coaching_agent
import main

ENDPOINT = dict(label='TestAI', url='https://provider.test/v1/chat/completions')


def piece(payload):
    return 'data: ' + json.dumps(payload) + '\n\n'


def answer(text):
    return [piece({'choices': [{'delta': {'content': text}}]}), 'data: [DONE]\n\n']


def ask(name, arguments, call_id='c1'):
    return [piece({'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': call_id, 'function': {
        'name': name, 'arguments': json.dumps(arguments)}}]}}]}), 'data: [DONE]\n\n']


def reply(chunks=(), status=200, error=None):
    response = MagicMock()
    response.status_code = status
    response.iter_text.return_value = iter(chunks)
    response.json.return_value = {'error': {'message': error}} if error else {}
    return response


def lookup_tool(calls):
    return coaching_agent.Tool('plan_document', 'A plan', {'type': 'object', 'properties': {}},
                               lambda **a: calls.append(a) or {'plan': 'KBR1.5'})


class ProviderWithLookupsTests(TestCase):
    def stream(self, responses, tools=None, **extra):
        client = MagicMock()
        client.send.side_effect = responses
        self.saved = []
        self.patch = patch.object(main.httpx, 'Client', return_value=client)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        response = main._stream_openrouter('m', 'key', [{'role': 'user', 'content': 'hi'}], endpoint=ENDPOINT, tools=tools,
                                           on_finish=lambda content, status, reason=None: self.saved.append((content, status, reason)),
                                           **extra)

        async def collect():
            return [chunk async for chunk in response.body_iterator]
        asyncio.run(collect())
        return client

    def bodies(self, client):
        return [call.kwargs['json'] for call in client.build_request.call_args_list]

    def test_without_tools_the_request_is_unchanged(self):
        client = self.stream([reply(answer('Plain.'))])
        self.assertNotIn('tools', self.bodies(client)[0])
        self.assertEqual([('Plain.', 'complete', None)], self.saved)

    def test_tools_are_sent_and_a_lookup_is_run_then_the_answer_is_saved(self):
        calls = []
        client = self.stream([reply(ask('plan_document', {'plan_id': 'p5'})), reply(answer('Repeat KBR1.5.'))], tools=[lookup_tool(calls)])
        first, second = self.bodies(client)
        self.assertEqual(['plan_document'], [t['function']['name'] for t in first['tools']])
        self.assertEqual([{'plan_id': 'p5'}], calls)
        self.assertEqual(('tool', json.dumps({'plan': 'KBR1.5'})), (second['messages'][-1]['role'], second['messages'][-1]['content']))
        self.assertEqual([('Repeat KBR1.5.', 'complete', None)], self.saved)

    def test_a_provider_that_refuses_tools_gets_the_same_request_without_them(self):
        refused = reply(status=404, error='No endpoints found that support tool use')
        client = self.stream([refused, reply(answer('Without lookups.'))], tools=[lookup_tool([])])
        first, second = self.bodies(client)
        self.assertIn('tools', first)
        self.assertNotIn('tools', second)
        self.assertEqual(first['messages'], second['messages'])
        self.assertEqual([('Without lookups.', 'complete', None)], self.saved)

    def test_a_real_refusal_is_not_retried_and_keeps_its_message(self):
        client = MagicMock()
        client.send.side_effect = [reply(status=401, error='Invalid key')]
        with patch.object(main.httpx, 'Client', return_value=client):
            with self.assertRaises(main.HTTPException) as caught:
                main._stream_openrouter('m', 'key', [], endpoint=ENDPOINT, tools=[lookup_tool([])])
        self.assertEqual((502, 'TestAI rejected your API key. Check it in Settings → AI Settings. (TestAI said: "Invalid key")'),
                         (caught.exception.status_code, caught.exception.detail))
        self.assertEqual(1, client.send.call_count)

    def test_a_refusal_after_a_lookup_is_recorded_as_a_failed_reply(self):
        self.stream([reply(ask('plan_document', {})), reply(status=429, error='Rate limited')], tools=[lookup_tool([])])
        (content, status, reason), = self.saved
        self.assertEqual('failed', status)
        self.assertIn('Rate limited', reason)
        self.assertNotIn('The AI provider reported an error', reason)

    def test_every_response_and_the_client_are_closed_afterwards(self):
        first, second = reply(ask('plan_document', {})), reply(answer('Done.'))
        client = self.stream([first, second], tools=[lookup_tool([])])
        first.close.assert_called()
        second.close.assert_called()
        client.close.assert_called()


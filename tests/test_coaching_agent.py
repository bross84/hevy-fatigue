"""The coach's lookup loop against the stream shapes OpenAI-compatible providers send.

No network and no database: a fake provider hands back scripted chunks. The finished event stream is
also fed through coaching_stream.relay, the same recorder real replies use, to prove a reply that used
lookups is saved, failed or interrupted exactly like one that did not.
"""
import json
import unittest

import coaching_agent as agent
import coaching_stream


def sse(payload):
    return 'data: ' + (payload if isinstance(payload, str) else json.dumps(payload)) + '\n\n'


def text(piece, finish=None):
    return sse({'choices': [{'delta': {'content': piece}, 'finish_reason': finish}]})


def call_piece(index=None, id=None, name=None, arguments=None, finish=None):
    function = {}
    if name is not None:
        function['name'] = name
    if arguments is not None:
        function['arguments'] = arguments
    piece = {'function': function}
    if index is not None:
        piece['index'] = index
    if id is not None:
        piece['id'] = id
        piece['type'] = 'function'
    return sse({'choices': [{'delta': {'tool_calls': [piece]}, 'finish_reason': finish}]})


DONE = 'data: [DONE]\n\n'


class FakeProvider:
    """Plays one scripted round per request and records what each request was given."""

    def __init__(self, *rounds):
        self.rounds, self.requests = list(rounds), []

    def __call__(self, messages, tools):
        self.requests.append({'messages': json.loads(json.dumps(messages)), 'tools': tools})
        return iter(self.rounds.pop(0))


def lookup(**arguments):
    return {'echo': arguments}


def tools(**extra):
    return [agent.Tool('plan_document', 'A plan', {'type': 'object', 'properties': {'plan': {'type': 'string'}}},
                       lookup, label=lambda a: 'Looking up plan ' + str(a.get('plan'))), *extra.values()]


def events(stream):
    out = []
    for chunk in stream:
        raw = chunk[len('data:'):].strip()
        out.append('DONE' if raw == '[DONE]' else json.loads(raw))
    return out


def reply_of(items):
    return ''.join(c['delta'].get('content', '') for e in items if e != 'DONE' for c in e.get('choices', []))


class ToolLoopTests(unittest.TestCase):
    def test_a_reply_without_lookups_streams_through(self):
        provider = FakeProvider([text('Keep '), text('the plan.'), sse({'choices': [{'delta': {}, 'finish_reason': 'stop'}]}), DONE])
        items = events(agent.run(provider, [{'role': 'user', 'content': 'hi'}], tools()))
        self.assertEqual(reply_of(items), 'Keep the plan.')
        self.assertEqual(items[-1], 'DONE')
        self.assertEqual(len(provider.requests), 1)
        self.assertEqual(provider.requests[0]['tools'][0]['function']['name'], 'plan_document')
        self.assertFalse(any('status' in e for e in items if e != 'DONE'))

    def test_one_lookup_with_arguments_split_across_chunks(self):
        first = [text('Let me check. '),
                 call_piece(index=0, id='call_a', name='plan_document', arguments=''),
                 call_piece(index=0, arguments='{"pl'), call_piece(index=0, arguments='an": "KBR1.5"}'),
                 sse({'choices': [{'delta': {}, 'finish_reason': 'tool_calls'}]}), DONE]
        second = [text('KBR1.5 has two pull days.'), DONE]
        provider = FakeProvider(first, second)
        items = events(agent.run(provider, [{'role': 'user', 'content': 'next week?'}], tools()))
        self.assertEqual(reply_of(items), 'Let me check. \n\nKBR1.5 has two pull days.')
        self.assertIn({'status': 'Looking up plan KBR1.5'}, items)
        sent = provider.requests[1]['messages']
        self.assertEqual(sent[-2]['role'], 'assistant')
        self.assertEqual(sent[-2]['tool_calls'][0]['function']['arguments'], '{"plan": "KBR1.5"}')
        self.assertEqual(sent[-1], {'role': 'tool', 'tool_call_id': 'call_a', 'content': json.dumps({'echo': {'plan': 'KBR1.5'}})})

    def test_answer_only_records_just_the_final_answer_after_a_lookup(self):
        first = [text('Let me check the plan first. '),
                 call_piece(index=0, id='call_a', name='plan_document', arguments='{"plan": "KBR1.5"}'), DONE]
        second = [text('{"action": "continue", '), text('"reason": "Steady."}'), DONE]
        provider = FakeProvider(first, second)
        items = events(agent.run(provider, [{'role': 'user', 'content': 'today?'}], tools(), answer_only=True))
        self.assertEqual(reply_of(items), '{"action": "continue", "reason": "Steady."}')
        self.assertIn({'status': 'Looking up plan KBR1.5'}, items)
        self.assertEqual(provider.requests[1]['messages'][-2]['content'], 'Let me check the plan first. ',
                         'the model still sees what it wrote before the lookup')
        recorded = []
        list(coaching_stream.relay(agent.run(FakeProvider(first, second), [], tools(), answer_only=True),
                                   lambda content, status, *_: recorded.append((content, status))))
        self.assertEqual([('{"action": "continue", "reason": "Steady."}', 'complete')], recorded)

    def test_answer_only_without_a_lookup_still_answers_and_an_early_stop_is_interrupted(self):
        items = events(agent.run(FakeProvider([text('{"a": 1}'), DONE]), [], tools(), answer_only=True))
        self.assertEqual(reply_of(items), '{"a": 1}')
        recorded = []
        list(coaching_stream.relay(agent.run(FakeProvider([text('{"a"')]), [], tools(), answer_only=True),
                                   lambda content, status, *_: recorded.append((content, status))))
        self.assertEqual('interrupted', recorded[0][1])

    def test_events_split_mid_line_and_comments_are_handled(self):
        whole = text('Whole') + ': keep-alive\n\n' + text(' reply') + DONE
        pieces = [whole[i:i + 7] for i in range(0, len(whole), 7)]
        items = events(agent.run(FakeProvider(pieces), [], tools()))
        self.assertEqual(reply_of(items), 'Whole reply')

    def test_two_parallel_lookups_keep_their_order(self):
        first = [call_piece(index=0, id='a', name='plan_document', arguments='{"plan": "one"}'),
                 call_piece(index=1, id='b', name='plan_document', arguments='{"plan": "two"}'), DONE]
        provider = FakeProvider(first, [text('Done.'), DONE])
        events(agent.run(provider, [], tools()))
        tool_messages = [m for m in provider.requests[1]['messages'] if m['role'] == 'tool']
        self.assertEqual([m['tool_call_id'] for m in tool_messages], ['a', 'b'])
        self.assertIn('one', tool_messages[0]['content'])
        self.assertIn('two', tool_messages[1]['content'])

    def test_providers_that_omit_index_or_send_arguments_as_an_object(self):
        whole = sse({'choices': [{'delta': {'tool_calls': [
            {'id': 'x', 'type': 'function', 'function': {'name': 'plan_document', 'arguments': {'plan': 'solo'}}}]}}]})
        provider = FakeProvider([whole, DONE], [text('ok'), DONE])
        events(agent.run(provider, [], tools()))
        tool_message = provider.requests[1]['messages'][-1]
        self.assertEqual(tool_message['tool_call_id'], 'x')
        self.assertIn('solo', tool_message['content'])

    def test_a_missing_call_id_gets_one(self):
        provider = FakeProvider([call_piece(index=0, name='plan_document', arguments='{}'), DONE], [text('ok'), DONE])
        events(agent.run(provider, [], tools()))
        second = provider.requests[1]['messages']
        self.assertTrue(second[-2]['tool_calls'][0]['id'])
        self.assertEqual(second[-2]['tool_calls'][0]['id'], second[-1]['tool_call_id'])

    def test_bad_lookups_become_results_the_model_can_read(self):
        def boom(**_):
            raise RuntimeError('secret path C:/keys/app.key')
        broken = [agent.Tool('boom', 'x', {}, boom), agent.Tool('strict', 'x', {}, lambda plan: plan)]
        first = [call_piece(index=0, id='1', name='nope', arguments='{}'),
                 call_piece(index=1, id='2', name='boom', arguments='{}'),
                 call_piece(index=2, id='3', name='strict', arguments='{"other": 1}'),
                 call_piece(index=3, id='4', name='strict', arguments='[1, 2]'),
                 call_piece(index=4, id='5', name='strict', arguments='{"plan"'), DONE]
        provider = FakeProvider(first, [text('Answered anyway.'), DONE])
        items = events(agent.run(provider, [], broken))
        self.assertEqual(reply_of(items), 'Answered anyway.')
        results = [json.loads(m['content']) for m in provider.requests[1]['messages'] if m['role'] == 'tool']
        self.assertIn('Unknown lookup', results[0]['error'])
        self.assertEqual(results[1], {'error': 'That lookup failed. Answer without it and say so.'})
        self.assertIn('do not fit', results[2]['error'])
        self.assertIn('not a valid JSON object', results[3]['error'])
        self.assertIn('not a valid JSON object', results[4]['error'])
        self.assertNotIn('app.key', json.dumps(results))

    def test_a_large_result_is_cut_and_says_so(self):
        big = [agent.Tool('big', 'x', {}, lambda: 'y' * 500, max_chars=100)]
        provider = FakeProvider([call_piece(index=0, id='1', name='big', arguments='{}'), DONE], [text('ok'), DONE])
        events(agent.run(provider, [], big))
        result = json.loads(provider.requests[1]['messages'][-1]['content'])
        self.assertTrue(result['truncated'])
        self.assertEqual(result['shown_chars'], 100)
        self.assertEqual(len(result['text']), 100)

    def test_the_lookup_limit_withholds_tools_and_ends_in_an_answer(self):
        calls = []
        counted = [agent.Tool('count', 'x', {}, lambda: calls.append(1) or 'n')]
        chatty = [call_piece(index=0, id='1', name='count', arguments='{}'),
                  call_piece(index=1, id='2', name='count', arguments='{}'),
                  call_piece(index=2, id='3', name='count', arguments='{}'), DONE]
        provider = FakeProvider(chatty, [text('Final answer.'), DONE])
        items = events(agent.run(provider, [], counted, max_calls=2))
        self.assertEqual(len(calls), 2, 'the third lookup must not run')
        self.assertIsNone(provider.requests[1]['tools'], 'no lookups offered once the limit is used')
        third = [m for m in provider.requests[1]['messages'] if m['role'] == 'tool'][2]
        self.assertIn('Lookup limit reached', third['content'])
        self.assertEqual(reply_of(items), 'Final answer.')

    def test_a_model_that_keeps_asking_after_the_limit_is_ignored(self):
        counted = [agent.Tool('count', 'x', {}, lambda: 'n')]
        provider = FakeProvider([call_piece(index=0, id='1', name='count', arguments='{}'), DONE],
                                [text('Stopping. '), call_piece(index=0, id='2', name='count', arguments='{}'), DONE])
        items = events(agent.run(provider, [], counted, max_calls=1))
        self.assertEqual(reply_of(items), 'Stopping. ')
        self.assertEqual(len(provider.requests), 2)

    def test_the_result_budget_is_shared_across_lookups(self):
        wide = [agent.Tool('wide', 'x', {}, lambda: 'z' * 300)]
        provider = FakeProvider([call_piece(index=0, id='1', name='wide', arguments='{}'),
                                 call_piece(index=1, id='2', name='wide', arguments='{}'), DONE], [text('ok'), DONE])
        events(agent.run(provider, [], wide, max_result_chars=350))
        first, second = [m['content'] for m in provider.requests[1]['messages'] if m['role'] == 'tool']
        self.assertEqual(len(first), len(json.dumps('z' * 300)))
        self.assertTrue(json.loads(second)['truncated'])
        self.assertIsNone(provider.requests[1]['tools'])

    def test_the_callers_messages_are_not_changed(self):
        original = [{'role': 'user', 'content': 'hi'}]
        provider = FakeProvider([call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE], [text('ok'), DONE])
        events(agent.run(provider, original, tools()))
        self.assertEqual(original, [{'role': 'user', 'content': 'hi'}])

    def test_a_first_round_the_caller_already_sent_is_used_instead_of_a_new_request(self):
        first = iter([call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE])
        provider = FakeProvider([text('After the lookup.'), DONE])
        items = events(agent.run(provider, [{'role': 'user', 'content': 'hi'}], tools(), first=first))
        self.assertEqual(reply_of(items), 'After the lookup.')
        self.assertEqual(len(provider.requests), 1, 'only the second round is opened by the loop')
        self.assertEqual(provider.requests[0]['messages'][-1]['role'], 'tool')

    def test_a_cut_off_reply_reports_its_finish_reason(self):
        items = events(agent.run(FakeProvider([text('Half', finish='length'), DONE]), [], tools()))
        self.assertEqual(items[-2]['choices'][0]['finish_reason'], 'length')

    def test_a_provider_error_event_ends_the_reply_with_that_error(self):
        provider = FakeProvider([sse({'error': {'message': 'Out of credits'}})])
        items = events(agent.run(provider, [], tools()))
        self.assertEqual(items[0], {'error': {'message': 'Out of credits'}})
        self.assertEqual(items[-1], 'DONE')

    def test_unreadable_provider_data_is_an_error_not_a_crash(self):
        items = events(agent.run(FakeProvider(['data: {not json}\n\n']), [], tools()))
        self.assertIn('could not read', items[0]['error']['message'])


class RecordedLikeAnyReplyTests(unittest.TestCase):
    """The loop's output goes through the same recorder as every reply."""

    def record(self, stream):
        saved = []
        list(coaching_stream.relay(stream, lambda content, status, reason=None: saved.append((content, status, reason))))
        self.assertEqual(len(saved), 1, 'recorded exactly once')
        return saved[0]

    def test_a_reply_that_used_a_lookup_is_saved_complete(self):
        provider = FakeProvider([text('Checking. '), call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE],
                                [text('Same week again.'), DONE])
        content, status, _ = self.record(agent.run(provider, [], tools()))
        self.assertEqual((content, status), ('Checking. \n\nSame week again.', 'complete'))

    def test_a_provider_error_after_a_lookup_is_saved_failed(self):
        provider = FakeProvider([call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE],
                                [sse({'error': {'message': 'Rate limited'}})])
        _, status, reason = self.record(agent.run(provider, [], tools()))
        self.assertEqual(status, 'failed')
        self.assertIn('Rate limited', reason)

    def test_a_stream_that_dies_mid_lookup_is_saved_interrupted(self):
        provider = FakeProvider([text('Partial. '), call_piece(index=0, id='1', name='plan_document', arguments='{"pl')])
        content, status, _ = self.record(agent.run(provider, [], tools()))
        self.assertEqual((content, status), ('Partial. ', 'interrupted'))

    def test_a_second_round_that_dies_is_saved_interrupted_with_the_text_so_far(self):
        provider = FakeProvider([call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE], [text('Half an ans')])
        content, status, _ = self.record(agent.run(provider, [], tools()))
        self.assertEqual((content, status), ('Half an ans', 'interrupted'))

    def test_an_empty_final_reply_is_failed_not_complete(self):
        provider = FakeProvider([call_piece(index=0, id='1', name='plan_document', arguments='{}'), DONE], [DONE])
        _, status, _ = self.record(agent.run(provider, [], tools()))
        self.assertEqual(status, 'failed')

    def test_status_lines_do_not_become_part_of_the_saved_reply(self):
        provider = FakeProvider([call_piece(index=0, id='1', name='plan_document', arguments='{"plan": "x"}'), DONE], [text('Answer.'), DONE])
        content, _, _ = self.record(agent.run(provider, [], tools()))
        self.assertEqual(content, 'Answer.')


if __name__ == '__main__':
    unittest.main()

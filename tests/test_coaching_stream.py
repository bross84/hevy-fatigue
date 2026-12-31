"""Streamed-reply relay: how a reply ends is decided here, with plain chunks and no network."""
import json
from unittest import TestCase
from unittest.mock import patch

import coaching
import coaching_stream


def delta(text):
    return 'data: ' + json.dumps({'choices': [{'delta': {'content': text}}]}) + '\n\n'


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, content, status):
        self.calls.append((content, status))


class ReasonRecorder:
    """A recorder that opts in to the failure reason by declaring a third parameter."""
    def __init__(self):
        self.calls = []

    def __call__(self, content, status, reason=None):
        self.calls.append((content, status, reason))


def finish_reason_chunk(text, finish_reason):
    return 'data: ' + json.dumps({'choices': [{'delta': {'content': text}, 'finish_reason': finish_reason}]}) + '\n\ndata: [DONE]\n\n'


class FailureReasonTests(TestCase):
    def reasons(self, chunks, **kwargs):
        recorder = ReasonRecorder()
        ''.join(coaching_stream.relay(iter(chunks), recorder, **kwargs))
        self.assertEqual(1, len(recorder.calls))
        return recorder.calls[0]

    def test_each_way_a_reply_fails_has_its_own_plain_reason(self):
        cases = {
            'provider error': (['data: {"error":{"message":"Rate limited"}}\n\ndata: [DONE]\n\n'],
                               'The AI provider reported an error: Rate limited'),
            'provider error without text': (['data: {"error":{"code":429}}\n\ndata: [DONE]\n\n'],
                                            'The AI provider reported an error.'),
            'length': ([finish_reason_chunk('cut', 'length')], "The reply was cut off at the model's length limit."),
            'content filter': ([finish_reason_chunk('x', 'content_filter')],
                               "The provider's content filter stopped the reply."),
            'empty': (['data: [DONE]\n\n'], 'The model returned an empty reply.'),
            'unreadable': (['data: not-json\n\n' + delta('ok') + 'data: [DONE]\n\n'],
                           'The provider sent data the app could not read.'),
        }
        for name, (chunks, reason) in cases.items():
            with self.subTest(name):
                _, status, got = self.reasons(chunks)
                self.assertEqual('failed', status)
                self.assertEqual(reason, got)

    def test_the_first_reason_is_kept_and_provider_text_is_one_bounded_line(self):
        message = 'Line one\n' + 'x' * 400
        chunk = 'data: ' + json.dumps({'error': {'message': message}}) + '\n\n'
        _, status, reason = self.reasons([chunk, finish_reason_chunk('cut', 'length')])
        self.assertEqual('failed', status)
        self.assertTrue(reason.startswith('The AI provider reported an error: Line one xxx'))
        self.assertNotIn('\n', reason)
        self.assertLess(len(reason), 220)
        self.assertNotIn('length limit', reason)

    def test_interrupted_replies_say_what_stopped(self):
        self.assertEqual(('Partial', 'interrupted', 'The provider stopped sending before the reply was complete.'),
                         self.reasons([delta('Partial')]))
        with patch.object(coaching, 'MAX_REPLY_CHARS', 10):
            _, status, reason = self.reasons([delta('x' * 25)])
        self.assertEqual(('interrupted', 'The reply was longer than the saved review limit and was stopped.'), (status, reason))

        def chunks():
            yield delta('Before the drop')
            raise ConnectionError('lost')
        _, status, reason = self.reasons(chunks())
        self.assertEqual(('interrupted', 'The reply stopped unexpectedly (connection or storage error).'), (status, reason))

    def test_a_complete_reply_has_no_reason(self):
        self.assertEqual(('Keep going.', 'complete', None), self.reasons([delta('Keep going.') + 'data: [DONE]\n\n']))

    def test_two_parameter_recorders_still_work_without_a_reason(self):
        recorder = Recorder()
        ''.join(coaching_stream.relay(iter([finish_reason_chunk('cut', 'length')]), recorder))
        self.assertEqual([('cut', 'failed')], recorder.calls)


def error_event(**error):
    return 'data: ' + json.dumps({'error': error}) + '\n\n'


class ErrorEventTests(TestCase):
    def run_relay(self, chunks, **kwargs):
        recorder = ReasonRecorder()
        events = []
        for event in coaching_stream.relay(iter(chunks), recorder, **kwargs):
            if '"error"' in event:
                self.assertEqual(1, len(recorder.calls), 'the turn is saved before the page sees the error')
            events.append(event)
        return ''.join(events), recorder.calls

    def test_explain_words_the_reason_from_the_code_and_message(self):
        asked = []

        def explain(status, detail):
            asked.append((status, detail))
            return 'In plain words.'
        events, calls = self.run_relay([delta('Half'), error_event(message='slow down', code=429) + 'data: [DONE]\n\n'],
                                       explain=explain)
        self.assertEqual([(429, 'slow down')], asked)
        self.assertEqual([('Half', 'failed', 'In plain words.')], calls)
        self.assertTrue(events.endswith(error_event(message='In plain words.') + 'data: [DONE]\n\n'))

    def test_a_code_that_is_not_a_number_is_not_passed_as_a_status(self):
        asked = []
        self.run_relay([error_event(message='boom', code='server_error')],
                       explain=lambda status, detail: asked.append((status, detail)) or 'Words.')
        self.assertEqual([(None, 'boom')], asked)

    def test_an_explained_message_is_kept_as_it_is(self):
        events, calls = self.run_relay([error_event(message='Already plain.', explained=True)],
                                       explain=lambda *_: self.fail('already explained'))
        self.assertEqual([('', 'failed', 'Already plain.')], calls)
        self.assertIn(error_event(message='Already plain.'), events)

    def test_without_explain_the_event_is_forwarded_as_sent(self):
        raw = error_event(message='boom', code=500)
        events, calls = self.run_relay([raw, delta('never read')])
        self.assertEqual(raw + 'data: [DONE]\n\n', events)
        self.assertEqual([('', 'failed', 'The AI provider reported an error: boom')], calls)


class RelayTests(TestCase):
    def run_relay(self, chunks, **kwargs):
        recorder = Recorder()
        closed = []
        events = ''.join(coaching_stream.relay(iter(chunks), recorder, close=lambda: closed.append(True), **kwargs))
        return events, recorder.calls, closed

    def test_complete_reply_is_recorded_once_and_forwarded(self):
        events, calls, closed = self.run_relay([delta('Keep '), delta('going.') + 'data: [DONE]\n\n'])
        self.assertEqual(calls, [('Keep going.', 'complete')])
        self.assertTrue(events.endswith('data: [DONE]\n\n'))
        self.assertIn('Keep ', events)
        self.assertEqual(closed, [True])

    def test_events_split_across_chunks_are_reassembled(self):
        whole = delta('Split reply') + 'data: [DONE]\n\n'
        events, calls, _ = self.run_relay([whole[:15], whole[15:40], whole[40:]])
        self.assertEqual(calls, [('Split reply', 'complete')])

    def test_stream_ending_without_done_is_interrupted_with_the_partial_text(self):
        events, calls, closed = self.run_relay([delta('Partial')])
        self.assertEqual(calls, [('Partial', 'interrupted')])
        self.assertIn('Response interrupted', events)
        self.assertEqual(closed, [True])

    def test_provider_error_event_is_failed(self):
        _, calls, _ = self.run_relay(['data: {"error":{"message":"boom"}}\n\ndata: [DONE]\n\n'])
        self.assertEqual(calls[0][1], 'failed')

    def test_truncated_or_filtered_reply_is_failed(self):
        chunk = 'data: ' + json.dumps({'choices': [{'delta': {'content': 'cut'}, 'finish_reason': 'length'}]}) + '\n\ndata: [DONE]\n\n'
        _, calls, _ = self.run_relay([chunk])
        self.assertEqual(calls, [('cut', 'failed')])

    def test_empty_reply_is_failed_not_complete(self):
        _, calls, _ = self.run_relay(['data: [DONE]\n\n'])
        self.assertEqual(calls, [('', 'failed')])

    def test_unreadable_event_marks_failure(self):
        _, calls, _ = self.run_relay(['data: not-json\n\n' + delta('ok') + 'data: [DONE]\n\n'])
        self.assertEqual(calls, [('ok', 'failed')])

    def test_reply_over_the_limit_is_stopped_and_recorded_as_interrupted(self):
        with patch.object(coaching, 'MAX_REPLY_CHARS', 10):
            events, calls, closed = self.run_relay([delta('x' * 25), delta('never read') + 'data: [DONE]\n\n'])
        self.assertEqual(calls, [('x' * 10, 'interrupted')])
        self.assertIn('no automatic resend', events)
        self.assertEqual(closed, [True])

    def test_connection_dropping_mid_reply_is_interrupted(self):
        def chunks():
            yield delta('Before the drop')
            raise ConnectionError('lost')
        recorder = Recorder()
        events = ''.join(coaching_stream.relay(chunks(), recorder))
        self.assertEqual(recorder.calls, [('Before the drop', 'interrupted')])
        self.assertIn('no automatic resend', events)

    def test_failing_recorder_does_not_claim_the_reply_was_saved(self):
        def broken(content, status):
            raise RuntimeError('database unavailable')
        events = ''.join(coaching_stream.relay(iter([delta('Reply') + 'data: [DONE]\n\n']), broken))
        self.assertIn('no automatic resend', events)
        self.assertNotIn('[DONE]', events)

    def test_plain_chat_forwards_untouched_and_tracks_nothing(self):
        raw = 'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'
        closed = []
        events = ''.join(coaching_stream.relay(iter([raw]), close=lambda: closed.append(True)))
        self.assertEqual(events, raw)
        self.assertEqual(closed, [True])

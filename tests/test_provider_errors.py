"""Plain words for a refused or failed AI provider request."""
from unittest import TestCase

import provider_errors

CREDITS = ("TestAI refused the message: your account is out of credits or over its spending limit. "
           "Check billing on the provider's website.")
KEY = 'TestAI rejected your API key. Check it in Settings → AI Settings.'
RATE = 'TestAI is limiting how often you can send. Wait a minute and try again.'
MODEL = 'TestAI could not find the model "test/model". Check the model in Settings → AI Settings.'
DOWN = 'TestAI is having trouble right now. Try again in a few minutes.'


def explain(status, detail, label='TestAI'):
    return provider_errors.explain(label, status, detail, 'test/model')


class ExplainTests(TestCase):
    def test_each_kind_of_failure_by_status_and_by_the_providers_words(self):
        cases = [
            (CREDITS, 402, None), (CREDITS, 400, 'Your CREDIT balance is too low'), (CREDITS, 403, 'Quota exceeded'),
            (CREDITS, None, 'Billing hard limit reached'), (CREDITS, 400, 'Insufficient Balance'),
            (KEY, 401, None), (KEY, 400, 'Incorrect API key provided'), (KEY, 403, 'invalid_api_key'),
            (RATE, 429, None), (RATE, None, 'Rate limit exceeded'), (RATE, None, 'rate-limited upstream'),
            (RATE, 400, 'Too Many Requests'),
            (MODEL, 404, None), (MODEL, 400, 'test/model is not a valid model ID'),
            (MODEL, 400, 'The model does not exist'), (MODEL, None, 'Unknown model'),
            (DOWN, 500, None), (DOWN, 529, 'Overloaded'),
        ]
        for sentence, status, detail in cases:
            with self.subTest(status=status, detail=detail):
                expected = sentence + (f' (TestAI said: "{detail}")' if detail else '')
                self.assertEqual(expected, explain(status, detail))

    def test_credits_win_over_the_rate_limit_status(self):
        self.assertTrue(explain(429, 'You exceeded your current quota').startswith(CREDITS))

    def test_anything_else_is_the_providers_own_message(self):
        self.assertEqual('TestAI error: Something odd', explain(400, 'Something odd'))
        self.assertEqual('TestAI reported an error.', explain(None, None))
        self.assertEqual('TestAI reported an error.', explain(418, '   '))

    def test_a_custom_address_is_named_as_your_provider(self):
        label = 'Other address (OpenAI-compatible)'
        self.assertEqual('Your AI provider rejected your API key. Check it in Settings → AI Settings. '
                         '(your AI provider said: "nope")', explain(401, 'nope', label))
        self.assertEqual('Your AI provider reported an error.', explain(None, None, label))
        self.assertEqual('Could not reach your AI provider. Check the connection and try again.',
                         provider_errors.unreachable(label))

    def test_a_long_message_is_clipped_to_one_line(self):
        quoted = explain(500, 'line one\nline two ' + 'x' * 400).split('said: "')[1]
        self.assertTrue(quoted.startswith('line one line two xxx'))
        self.assertTrue(quoted.endswith('…")'))
        self.assertLessEqual(len(quoted), provider_errors.QUOTE_CHARS + 2)

    def test_unreachable_says_only_where(self):
        self.assertEqual('Could not reach TestAI. Check the connection and try again.',
                         provider_errors.unreachable('TestAI'))

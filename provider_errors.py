"""Plain words for a refused or failed AI provider request.

Pure: no HTTP and no database. The caller supplies the provider's label, the status code and the
provider's own words; the result says what happened and where to fix it.
"""
from coaching_stream import clip

QUOTE_CHARS = 120

CREDIT_WORDS = ('credit', 'quota', 'billing', 'insufficient balance')
KEY_WORDS = ('api key', 'api_key')
RATE_WORDS = ('rate limit', 'rate-limit', 'rate limited', 'too many requests')
MODEL_PROBLEMS = ('not found', 'does not exist', 'not a valid', 'invalid', 'unknown')


def _name(label):
    """The label, except the setting for a custom address, which is not a provider's name."""
    return 'your AI provider' if label.startswith('Other address') else label


def _capitalized(name):
    return 'Your AI provider' if name == 'your AI provider' else name


def _kind(status, text, model):
    """The sentence for the first kind of failure that matches, or None. `{name}` starts the sentence."""
    # Credits come before the rate limit: some providers answer 429 for an empty balance.
    if status == 402 or any(word in text for word in CREDIT_WORDS):
        return ('{name} refused the message: your account is out of credits or over its spending limit. '
                "Check billing on the provider's website.")
    if status == 401 or any(word in text for word in KEY_WORDS):
        return '{name} rejected your API key. Check it in Settings → AI Settings.'
    if status == 429 or any(word in text for word in RATE_WORDS):
        return '{name} is limiting how often you can send. Wait a minute and try again.'
    if status == 404 or ('model' in text and any(word in text for word in MODEL_PROBLEMS)):
        return '{name} could not find the model "' + model.replace('{', '{{').replace('}', '}}') + \
               '". Check the model in Settings → AI Settings.'
    if status is not None and status >= 500:
        return '{name} is having trouble right now. Try again in a few minutes.'
    return None


def explain(label, status, detail, model=''):
    """One plain sentence for the failure, then the provider's own words when there are any."""
    name = _name(label)
    words = detail.strip() if isinstance(detail, str) else ''
    sentence = _kind(status, words.lower(), model)
    if sentence is None:
        return f'{label} error: {words}' if words else f'{_capitalized(name)} reported an error.'
    message = sentence.format(name=_capitalized(name))
    return f'{message} ({name} said: "{clip(words, QUOTE_CHARS)}")' if words else message


def unreachable(label):
    """The provider could not be reached. The exception's own text is left out: it can hold internals."""
    return f'Could not reach {_name(label)}. Check the connection and try again.'

"""Where the AI Coach sends its requests: provider, address and model.

These three choices are saved on the server in the host app settings table, so every
device uses the same ones. The API key stays with the encrypted settings in main.py and
credentials.py; nothing here reads, returns or logs it.

Every provider listed speaks the OpenAI-style chat completions format, so a provider is
only a name and an address.
"""
from urllib.parse import urlparse

import httpx

DEFAULT_PROVIDER = 'openrouter'
OTHER = 'other'
MAX_MODEL_CHARS = 200

# id -> (label, chat completions address). Addresses were written from each provider's
# public documentation; the Test button in Settings confirms one actually works.
PROVIDERS = {
    'openrouter': ('OpenRouter', 'https://openrouter.ai/api/v1/chat/completions'),
    'openai': ('OpenAI', 'https://api.openai.com/v1/chat/completions'),
    'anthropic': ('Anthropic', 'https://api.anthropic.com/v1/chat/completions'),
    'gemini': ('Google Gemini', 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions'),
    'mistral': ('Mistral', 'https://api.mistral.ai/v1/chat/completions'),
    'groq': ('Groq', 'https://api.groq.com/openai/v1/chat/completions'),
    'deepseek': ('DeepSeek', 'https://api.deepseek.com/chat/completions'),
    'xai': ('xAI (Grok)', 'https://api.x.ai/v1/chat/completions'),
    'together': ('Together AI', 'https://api.together.xyz/v1/chat/completions'),
    OTHER: ('Other address…', None),
}

# Older versions stored ai_provider/ai_model rows in the same table (a stale model such as
# openai/gpt-4o-mini is still there on a real database). New names keep that history from
# silently becoming the saved choice.
PROVIDER_KEY = 'ai_chat_provider'
ADDRESS_KEY = 'ai_chat_base_url'
MODEL_KEY = 'ai_chat_model'


class SettingError(ValueError):
    """A submitted setting is not usable. The message is safe to show to the athlete."""


def chat_url(address):
    """Turn a typed address such as http://host:1234/v1 into its chat completions address."""
    text = (address or '').strip()
    parsed = urlparse(text)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise SettingError('Enter the full address, starting with http:// or https://.')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SettingError('Enter the address only, without a login, query or fragment.')
    text = text.rstrip('/')
    return text if text.endswith('/chat/completions') else text + '/chat/completions'


def providers():
    return [dict(id=key, label=value[0]) for key, value in PROVIDERS.items()]


def load(get):
    """Saved settings. `get(key)` returns a stored string or None."""
    provider = get(PROVIDER_KEY) or DEFAULT_PROVIDER
    if provider not in PROVIDERS:
        provider = DEFAULT_PROVIDER
    address = (get(ADDRESS_KEY) or '').strip()
    saved_model = (get(MODEL_KEY) or '').strip()
    if provider == OTHER:
        try:
            url = chat_url(address) if address else None
        except SettingError:
            url = None
    else:
        url = PROVIDERS[provider][1]
    return dict(provider=provider, label=PROVIDERS[provider][0], base_url=address if provider == OTHER else '',
                url=url, saved_model=saved_model, model=saved_model)


def save(get, put, *, provider=None, base_url=None, model=None):
    """Validate and store the submitted settings. Fields left as None are kept as they are."""
    current = load(get)
    chosen = current['provider'] if provider is None else provider
    if chosen not in PROVIDERS:
        raise SettingError('Choose a provider from the list.')
    address = current['base_url'] if base_url is None else base_url.strip()
    if model is None and chosen != current['provider']:
        model = ''  # a model ID from one provider means nothing to another
    if chosen == OTHER:
        if not address:
            raise SettingError('Enter the address for your provider.')
        chat_url(address)
    else:
        address = ''
    if model is not None:
        model = model.strip()
        if len(model) > MAX_MODEL_CHARS or any(ch.isspace() for ch in model):
            raise SettingError('A model ID has no spaces and is at most %d characters.' % MAX_MODEL_CHARS)
        put(MODEL_KEY, model)
    put(PROVIDER_KEY, chosen)
    put(ADDRESS_KEY, address)


def check(settings, api_key):
    """Send one tiny request with the saved settings. Returns (ok, message); never the key."""
    if not settings['url']:
        return False, 'Enter the address for your provider first.'
    if not settings['model']:
        return False, 'Enter a model first.'
    try:
        response = httpx.post(
            settings['url'], timeout=httpx.Timeout(30.0, connect=10.0),
            headers={'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'},
            json=dict(model=settings['model'], max_tokens=16,
                      messages=[dict(role='user', content='Reply with the single word ok.')]))
    except httpx.TimeoutException:
        return False, '%s did not answer in time. Try again.' % settings['label']
    except httpx.HTTPError:
        # The exception text can include internal details, so only a fixed message is returned.
        return False, 'Could not reach %s. Check the address and the connection.' % settings['label']
    if response.status_code >= 400:
        return False, '%s error: %s' % (settings['label'], error_message(response))
    return True, '%s accepted %s.' % (settings['label'], settings['model'])


def error_message(response):
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get('error')
        if isinstance(error, dict):
            message = error.get('message') or error.get('type')
            if message:
                return str(message)
        if isinstance(error, str):
            return error
        if isinstance(payload.get('message'), str):
            return payload['message']
    return (response.text or '').strip() or 'HTTP %d' % response.status_code

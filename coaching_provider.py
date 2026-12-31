"""One request to the AI provider, shared by the plain reply and the reply that may use lookups.

Kept apart from the web routes so both paths send the same request. `open_round` returns the open streaming
response; a refusal (HTTP error or an unreachable provider) raises ProviderRequestError carrying the status,
so the caller can decide whether the refusal means "this model does not take tools" or is a real failure.
"""
import httpx

import provider_errors

# A provider that cannot take `tools` answers with one of these; the same request without tools is then sent once.
TOOLS_REFUSED_STATUSES = (400, 404, 422)


class ProviderRequestError(Exception):
    """The provider refused the request or could not be reached. `status` is None when it was unreachable."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def open_round(client, endpoint, api_key, model, messages, tool_schemas, extract_error):
    """Send one streaming request and return the open response, or raise ProviderRequestError."""
    label = endpoint['label']
    body = {'model': model, 'messages': messages, 'stream': True}
    if tool_schemas:
        body['tools'] = tool_schemas
    request = client.build_request(
        'POST', endpoint['url'],
        headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
        json=body)
    try:
        response = client.send(request, stream=True)
    except httpx.HTTPError as exc:
        raise ProviderRequestError(provider_errors.unreachable(label)) from exc
    if response.status_code >= 400:
        response.read()
        detail = extract_error(response)
        status = response.status_code
        response.close()
        raise ProviderRequestError(provider_errors.explain(label, status, detail, model), status)
    return response


def complete(client, endpoint, api_key, model, messages, extract_error):
    """Send one request for a whole reply (no streaming) and return its text, or raise ProviderRequestError."""
    label = endpoint['label']
    try:
        response = client.post(
            endpoint['url'],
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            json={'model': model, 'messages': messages, 'stream': False})
    except httpx.HTTPError as exc:
        raise ProviderRequestError(provider_errors.unreachable(label)) from exc
    if response.status_code >= 400:
        status = response.status_code
        raise ProviderRequestError(provider_errors.explain(label, status, extract_error(response), model), status)
    try:
        content = response.json()['choices'][0]['message']['content']
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProviderRequestError(f'{label} sent a reply that could not be read.') from exc
    if isinstance(content, list):  # some providers send the reply as text parts
        content = ''.join(part.get('text', '') for part in content if isinstance(part, dict))
    return content if isinstance(content, str) else ''

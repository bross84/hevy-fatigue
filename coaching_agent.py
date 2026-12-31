"""The coach's lookup loop: let the model call read-only tools, then answer.

Pure of HTTP, the database and the web framework (like coaching_stream). The caller supplies
`open_round(messages, tools)`, which sends one request to the provider and returns its streamed
text chunks; `run` reads each round, runs any tools the model asked for, sends the results back
and repeats until the model answers in text. It yields server-sent events in the same shape the
browser and `coaching_stream.relay` already expect, so a reply that used tools is recorded,
interrupted or failed exactly like one that did not.

Tools only read. Nothing here writes, and a tool's result is used for this reply only: it is
never added to the stored conversation.
"""
import json

MAX_TOOL_CALLS = 8              # lookups allowed for one reply
MAX_TOOL_RESULT_CHARS = 80_000  # all lookup results for one reply, together
DEFAULT_TOOL_CHARS = 30_000     # one lookup's result unless the tool says otherwise

LIMIT_NOTE = 'Lookup limit reached for this reply. Answer with what you already have and say what you could not check.'


class Tool:
    """One read-only lookup the coach can ask for.

    `parameters` is a JSON schema for the arguments; `handler(**arguments)` returns anything JSON can
    hold. `label(arguments)` is the short line the athlete sees while it runs.
    """

    def __init__(self, name, description, parameters, handler, *, max_chars=DEFAULT_TOOL_CHARS, label=None):
        self.name, self.description, self.parameters = name, description, parameters
        self.handler, self.max_chars, self._label = handler, max_chars, label

    def schema(self):
        return {'type': 'function', 'function': {
            'name': self.name, 'description': self.description, 'parameters': self.parameters}}

    def label(self, arguments):
        if callable(self._label):
            try:
                return str(self._label(arguments))
            except Exception:
                pass
        return self._label or 'Looking up ' + self.name.replace('_', ' ') + '…'


def schemas(tools):
    return [tool.schema() for tool in tools]


def _sse(payload):
    return 'data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n'


class ProviderError(Exception):
    """The provider sent an error event or data that could not be read, or refused a later request.

    `status` is the provider's status or error code when it gave one. `explained` means the message is
    already in plain words and is passed on as it is.
    """

    def __init__(self, message, status=None, explained=False):
        super().__init__(message)
        self.status = status
        self.explained = explained


def _events(chunks):
    """Yield each event's data (a dict, or the string 'DONE') from raw text chunks.

    An event may be split across chunks. Comment lines (": keep-alive") and non-data lines are skipped.
    Ends without yielding 'DONE' when the provider stopped sending early.
    """
    buffer = ''
    for chunk in chunks:
        buffer += chunk.replace('\r\n', '\n')
        while '\n\n' in buffer:
            event, buffer = buffer.split('\n\n', 1)
            for line in event.splitlines():
                if not line.startswith('data:'):
                    continue
                raw = line[5:].strip()
                if raw == '[DONE]':
                    yield 'DONE'
                    return
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    raise ProviderError('The provider sent data the app could not read.')
                if isinstance(data, dict):
                    yield data


class _Round:
    """What one provider request produced."""

    def __init__(self):
        self.text = ''
        self.calls = {}        # position -> {'id', 'name', 'arguments'}
        self.finish = None
        self.complete = False  # saw [DONE]

    def add_call_piece(self, piece):
        position = piece.get('index')
        if position is None:
            known = [p for p, c in self.calls.items() if piece.get('id') and c['id'] == piece['id']]
            position = known[0] if known else len(self.calls)
        call = self.calls.setdefault(position, {'id': '', 'name': '', 'arguments': ''})
        function = piece.get('function') or {}
        if piece.get('id') and not call['id']:
            call['id'] = piece['id']
        if function.get('name') and not call['name']:
            call['name'] = function['name']
        arguments = function.get('arguments')
        if isinstance(arguments, (dict, list)):
            arguments = json.dumps(arguments)
        if arguments:
            call['arguments'] += arguments

    def ordered_calls(self):
        calls = []
        for number, position in enumerate(sorted(self.calls), 1):
            call = dict(self.calls[position])
            call['id'] = call['id'] or 'call_' + str(number)
            calls.append(call)
        return calls


def _read_round(chunks):
    """Yield ('text', piece) as the reply arrives; the generator's return value is the finished _Round."""
    result = _Round()
    for data in _events(chunks):
        if data == 'DONE':
            result.complete = True
            break
        if data.get('error'):
            error = data['error']
            message = error.get('message') if isinstance(error, dict) else error
            code = error.get('code') if isinstance(error, dict) else None
            raise ProviderError(str(message or 'The AI provider reported an error.'),
                                code if type(code) is int else None)
        for choice in data.get('choices', []):
            delta = choice.get('delta') or {}
            piece = delta.get('content') or choice.get('text') or ''
            if piece:
                result.text += piece
                yield 'text', piece
            for call_piece in delta.get('tool_calls') or []:
                result.add_call_piece(call_piece)
            if choice.get('finish_reason'):
                result.finish = choice['finish_reason']
    return result


def _clip(text, limit):
    if len(text) <= limit:
        return text
    return json.dumps({'truncated': True, 'shown_chars': limit, 'text': text[:limit]}, ensure_ascii=False)


def _prepare(call, tools):
    """(tool, arguments, error_result) for one requested lookup; the error is a result text when it cannot run."""
    tool = tools.get(call['name'])
    if tool is None:
        return None, {}, json.dumps({'error': 'Unknown lookup ' + repr(call['name']) + '. Available: ' + ', '.join(sorted(tools))})
    try:
        arguments = json.loads(call['arguments']) if call['arguments'].strip() else {}
        if not isinstance(arguments, dict):
            raise ValueError
    except ValueError:
        return tool, {}, json.dumps({'error': 'The arguments were not a valid JSON object.'})
    return tool, arguments, None


def _execute(tool, arguments, room):
    """The result text for one lookup, clipped to what is left of the budget. Never raises."""
    try:
        text = json.dumps(tool.handler(**arguments), ensure_ascii=False, default=str)
    except TypeError:
        return json.dumps({'error': 'Those arguments do not fit this lookup. Check its parameters.'})
    except Exception:
        # The reason stays out of the reply: a lookup's own error text could name files or internals.
        return json.dumps({'error': 'That lookup failed. Answer without it and say so.'})
    return _clip(text, max(0, min(tool.max_chars, room)))


def run(open_round, messages, tools, *, first=None, max_calls=MAX_TOOL_CALLS, max_result_chars=MAX_TOOL_RESULT_CHARS,
        answer_only=False):
    """Yield server-sent events for a reply that may use lookups.

    `open_round(messages, tool_schemas)` returns the provider's text chunks for one request;
    `tool_schemas` is None once the limits are used up, so the model must answer. `messages` is not changed.
    `first` is the first request's chunks when the caller already sent it (so an HTTP refusal could be handled
    before streaming began); later rounds are opened with `open_round`.
    `answer_only` relays only the final round's text, in one piece once that round ends: words written before a
    lookup are dropped, so a reply with a fixed format (the daily note's JSON) is recorded as just the answer.
    """
    by_name = {tool.name: tool for tool in tools}
    available = schemas(tools)
    conversation = list(messages)
    calls_made, chars_used = 0, 0
    break_before_text = False
    last_finish = None
    try:
        while True:
            exhausted = calls_made >= max_calls or chars_used >= max_result_chars
            if first is not None:
                chunks, first = first, None
            else:
                chunks = open_round(conversation, None if exhausted or not available else available)
            if answer_only:
                round_ = _drain(_read_round(chunks))
            else:
                round_ = yield from _stream_round(chunks, break_before_text)
            if not round_.complete:
                return  # the provider stopped early; the relay records it as interrupted
            last_finish = round_.finish
            requested = round_.ordered_calls()
            if not requested or exhausted or not available:
                if answer_only and round_.text:
                    yield _sse({'choices': [{'delta': {'content': round_.text}}]})
                break
            conversation.append({'role': 'assistant', 'content': round_.text or None, 'tool_calls': [
                {'id': c['id'], 'type': 'function', 'function': {'name': c['name'], 'arguments': c['arguments'] or '{}'}}
                for c in requested]})
            for call in requested:
                if calls_made >= max_calls or chars_used >= max_result_chars:
                    result = json.dumps({'error': LIMIT_NOTE})
                else:
                    calls_made += 1
                    tool, arguments, result = _prepare(call, by_name)
                    yield _sse({'status': tool.label(arguments) if tool else 'Looking something up…'})
                    if result is None:
                        result = _execute(tool, arguments, max_result_chars - chars_used)
                    chars_used += len(result)
                conversation.append({'role': 'tool', 'tool_call_id': call['id'], 'content': result})
            break_before_text = bool(round_.text)
    except ProviderError as exc:
        error = {'message': str(exc)}
        if exc.status is not None:
            error['code'] = exc.status
        if exc.explained:
            error['explained'] = True
        yield _sse({'error': error})
        yield 'data: [DONE]\n\n'
        return
    if last_finish in ('length', 'content_filter'):
        yield _sse({'choices': [{'delta': {}, 'finish_reason': last_finish}]})
    yield 'data: [DONE]\n\n'


def _drain(reader):
    """Read a whole round without relaying its text; return the round."""
    while True:
        try:
            next(reader)
        except StopIteration as stop:
            return stop.value


def _stream_round(chunks, break_before_text):
    """Relay one round's text as events; return the round. Text after a lookup starts a new paragraph."""
    reader = _read_round(chunks)
    first = True
    while True:
        try:
            kind, piece = next(reader)
        except StopIteration as stop:
            return stop.value
        if first and break_before_text:
            piece = '\n\n' + piece
        first = False
        yield _sse({'choices': [{'delta': {'content': piece}}]})

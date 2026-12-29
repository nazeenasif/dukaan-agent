"""A fake OpenAI client for tests: no network, no API key.

You give it a script of responses; each chat.completions.create() call returns the
next one (or raises it, if it's an exception) and records what was sent.
"""

import copy
import json
from types import SimpleNamespace

import httpx2
import openai

URL = "https://openrouter.ai/api/v1/chat/completions"


def text(content):
    """A model reply with plain text."""
    return _response(SimpleNamespace(content=content, tool_calls=None))


def tools(*calls, content=None):
    """A model reply asking for one or more tool calls: tools(call(...), call(...))."""
    return _response(SimpleNamespace(content=content, tool_calls=list(calls)))


def call(name, args, call_id="call_1"):
    """One tool call. args may be a dict (sent as JSON) or a raw string (to test bad JSON)."""
    arguments = args if isinstance(args, str) else json.dumps(args)
    return SimpleNamespace(id=call_id, type="function",
                           function=SimpleNamespace(name=name, arguments=arguments))


def _response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def empty_response():
    return SimpleNamespace(choices=[])


def rate_limit_error():
    response = httpx2.Response(429, request=httpx2.Request("POST", URL))
    return openai.RateLimitError("rate limited", response=response, body=None)


def server_error():
    response = httpx2.Response(500, request=httpx2.Request("POST", URL))
    return openai.InternalServerError("server error", response=response, body=None)


def not_found_error(body):
    response = httpx2.Response(404, request=httpx2.Request("POST", URL))
    return openai.NotFoundError("Provider returned error", response=response, body=body)


def connection_error():
    return openai.APIConnectionError(request=httpx2.Request("POST", URL))


class FakeClient:
    def __init__(self, *script):
        self.script = list(script)
        self.requests = []   # a copy of every request the agent sent
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        if not self.script:
            raise AssertionError("The agent called the model more times than the test expected")
        next_item = self.script.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item

import itertools
from types import SimpleNamespace

import pytest

from app import store
from app.config import get_settings
from app.db import reset_engine
from app.seed import seed


@pytest.fixture(autouse=True)
def fresh_env(tmp_path):
    s = get_settings()
    s.redis_url = None
    s.mock_transient_error_rate = 0.0
    s.tool_retry_base_delay_s = 0.0
    reset_engine(f"sqlite:///{tmp_path}/test.db")
    store.reset_redis()
    seed(drop=True)
    yield


_ids = itertools.count(1)


def text(t: str):
    return SimpleNamespace(type="text", text=t)


def tool_use(name: str, **inp):
    return SimpleNamespace(type="tool_use", id=f"toolu_{next(_ids)}", name=name, input=inp)


def response(*blocks, stop_reason=None):
    if stop_reason is None:
        stop_reason = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return SimpleNamespace(
        content=list(blocks), stop_reason=stop_reason, model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0),
    )


class FakeClient:
    """Stands in for anthropic.Anthropic: returns scripted responses and records requests."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        item = self.script.pop(0)
        return item(kwargs) if callable(item) else item

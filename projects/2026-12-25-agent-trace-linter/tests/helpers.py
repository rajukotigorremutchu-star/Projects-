from tracelint.trace import Event, Run


def make_run(*events, run_id="r"):
    """Build a Run from (type, fields) tuples; seq is the position (1-based)."""
    built = [Event(run_id, i, etype, i, {"run_id": run_id, "seq": i, "type": etype, **fields})
             for i, (etype, fields) in enumerate(events, start=1)]
    return Run(run_id, built)


def call(call_id, tool, **args):
    return ("tool_call", {"call_id": call_id, "tool": tool, "args": args})


def ok(call_id, content="ok"):
    return ("tool_result", {"call_id": call_id, "ok": True, "content": content})


def fail(call_id, error="boom"):
    return ("tool_result", {"call_id": call_id, "ok": False, "error": error})


def final(content="done"):
    return ("final", {"content": content})


def assistant(tokens_in=0, tokens_out=0):
    return ("assistant", {"tokens_in": tokens_in, "tokens_out": tokens_out})

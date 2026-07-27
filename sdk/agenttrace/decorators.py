"""@traced decorator for tool functions."""
import functools

from .tracer import AgentTracer, current_tracer


def traced(type_="tool_call", name: str | None = None, tracer: AgentTracer | None = None):
    """Trace a function as a step. Works bare or with arguments:

        @traced                     # tool_call step named after the function
        @traced("tool_call")
        @traced("thinking", name="reflect")
    """
    if callable(type_):  # bare @traced
        return traced()(type_)

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            t = tracer or current_tracer()
            if t is None:  # no active tracer — run untraced, never break the agent
                return fn(*args, **kwargs)
            with t.step(type_, name or fn.__name__) as s:
                result = fn(*args, **kwargs)
                arg_bits = [repr(a) for a in args] + [f"{k}={v!r}" for k, v in kwargs.items()]
                s.log(input=", ".join(arg_bits), output=result)
                return result
        return wrapper

    return decorator

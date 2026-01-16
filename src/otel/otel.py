import logging
from functools import wraps
from typing import Callable

logger = logging.getLogger(__name__)

# No-op implementation - using OpenTelemetry auto-instrumentation instead
_initialized = False

def init_otel():
    """No-op - using auto-instrumentation"""
    global _initialized
    if not _initialized:
        logger.info("📡 OpenTelemetry: Using auto-instrumentation (opentelemetry-instrument)")
        _initialized = True

def get_tracer():
    """No-op"""
    return None

def get_meter():
    """No-op"""
    return None

def trace_function(span_name=None):
    """No-op decorator - auto-instrumentation handles tracing"""
    def decorator(func: Callable):
        @wraps(func)
        def wrapper(*args, **kwargs):
            return func(*args, **kwargs)
        return wrapper
    return decorator

tracer = None
meter = None

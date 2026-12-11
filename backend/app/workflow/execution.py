"""Runtime identifiers only. No private input or model messages in this contextvar."""
from contextvars import ContextVar

current_execution = ContextVar('dwellwise_execution',default=None)

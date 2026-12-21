"""Backward-compatible re-export shim for social models."""

from .friendship import EventJoinRequest, Friendship
from .memory import MemoryComment, TripMemory

__all__ = [
    "Friendship",
    "EventJoinRequest",
    "TripMemory",
    "MemoryComment",
]

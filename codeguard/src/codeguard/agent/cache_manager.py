"""Prompt cache manager — tracks hits, misses, and estimated savings."""

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from ..models.report import CacheStats


@dataclass
class CacheEntry:
    """Tracks a single cacheable item (e.g., system prompt)."""

    key: str
    created_at: float = field(default_factory=time.time)
    last_hit_at: float = field(default_factory=time.time)
    hit_count: int = 0
    estimated_tokens: int = 0


class PromptCacheManager:
    """Tracks prompt cache performance across the session."""

    def __init__(self, ttl_seconds: int = 300):
        self.ttl_seconds = ttl_seconds
        self._entries: dict[str, CacheEntry] = {}
        self._lock = threading.Lock()

        # Aggregated counters
        self._total_hits = 0
        self._total_misses = 0
        self._estimated_tokens_saved = 0
        self._session_start = time.time()

    def register(self, key: str, estimated_tokens: int = 0) -> None:
        """Register a cacheable item."""
        with self._lock:
            self._entries[key] = CacheEntry(
                key=key,
                estimated_tokens=estimated_tokens,
            )

    def record_hit(self, key: str, tokens_read: int = 0) -> None:
        """Record a cache hit."""
        with self._lock:
            self._total_hits += 1
            self._estimated_tokens_saved += tokens_read

            entry = self._entries.get(key)
            if entry:
                entry.hit_count += 1
                entry.last_hit_at = time.time()

    def record_miss(self) -> None:
        """Record a cache miss."""
        with self._lock:
            self._total_misses += 1

    def is_stale(self, key: str) -> bool:
        """Check if a cache entry has exceeded TTL."""
        entry = self._entries.get(key)
        if not entry:
            return True
        age = time.time() - entry.created_at
        return age > self.ttl_seconds

    def get_stats(self) -> CacheStats:
        """Get current cache statistics."""
        with self._lock:
            total = self._total_hits + self._total_misses
            hit_rate = self._total_hits / max(total, 1)
            return CacheStats(
                hits=self._total_hits,
                misses=self._total_misses,
                ttl_seconds=self.ttl_seconds,
                estimated_tokens_saved=self._estimated_tokens_saved,
                estimated_cost_saved_usd=(
                    self._estimated_tokens_saved / 1_000_000 * 2.70
                ),
            )

    def reset(self) -> None:
        """Reset all counters (not the cache entries themselves)."""
        with self._lock:
            self._total_hits = 0
            self._total_misses = 0
            self._estimated_tokens_saved = 0
            self._session_start = time.time()

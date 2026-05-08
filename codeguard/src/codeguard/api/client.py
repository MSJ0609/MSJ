"""Anthropic API client wrapper with caching, retry, and streaming support."""

import json
import os
import time
from typing import Any, Optional

from anthropic import Anthropic, AnthropicError, APIStatusError, RateLimitError

from ..utils.logger import setup_logger

logger = setup_logger(__name__)


class AnthropicClient:
    """Wrapper around anthropic.Anthropic with production-grade features.

    Features:
    - Exponential backoff retry (3 attempts default)
    - Prompt caching via cache_control breakpoints
    - Structured JSON output parsing
    - Streaming support with chunk accumulation
    - Usage tracking (tokens, cache hits)
    """

    def __init__(
        self,
        model: str = "claude-sonnet-4-6",
        max_tokens: int = 4096,
        temperature: float = 0.2,
        timeout: int = 120,
        max_retries: int = 3,
        retry_base_delay: float = 2.0,
        cache_enabled: bool = True,
        api_key: Optional[str] = None,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.cache_enabled = cache_enabled

        api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._client = Anthropic(api_key=api_key, timeout=timeout)

        # Usage tracking
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.cache_hits = 0
        self.cache_misses = 0
        self.cache_write_tokens = 0

    def _build_messages(
        self,
        system_prompt: str,
        user_content: str,
        cache_system: bool = True,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Build messages with cache_control breakpoints.

        Returns (system, messages) where system has cache_control on the prompt
        block and the last user message has cache_control to set up the next turn.
        """
        system = system_prompt
        if self.cache_enabled and cache_system:
            # The system prompt is a single text block with cache_control
            pass  # We handle caching via the beta header at request time

        messages = [{"role": "user", "content": user_content}]

        return system, messages

    def send_message(
        self,
        system_prompt: str,
        user_content: str,
        cache_system: bool = True,
    ) -> dict[str, Any]:
        """Send a message to Claude and return the parsed JSON response.

        Args:
            system_prompt: The system prompt (cached if enabled).
            user_content: The user message with the diff/code to review.
            cache_system: Whether to apply cache control to the system prompt.

        Returns:
            Parsed JSON response dict.

        Raises:
            AnthropicError: After exhausting all retries.
        """
        last_error: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            try:
                response = self._make_request(system_prompt, user_content, cache_system)
                return self._parse_response(response)

            except RateLimitError as e:
                last_error = e
                if attempt < self.max_retries:
                    delay = self.retry_base_delay * (2**attempt)
                    logger.warning(
                        f"Rate limited (attempt {attempt + 1}/{self.max_retries + 1}), "
                        f"retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)

            except APIStatusError as e:
                if e.status_code >= 500 and attempt < self.max_retries:
                    delay = self.retry_base_delay * (2**attempt)
                    logger.warning(
                        f"Server error {e.status_code} (attempt {attempt + 1}/"
                        f"{self.max_retries + 1}), retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)
                    last_error = e
                else:
                    raise

            except AnthropicError as e:
                last_error = e
                if attempt < self.max_retries:
                    delay = self.retry_base_delay * (2**attempt)
                    logger.warning(
                        f"API error (attempt {attempt + 1}/{self.max_retries + 1}), "
                        f"retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)
                else:
                    raise

        raise AnthropicError(
            f"Request failed after {self.max_retries + 1} attempts. "
            f"Last error: {last_error}"
        )

    def _make_request(
        self,
        system_prompt: str,
        user_content: str,
        cache_system: bool,
    ) -> Any:
        """Make a single API request with cache control."""
        system_blocks: list[dict[str, Any]] = []

        if self.cache_enabled and cache_system:
            # Split: cache the system prompt, keep instructions dynamic
            system_blocks = [
                {
                    "type": "text",
                    "text": system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        else:
            system_blocks = [{"type": "text", "text": system_prompt}]

        user_blocks = [
            {
                "type": "text",
                "text": user_content,
                # Cache the last user message to prime the next turn
                **(
                    {"cache_control": {"type": "ephemeral"}}
                    if self.cache_enabled
                    else {}
                ),
            }
        ]

        response = self._client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            system=system_blocks,
            messages=[{"role": "user", "content": user_blocks}],
        )

        return response

    def send_message_streaming(
        self,
        system_prompt: str,
        user_content: str,
        cache_system: bool = True,
    ):
        """Send a message with streaming response.

        Yields text chunks as they arrive. Useful for showing progress in the CLI.
        """
        system_blocks: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": system_prompt,
                **(
                    {"cache_control": {"type": "ephemeral"}}
                    if (self.cache_enabled and cache_system)
                    else {}
                ),
            }
        ]

        user_blocks = [
            {
                "type": "text",
                "text": user_content,
            }
        ]

        try:
            with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                system=system_blocks,
                messages=[{"role": "user", "content": user_blocks}],
            ) as stream:
                for text in stream.text_stream:
                    yield text
        except AnthropicError as e:
            logger.error(f"Streaming error: {e}")
            raise

    def _parse_response(self, response: Any) -> dict[str, Any]:
        """Parse the API response and update usage stats."""
        # Track token usage
        usage = getattr(response, "usage", None)
        if usage:
            self.total_input_tokens += getattr(usage, "input_tokens", 0) or 0
            self.total_output_tokens += getattr(usage, "output_tokens", 0) or 0

            # Track cache metrics
            cache_input = getattr(usage, "cache_read_input_tokens", None) or 0
            cache_creation = getattr(usage, "cache_creation_input_tokens", None) or 0
            if cache_input > 0:
                self.cache_hits += 1
            else:
                self.cache_misses += 1
            self.cache_write_tokens += cache_creation

        # Extract text content
        content = response.content
        if not content:
            return {"issues": []}

        text = ""
        for block in content:
            if getattr(block, "type", "") == "text":
                text += getattr(block, "text", "")

        # Try to parse JSON
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Try to extract JSON from code blocks
            if "```json" in text:
                start = text.index("```json") + 7
                end = text.index("```", start)
                return json.loads(text[start:end].strip())
            elif "```" in text:
                start = text.index("```") + 3
                end = text.index("```", start)
                return json.loads(text[start:end].strip())
            elif "{" in text:
                start = text.index("{")
                end = text.rindex("}") + 1
                return json.loads(text[start:end])

            logger.warning(f"Failed to parse JSON from response: {text[:200]}...")
            return {"issues": [], "_parse_error": text[:500]}

    @property
    def cache_stats(self) -> dict[str, Any]:
        return {
            "hits": self.cache_hits,
            "misses": self.cache_misses,
            "hit_rate": (
                self.cache_hits / max(self.cache_hits + self.cache_misses, 1)
            ),
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }

    def estimate_cache_savings(self) -> float:
        """Estimate cost savings from prompt caching in USD.

        Cache reads are ~90% cheaper than base input tokens for Claude models.
        """
        saved = self.cache_hits * 2000  # rough avg cached tokens per hit
        # Sonnet pricing: $3/M input, $0.30/M cache read  → 90% savings
        return saved / 1_000_000 * (3.00 - 0.30)

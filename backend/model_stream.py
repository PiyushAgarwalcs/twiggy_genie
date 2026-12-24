"""Collect Groq stream chunks into complete, validated tool calls."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any


@dataclass
class StreamedCall:
    """A complete function call assembled from streamed fragments."""

    id: str = ""
    name: str = ""
    arguments: str = ""

    @property
    def function(self) -> SimpleNamespace:
        return SimpleNamespace(name=self.name, arguments=self.arguments)

    def model_dump(self) -> dict[str, object]:
        """Return the OpenAI-compatible tool message shape."""
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }


@dataclass
class StreamCollector:
    """Collect content, tool fragments and usage without executing partial calls."""

    content: str = ""
    calls: dict[int, StreamedCall] = field(default_factory=dict)
    usage: Any = None

    def add(self, chunk: Any) -> str:
        """Add a provider chunk and return its user-facing text fragment."""
        usage = getattr(chunk, "usage", None) or getattr(
            getattr(chunk, "x_groq", None), "usage", None
        )
        if usage is not None:
            self.usage = usage
        choices = getattr(chunk, "choices", [])
        if not choices:
            return ""
        delta = choices[0].delta
        fragment = getattr(delta, "content", None) or ""
        self.content += fragment
        for part in getattr(delta, "tool_calls", None) or []:
            call = self.calls.setdefault(part.index, StreamedCall())
            if getattr(part, "id", None):
                call.id += part.id
            function = getattr(part, "function", None)
            if function is not None:
                call.name += getattr(function, "name", None) or ""
                call.arguments += getattr(function, "arguments", None) or ""
        return str(fragment)

    def completion(self) -> Any:
        """Return the completion shape used by the agent loop."""
        calls = [self.calls[index] for index in sorted(self.calls)]
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=self.content, tool_calls=calls))
            ],
            usage=self.usage,
        )

"""RAG answer formatting and generation reused cleanly from Purvaja's implementation."""

from __future__ import annotations

import re
from typing import Callable


def clean_answer_formatting(answer: object) -> str:
    """Clean HTML line breaks and excess whitespace safely."""
    text = answer if isinstance(answer, str) else str(answer)

    # Convert HTML line breaks to regular newlines.
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)

    # Remove trailing spaces without changing word content.
    text = "\n".join(line.rstrip() for line in text.splitlines())

    # Prevent excessive blank lines.
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def generate_rag_answer(
    rag_prompt: str,
    llm_callable: Callable[[str], str],
    *,
    max_tokens: int | None = 550,
) -> str:
    """Generate an answer and clean common formatting artifacts."""
    if not isinstance(rag_prompt, str) or not rag_prompt.strip():
        raise ValueError("RAG prompt cannot be empty.")

    if not callable(llm_callable):
        raise TypeError("llm_callable must be a callable function.")

    generate_fn = getattr(llm_callable, "generate", None)
    if callable(generate_fn) and max_tokens is not None:
        try:
            answer = generate_fn(rag_prompt, max_tokens=max_tokens)
        except TypeError:
            answer = llm_callable(rag_prompt)
    else:
        answer = llm_callable(rag_prompt)
    return clean_answer_formatting(answer)

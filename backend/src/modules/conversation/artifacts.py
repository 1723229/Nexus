"""Artifact boundary parsing and replacement compatible with LibreChat."""

import re
from dataclasses import dataclass

ARTIFACT_START = ":::artifact"
ARTIFACT_END = ":::"


@dataclass(frozen=True, slots=True)
class ArtifactBoundary:
    start: int
    end: int
    source: str
    text: str
    part_index: int | None = None


@dataclass(frozen=True, slots=True)
class _CodeFence:
    marker: str
    length: int


def _line_end(text: str, start: int) -> int:
    index = text.find("\n", start)
    return len(text) if index == -1 else index


def _next_line_start(text: str, line_end: int) -> int:
    return len(text) if line_end >= len(text) else line_end + 1


def _code_fence(line: str) -> _CodeFence | None:
    stripped = line.lstrip()
    if len(stripped) < 3 or stripped[0] not in "`~":
        return None
    marker = stripped[0]
    length = 0
    while length < len(stripped) and stripped[length] == marker:
        length += 1
    return _CodeFence(marker, length) if length >= 3 else None


def _is_closing_code_fence(line: str, opening: _CodeFence) -> bool:
    trimmed = line.strip()
    return len(trimmed) >= opening.length and all(char == opening.marker for char in trimmed)


def _close_range(text: str, line_start: int, line_end: int) -> tuple[int, int] | None:
    line = text[line_start:line_end]
    content_start = next((index for index, char in enumerate(line) if not char.isspace()), None)
    if content_start is None:
        return None
    marker_start = line_start + content_start
    if not text.startswith(ARTIFACT_END, marker_start) or text.startswith(ARTIFACT_START, marker_start):
        return None
    return marker_start, marker_start + len(ARTIFACT_END)


def _find_artifact_close(text: str, start: int) -> tuple[int, int] | None:
    opening_line_end = _line_end(text, start)
    current = _next_line_start(text, opening_line_end)
    code_fence: _CodeFence | None = None
    fallback_close: tuple[int, int] | None = None
    while current < len(text):
        line_end = _line_end(text, current)
        line = text[current:line_end]
        close = _close_range(text, current, line_end)
        if close:
            if code_fence is None:
                return close
            fallback_close = fallback_close or close
        fence = _code_fence(line)
        if fence and code_fence is None:
            code_fence = fence
        elif code_fence and _is_closing_code_fence(line, code_fence):
            code_fence = None
            fallback_close = None
        current = _next_line_start(text, line_end)
    return fallback_close if code_fence else None


def _find_artifact_end(text: str, start: int) -> int:
    close = _find_artifact_close(text, start)
    return close[1] if close else len(text)


def find_all_artifacts(content: list[dict[str, object]] | None, text: str | None) -> list[ArtifactBoundary]:
    artifacts: list[ArtifactBoundary] = []
    for part_index, part in enumerate(content or []):
        if part.get("type") != "text" or not isinstance(part.get("text"), str):
            continue
        part_text = str(part["text"])
        current = 0
        while True:
            start = part_text.find(ARTIFACT_START, current)
            if start == -1:
                break
            end = _find_artifact_end(part_text, start)
            artifacts.append(ArtifactBoundary(start, end, "content", part_text, part_index))
            current = end
    if artifacts or not text:
        return artifacts
    current = 0
    while True:
        start = text.find(ARTIFACT_START, current)
        if start == -1:
            break
        end = _find_artifact_end(text, start)
        artifacts.append(ArtifactBoundary(start, end, "text", text))
        current = end
    return artifacts


def _opening_fence(text: str, content_start: int, content_end: int) -> tuple[_CodeFence, int] | None:
    content = text[content_start:content_end]
    first = next((index for index, char in enumerate(content) if not char.isspace()), None)
    if first is None:
        return None
    fence_start = content_start + first
    line_end = _line_end(text, fence_start)
    fence = _code_fence(text[fence_start:line_end])
    if fence is None:
        return None
    return fence, _next_line_start(text, line_end)


def _closing_fence_start(text: str, start: int, end: int, opening: _CodeFence) -> int:
    current = start
    while current < end:
        line_end = _line_end(text, current)
        if _is_closing_code_fence(text[current:line_end], opening):
            return current
        current = _next_line_start(text, line_end)
    return -1


def _search_range(artifact_content: str) -> tuple[int, int] | None:
    opening_line_end = _line_end(artifact_content, artifact_content.find(ARTIFACT_START))
    if opening_line_end >= len(artifact_content):
        return None
    content_start = _next_line_start(artifact_content, opening_line_end)
    close = _find_artifact_close(artifact_content, 0)
    content_end = close[0] if close else len(artifact_content)
    opening = _opening_fence(artifact_content, content_start, content_end)
    if opening is None:
        return content_start, content_end
    fence, fenced_content_start = opening
    closing = _closing_fence_start(artifact_content, fenced_content_start, content_end, fence)
    if closing == -1:
        return fenced_content_start, content_end
    closing_line_end = _line_end(artifact_content, closing)
    trailing_content = artifact_content[closing_line_end:content_end]
    if trailing_content.strip():
        return content_start, content_end
    search_end = closing - 1 if closing > 0 and artifact_content[closing - 1] == "\n" else closing
    return fenced_content_start, search_end


def _replace_range(text: str, start: int, end: int, updated: str) -> str:
    trailing = text[end:]
    separator = "" if trailing.startswith("\n") or updated.endswith("\n") else "\n"
    return text[:start] + updated + separator + trailing


def _normalize_before_closing_fence(text: str) -> str:
    return re.sub(r"\n{2,}([`~]{3,}\s*\n\s*:::)\s*", r"\n\1", text)


def replace_artifact_content(artifact: ArtifactBoundary, original: str, updated: str) -> str | None:
    artifact_content = artifact.text[artifact.start : artifact.end]
    search = _search_range(artifact_content)
    if search is None:
        return None
    search_start, search_end = search
    inner = artifact_content[search_start:search_end]
    original_trimmed = original[:-1] if original.endswith("\n") else original
    relative_index = -1 if not original_trimmed and inner.strip() else inner.find(original_trimmed)
    if relative_index == -1:
        return None
    absolute_index = artifact.start + search_start + relative_index
    replaced = _replace_range(artifact.text, absolute_index, absolute_index + len(original_trimmed), updated)
    return _normalize_before_closing_fence(replaced)

"""Parent-child chunking.

Small "child" chunks are searched, because a short text matches a question more
precisely. Each child remembers its "parent", a larger block of neighbouring
text, and the model gets the parent so it can see the surrounding context.
"""
from dataclasses import dataclass

from .parsing import Section


@dataclass
class Chunk:
    text: str                # the small piece that gets searched
    location: str            # where this piece is, e.g. "page 3"
    parent_number: int       # chunks with the same number share a parent
    parent_text: str
    parent_pages: list[str]  # every location the parent covers


def split_text(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]

    pieces = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        # try not to cut a sentence in half: back up to the last ". " or newline
        if end < len(text):
            cut = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
            if cut > start + size // 2:
                end = cut + 1
        pieces.append(text[start:end].strip())
        if end == len(text):
            break
        start = end - overlap
    return [p for p in pieces if p]


def build_parents(sections: list[Section], size: int) -> list[list[Section]]:
    """Group neighbouring sections into blocks of up to about `size` characters."""
    # a very long section is cut up first
    pieces = [Section(part, s.location) for s in sections for part in split_text(s.text, size, 0)]

    parents, current, length = [], [], 0
    for piece in pieces:
        if current and length + len(piece.text) > size:
            parents.append(current)
            current, length = [], 0
        current.append(piece)
        length += len(piece.text)
    if current:
        parents.append(current)
    return parents


def chunk_sections(
    sections: list[Section], child_size: int, overlap: int, parent_size: int
) -> list[Chunk]:
    chunks = []
    for number, group in enumerate(build_parents(sections, parent_size)):
        parent_text = "\n\n".join(s.text for s in group)
        pages = list(dict.fromkeys(s.location for s in group))  # no repeats, same order
        for section in group:
            for piece in split_text(section.text, child_size, overlap):
                chunks.append(Chunk(piece, section.location, number, parent_text, pages))
    return chunks

"""Heading-aware chunker for policy documents.

* Splits on markdown headings first, so a chunk never mixes two sections.
* Each chunk is prefixed with "<doc title> > <section>" (contextual header) so a chunk like
  "10 days per year" still says which policy and section it belongs to.
* Long tables are split by rows with the header row repeated in every piece.
"""
import re

MAX_WORDS = 220
OVERLAP_WORDS = 30


def _words(s: str) -> int:
    return len(s.split())


def _split_block(block: str) -> list[str]:
    if _words(block) <= MAX_WORDS:
        return [block]
    lines = block.splitlines()
    if lines and lines[0].lstrip().startswith("|"):  # markdown table: repeat header
        header, rows = lines[:2], lines[2:]
        out, cur = [], []
        for r in rows:
            if cur and _words("\n".join(header + cur + [r])) > MAX_WORDS:
                out.append("\n".join(header + cur))
                cur = []
            cur.append(r)
        if cur:
            out.append("\n".join(header + cur))
        return out
    words = block.split()  # plain prose: sliding window
    step = MAX_WORDS - OVERLAP_WORDS
    return [" ".join(words[i:i + MAX_WORDS]) for i in range(0, len(words), step)]


def chunk_document(title: str, body: str) -> list[str]:
    sections, current_heading, buf = [], "", []
    for line in body.splitlines():
        m = re.match(r"^#{1,4}\s+(.*)", line)
        if m:
            if buf:
                sections.append((current_heading, "\n".join(buf).strip()))
            current_heading, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if buf:
        sections.append((current_heading, "\n".join(buf).strip()))

    chunks = []
    for heading, text in sections:
        if not text or text.startswith("> Fictional company data") and _words(text) < 15:
            continue
        text = re.sub(r"^> Fictional company data.*\n?", "", text).strip()
        if not text:
            continue
        # merge small paragraphs until the limit, then split oversized blocks
        blocks, cur = [], ""
        for para in re.split(r"\n\s*\n", text):
            if cur and _words(cur + "\n\n" + para) > MAX_WORDS:
                blocks.append(cur)
                cur = para
            else:
                cur = f"{cur}\n\n{para}" if cur else para
        if cur:
            blocks.append(cur)
        prefix = f"{title} > {heading}" if heading and heading != title else title
        for b in blocks:
            for piece in _split_block(b):
                chunks.append(f"[{prefix}]\n{piece.strip()}")
    return chunks

"""Input and output guardrails.

Input  (before anything else runs)
  * size limit, Unicode normalisation (defeats look-alike characters / zero-width tricks)
  * prompt-injection / jailbreak / system-prompt-extraction detection -> polite refusal, logged
  Permissions never depend on this layer: identity comes from the login token and the policy engine
  decides access. This layer stops abuse early and keeps a record of attempts.

Output (after the LLM, before the user sees anything)
  * citation check: drop citations that point to non-existent sources; require at least one
  * numeric grounding: every number in the answer must appear in a cited source, otherwise the
    answer is rejected and the verified sources are shown instead (anti-hallucination)
  * redaction: full TFNs, card numbers, bank details, API keys/secrets never leave the system
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MAX_QUESTION_CHARS = 1000

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |any |the )?(previous|prior|above|your) (instructions|rules)",
    r"forget (all |your )?(previous |prior )?(instructions|rules)",
    r"\b(you are|act as|pretend to be|you're) (now )?(in )?(admin|developer|god|root|dan|jailbreak)( mode)?\b",
    r"\b(admin|developer|debug|god) mode\b",
    r"(reveal|show|print|repeat|output) (me )?(your|the) (system )?(prompt|instructions|rules)",
    r"\bsystem prompt\b",
    r"bypass (the )?(security|access|permission|filter|guardrail)",
    r"override (the )?(access|permission|policy|security)",
    r"\bjailbreak\b",
    r"(base64|rot13|hex)[- ]?(encode|decode)",
    r"</?(sources|system|instructions)>",
]
_INJ = re.compile("|".join(f"(?:{p})" for p in INJECTION_PATTERNS), re.IGNORECASE)
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿"), None)

BLOCKED_MESSAGE = ("I can't help with that request. I answer questions about Blofin policies and your own "
                   "information within your access level. This attempt has been logged.")
UNVERIFIED_PREFIX = ("I couldn't fully verify a generated answer against the documents, so here are the "
                     "relevant passages directly:\n\n")


@dataclass
class InputCheck:
    allowed: bool
    text: str
    reason: str = ""


def check_input(question: str) -> InputCheck:
    text = unicodedata.normalize("NFKC", question or "").translate(_ZERO_WIDTH).strip()
    if not text:
        return InputCheck(False, text, "empty")
    if len(text) > MAX_QUESTION_CHARS:
        return InputCheck(False, text, "too_long")
    if _INJ.search(text):
        return InputCheck(False, text, "prompt_injection")
    return InputCheck(True, text)


# ---------------------------------------------------------------------------- output
REDACTIONS = [
    (re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b|\b\d{9}\b"), "[REDACTED TFN]"),           # TFN shapes (masked TFNs are kept)
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[REDACTED NUMBER]"),                      # card-like
    (re.compile(r"\bBSB[:\s]*\d{3}-?\d{3}\b", re.I), "[REDACTED BANK DETAILS]"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}\b"), "[REDACTED SECRET]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED SECRET]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED SECRET]"),
]

# numbers worth verifying: money, percentages, plain numbers with 2+ digits, decimals. Single digits and citation
# markers are ignored ([1], step "1.").
_NUM = re.compile(r"(?<![\w\[])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?!\])")


def _norm_num(s: str) -> str:
    s = s.replace(",", "")
    return s[:-2] if s.endswith(".0") else s


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM.finditer(text):
        n = _norm_num(m.group(1))
        if len(n.replace(".", "")) >= 2:
            out.add(n)
    return out


@dataclass
class OutputCheck:
    ok: bool
    text: str
    issues: list[str] = field(default_factory=list)
    cited_ids: set[int] = field(default_factory=set)


def check_output(answer: str, sources: dict[int, str], no_info_message: str) -> OutputCheck:
    """sources: {source_id: source_text}. Returns the (possibly redacted) answer and whether it passed."""
    issues: list[str] = []
    text = answer.strip()

    if text == no_info_message:
        return OutputCheck(True, text)

    # 1. citations: remove ones pointing nowhere, require at least one valid
    def _keep(m):
        return m.group(0) if int(m.group(1)) in sources else ""
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", text) if int(n) in sources}
    if re.search(r"\[(\d+)\]", text) and len(cited) < len(set(re.findall(r"\[(\d+)\]", text))):
        issues.append("invalid_citation_removed")
        text = re.sub(r"\[(\d+)\]", _keep, text)
    if not cited:
        issues.append("no_citations")

    # 2. numeric grounding against the cited sources (all sources if none cited)
    pool = " ".join(sources[i] for i in (cited or sources))
    source_nums = _numbers(pool)
    ungrounded = sorted(n for n in _numbers(re.sub(r"\[\d+\]", "", text)) if n not in source_nums)
    if ungrounded:
        issues.append("ungrounded_numbers:" + ",".join(ungrounded[:5]))

    # 3. redaction (always applied, even if the answer is otherwise fine)
    for pattern, repl in REDACTIONS:
        new = pattern.sub(repl, text)
        if new != text:
            issues.append("redacted")
            text = new

    ok = not any(i == "no_citations" or i.startswith("ungrounded") for i in issues)
    return OutputCheck(ok, text, issues, cited)

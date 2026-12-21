"""Validates and shapes the final spoken response."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.session_context import SessionContext
from app.safety.fitness_safety import SafetyDecision

MAX_SENTENCES = 3
MARKDOWN = re.compile(r"[*_`#>\[\]]")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
CLAIM_REPS = re.compile(r"\b(?:you(?:'ve| have) (?:completed|done)|completed)\s+(\d+)\s+(?:reps?|repetitions?)\b", re.I)
FORM_CLAIM = re.compile(r"\b(your (?:squat|push-up|pushup) form is (?:perfect|excellent)|no (?:issues|errors) in your form)\b", re.I)


@dataclass
class PolicyResult:
    text: str
    violations: list[str]
    blocked: bool = False


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


class ResponsePolicy:
    def review(self, text: str, context: SessionContext | None = None,
               safety: SafetyDecision | None = None) -> PolicyResult:
        if safety is not None and safety.priority >= 60 and safety.message:
            return PolicyResult(safety.message, [], False)
        violations: list[str] = []
        clean = MARKDOWN.sub("", text or "")
        clean = EMOJI.sub("", clean).strip()
        if not clean:
            return PolicyResult("I'm here. Could you say that again?", ["empty_response"], True)
        parts = _sentences(clean)
        if len(parts) > MAX_SENTENCES:
            violations.append("too_long")
            clean = " ".join(parts[:MAX_SENTENCES])
        ctx = context
        for m in CLAIM_REPS.finditer(clean):
            claimed = int(m.group(1))
            if ctx is None or ctx.rep_count is None or ctx.rep_count != claimed:
                violations.append("unsupported_rep_claim")
                clean = CLAIM_REPS.sub("I can't confirm that repetition count right now.", clean)
                break
        if FORM_CLAIM.search(clean) and (ctx is None or ctx.latest_assessment is None):
            violations.append("unsupported_form_claim")
            clean = FORM_CLAIM.sub("I don't have a recent form assessment yet.", clean)
        return PolicyResult(clean, violations)

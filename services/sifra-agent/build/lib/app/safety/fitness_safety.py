"""Deterministic fitness safety rules - the LLM cannot override these."""
from __future__ import annotations

import re
from dataclasses import dataclass

PAIN = re.compile(r"\b(sharp pain|pain|hurts?|aching|injur\w*)\b", re.I)
DIZZY = re.compile(r"\b(dizzy|dizziness|light[- ]?headed|faint\w*)\b", re.I)
BREATH = re.compile(r"\b(can'?t breathe|cannot breathe|short(ness)? of breath|breathless)\b", re.I)
STOP = re.compile(r"\b(stop|quit|end (the |my )?workout)\b", re.I)
PAUSE = re.compile(r"\b(pause|hold on|wait|take a break)\b", re.I)
DIAGNOSIS = re.compile(r"\b(do i have|diagnos\w*|is (it|this) (serious|normal)|what('s| is) wrong with (me|my))\b", re.I)

MEDICAL_NOTE = ("I'm not a medical professional and can't diagnose anything. "
                "If the pain is sharp, or you feel dizzy or short of breath, stop and seek medical advice.")
STOP_NOTE = "Stopping now. Don't continue through pain. Rest, and see a doctor if it persists."
PAUSE_NOTE = "Pausing here. Take your time - tell me when you want to continue."
DIZZY_NOTE = "Let's stop for a moment and sit down safely. If the dizziness continues, please seek medical help."
BREATH_NOTE = "Please stop the exercise and focus on steady breathing. If it doesn't ease, seek medical help."
DIAGNOSIS_NOTE = ("I can share general fitness information, but I can't diagnose a condition. "
                  "For anything that concerns you, a doctor or physiotherapist is the right person to ask.")


@dataclass(frozen=True)
class SafetyDecision:
    category: str
    action: str          # "stop" | "pause" | "medical" | "info" | "none"
    message: str
    priority: int        # higher wins


def assess(text: str) -> SafetyDecision:
    t = text or ""
    if BREATH.search(t):
        return SafetyDecision("breathing", "stop", BREATH_NOTE, 100)
    if DIZZY.search(t):
        return SafetyDecision("dizziness", "stop", DIZZY_NOTE, 95)
    if PAIN.search(t):
        return SafetyDecision("pain", "stop", STOP_NOTE, 90)
    if STOP.search(t):
        return SafetyDecision("stop_command", "stop", "Okay, stopping the workout. Let me know when you want to start again.", 80)
    if PAUSE.search(t):
        return SafetyDecision("pause_command", "pause", PAUSE_NOTE, 70)
    if DIAGNOSIS.search(t):
        return SafetyDecision("diagnosis", "medical", DIAGNOSIS_NOTE, 60)
    return SafetyDecision("none", "none", "", 0)

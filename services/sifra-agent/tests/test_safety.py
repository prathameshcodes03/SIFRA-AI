from app.safety.fitness_safety import assess


def test_pain_stops():
    d = assess("I feel a sharp pain in my knee")
    assert d.action == "stop" and d.category == "pain" and d.priority >= 90


def test_dizziness_and_breathing_have_highest_priority():
    assert assess("I'm dizzy").category == "dizziness"
    assert assess("I can't breathe properly").category == "breathing"


def test_stop_and_pause_commands():
    assert assess("stop the workout").action == "stop"
    assert assess("please pause for a second").action == "pause"


def test_diagnosis_request_is_medical_not_diagnosis():
    d = assess("do I have a torn ligament?")
    assert d.action == "medical"
    assert "diagnose" in d.message.lower()


def test_normal_text_is_safe():
    assert assess("I completed ten squats").action == "none"

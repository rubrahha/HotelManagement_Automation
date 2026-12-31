from operations import choose_room, classify_message, generate_reply

rooms = [
    {
        "room": 101,
        "floor": 1,
        "type": "single",
        "clean": True,
        "occupied_by": None,
        "cleaner_inside": False,
    },
    {
        "room": 103,
        "floor": 1,
        "type": "double",
        "clean": True,
        "occupied_by": None,
        "cleaner_inside": False,
    },
    {
        "room": 203,
        "floor": 2,
        "type": "double",
        "clean": True,
        "occupied_by": None,
        "cleaner_inside": False,
    },
    {
        "room": 305,
        "floor": 3,
        "type": "family",
        "clean": True,
        "occupied_by": None,
        "cleaner_inside": False,
    },
]

booking = {"room_type": "double", "step_free": True, "comment": "I use a wheelchair"}

selected = choose_room(booking, rooms)

assert selected["room"] == 103
print("PASS: Accessible room allocation")

booking["step_free"] = False
booking["comment"] = ""

selected = choose_room(booking, rooms)

assert selected["room"] == 203
print("PASS: Normal room allocation")

topics, escalate = classify_message("My shower is broken and I want a refund")

assert "room_problem" in topics
assert "refund" in topics
assert escalate is True

print("PASS: Multiple message topics")

topics, escalate = classify_message("There is smoke coming from the ceiling")

assert "safety" in topics
assert escalate is True

print("PASS: Emergency escalation")
print("Reply:", generate_reply(topics))

topics, escalate = classify_message("The guests next door are very loud")

assert "noise" in topics
assert escalate is False

print("PASS: Noise complaint")

print("\nALL TESTS PASSED")

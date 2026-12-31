import re

ROOM_TYPES = {"single": 1, "double": 2, "family": 3}


def choose_room(booking, rooms, blocked=None):
    blocked = blocked or set()
    comment = str(booking.get("comment") or "").lower()

    required_type = ROOM_TYPES.get(str(booking.get("room_type", "single")).lower(), 1)

    step_free = booking.get("step_free", False) or any(
        word in comment
        for word in [
            "wheelchair",
            "step-free",
            "step free",
            "cannot climb stairs",
            "no stairs",
        ]
    )

    preferred_floor = None

    if any(
        x in comment
        for x in ["ground floor", "first floor", "low floor", "floor 1", "downstairs"]
    ):
        preferred_floor = 1
    elif any(x in comment for x in ["top floor", "highest floor", "floor 4"]):
        preferred_floor = 4
    else:
        match = re.search(r"floor\s*([1-4])", comment)
        if match:
            preferred_floor = int(match.group(1))

    candidates = []

    for room in rooms:
        if str(room["room"]) in blocked:
            continue

        if room.get("occupied_by"):
            continue

        if not room.get("clean"):
            continue

        if room.get("cleaner_inside"):
            continue

        floor = int(room["floor"])

        if step_free and floor != 1:
            continue

        capacity = ROOM_TYPES.get(str(room["type"]).lower(), 0)

        if capacity < required_type:
            continue

        score = 100

        # Avoid unnecessary room upgrades.
        score -= (capacity - required_type) * 10

        # Preserve accessible rooms where possible.
        if not step_free and floor == 1:
            score -= 15

        if preferred_floor == floor:
            score += 50

        if "high floor" in comment or "upper floor" in comment:
            score += floor * 10

        candidates.append((score, room))

    candidates.sort(key=lambda x: x[0], reverse=True)

    return candidates[0][1] if candidates else None


def norm(s):
    return str(s or "").lower().replace("’", "'").replace("-", " ")


def classify_message(s, render=None):
    s = norm(s)
    parts = {}

    def add(topic, pattern, answer):
        if topic in render if render is not None else re.search(pattern, s):
            parts[topic] = answer

    add(
        "safety",
        r"trapped|smoke|sparks?|sparking|fire\b|burning|gas smell|smell.*gas|shock|exposed|danger|unsafe|slip|hurt|injur|bleed|shattered|broken glass|emergency|fell\b|loose railing|water.*(?:socket|electric|light)|ceiling.*fall|can.t breathe|flood|won.t lock|can.t lock",
        "Please move to safety, avoid the hazard and call emergency services if needed. I am escalating this urgently.",
    )
    add(
        "refund",
        r"refund|money back|reimburs|compensat|discount|charge.*back|waive|credit.*bill|part of .*back|return .*money|pay.*back|overcharg",
        "I will refer the payment request to the manager for review. Only the manager can approve it.",
    )
    add(
        "room_problem",
        r"ducha|no funciona|poca agua|arreglar|broken|broke\b|won.t (?:work|turn|open|close|shut|lock|flush|start)|not working|doesn.t work|stopped working|isn.t working|leak|drip|clog|blocked|no (?:hot |cold )?water|no power|fix\b|repair|out of order|fault|stuck|sparking|socket|air con|heater|heating|shower|toilet|tap\b|sink\b|radiator|\bac\b|a/c|flicker|light.*out|electric|ceiling|lock.*(?:jam|work)|room.*(?:cold|hot)|flood",
        "I am sorry about the room issue. We will arrange a maintenance check.",
    )
    add(
        "noise",
        r"noise|noisy|loud|music|shout|party|partying|banging|can.t sleep|keeping .*awake|disturb",
        "Sorry for the disturbance. We will investigate and ask for quiet.",
    )
    add(
        "late_arrival",
        r"late.*(?:arriv|check in|reach)|arriv.*(?:late|after|night)|running late|delayed|delay\b|check in.*late|get there.*(?:late|after)|after midnight",
        "Thank you for letting us know about the delay. Please update reception with your arrival time.",
    )
    add(
        "early_checkin",
        r"early|before.*check|check in.*before|arriv.*morning|room.*sooner",
        "Early check-in depends on a clean room being available. Reception can check when you arrive.",
    )
    add(
        "lost_property",
        r"\blost\b|left (?:my|a |an |something|the |our )|forgot|missing|can.t find|misplaced|found a",
        "We will check lost property. Please share a description and where you last saw the item.",
    )
    if (
        (render is not None and "question" in render)
        or not parts
        or re.search(
            "breakfast (?:finish|start|time|served)|parking|wi ?fi|what time|directions|luggage|taxi|restaurant|checkout time",
            s,
        )
    ):
        parts["question"] = (
            "Please contact reception for the confirmed details. We will check for you."
        )
    if render is not None:
        return " ".join(parts.values())
    return list(parts), bool({"refund", "safety"} & parts.keys())


def generate_reply(topics):
    return classify_message("", render=topics)

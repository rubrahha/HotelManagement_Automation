import os, re, logging
from concurrent.futures import ThreadPoolExecutor
from operations import norm

pool = ThreadPoolExecutor(max_workers=2)
jobs = {}
SIZE = {"single": 1, "double": 2, "family": 3}


def minutes(s):
    m = re.search(r"(\d{1,2}):(\d\d)", str(s))
    if not m:
        return 2000
    h = int(m[1])
    suffix = str(s)[m.end() :].strip().lower()
    if suffix in ("am", "pm"):
        h = h % 12 + 12 * (suffix == "pm")
    return h * 60 + int(m[2])


def needs(b):
    s = norm(b.get("comment"))
    has = lambda pat: bool(re.search(pat, s))
    size = SIZE.get(norm(b.get("room_type")), 1)
    if has(r"family room|two children|both kids|\b(?:three|four|3|4) of us|bunk beds"):
        size = 3
    elif has(
        r"bigger|larger|extra bed|more space|joining|coming with|plus one|two of us|double bed|another person|bringing my|room for two|won.t fit|too small"
    ):
        size = min(3, size + 1)
    elif has("double room|twin beds"):
        size = max(2, size)
    floors = {1, 2, 3, 4}
    if not has("nothing above|not above") and has(
        "up high|higher floor|high floor|upper floor|above the second"
    ):
        floors &= {3, 4}
    if has("lower floor|low floor|near the ground"):
        floors &= {1, 2}
    for i, n in enumerate(["first|ground", "second", "third", "fourth|top|highest"], 1):
        if has(
            rf"(?:{n}) (?:floor|level)|(?:floor|level) {i}\b|\b{i}(?:st|nd|rd|th) floor"
        ):
            if has(
                rf"(?:nothing above|no higher than|at most|not above) (?:the )?(?:{n}) floor"
            ):
                floors &= set(range(1, i + 1))
            elif has(
                rf"(?:nothing below|no lower than|at least|not below) (?:the )?(?:{n}) floor"
            ):
                floors &= set(range(i, 5))
            elif has(
                rf"(?:avoid|except|not on|anything but|away from|no) (?:the )?(?:(?:{n}) floor|floor {i})"
            ):
                floors.discard(i)
            else:
                floors &= {i}
    if b.get("step_free") or has(
        r"wheelchair|step free|no stairs|can.t .*stairs|cannot .*stairs|avoid .*stairs|walking frame|without .*stairs|mobility|struggle .*stairs"
    ):
        floors = {1}
    pref = 0
    job = jobs.get((s, b.get("room_type")))
    if job and job.done():
        ai = job.result()
        size = max(size, SIZE.get(ai.get("minimum_room_type"), 1))
        low, high = ai.get("minimum_floor"), ai.get("maximum_floor")
        if low in range(1, 5) and high in range(1, 5) and low <= high:
            floors = floors.intersection(range(low, high + 1)) or floors
        pref = ai.get("preferred_floor", 0)
        if ai.get("step_free") is True:
            floors = {1}
    return size, floors, pref


def interpret(comment, kind):
    try:
        from ai_engine import understand_preference

        return understand_preference(comment, kind)
    except Exception as e:
        logging.warning("Using local preferences (%s)", type(e).__name__)
        return {}


def prepare(b):
    key = (norm(b.get("comment")), b.get("room_type"))
    if key[0] and key[1] in SIZE and os.getenv("GEMINI_API_KEY") and key not in jobs:
        jobs[key] = pool.submit(interpret, *key)


def intelligent_room(booking, rooms, blocked=None, future=()):
    usable = [
        r
        for r in rooms
        if r.get("clean")
        and not r.get("occupied_by")
        and not r.get("cleaner_inside")
        and str(r["room"]) not in (blocked or set())
    ]

    def options(b):
        size, floors, pref = needs(b)

        def rank(r):
            return (
                r["floor"] != pref,
                SIZE[r["type"]] - size,
                int(r["floor"]) == 1,
                int(r["room"]),
            )

        return sorted(
            [
                r
                for r in usable
                if int(r["floor"]) in floors and SIZE.get(r["type"], 0) >= size
            ],
            key=rank,
        )

    # Find alternate allocations for future guests without making speculative API assignments.
    sets = [options(booking)] + [
        options(b) for b in future if b.get("room_type") in SIZE
    ]
    if not sets[0]:
        return None
    owners = {}

    def place(i, seen):
        for r in sorted(sets[i], key=lambda r: r["room"] in owners):
            n = r["room"]
            if n in seen:
                continue
            seen.add(n)
            if n not in owners or place(owners[n], seen):
                owners[n] = i
                return True
        return False

    for i in sorted(range(len(sets)), key=lambda i: (i != 0, len(sets[i]))):
        place(i, set())
    return next(r for r in sets[0] if owners.get(r["room"]) == 0)

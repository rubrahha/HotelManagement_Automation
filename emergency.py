import logging, os, re, time
from concurrent.futures import ThreadPoolExecutor
from intelligent_rooms import intelligent_room, minutes, SIZE
from operations import norm

worker = ThreadPoolExecutor(max_workers=1)


def parse_ai(text):
    from ai_engine import understand_notice

    return understand_notice(text)


def number(s):
    return {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}.get(
        s, int(s) if s.isdigit() else 0
    )


def notice(text):
    s = norm(text)
    f = re.search(
        r"(?:floor|level) (\d|one|two|three|four)|(?:first|second|third|fourth|ground) floor",
        s,
    )
    floor = (
        number(f[1])
        if f and f[1]
        else (
            dict(first=1, second=2, third=3, fourth=4, ground=1)[f[0].split()[0]]
            if f
            else None
        )
    )
    ids = set(map(int, re.findall(r"\b[1-4]0[1-5]\b", s)))
    count = re.search(r"\b(\d+|one|two|three|four|five) (?:[a-z]+ ){0,5}rooms?\b", s)
    kind = next((k for k in SIZE if k in s), None)
    evacuate = bool(
        re.search(
            "evacuat|vacate|clear (?:the |all )?floor|out of service|move (?:all |every|the guests)|no guests|nobody|must be empty|cannot be used|closed",
            s,
        )
    )
    end = minutes(s)
    times = re.findall(r"\d{1,2}:\d\d", s)
    duration = re.search(r"for (one|two|three|four|five|an|\d+) (hour|minute)", s)
    if len(times) > 1:
        end = minutes(times[-1])
    elif duration:
        end += (number(duration[1]) or 1) * (60 if duration[2] == "hour" else 1)
    if ids and "above and below" in s and "every floor" in s:
        ids = {floor_no * 100 + room % 100 for room in ids for floor_no in range(1, 5)}
        evacuate = True
    if "stay empty today" in s:
        end = 22 * 60
    if ids:
        floor = kind = None
        count = None
    return dict(
        end=end,
        repair=bool(re.search(r"repair|fix |maintenance work", s)),
        ids=ids,
        floor=floor,
        kind=kind,
        count=(
            number(count[1]) if count else len(ids) or (5 if evacuate and floor else 0)
        ),
        deadline=minutes(s),
        evacuate=evacuate,
    )


def reserved(rooms, n, now):
    if not n or now > n["end"]:
        return set()
    eligible = [
        r
        for r, d in rooms.items()
        if (not n["ids"] or r in n["ids"])
        and (not n["floor"] or r // 100 == n["floor"])
        and (not n["kind"] or d["type"] == n["kind"])
    ]
    eligible.sort(
        key=lambda r: (
            bool(rooms[r].get("occupied_by")),
            not rooms[r]["clean"],
            r < 200,
            -r,
        )
    )
    return set(eligible[: n["count"]])


class EmergencyManager:
    def __init__(self):
        self.rooms = set()
        self.repaired = set()
        self.plan = None
        self.job = None

    def receive(self, text):
        self.plan = notice(text)
        self.repaired.clear()
        self.started = time.monotonic()
        # Explicit room numbers take priority over inferred floors.
        if os.getenv("GEMINI_API_KEY"):
            self.job = worker.submit(parse_ai, text)
        logging.warning("Local notice plan %s", self.plan)

    def execute(self, agent):
        if not self.plan:
            return
        n = self.plan
        if self.job and self.job.done():
            try:
                ai = self.job.result()
                logging.warning("AI notice review: %s", ai.get("summary"))
                if not n["ids"] and not n["count"]:
                    n["ids"] = {
                        int(x)
                        for x in ai.get("affected_rooms", [])
                        if re.fullmatch(r"[1-4]0[1-5]", str(x))
                    }
                    if not n["ids"]:
                        n["ids"] = {
                            100 * f + i
                            for f in ai.get("affected_floors", [])
                            if f in range(1, 5)
                            for i in range(1, 6)
                        }
                    n["count"] = len(n["ids"])
                if ai.get("keep_empty_until"):
                    n["end"] = max(n["end"], minutes(ai["keep_empty_until"]))
                n["repair"] |= ai.get("repair_rooms") is True
                n["evacuate"] |= ai.get("relocate_guests") is True
            except Exception as exc:
                logging.warning("Using local notice plan (%s)", type(exc).__name__)
            self.job = None
        now = minutes(agent.hotel_time)
        if now > n["end"]:
            agent.blocked.difference_update(self.rooms)
            self.rooms.clear()
            self.plan = None
            return
        rooms = {int(r["room"]): r for r in agent.rooms}
        if not self.rooms:
            self.rooms = set(map(str, reserved(rooms, n, now)))
        if not self.rooms or len(self.rooms) < n["count"]:
            logging.critical("NOTICE NEEDS MANUAL REVIEW: %s", n)
        agent.blocked.update(self.rooms)
        for room in agent.rooms:

            rid = str(room["room"])

            if rid not in self.rooms:
                continue

            if room.get("occupied_by") and n["evacuate"]:

                booking = next(
                    (
                        b
                        for b in agent.bookings.values()
                        if (
                            str(b.get("booking_id")) == str(room["occupied_by"])
                            or b.get("guest") == room["occupied_by"]
                        )
                    ),
                    None,
                )

                if not booking:
                    logging.warning("Cannot identify occupant: %s", rid)
                    continue

                destination = intelligent_room(
                    booking,
                    agent.rooms,
                    agent.blocked | agent.repairs | set(map(str, agent.repair_queue)),
                )

                if not destination:
                    continue

                if agent.action(
                    agent.api.assign, booking["booking_id"], destination["room"]
                ):

                    destination["occupied_by"] = booking["booking_id"]

                    booking["room"] = destination["room"]

                    room["occupied_by"] = None
                    room["clean"] = False

                    logging.info("EMERGENCY MOVE: %s to %s", rid, destination["room"])

            if n["repair"] and rid not in self.repaired and rid not in agent.repairs:
                agent.queue_repair(room["room"], urgent=True)

        ready = (
            bool(self.rooms)
            and len(self.rooms) >= n["count"]
            and (not n["repair"] or self.rooms <= self.repaired)
            and all(
                not r.get("occupied_by")
                and r.get("clean")
                and not r.get("cleaner_inside")
                for r in agent.rooms
                if str(r["room"]) in self.rooms
            )
        )

        logging.info("NOTICE READINESS: %s", ready)

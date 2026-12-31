import time
import json
import logging
import requests

from hotel_api import HotelAPI
from intelligent_rooms import intelligent_room, prepare, minutes
from emergency import EmergencyManager
from operations import classify_message, generate_reply

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("hotel_v3.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)


class HotelAgent:

    def __init__(self):
        self.api = HotelAPI()
        self.cursor = 0
        self.emergency = EmergencyManager()
        self.bookings = {}
        self.rooms = []
        self.waiting = {}
        self.cleaning = set()
        self.repairs = set()
        self.repair_queue = []
        self.messages = {}
        self.blocked = set()
        self.seen = set()
        self.hotel_time = None
        self.closed = set()
        self.pending_faults = {}

    def sync_bookings(self):
        response = self.api.bookings()
        logging.info(
            "BOOKING REPORT | Keys: %s | Count: %s",
            list(response.keys()),
            len(response.get("bookings", [])),
        )

        for booking in response.get("bookings", []):
            bid = str(booking["booking_id"])

            if bid not in self.bookings:
                self.bookings[bid] = booking
            else:
                for key, value in booking.items():
                    if (
                        key not in self.bookings[bid]
                        or self.bookings[bid][key] is None
                        or self.bookings[bid][key] == ""
                    ):
                        self.bookings[bid][key] = value

        for b in self.bookings.values():
            if b.get("status") not in ("cancelled", "checked_out"):
                prepare(b)

    def sync_rooms(self):
        response = self.api.rooms()
        self.rooms = response.get("rooms", [])

        self.hotel_time = response.get("hotel_time", self.hotel_time)

        active = {str(r["room"]) for r in self.rooms if r.get("cleaner_inside")}

        self.cleaning = active
        for bid in list(self.pending_faults):
            b = self.bookings.get(bid, {})
            for room in self.rooms:
                who = room.get("occupied_by")
                if who and (str(who) == bid or who == b.get("guest")):
                    self.queue_repair(room["room"], self.pending_faults[bid])
                    del self.pending_faults[bid]
                    break

    def action(self, method, *args, **kwargs):
        try:
            result = method(*args, **kwargs)

            if result.get("error") or result.get("success") is False:
                logging.warning("Action rejected: %s", result)
                return False

            logging.info("%s %s | SUCCESS", method.__name__.upper(), args)

            return True

        except requests.RequestException as error:
            logging.warning("Action failed: %s", error)
            return False

    def get_booking(self, booking_id):
        return self.bookings.get(str(booking_id))

    def assign_waiting(self):
        for bid in sorted(self.waiting, key=lambda k: minutes(self.waiting[k])):
            if minutes(self.hotel_time) - minutes(self.waiting[bid]) >= 30:
                logging.error("Arrival timed out: %s", bid)
                del self.waiting[bid]
                continue

            booking = self.get_booking(bid)

            if any(
                str(r.get("occupied_by")) == bid
                or (
                    booking
                    and booking.get("guest")
                    and r.get("occupied_by") == booking["guest"]
                )
                for r in self.rooms
            ):
                self.waiting.pop(bid, None)
                continue

            if not booking or not booking.get("room_type"):
                logging.warning("Missing booking details: %s", bid)
                continue

            room = intelligent_room(
                booking,
                self.rooms,
                self.blocked | self.repairs | set(map(str, self.repair_queue)),
                future=[
                    b
                    for k, b in self.bookings.items()
                    if k != bid
                    and b.get("status") not in ("cancelled", "checked_out", "staying")
                    and not b.get("room")
                    and (
                        k in self.waiting
                        or minutes(b.get("arrival_time")) >= minutes(self.hotel_time)
                    )
                ],
            )

            if room is None:
                logging.warning("No suitable room for %s", bid)
                continue

            room_number = room["room"]

            if self.action(self.api.assign, booking["booking_id"], room_number):
                booking["room"] = room_number
                booking["status"] = "staying"

                room["occupied_by"] = bid

                self.waiting.pop(bid, None)

                logging.info("CHECK-IN | Booking %s | Room %s", bid, room_number)

    def schedule_cleaning(self):
        active = sum(bool(r.get("cleaner_inside")) for r in self.rooms)

        available = max(0, 2 - active)

        for room in sorted(
            self.rooms, key=lambda r: str(r["room"]) not in self.blocked
        ):

            if available <= 0:
                break

            rid = str(room["room"])

            if (
                not room.get("clean")
                and not room.get("occupied_by")
                and not room.get("cleaner_inside")
                and rid not in self.cleaning
                and rid not in self.repairs
            ):

                if self.action(self.api.clean, room["room"]):
                    self.cleaning.add(rid)
                    room["cleaner_inside"] = True
                    available -= 1

    def schedule_repairs(self):
        if self.repairs:
            return

        if not self.repair_queue:
            return

        room = self.repair_queue[0]

        if self.action(self.api.repair, room):
            self.repairs.add(str(room))
            self.repair_queue.pop(0)

    def queue_repair(self, room, urgent=False):
        if room is None:
            return

        if str(room) in self.repairs:
            return

        if room in self.repair_queue:
            return

        if urgent:
            self.repair_queue.insert(0, room)
        else:
            self.repair_queue.append(room)

    def handle_message(self, data):
        mid = data.get("message_id")
        text = data.get("text", "")

        topics, escalate = classify_message(text)

        reply = generate_reply(topics)

        if "room_problem" in topics and not data.get("_queued"):
            bid = str(data["booking_id"])
            b = self.bookings.get(bid, {})
            for room in self.rooms:
                who = room.get("occupied_by")
                if who and (str(who) == bid or who == b.get("guest")):
                    self.queue_repair(room["room"], "safety" in topics)
                    break
            else:
                self.pending_faults[bid] = "safety" in topics
            data["_queued"] = True

        if self.action(self.api.reply, mid, reply, topics, escalate):
            self.messages.pop(str(mid), None)

        logging.info("MESSAGE | %s | Topics: %s | Escalate: %s", mid, topics, escalate)

    def handle_notice(self, data):
        text = data.get("text", "")

        logging.critical(
            "\n" + "=" * 60 + "\nURGENT HOTEL NOTICE\n" + text + "\n" + "=" * 60
        )

        self.emergency.receive(text)
        with open("notice.txt", "a", encoding="utf-8") as file:
            file.write(str(self.hotel_time) + "\n" + text + "\n\n")

    def handle_event(self, event):

        event_type = event.get("type")
        data = event.get("data") or {}

        bid = str(data.get("booking_id", ""))

        logging.info(
            "EVENT | %s | %s", event_type, json.dumps(data, ensure_ascii=False)
        )

        if event_type == "booking.created":
            booking = data.get("booking", data)
            bid = str(booking.get("booking_id", bid))

            self.bookings.setdefault(bid, {}).update(booking)

            self.closed.discard(bid)
            prepare(self.bookings[bid])

        elif event_type == "booking.changed":
            changes = data.get("changes", data)

            if isinstance(changes, dict):
                self.bookings.setdefault(bid, {}).update(changes)
                prepare(self.bookings[bid])

        elif event_type == "booking.cancelled":
            self.waiting.pop(bid, None)
            self.closed.add(bid)
            self.pending_faults.pop(bid, None)
            self.bookings.setdefault(bid, {"booking_id": bid})
            if bid in self.bookings:
                self.bookings[bid]["status"] = "cancelled"

        elif event_type == "guest.arrived":
            if bid not in self.closed:
                self.waiting.setdefault(
                    bid, event.get("occurred_at") or self.hotel_time
                )

        elif event_type == "guest.checked_out":
            self.waiting.pop(bid, None)
            self.closed.add(bid)
            self.pending_faults.pop(bid, None)
            self.bookings.setdefault(bid, {"booking_id": bid})
            if bid in self.bookings:
                self.bookings[bid]["status"] = "checked_out"
                self.bookings[bid]["room"] = None

        elif event_type == "cleaning.finished":
            self.cleaning.discard(str(data["room"]))

        elif event_type == "repair.finished":
            self.repairs.discard(str(data["room"]))
            self.emergency.repaired.add(str(data["room"]))

        elif event_type == "message.received":
            self.messages[str(data["message_id"])] = data

        elif event_type == "notice":
            self.handle_notice(data)

    def poll_events(self):
        while True:
            response = self.api.events(self.cursor)
            events = response.get("events", [])

            for event in events:
                eid = str(event.get("event_id"))

                if eid not in self.seen:
                    self.handle_event(event)
                    self.seen.add(eid)

            next_cursor = response.get("next", self.cursor)

            if next_cursor == self.cursor:
                break

            self.cursor = next_cursor

            if len(events) < 50:
                break

    def run(self, wait=False):

        logging.info("HotelAI Agent starting")

        next_report = 0

        while True:
            try:
                status = self.api.status()

                self.hotel_time = status.get("hotel_time")

                if status.get("finished") is True or status.get("status") in [
                    "finished",
                    "completed",
                    "ended",
                ]:
                    if wait:
                        logging.info(
                            "Waiting for a new day. Start practice on the portal."
                        )
                        time.sleep(2)
                        continue
                    logging.info("Hotel day completed")
                    break

                wait = False
                self.poll_events()

                if time.monotonic() >= next_report:
                    try:
                        self.sync_bookings()
                        next_report = time.monotonic() + 16
                    except (requests.RequestException, ValueError, KeyError) as exc:
                        logging.warning("Report refresh failed: %s", exc)
                        next_report = time.monotonic() + 1
                if any(
                    not self.bookings.get(k, {}).get("room_type") for k in self.waiting
                ):
                    next_report = min(next_report, time.monotonic() + 2)

                self.sync_rooms()

                for message in list(self.messages.values()):
                    self.handle_message(message)

                self.emergency.execute(self)
                self.assign_waiting()
                self.schedule_repairs()
                self.schedule_cleaning()

                logging.info(
                    "TIME %s | Waiting: %s | Cleaning: %s "
                    "| Repairs: %s | Messages: %s",
                    self.hotel_time,
                    len(self.waiting),
                    len(self.cleaning),
                    len(self.repairs),
                    len(self.messages),
                )

                time.sleep(0.5)

            except requests.RequestException as error:
                if error.response is not None and error.response.status_code in (
                    401,
                    403,
                ):
                    logging.error("Check HOTEL_API_KEY in .env")
                    break
                logging.error("API error: %s", error)
                time.sleep(0.65)

            except KeyboardInterrupt:
                logging.info("Agent stopped manually")
                break

            except Exception:
                logging.exception("Unexpected error")
                time.sleep(1)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--wait", action="store_true", help="Wait until the portal opens a hotel day"
    )
    args = parser.parse_args()
    HotelAgent().run(args.wait)

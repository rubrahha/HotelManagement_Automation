import unittest, os, logging
from unittest.mock import Mock
from agent_v3 import HotelAgent
from intelligent_rooms import intelligent_room, minutes
from operations import classify_message, generate_reply


def room(n, who=None):
    return dict(
        room=n,
        floor=n // 100,
        type=["", "single", "single", "double", "double", "family"][n % 10],
        occupied_by=who,
        clean=True,
        cleaner_inside=False,
    )


def booking(k, **kw):
    return dict(booking_id=k, room_type="single", status="expected", **kw)


class Tests(unittest.TestCase):
    def setUp(self):
        os.environ.update(HOTEL_API_KEY="offline", GEMINI_API_KEY="")
        self.a = a = HotelAgent()
        a.hotel_time = "14:05"
        a.rooms = [room(f * 100 + i) for f in range(1, 5) for i in range(1, 6)]
        a.api.request = Mock(return_value={})

    def test_vertical_closure(self):
        a = self.a
        a.emergency.receive("Room 204 and rooms directly above and below on every floor must be empty by 16:57 and stay empty today.")
        a.hotel_time = "18:15"
        a.emergency.execute(a)
        self.assertEqual(a.blocked, {"104", "204", "304", "404"})

    def test_pages(self):
        a = self.a
        a.handle_event(
            dict(
                type="booking.changed", data=dict(booking_id="X", arrival_time="14:00")
            )
        )
        a.handle_event(
            dict(type="guest.arrived", occurred_at="14:02", data=dict(booking_id="X"))
        )
        a.api.request.side_effect = [
            dict(page=1, pages=2, bookings=[booking(str(i)) for i in range(8)]),
            dict(
                page=2,
                pages=2,
                bookings=[
                    booking(
                        "X",
                        arrival_time="16:00",
                        comment="My father uses a wheelchair.",
                    )
                ],
            ),
            {},
        ]
        a.sync_bookings()
        self.assertEqual(a.bookings["X"]["arrival_time"], "14:00")
        a.assign_waiting()
        self.assertEqual(a.bookings["X"]["room"], 101)
        self.assertFalse(a.waiting)
        self.assertEqual(a.api.request.call_args_list[1].kwargs["params"], {"page": 2})

    def test_duplicates(self):
        a = self.a
        a.api.request.return_value = dict(page=1, pages=2, bookings=[booking("A")])
        with self.assertRaises(ValueError):
            a.sync_bookings()
        self.assertFalse(a.bookings)

    def test_rooms(self):
        b = booking(
            "A",
            comment="My sister is joining me now, so we need a bigger bed than I booked.",
        )
        self.assertEqual(intelligent_room(b, self.a.rooms)["type"], "double")
        b["comment"] = "nothing above the second floor please"
        self.assertEqual(intelligent_room(b, [room(101), room(301)])["room"], 101)
        self.assertEqual(minutes("1:50pm"), 830)
        self.assertIsNone(intelligent_room(booking("A", step_free=True), [room(201)]))
        self.assertEqual(
            intelligent_room(
                booking("A"),
                [room(101), room(205)],
                future=[booking("B", step_free=True)],
            )["room"],
            205,
        )

    def test_no_moves(self):
        a = self.a
        a.rooms[0]["occupied_by"] = "X"
        a.waiting = {"X": "14:00"}
        a.assign_waiting()
        a.api.request.assert_not_called()

    def test_inspection(self):
        a = self.a
        a.rooms = [room(305, "X"), room(404, "Y"), room(201), room(202)]
        a.bookings = {k: booking(k) for k in "XY"}
        a.emergency.receive(
            "Rooms 305 and 404 must be empty and clean at 16:50 and stay that way for one hour."
        )
        a.emergency.execute(a)
        a.schedule_cleaning()
        self.assertEqual(a.cleaning, {"305", "404"})
        self.assertEqual(a.api.request.call_count, 4)
        a.hotel_time = "17:30"
        a.emergency.execute(a)
        self.assertTrue(a.blocked)
        a.hotel_time = "17:51"
        a.emergency.execute(a)
        self.assertFalse(a.blocked)

    def test_topics(self):
        for msg, topics in [
            ("Flight delayed", "late_arrival"),
            ("La ducha no funciona", "room_problem"),
            ("I left my jacket in the breakfast area", "lost_property"),
            ("No hot water. What time does breakfast finish?", "room_problem question"),
            ("Can we get in before check-in?", "early_checkin"),
            ("Burning smell from the power socket", "safety room_problem"),
            ("Approve my refund", "refund"),
        ]:
            t, e = classify_message(msg)
            self.assertEqual(set(t), set(topics.split()))
            self.assertEqual(e, bool(set(t) & {"safety", "refund"}))
            self.assertNotIn("approved", generate_reply(t))

    def test_cleaning(self):
        a = self.a
        for r in a.rooms:
            r["clean"] = False
        a.rooms[0]["occupied_by"] = "X"
        a.schedule_cleaning()
        self.assertEqual(a.cleaning, {"102", "103"})

    def test_retry(self):
        a = self.a
        a.waiting = {"X": "14:01"}
        a.bookings = {"X": booking("X")}
        a.api.request.side_effect = [{"success": False}, {}]
        a.assign_waiting()
        self.assertIn("X", a.waiting)
        a.assign_waiting()
        self.assertFalse(a.waiting)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    unittest.main(verbosity=2)

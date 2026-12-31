import os
import time
import requests
from dotenv import load_dotenv

from pathlib import Path
import logging
from getpass import getpass

root = Path(__file__).resolve().parent
load_dotenv(root / ".env")


class HotelAPI:
    def __init__(self):
        self.base_url = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
        key = os.getenv("HOTEL_API_KEY") or getpass("Hotel key (hidden): ").strip()
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        )
        self.last_request = 0

    def request(self, method, endpoint, **kwargs):
        elapsed = time.monotonic() - self.last_request
        if elapsed < 0.25:
            time.sleep(0.25 - elapsed)

        self.last_request = time.monotonic()

        response = self.session.request(
            method,
            f"{self.base_url}/{endpoint.lstrip('/')}",
            timeout=4,
            allow_redirects=False,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def status(self):
        return self.request("GET", "/status")

    def rooms(self):
        return self.request("GET", "/rooms")

    def bookings(self):
        report = self.request("GET", "/bookings")
        first = int(report.get("page", 1))
        pages = int(report.get("pages", 1))
        rows = {str(b["booking_id"]): b for b in report["bookings"]}
        for page in range(first + 1, first + pages):
            part = self.request("GET", "/bookings", params={"page": page})
            if int(part.get("page", page)) != page:
                raise ValueError(f"Server ignored requested booking page {page}")
            if part.get("report_time") != report.get("report_time"):
                raise ValueError("Report changed during pagination, refreshing")
            previous = len(rows)
            rows.update((str(b["booking_id"]), b) for b in part["bookings"])
            if len(rows) == previous and part["bookings"]:
                raise ValueError(f"Duplicate booking page {page}")
        logging.info("BOOKINGS | pages=%d unique=%d", pages, len(rows))
        return {**report, "bookings": list(rows.values())}

    def events(self, after=0):
        return self.request("GET", "/events", params={"after": after})

    def assign(self, booking_id, room):
        return self.request(
            "POST", "/assign", json={"booking_id": booking_id, "room": room}
        )

    def clean(self, room):
        return self.request("POST", "/clean", json={"room": room})

    def repair(self, room):
        return self.request("POST", "/repair", json={"room": room})

    def reply(self, message_id, text, topics, escalate=False):
        return self.request(
            "POST",
            "/reply",
            json={
                "message_id": message_id,
                "text": text,
                "topics": topics,
                "escalate": escalate,
            },
        )

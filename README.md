# Hotel Management Automation

Python agent for a 20-room hotel simulation. It combines live events with an hourly booking report to assign suitable rooms, dispatch staff and respond to guests.

## Run locally in PowerShell

Use Python 3.10 or later. The offline tests use mock API responses and require no credentials.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe test_operations.py
.\.venv\Scripts\python.exe test_v3.py
```

Create a local `.env` with HOTEL_API_KEY and optionally GEMINI_API_KEY. Keep it private. With Gemini enabled, comments and notices are sent to Google for interpretation. Local rules work without Gemini.

```powershell
.\.venv\Scripts\python.exe agent_v3.py --wait
```

Start one instance and open the practice day in the assessment portal. An active day triggers real simulation actions immediately. The portal controls the session. Monitor hotel_v3.log and notice.txt locally. Restarting replays earlier events, so check for repeated actions.

## Design

- hotel_api.py spaces requests and fetches every page of the booking report.
- agent_v3.py deduplicates event IDs, tracks waiting guests and schedules two cleaners and one repair person.
- intelligent_rooms.py matches guests to clean rooms while considering future bookings, room size and accessibility.
- operations.py classifies messages and escalates safety and refund requests. Only a manager can approve refunds.
- ai_engine.py and emergency.py interpret comments and notices. The operator should review ambiguous instructions and deadlines.

## Assessment and follow-up

Practice improved from 38 to 67 to 100. The final simulation scored 85/100 with manual intervention during the water leak. Two assignments targeted a restricted room and one additional move was penalized.

This repository contains a consolidated V3 revision based on the project and run-time changes. It differs from the exact Windows session. The follow-up includes background interpretation, room matching and a regression test for closing rooms directly above and below a leak on every floor. These changes have not been scored in another final run.

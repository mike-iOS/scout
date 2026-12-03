"""Runs each CA-5800 case on the simulator one by one and prints its outcome."""
import json
import time

from scout_mobile import mcp_server as m

WORKSPACE = "947f364f-c309-44b2-806b-70f483be3c64"
SERIAL = "FC72B4F6-84E9-4DD6-932F-A87817347FBB"
ORDER = [
    "cb385538-3af7-4aa1-b2cf-b615a3d990aa",  # Home header
    "04b6cc3b-12ae-4aee-a142-a33248f45a48",  # TOP 5 ranking
    "0a67d57c-15b8-491f-a6e8-d72de15144a4",  # Last week
    "67063d1a-17a6-422f-b273-e90861dfae29",  # Drafts dashboard
    "2768fb6e-ab30-4973-858a-89437c1b6abb",  # Script filter
    "6f8a9869-6c7c-423d-bed4-4482b8540318",  # Edit mode, no delete
]
TERMINAL = {"completed", "failed", "stopped", "error", "blocked", "finished"}

for case_id in ORDER:
    start = m.run_test_case(WORKSPACE, case_id, SERIAL, conditions_confirmed=True,
                            start_mode="relaunch", max_steps=15, allow_consent=False)
    session = start.get("session_id")
    progress = {}
    for _ in range(180):
        time.sleep(5)
        progress = m.get_run_progress(session)
        if str(progress.get("status", "")).lower() in TERMINAL or progress.get("done"):
            break
    summary = {k: progress.get(k) for k in ("status", "outcome", "results", "summary", "error") if k in progress}
    print(case_id, json.dumps(summary, default=str)[:1200], flush=True)

"""Imports the CA-5800 iOS cases into the local Scout dashboard (dry run unless --save)."""
import json
import sys
import uuid
from pathlib import Path

from scout_mobile import mcp_server as m

sys.path.insert(0, str(Path(__file__).parent))
from l10n import expand_case  # noqa: E402

WORKSPACE = "947f364f-c309-44b2-806b-70f483be3c64"
NAMESPACE = uuid.UUID("5c0b7e9e-0c2f-4f4e-9d1a-ca5800000000")

IDS = {c["title"]: (c["id"], c["revision"]) for c in m.list_test_cases(WORKSPACE)["items"]}
cases = [expand_case(case) for case in json.loads((Path(__file__).parent / "ca-5800-ios.json").read_text())]
items = []
for case in cases:
    items.append({
        "request_id": str(uuid.uuid4()),
        **({"id": IDS[case["title"]][0], "expected_revision": IDS[case["title"]][1]} if case["title"] in IDS else {}),
        "case": {
            **case,
            "workspace_id": WORKSPACE,
            "platform": "iOS",
            "project": "Twomi UAT",
            "suite": "CA-5800 Live TV show UI",
            "ticket_key": "CA-5800",
            "package": "com.twomi.app.uat",
            "preconditions": "UAT build from release/1.21.0 installed; test account signed in; any app language" + ("; the account has at least one script draft." if "Script filter" in case["title"] else "; the account has drafts but no script draft." if "without script drafts" in case["title"] else "."),
            "starting_conditions": {"login_state": "any"},
        },
    })

result = m.import_test_cases(WORKSPACE, items, dry_run="--save" not in sys.argv)
print(json.dumps(result, indent=1, default=str)[:4000])

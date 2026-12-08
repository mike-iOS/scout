"""Import and run one ticket's case file against the Twomi app, for the iOS implement flow (skill scout-test).

    uv run python cases/scout_cases.py import cases/ca-5800-ios.json --ticket CA-5800 --save
    uv run python cases/scout_cases.py run --ticket CA-5800 --serial <udid> [--only "Script filter"] [--account 2]

`--account 2` signs the run in as the second test account (SCOUT_TEST_EMAIL_2 / SCOUT_TEST_PASSWORD_2 in .env), for the
other role of a two-account case; run it on a second device (a simulator) while account 1 stays on the phone.

A case file is a JSON list of cases whose text is written as Lokalise keys ({{key}}) and whose controls are named by
accessibility id; Scout resolves the keys to the app's language at run time (scout_mobile/l10n.py, SCOUT_L10N_DIR).
"""
from __future__ import annotations
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scout_mobile.config import getenv, load_local_env  # noqa: E402

load_local_env()
from scout_mobile import mcp_server as m  # noqa: E402

WORKSPACE = getenv('SCOUT_TWOMI_WORKSPACE') or '947f364f-c309-44b2-806b-70f483be3c64'
PROJECT = 'Twomi UAT'
PACKAGE = 'com.twomi.app.uat'
TERMINAL = {'completed', 'failed', 'stopped', 'error', 'blocked', 'finished'}


def suite_of(ticket: str) -> str:
    return f'{ticket} iOS'


def import_cases(path: Path, ticket: str, suite: str | None, release: str, save: bool) -> int:
    cases = json.loads(path.read_text(encoding='utf-8'))
    existing = {c['title']: c for c in m.list_test_cases(WORKSPACE)['items']}
    items = []
    for case in cases:
        if not case['title'].startswith(ticket):
            raise SystemExit(f'Case "{case["title"]}" must start with the ticket key {ticket}.')
        known = existing.get(case['title'])
        items.append({
            'request_id': str(uuid.uuid4()),
            **({'id': known['id'], 'expected_revision': known['revision']} if known else {}),
            'case': {
                'preconditions': f'UAT build from {release} installed; test account signed in; any app language.',
                'starting_conditions': {'login_state': 'any'},
                **case,
                'workspace_id': WORKSPACE, 'platform': 'iOS', 'project': PROJECT, 'package': PACKAGE,
                'suite': suite or suite_of(ticket), 'ticket_key': ticket,
            },
        })
    result = m.import_test_cases(WORKSPACE, items, dry_run=not save)
    bad = [r for r in result.get('results', []) if not r.get('valid', True)]
    for row in result.get('results', []):
        print(('saved ' if save else 'valid ') if row.get('valid', True) else 'INVALID', cases[row['index']]['title'], row.get('error') or '')
    return 1 if bad else 0


def _wait(session: str) -> dict:
    progress = {}
    for _ in range(240):
        time.sleep(5)
        progress = m.get_run_progress(session)
        if progress.get('done') or str(progress.get('status', '')).lower() in TERMINAL:break
    return progress


def go_home(serial: str, home_id: str) -> None:
    """Bring the app forward and tap its home control, so a case never starts where the previous one ended."""
    from appium import webdriver
    from appium.options.ios import XCUITestOptions
    caps = {'platformName': 'iOS', 'appium:automationName': 'XCUITest', 'appium:udid': serial, 'appium:bundleId': PACKAGE,
            'appium:noReset': True, 'appium:autoLaunch': False}
    for env, cap in [('SCOUT_IOS_TEAM_ID', 'xcodeOrgId'), ('SCOUT_IOS_SIGNING_ID', 'xcodeSigningId'), ('SCOUT_IOS_WDA_BUNDLE_ID', 'updatedWDABundleId')]:
        if getenv(env):caps['appium:' + cap] = getenv(env)
    try:
        driver = webdriver.Remote(getenv('SCOUT_APPIUM_URL') or 'http://127.0.0.1:4723', options=XCUITestOptions().load_capabilities(caps))
    except Exception as exc:
        raise SystemExit(f'Cannot reach device {serial} through Appium ({str(exc).splitlines()[0][:160]}). '
                         'A physical device must show "connected" in `xcrun devicectl list devices`; replug it.') from None
    try:
        driver.activate_app(PACKAGE)
        time.sleep(3)
        home = driver.find_elements('xpath', f'//XCUIElementTypeButton[@name="{home_id}"]')
        if home:home[-1].click()
        time.sleep(2)
    finally:
        driver.quit()


def account_credentials(account: int) -> tuple[str, str]:
    """Account 1 is the .env default (empty here, the runner reads it); account 2 must be set in .env."""
    if account == 1:return '', ''
    email, password = getenv('SCOUT_TEST_EMAIL_2') or '', getenv('SCOUT_TEST_PASSWORD_2') or ''
    if not email or not password:raise SystemExit('Set SCOUT_TEST_EMAIL_2 and SCOUT_TEST_PASSWORD_2 in .env for --account 2.')
    return email, password


def run_cases(ticket: str, serial: str, only: list[str], start_mode: str, max_steps: int, home_id: str,
              account: int = 1) -> int:
    test_email, test_password = account_credentials(account)
    cases = sorted((c for c in m.list_test_cases(WORKSPACE)['items'] if c['title'].startswith(ticket)), key=lambda c: c['title'])
    if only:cases = [c for c in cases if any(word in c['title'] for word in only)]
    if not cases:raise SystemExit(f'No saved case starts with {ticket}; import the case file first.')
    rows = []
    for case in cases:
        if home_id:go_home(serial, home_id)
        session = m.run_test_case(WORKSPACE, case['id'], serial, conditions_confirmed=True, start_mode=start_mode,
                                  max_steps=max_steps, allow_consent=False,
                                  test_email=test_email, test_password=test_password)
        outcome = (_wait(session['session_id']).get('outcomes') or [{}])[0]
        if not outcome.get('run_id'):
            rows.append((case['title'], outcome.get('status') or 'No result', outcome.get('runner_error') or '', None, []))
            continue
        result = m.get_run_result(outcome['run_id'])['result']
        missed = [f"{c['id']} {c['verdict']}" for c in result['checkpoint_results'] if c['required'] and c['verdict'] != 'satisfied']
        rows.append((case['title'], result['status'], (result.get('notes') or '')[:200] if result['status'] != 'Passed' else '',
                     result.get('app_language'), missed))
    print(f'| Case | Result | Language | Not satisfied | Notes |\n|---|---|---|---|---|')
    for title, status, notes, language, missed in rows:
        print(f'| {title.removeprefix(ticket).strip()} | {status} | {language or "-"} | {", ".join(missed) or "-"} | {notes.replace("|", "/")} |')
    return 0 if all(row[1] == 'Passed' for row in rows) else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    imp = sub.add_parser('import', help='validate (default) or save a case file to the Scout dashboard')
    imp.add_argument('file', type=Path)
    imp.add_argument('--ticket', required=True)
    imp.add_argument('--suite')
    imp.add_argument('--release', default='the release branch')
    imp.add_argument('--save', action='store_true')
    run = sub.add_parser('run', help='run the saved cases of a ticket on one device and print a Markdown table')
    run.add_argument('--ticket', required=True)
    run.add_argument('--serial', required=True)
    run.add_argument('--only', nargs='*', default=[])
    # current: start from the screen the app shows; Scout's launch wait is shorter than the iPad splash.
    run.add_argument('--start-mode', choices=('current', 'relaunch'), default='current')
    run.add_argument('--max-steps', type=int, default=15)
    run.add_argument('--home', default='button_tab_home', help='accessibility id tapped before each case; empty to skip')
    run.add_argument('--account', type=int, choices=(1, 2), default=1,
                     help='test account to sign in with when a case reaches login; 2 = SCOUT_TEST_EMAIL_2 / _PASSWORD_2')
    args = parser.parse_args()
    if args.command == 'import':return import_cases(args.file, args.ticket, args.suite, args.release, args.save)
    return run_cases(args.ticket, args.serial, args.only, args.start_mode, args.max_steps, args.home, args.account)


if __name__ == '__main__':
    raise SystemExit(main())

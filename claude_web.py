"""Drive the user's Chrome profile through macOS Accessibility."""
from contextlib import ExitStack
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlsplit

import httpx
from collector import ROOT, Writer, neon_row, read


CATCH_UP_DAYS = 7
RETRY_SECONDS = 3600
REQUEST_SECONDS = 4*3600


def due_day(now):
    nz = now.astimezone(ZoneInfo("Pacific/Auckland"))
    morning = nz.hour == 5 and 12 <= nz.minute < 55
    if not (ROOT/"claude-export.json").is_file():
        return (nz.date() - timedelta(days=1)).isoformat() if morning else None
    if (nz.hour,nz.minute) < (5,12):
        return
    # The mail does not name its export, so only one request may be open.
    for pending in (ROOT/"claude-exports").glob("*.pending"):
        if now.timestamp()-pending.stat().st_mtime < REQUEST_SECONDS:
            return pending.stem
    # Newest first, so a backlog never delays the day the planner needs.
    for back in range(1,CATCH_UP_DAYS+1):
        day = (nz.date() - timedelta(days=back)).isoformat()
        attempt = ROOT/"claude-exports"/(day+".tried")
        if (ROOT/"claude-exports"/(day+".done")).exists() or (ROOT/("claude-send-"+day)).exists():
            continue
        if (back == 1 and morning) or not attempt.exists() or now.timestamp()-attempt.stat().st_mtime >= RETRY_SECONDS:
            return day


def receipt(writer, day, start):
    result = neon_row(writer.client, writer.key,
                      'select d.* from (values(1)) v left join collector.claude_delivery($1,$2) d on true',
                      [day, start])
    if result['topics'] is not None:
        return int(result['topics']), result['coverage']


def collect(day, browser=None, report=True):
    from claude_export import deliver, ExportError
    day = date.fromisoformat(day).isoformat()
    export = ROOT/"claude-export.json"
    marker = ROOT/('claude-send-'+day)
    start = datetime.now(UTC).isoformat()
    count, error = 0, None
    with httpx.Client(timeout=20,trust_env=False) as client, ExitStack() as windows:
        writer = Writer(client)
        try:
            if export.is_file():
                count = deliver(ROOT, day, read(export), writer, browser)
                error = "ClaudePartial" if count else "ClaudeAutomationOnly"
            else:
                if not marker.exists():
                    run(day, windows=windows)
                sent = datetime.fromtimestamp(float(marker.read_text()),UTC).isoformat()
                for _ in range(60):
                    delivery = receipt(writer,day,sent)
                    if delivery is not None:
                        count, coverage = delivery
                        if coverage != 'complete':
                            error = 'ClaudePartial' if coverage == 'partial' else 'ClaudeUnavailable'
                        print(day,'NeonReceipt',count,coverage,flush=True)
                        break
                    time.sleep(10)
                else:
                    error = 'ClaudeReceiptMissing'
        except ExportError as exc:
            error = str(exc)
        except RuntimeError as exc:
            error = str(exc) if str(exc) in ('ProfileUnavailable','SubmitUnconfirmed',
                    'SignInRequired','DraftUnavailable','WindowUnavailable','PageUnavailable') else type(exc).__name__
        except Exception as exc:
            error = type(exc).__name__
        print(day,'review',error or 'ok',flush=True)
        if report:
            writer.send('claude-web','Claude web review','scan',
                        [start,datetime.now(UTC).isoformat(),count,error])
    return int(error is not None)


def review_prompt(template, day):
    history = template.split('| claude | ')[1].split(' |')[0]
    prompt = template.split('## Shared prompt')[1].split('## Downstream review')[0].strip()
    return (prompt.replace('{{provider}}','claude').replace('{{history}}',history)
            .replace('yesterday (the previous calendar day in Pacific/Auckland)',
                     day.isoformat()+' (one calendar day in Pacific/Auckland)')
            .replace('YYYY-MM-DD',day.isoformat()))


def draft_controls(area, attr):
    stack = [area]
    editors, buttons = [], []
    for _ in range(2000):
        if not stack:
            break
        node = stack.pop()
        role = attr(node, 'AXRole')
        if role == 'AXTextArea':
            editors.append(str(attr(node, 'AXValue') or ''))
        if role == 'AXButton' and attr(node, 'AXEnabled'):
            label = attr(node, 'AXDescription') or attr(node, 'AXTitle')
            if label in ('Send', 'Send message'):
                buttons.append(node)
        stack.extend(attr(node, 'AXChildren') or [])
    if not stack and len(editors)==len(buttons)==1:
        return editors[0], buttons[0]
    return '', None


def verified_send(area, prompt, attr):
    value, button = draft_controls(area, attr)
    if value.split()==prompt.split():
        return button


def run(day, *, check_only=False, windows=None):
    from claude_mac import task_window, wait_for, window_page, press
    from wechat import attr

    target = date.fromisoformat(day)
    prompt = f'PQM draft check {time.time_ns()}' if check_only else review_prompt((ROOT/'chat_review.md').read_text(),target)
    url = 'https://claude.ai/new?q='+quote(prompt,safe='')
    with ExitStack() as local:
        window, _ = (windows if windows is not None else local).enter_context(task_window(url))

        def draft():
            area, current = window_page(window,attr)
            if current.startswith('https://claude.ai/login'):
                raise RuntimeError('SignInRequired')
            if current.startswith('https://claude.ai/') and urlsplit(current).path == '/new':
                return verified_send(area, prompt, attr)

        button = wait_for(draft,90)
        if check_only:
            print('VerifiedSendButton',flush=True)
            return 0
        with (ROOT/('claude-send-'+day)).open('x') as f:
            f.write(str(time.time()))
        press(button)
        wait_for(lambda: window_page(window,attr)[1].startswith('https://claude.ai/chat/'),90)
        print(day,'ConversationOpened',flush=True)
        return 0

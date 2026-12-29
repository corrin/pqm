"""Drive the dedicated Claude Chrome profile through macOS Accessibility."""
import os
import re
import subprocess
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlsplit

import httpx
from collector import ROOT, Writer, neon_row, read


def due_day(now):
    nz = now.astimezone(ZoneInfo("Pacific/Auckland"))
    if nz.hour == 5 and 12 <= nz.minute < 55:
        return (nz.date() - timedelta(days=1)).isoformat()


def receipt(writer, day, start):
    result = neon_row(writer.client, writer.key,
                      'select d.* from (values(1)) v left join collector.claude_delivery($1,$2) d on true',
                      [day, start])
    if result['topics'] is not None:
        return int(result['topics']), result['coverage']


def collect(day):
    from claude_export import deliver, ExportError
    day = date.fromisoformat(day).isoformat()
    export = ROOT/"claude-export.json"
    marker = ROOT/('claude-send-'+day)
    start = datetime.now(UTC).isoformat()
    count, error = 0, None
    with httpx.Client(timeout=20,trust_env=False) as client:
        writer = Writer(client)
        try:
            if export.is_file():
                count = deliver(ROOT, day, read(export), writer)
                error = "ClaudePartial"
            else:
                if not marker.exists():
                    run(day)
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


def close_test_drafts(app, attr, press):
    for window, area, path in list(claude_pages(app, attr)):
        if path != 'new':
            continue
        value, button = draft_controls(area, attr)
        if not button or not re.fullmatch(r'PQM draft check(?: [0-9]+)?', value.strip()):
            continue
        stack, tabs = [window], []
        while stack:
            node = stack.pop()
            role = attr(node,'AXRole')
            if role == 'AXTabGroup':
                tabs.extend(attr(node,'AXTabs') or attr(node,'AXChildren') or [])
            elif role != 'AXWebArea':
                stack.extend(attr(node,'AXChildren') or [])
        close = attr(window,'AXCloseButton') if len(tabs)==1 else None
        selected = [tab for tab in tabs if attr(tab,'AXSubrole')=='AXTabButton'
                    and attr(tab,'AXSelected')]
        if len(selected)==1:
            buttons = [child for child in attr(selected[0],'AXChildren') or []
                       if attr(child,'AXRole')=='AXButton' and
                       attr(child,'AXDescription') in ('Close','Close tab')]
            if len(buttons)==1:
                close = buttons[0]
        if close and verified_send(area, value, attr):
            print('Test tab close', press(close,'AXPress'), flush=True)
        else:
            print('Kept test window, tabs', len(tabs), flush=True)


def claude_pages(app, attr):
    windows = []
    for window in [attr(app, 'AXFocusedWindow'), attr(app, 'AXMainWindow'),
                   *(attr(app, 'AXWindows') or [])]:
        if window and window not in windows:
            windows.append(window)
    for window in windows:
        stack = [window]
        for _ in range(2000):
            if not stack:
                break
            node = stack.pop()
            if attr(node,'AXRole') != 'AXWebArea':
                stack.extend(attr(node,'AXChildren') or [])
                continue
            url = urlsplit(str(attr(node,'AXURL') or ''))
            if url.scheme=='https' and url.netloc=='claude.ai':
                yield window,node,url.path.strip('/').partition('/')[0]


def run(day, *, check_only=False):
    from AppKit import NSRunningApplication
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    from ApplicationServices import AXUIElementPerformAction
    from Quartz import CGEventCreateKeyboardEvent, CGEventPostToPid
    from wechat import attr

    target = date.fromisoformat(day)
    prompt = f'PQM draft check {time.time_ns()}' if check_only else review_prompt((ROOT/'chat_review.md').read_text(),target)
    profile = ROOT/'ai-profile'
    subprocess.run(['open','-na','Google Chrome','--args','--user-data-dir='+str(profile),
                    '--no-first-run','--no-default-browser-check',
                    'https://claude.ai/new?q='+quote(prompt,safe='')],check=True)
    time.sleep(3)
    pid = int(os.readlink(profile/'SingletonLock').rsplit('-',1)[1])
    chrome = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if not chrome or chrome.bundleIdentifier() != 'com.google.Chrome':
        raise RuntimeError('ProfileUnavailable')
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetAttributeValue(app,'AXEnhancedUserInterface',True)
    pressed = False
    seen = set()
    reason = 'WindowUnavailable'
    for _ in range(90):
        time.sleep(1)
        editor = attr(app,'AXFocusedUIElement')
        focused = attr(app,'AXFocusedWindow')
        if reason == 'WindowUnavailable' and (focused or attr(app,'AXWindows') or attr(app,'AXMainWindow')):
            reason = 'PageUnavailable'
        for window,node,path in claude_pages(app, attr):
            if path not in seen:
                seen.add(path)
                print(day,'page',path if path in ('new','chat','login') else 'other',flush=True)
            if path=='chat' and pressed and window == sent_window:
                print(day,'ConversationOpened',flush=True)
                return 0
            if path=='login' and 'new' not in seen:
                reason = 'SignInRequired'
            if path!='new' or pressed:
                continue
            reason = 'DraftUnavailable'
            button = verified_send(node, prompt, attr)
            if check_only:
                if button:
                    print('VerifiedSendButton',flush=True)
                    print('Profile windows',len(attr(app,'AXWindows') or []),flush=True)
                    close_test_drafts(app, attr, AXUIElementPerformAction)
                    return 0
                continue
            value = str(attr(editor,'AXValue') or '') if editor else ''
            if not button and not (window == focused and chrome.isActive() and editor and attr(editor,'AXRole')=='AXTextArea'
                                   and ''.join(value.split()) == ''.join(prompt.split())):
                continue
            marker = ROOT/('claude-send-'+day)
            with marker.open('x') as f:
                f.write(str(time.time()))
            sent_window = window
            pressed = True
            if button:
                if AXUIElementPerformAction(button,'AXPress'):
                    raise RuntimeError('SubmitUnconfirmed')
            else:
                for down in (True,False):
                    CGEventPostToPid(pid,CGEventCreateKeyboardEvent(None,36,down))
            print(day,'ReturnSent',flush=True)
            break
    raise RuntimeError('SubmitUnconfirmed' if pressed else reason)

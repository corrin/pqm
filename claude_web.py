"""Drive the dedicated Claude Chrome profile through macOS Accessibility."""
import os
import subprocess
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlsplit

import httpx
from collector import HOST, ROOT, Writer


def due_day(now):
    nz = now.astimezone(ZoneInfo("Pacific/Auckland"))
    if nz.hour == 5 and 12 <= nz.minute < 45:
        return (nz.date() - timedelta(days=1)).isoformat()


def receipt(writer, day, start):
    response = writer.client.post('https://api.' + HOST.split('.', 1)[1] + '/sql',
        headers={'Neon-Connection-String': writer.key},
        json={'query':'select collector.claude_receipt($1,$2) as topics','params':[day,start]})
    response.raise_for_status()
    return response.json()['rows'][0]['topics']


def collect(day):
    day = date.fromisoformat(day).isoformat()
    marker = ROOT/('claude-send-'+day)
    start = datetime.now(UTC).isoformat()
    count, error = 0, None
    with httpx.Client(timeout=20,trust_env=False) as client:
        writer = Writer(client)
        try:
            if not marker.exists():
                run(day)
            sent = datetime.fromtimestamp(float(marker.read_text()),UTC).isoformat()
            for _ in range(60):
                topics = receipt(writer,day,sent)
                if topics is not None:
                    count = int(topics)
                    print(day,'NeonReceipt',count,flush=True)
                    break
                time.sleep(10)
            else:
                error = 'ClaudeReceiptMissing'
        except RuntimeError as exc:
            error = str(exc) if str(exc) in ('ProfileUnavailable','SubmitUnconfirmed',
                    'SignInRequired','DraftUnavailable') else type(exc).__name__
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


def run(day, *, classify=False):
    from AppKit import NSRunningApplication
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    from Quartz import CGEventCreateKeyboardEvent, CGEventPostToPid
    from wechat import attr

    target = date.fromisoformat(day)
    if classify:
        prompt = (ROOT/'classify_claude.txt').read_text().strip().replace('DAY',target.isoformat())
    else:
        prompt = review_prompt((ROOT/'chat_review.md').read_text(),target)
    profile = ROOT/'ai-profile'
    subprocess.run(['open','-na','Google Chrome','--args','--user-data-dir='+str(profile),
                    '--new-window','https://claude.ai/new?q='+quote(prompt,safe='')],check=True)
    time.sleep(3)
    pid = int(os.readlink(profile/'SingletonLock').rsplit('-',1)[1])
    chrome = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if not chrome or chrome.bundleIdentifier() != 'com.google.Chrome':
        raise RuntimeError('ProfileUnavailable')
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetAttributeValue(app,'AXEnhancedUserInterface',True)
    pressed = False
    last = ''
    for _ in range(90):
        time.sleep(1)
        editor = attr(app,'AXFocusedUIElement')
        window = attr(app,'AXFocusedWindow')
        if not window or not chrome.isActive():
            continue
        stack = [window]
        for _ in range(2000):
            if not stack:
                break
            node = stack.pop()
            if attr(node,'AXRole') != 'AXWebArea':
                stack.extend(attr(node,'AXChildren') or [])
                continue
            url = urlsplit(str(attr(node,'AXURL') or ''))
            if url.scheme!='https' or url.netloc!='claude.ai':
                continue
            path = url.path.split('/')[1]
            if path != last:
                last = path
                print(day,'page',path if path in ('new','chat','login') else 'other',flush=True)
            if path=='chat' and pressed and window == sent_window:
                print(day,'ConversationOpened',flush=True)
                return 0
            if path!='new' or pressed or not editor or attr(editor,'AXRole')!='AXTextArea':
                break
            value = str(attr(editor,'AXValue') or '')
            if ''.join(value.split()) != ''.join(prompt.split()):
                print(day,'DraftPending',len(value),len(prompt),flush=True)
                break
            marker = ROOT/(('claude-classify-' if classify else 'claude-send-')+day)
            with marker.open('x') as f:
                f.write(str(time.time()))
            sent_window = window
            pressed = True
            for down in (True,False):
                CGEventPostToPid(pid,CGEventCreateKeyboardEvent(None,36,down))
            print(day,'ReturnSent',flush=True)
            break
    raise RuntimeError('SubmitUnconfirmed' if pressed else
                       'SignInRequired' if last=='login' else 'DraftUnavailable')

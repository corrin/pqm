"""Compare a Messenger secure-storage ZIP with reference rows, without extracting it."""
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from zipfile import ZipFile


def compare(path, references):
    ids = Counter()
    id_text = {}
    bodies = Counter()
    seconds = Counter()
    totals = Counter()
    report = None
    with ZipFile(path) as archive:
        for member in archive.infolist():
            if not member.filename.lower().endswith('.json'):
                continue
            if member.file_size > 128 * 1024 * 1024:
                raise ValueError('OversizedJSON')
            raw = json.loads(archive.read(member))
            if member.filename == 'export_report.json':
                if report is not None or not isinstance(raw, dict):
                    raise ValueError('UnexpectedReport')
                report = raw
                continue
            if not isinstance(raw, dict) or 'messages' not in raw:
                totals['other_json'] += 1
                continue
            if ('threadName' not in raw or not isinstance(raw['messages'], list)
                    or not isinstance(raw.get('participants'), list)):
                raise ValueError('UnexpectedThread')
            totals['threads'] += 1
            for msg in raw['messages']:
                if not isinstance(msg, dict):
                    raise ValueError('UnexpectedMessage')
                totals['messages'] += 1
                if msg.get('senderName'):
                    totals['sender_names'] += 1
                stamp = str(msg.get('timestamp', ''))
                if not (stamp.isascii() and stamp.isdigit() and len(stamp) == 13):
                    totals['invalid_time'] += 1
                    continue
                second = int(stamp) // 1000
                seconds[second] += 1
                mid = msg.get('messageId') or msg.get('message_id') or msg.get('id')
                if mid:
                    totals['with_id'] += 1
                    ids[str(mid), second] += 1
                body = msg.get('text')
                if isinstance(body, str) and body and not msg.get('isUnsent'):
                    totals['text'] += 1
                    digest = hashlib.sha256(body.encode()).hexdigest()
                    bodies[second, digest] += 1
                    if mid:
                        id_text[str(mid), second] = digest
    if not totals['threads']:
        raise ValueError('NoSecureThreads')
    if report is not None:
        messages, threads = report.get('messages'), report.get('threads')
        if not isinstance(messages, dict) or not isinstance(threads, dict):
            raise ValueError('UnexpectedReport')
        if messages.get('written') != totals['messages'] or threads.get('exported') != totals['threads']:
            raise ValueError('ReportCountMismatch')
        totals['failed_threads'] = threads['failed']
        totals['decode_failures'] = messages['decodeFailures']
        totals['excluded'] = messages['excludedDisappearingAndRaven']
        totals['skipped'] = sum(messages['skippedByReason'].values())
    totals['duplicate_id_seconds'] = sum(n-1 for n in ids.values())
    ref_keys = Counter((int(r['sec']), r['h']) for r in references)
    for row in references:
        totals['reference'] += 1
        sec = int(row['sec'])
        key = sec, row['h']
        identity = str(row['message_id']), sec
        if ids[identity] == 1:
            totals['id_and_second'] += 1
            if row['n'] and row['h'] and id_text.get(identity) == row['h']:
                totals['id_second_and_text'] += 1
        elif not ids[identity]:
            totals['missing_with_text' if row['n'] else 'missing_without_text'] += 1
        if seconds[sec]:
            totals['same_second'] += 1
        if not row['h'] or not row['n']:
            totals['no_reference_text'] += 1
        elif bodies[key] == 1 and ref_keys[key] == 1:
            totals['unique_text_and_second'] += 1
        elif bodies[key]:
            totals['ambiguous_text'] += 1
        else:
            totals['no_exact_text_match'] += 1
    return dict(totals)


if __name__ == '__main__':
    print(json.dumps(compare(Path(sys.argv[1]), json.load(sys.stdin)), sort_keys=True))

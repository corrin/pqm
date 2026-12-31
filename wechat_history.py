"""Compare an open WeChat group with its open Chat History, without sending data."""
from collections import Counter
from datetime import datetime
import json
import re
import time


def compare(titles, history):
    """Chat History lists newest first and appends a local minute after the body."""
    stamps = []
    if not titles or len(history) < len(titles):
        raise ValueError("IncompleteHistory")
    for body, label in zip(reversed(titles), history):
        match = re.fullmatch(r"(.+) (\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{2})", label, re.S)
        if not match or match[1] != body:
            raise ValueError("HistoryMismatch")
        stamps.append(datetime.strptime(match[2], "%Y-%m-%d %H:%M"))
    if stamps != sorted(stamps, reverse=True):
        raise ValueError("HistoryOutOfOrder")
    return list(reversed(stamps))


def report(titles, history, labels, repeated):
    stamps = compare(titles, history)
    if len(labels) != len(stamps) or labels != repeated or not all(labels):
        raise ValueError("SenderUnverified")
    counts = Counter(zip(stamps, titles, labels))
    return dict(rows=len(titles), distinct_minutes=len(set(stamps)),
                distinct_labels=len(set(labels)), repeated_rows=sum(n-1 for n in counts.values()),
                latest_minute=stamps[-1].isoformat(timespec="minutes"))


def inspect_open(sender_samples=None):
    import wechat as w
    from ApplicationServices import AXUIElementCreateApplication

    apps = w.NSRunningApplication.runningApplicationsWithBundleIdentifier_(w.BUNDLE)
    if len(apps) != 1:
        raise ValueError("WeChatUnavailable")
    app = AXUIElementCreateApplication(apps[0].processIdentifier())

    def nodes(root):
        todo = [root]
        for node in todo:
            if len(todo) > 1800:
                raise ValueError("InspectionIncomplete")
            yield node
            todo.extend(w.attr(node, "AXChildren") or ())

    def read():
        main, history = [], []
        for win in w.attr(app, "AXWindows") or ():
            tree = list(nodes(win))
            chat = any(w.attr(n, "AXIdentifier") == "session_list" for n in tree)
            for n in tree:
                if w.attr(n, "AXRole") != "AXList":
                    continue
                rows = [w.attr(c, "AXTitle") or "" for c in w.attr(n, "AXChildren") or ()
                        if w.attr(c, "AXIdentifier") == "chat_bubble_item_view"]
                if rows:
                    (main if chat else history).append(rows)
        if len(main) != 1 or len(history) != 1:
            raise ValueError("OpenOneChatAndItsHistory")
        return main[0], history[0]

    first = read()
    time.sleep(0.5)
    if first != read():
        raise ValueError("ViewChanged")
    if sender_samples is not None:
        titles, labels, repeated = sender_samples
        if titles != first[0]:
            raise ValueError("ViewChanged")
        return report(*first, labels, repeated)
    stamps = compare(*first)
    return dict(rows=len(stamps), distinct_minutes=len(set(stamps)),
                latest_minute=stamps[-1].isoformat(timespec="minutes"))


if __name__ == "__main__":
    print(json.dumps(inspect_open()))

"""Keep WeChat signed in, check its window and read new messages from it."""
import json
import time
from collections import Counter, deque
from pathlib import Path

from AppKit import NSRunningApplication
from ApplicationServices import (AXIsProcessTrustedWithOptions, AXUIElementCopyAttributeNames,
    AXUIElementCopyAttributeValue, AXUIElementCreateApplication, AXUIElementSetMessagingTimeout,
    AXUIElementPerformAction, AXUIElementSetAttributeValue, AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType,
    kAXTrustedCheckOptionPrompt)

from pqm_runtime import ROOT
BUNDLE = "com.tencent.xinWeChat"
LISTS = {"chat_message_list","session_list"}


def attr(element, key):
    err, value = AXUIElementCopyAttributeValue(element,key,None)
    return value if not err else None


def inspect():
    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE)
    if not apps:
        return {"state":"WeChatClosed"}
    app = AXUIElementCreateApplication(apps[0].processIdentifier())
    AXUIElementSetMessagingTimeout(app,1.0)
    windows = [w for w in attr(app,"AXWindows") or () if attr(w,"AXRole")=="AXWindow"]
    if not windows:
        # A locked screen hides the windows, and WeChat then lists itself as its only window.
        return {"state":"WeChatWindowHidden"}
    # WeChat's menus contain the application again, so a search from the application never ends.
    todo = deque((window,None,0) for window in windows)
    counts = Counter()
    fields = set()
    ids = set()
    lists = set()
    roles = Counter()
    visited = 0
    while todo and visited < 1800:
        node, group, depth = todo.popleft()
        visited += 1
        role = attr(node,"AXRole")
        if depth>30:
            continue
        tag = attr(node,"AXIdentifier")
        if tag == "login_step_image_":
            counts["login_screen"] += 1
        if tag in LISTS:
            group = tag
            lists.add(group)
        elif group:
            if tag == "virtual_cell":
                counts[group+"_virtual_cells"] += 1
                continue
            counts[group] += 1
            if group == "chat_message_list":
                if tag:
                    ids.add(str(tag))
                if tag == "chat_bubble_item_view":
                    counts["bubble"] += 1
                err, names = AXUIElementCopyAttributeNames(node,None)
                if not err:
                    fields.update(str(name) for name in names if str(name).startswith("AX"))
        if role in ("AXList","AXTable","AXRow","AXWindow","AXGroup"):
            roles[role] += 1
        children = attr(node,"AXChildren") or ()
        if tag in LISTS:
            counts[tag+"_children"] += len(children)
        for child in children:
            todo.append((child,group,depth+1))
    return dict(state="Inspected",nodes=visited,truncated=bool(todo),lists=sorted(lists),
                roles=roles,counts=counts,message_attribute_names=sorted(fields),
                distinct_message_control_ids=len(ids))


def find(roots, match):
    todo = deque(roots)
    for _ in range(1800):
        if not todo:
            return None
        node = todo.popleft()
        if match(node):
            return node
        todo.extend(attr(node,"AXChildren") or ())


def resume():
    """Click Open WeChat, which continues the saved account. WeChat ignores an Accessibility press here."""
    import Quartz
    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE)
    if not apps:
        return
    app = AXUIElementCreateApplication(apps[0].processIdentifier())
    AXUIElementSetAttributeValue(app,"AXFrontmost",True)
    for attempt in range(1,4):
        button = find(attr(app,"AXWindows") or (), lambda n: attr(n,"AXRole")=="AXButton" and attr(n,"AXTitle")=="Open WeChat")
        if button is None:
            return
        for window in attr(app,"AXWindows") or ():
            AXUIElementPerformAction(window,"AXRaise")
        time.sleep(2)
        _, at = AXValueGetValue(attr(button,"AXPosition"),kAXValueCGPointType,None)
        _, size = AXValueGetValue(attr(button,"AXSize"),kAXValueCGSizeType,None)
        middle = (at.x+size.width/2, at.y+size.height/2)
        # The first click on a background window may only bring it forward.
        for kind in (Quartz.kCGEventMouseMoved,Quartz.kCGEventLeftMouseDown,Quartz.kCGEventLeftMouseUp):
            event = Quartz.CGEventCreateMouseEvent(None,kind,middle,Quartz.kCGMouseButtonLeft)
            Quartz.CGEventSetIntegerValueField(event,Quartz.kCGMouseEventClickState,int(kind!=Quartz.kCGEventMouseMoved))
            Quartz.CGEventPost(Quartz.kCGHIDEventTap,event)
            time.sleep(.2)
        print("wechat clicked Open WeChat, attempt",attempt,flush=True)
        time.sleep(15)


def close_extras():
    """WeChat can open its About window by itself. Only the window with the chats is needed."""
    for running in NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE):
        app = AXUIElementCreateApplication(running.processIdentifier())
        windows = attr(app,"AXWindows") or ()
        extras = [w for w in windows if find([w],lambda n: attr(n,"AXIdentifier") in LISTS) is None]
        if len(extras) < len(windows):
            for window in extras:
                AXUIElementPerformAction(attr(window,"AXCloseButton"),"AXPress")
                print("wechat closed an extra window", flush=True)


def publish(data):
    tmp = ROOT/"wechat.tmp"
    tmp.write_text(json.dumps(dict(data,checked=time.time())))
    tmp.replace(ROOT/"wechat.json")

def signed_out(info):
    return info["state"] == "Inspected" and not info["lists"] and bool(info["counts"].get("login_screen"))


def check(prompt=False):
    if not AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt:prompt}):
        publish({"state":"AccessibilityRequired"})
        return "AccessibilityRequired"
    info = inspect()
    if signed_out(info):
        resume()
        info = inspect()
    if "session_list" in info.get("lists",()):
        close_extras()
    publish(info)
    if info["state"] != "Inspected":
        return info["state"]
    if signed_out(info):
        return "SignInRequired"
    if "session_list" not in info["lists"]:
        return "WeChatMessageViewUnavailable"
    return read_messages()


def read_messages():
    import httpx
    import wechat_reader
    from local_imports import ingest
    from pqm_runtime import config
    from wechat_screen import Screen
    cfg = config()
    with httpx.Client(timeout=60,trust_env=False) as client:
        return wechat_reader.sync(Screen(),lambda rows: ingest(client,cfg,rows))[1]

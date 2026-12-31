"""Inspect WeChat AX structural metadata without reading chat text or clicking controls."""
import json
import time
from collections import Counter, deque
from pathlib import Path

from AppKit import NSRunningApplication
from ApplicationServices import (AXIsProcessTrustedWithOptions, AXUIElementCopyAttributeNames,
    AXUIElementCopyAttributeValue, AXUIElementCreateApplication, AXUIElementSetMessagingTimeout,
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
    todo = deque([(app,None,0)])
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
        if role in ("AXMenuBar","AXMenu","AXMenuItem") or depth>30:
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


def publish(data):
    tmp = ROOT/"wechat.tmp"
    tmp.write_text(json.dumps(dict(data,checked=time.time())))
    tmp.replace(ROOT/"wechat.json")

def check(prompt=False):
    if not AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt:prompt}):
        publish({"state":"AccessibilityRequired"})
        return "AccessibilityRequired"
    info = inspect()
    publish(info)
    if info["state"] != "Inspected":
        return info["state"]
    if info["counts"].get("bubble"):
        return "WeChatMessageIDsUnavailable"
    if info["truncated"]:
        return "WeChatInspectionIncomplete"
    if not info["lists"] and info["counts"].get("login_screen"):
        return "SignInRequired"
    if "chat_message_list" in info["lists"]:
        return "WeChatHistoryUnverified"
    if "session_list" in info["lists"]:
        return "WeChatConversationListOnly"
    return "WeChatMessageViewUnavailable"

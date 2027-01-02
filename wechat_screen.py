"""Drive the WeChat window for wechat_reader. Needs Accessibility permission and an unlocked screen."""
import re
import time

import Quartz
from AppKit import NSRunningApplication
from ApplicationServices import (AXUIElementCreateApplication, AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout, AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType)

from wechat import BUNDLE, LISTS, attr, find
from wechat_reader import SenderUnreadable, WrongChat

ROW = "session_item_"
# Points from a message row's edge and top to the middle of the sender's picture.
PICTURE = (36,28)


def box(element):
    _, at = AXValueGetValue(attr(element,"AXPosition"),kAXValueCGPointType,None)
    _, size = AXValueGetValue(attr(element,"AXSize"),kAXValueCGSizeType,None)
    return at.x, at.y, size.width, size.height


def post(event):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap,event)


class Screen:
    def __init__(self):
        self.pid = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE)[0].processIdentifier()
        self.app = AXUIElementCreateApplication(self.pid)
        AXUIElementSetMessagingTimeout(self.app,2.0)
        AXUIElementSetAttributeValue(self.app,"AXFrontmost",True)
        time.sleep(1)
        self.clicked = {}

    def windows(self):
        return [w for w in attr(self.app,"AXWindows") or () if attr(w,"AXRole")=="AXWindow"]

    def tagged(self, tag):
        return find(self.windows(),lambda n: attr(n,"AXIdentifier")==tag)

    def shown(self):
        """Number of windows on screen. Profile cards and menus each add one."""
        return sum(w["kCGWindowOwnerPID"]==self.pid for w in
                   Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly,0))

    def wait(self, test, seconds):
        end = time.monotonic()+seconds
        while not (result := test()) and time.monotonic() < end:
            time.sleep(.1)
        return result

    def click(self, at, right=False):
        # Double-clicking a picture sends that person a "pat", so the same spot is never clicked twice within two seconds.
        pause = self.clicked.get(at,-9)+2-time.monotonic()
        if pause > 0:
            time.sleep(pause)
        down,up,button = ((Quartz.kCGEventRightMouseDown,Quartz.kCGEventRightMouseUp,Quartz.kCGMouseButtonRight) if right else
                          (Quartz.kCGEventLeftMouseDown,Quartz.kCGEventLeftMouseUp,Quartz.kCGMouseButtonLeft))
        for kind in (Quartz.kCGEventMouseMoved,down,up):
            event = Quartz.CGEventCreateMouseEvent(None,kind,at,button)
            Quartz.CGEventSetIntegerValueField(event,Quartz.kCGMouseEventClickState,int(kind!=Quartz.kCGEventMouseMoved))
            post(event)
            time.sleep(.1)
        self.clicked[at] = time.monotonic()

    def dismiss(self, usual):
        for down in (True,False):
            Quartz.CGEventPostToPid(self.pid,Quartz.CGEventCreateKeyboardEvent(None,53,down))
        if not self.wait(lambda: self.shown()<=usual,3):
            raise SenderUnreadable
        time.sleep(.2)

    def scroll(self, tag, steps, pixels):
        x,y,width,height = box(self.tagged(tag))
        middle = (x+width/2,y+height/2)
        post(Quartz.CGEventCreateMouseEvent(None,Quartz.kCGEventMouseMoved,middle,0))
        time.sleep(.1)
        for _ in range(steps):
            event = Quartz.CGEventCreateScrollWheelEvent(None,Quartz.kCGScrollEventUnitPixel,1,pixels)
            Quartz.CGEventSetLocation(event,middle)
            post(event)
            time.sleep(.05)
        time.sleep(1)

    def listed(self):
        """Loaded chat list rows. Rows outside the view are empty placeholders."""
        return {str(attr(r,"AXIdentifier")).removeprefix(ROW):r for r in attr(self.tagged("session_list"),"AXChildren") or ()
                if str(attr(r,"AXIdentifier")).startswith(ROW)}

    def chats(self, stop):
        """Names and row text from the top of the list, until stop(row text) is true of the lowest row in view."""
        self.scroll("session_list",25,400)
        found = {}
        while True:
            page = {name:str(attr(row,"AXTitle")) for name,row in self.listed().items()}
            before = len(found)
            found.update(page)
            if len(found)==before or stop(list(page.values())[-1]):
                return list(found.items())
            self.scroll("session_list",3,-100)

    def row(self, chat):
        """Middle of the chat's row, scrolled into view."""
        _,top,_,height = box(self.tagged("session_list"))
        for attempt in range(30):
            if chat in (rows := self.listed()):
                x,y,w,h = box(rows[chat])
                if top <= y+h/2 <= top+height:
                    return x+w/2, y+h/2
            self.scroll("session_list",*((25,400) if not attempt else (3,-100)))
        raise WrongChat

    def menu(self, chat, *titles):
        """Open the chat's menu and return the first item with one of these titles."""
        usual = self.shown()
        self.click(self.row(chat),right=True)
        item = self.wait(lambda: find(attr(self.app,"AXWindows") or (),lambda n: attr(n,"AXTitle") in titles),3)
        return usual, item

    def open(self, chat):
        """Show a chat at its newest message. Returns whether it was unread."""
        usual, item = self.menu(chat,"Mark as Read","Mark as Unread")
        unread = item is not None and attr(item,"AXTitle")=="Mark as Read"
        self.dismiss(usual)
        self.close(chat)
        self.click(self.row(chat))
        time.sleep(1)
        if not self.wait(lambda: self.tagged("chat_message_list") is not None and self.heading(chat),5):
            raise WrongChat
        self.scroll("chat_message_list",20,-400)
        return unread

    def close(self, chat):
        """Clicking the open chat's row closes it. WeChat marks messages in an open chat as read when they arrive."""
        if self.tagged("chat_message_list") is not None and self.heading(chat):
            self.click(self.row(chat))
            if not self.wait(lambda: self.tagged("chat_message_list") is None,5):
                raise WrongChat

    def heading(self, chat):
        """Whether the chat's name is shown outside the two lists. A group's has its member count after it."""
        name = re.compile(re.escape(" ".join(chat.split()))+r"( ?[((]\d+[))])?")
        todo = self.windows()
        for node in todo:
            if attr(node,"AXIdentifier") in LISTS:
                continue
            if any(name.fullmatch(" ".join(str(attr(node,key) or "").split())) for key in ("AXTitle","AXValue")):
                return True
            todo.extend(attr(node,"AXChildren") or ())
        return False

    def mark_unread(self, chat):
        usual, item = self.menu(chat,"Mark as Unread")
        if item is None:
            self.dismiss(usual)
            return
        x,y,w,h = box(item)
        self.click((x+w/2,y+h/2))
        time.sleep(.5)

    def page(self):
        rows = {}
        for i,row in enumerate(attr(self.tagged("chat_message_list"),"AXChildren") or ()):
            tag = attr(row,"AXIdentifier")
            if tag != "virtual_cell":
                rows[i] = dict(text=str(attr(row,"AXTitle") or ""),message=bool(tag),row=row)
        return rows

    def up(self):
        self.scroll("chat_message_list",2,90)

    def sender(self, row):
        """(side, name) from the profile card that opens from the picture. The user's own picture is on the right.
        None while the picture is out of view."""
        _,top,_,height = box(self.tagged("chat_message_list"))
        x,y,width,_ = spot = box(row["row"])
        if not top+4 <= y+PICTURE[1] <= top+height-4:
            return None
        usual = self.shown()
        for side,at in (("left",x+PICTURE[0]),("right",x+width-PICTURE[0])):
            self.click((at,y+PICTURE[1]))
            if not self.wait(lambda: self.shown()>usual,1.5):
                continue
            card = self.wait(lambda: self.tagged("head_view_"),2)
            name = attr(card,"AXTitle") if card is not None else None
            self.dismiss(usual)
            # A message arriving meanwhile moves the rows, so the card could belong to another one.
            if not name or box(row["row"])!=spot or str(attr(row["row"],"AXTitle") or "")!=row["text"]:
                raise SenderUnreadable
            return side, str(name)
        raise SenderUnreadable

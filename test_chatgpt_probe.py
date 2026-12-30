"""Regression checks for the read-only ChatGPT history spike."""
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import patch

from chatgpt_probe import candidates, chat_id, summary


class ChatGPTProbe(unittest.TestCase):
    def test_project_links_and_scope(self):
        key = '01234567-89ab-cdef-0123-456789abcdef'
        url = 'https://chatgpt.com/g/g-p-123/c/'+key
        self.assertEqual(chat_id(url),key)
        self.assertIsNone(chat_id(url.replace('chatgpt.com','example.org')))
        self.assertIsNone(chat_id(url.replace('/c/','/share/')))
        with patch('chatgpt_probe.chrome_root',return_value=Path('Chrome')), \
             patch('chatgpt_probe.read',return_value={'profiles':{'Default':'owner'}}), \
             patch('chatgpt_probe.check_owner'), \
             patch('chatgpt_probe.snapshot',return_value=[(url+'?private=value',),(url+'#section',)]) as rows:
            self.assertEqual(candidates(date(2026,9,27)),{key:url})
            lo,hi=rows.call_args.args[-1]
            self.assertEqual(hi-lo,23*3600*1000000)

    def test_heading_echo_and_controls_are_not_turns(self):
        events=[('AXHeading','You said:'),('AXStaticText','You said:'),
                ('AXStaticText','first'),('AXButton','Copy message'),
                ('AXStaticText','thinking duration'),('AXHeading','ChatGPT said:'),
                ('AXStaticText','ChatGPT said:'),('AXStaticText','reply'),('AXButton','Copy')]
        users,replies=summary(events*2)
        self.assertEqual((len(users),len(replies)),(2,2))
        self.assertEqual(users[0],users[1])
        self.assertNotEqual(users[0],replies[0])
        self.assertEqual(summary(events[:2]),[[],[]])

class ChatGPTArchive(unittest.TestCase):
    def test_selected_branch_and_nz_midnight(self):
        from chatgpt_export_probe import branch, measure
        def node(key,parent,role,at=3600*11):
            return dict(parent=parent,message=dict(id=key,author=dict(role=role),create_time=at,
                        content=dict(parts=["sample"])))
        nodes=dict(root=dict(parent=None),old=node("old","root","user",3600*11-1),
                   edit=node("edit","old","user"),other=node("other","old","user"),
                   tool=node("tool","edit","tool"),hidden=node("hidden","tool","assistant"),
                   discarded=node("discarded","edit","assistant"),reply=node("reply","hidden","assistant"))
        nodes["hidden"]["message"]["metadata"]={"is_visually_hidden_from_conversation":True}
        chat=dict(id="chat",current_node="reply",mapping=nodes)
        self.assertEqual([m["id"] for m in branch(chat)],["old","edit","reply"])
        from datetime import datetime, timezone
        midnight=int(datetime(2026,12,28,11,tzinfo=timezone.utc).timestamp())
        for n in nodes.values():
            if "message" in n:
                n["message"]["create_time"] += midnight-3600*11
        result=measure([chat,chat],date(2026,12,29))
        self.assertEqual(result,dict(chats=2,candidate_turns=1,with_visible_reply=1,duplicates=3))
        nodes["edit"]["parent"]="reply"
        self.assertRaises(ValueError,branch,chat)
        nodes["edit"]["parent"]="missing"
        self.assertEqual(measure([chat],date.today())["invalid_chats"],1)

    def test_archive_parts_and_missing_time(self):
        from chatgpt_export_probe import conversations,measure
        from tempfile import TemporaryDirectory
        import json
        from zipfile import ZipFile
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"sample.zip"
            message=dict(id="m",author=dict(role="user"),content=dict(parts=["text"]))
            c=dict(id="a",current_node="m",mapping=dict(m=dict(message=message,parent=None)))
            with ZipFile(path,"w") as archive:
                archive.writestr("conversations-000.json",json.dumps([c]))
                archive.writestr("conversations-001.json",json.dumps([dict(raw=c)]))
                archive.writestr("other.json","invalid")
            self.assertEqual(measure(conversations(path),date.today()),dict(chats=2,unusable_messages=2))

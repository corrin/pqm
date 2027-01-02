import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from chatgpt_native import Sync, turns

AT=datetime(2026,12,29,11,30,tzinfo=timezone.utc)
END=datetime(2026,12,30,1,tzinfo=timezone.utc)


def sample():
    return dict(id='first',title='Work',messages=[
        dict(role='user',at=AT.timestamp(),text='Check it',id='u1'),
        dict(role='assistant',at=AT.timestamp()+20,text='Done\npassword: hidden',id='a1'),
        dict(role='user',at=AT.timestamp()+50,text='password: hidden',id='u2'),
        dict(role='user',at=AT.timestamp()+55,text='automated',automated=True,id='u3')])


class NativeChatGPT(unittest.TestCase):
    def test_installed_origin(self):
        from base64 import b64decode
        from hashlib import sha256
        from chatgpt_native import ORIGIN
        manifest=json.loads((Path(__file__).parent/'chatgpt_chrome'/'manifest.json').read_text())
        digest=sha256(b64decode(manifest['key'])).hexdigest()[:32]
        key=''.join(chr(97+int(c,16)) for c in digest)
        self.assertEqual(ORIGIN,'chrome-extension://'+key+'/')
        self.assertEqual(manifest['host_permissions'],['https://chatgpt.com/*'])

    def test_visible_replies(self):
        rows=list(turns(sample(),'project',END))
        self.assertEqual(len(rows),2)
        day,r=rows[0]
        self.assertEqual(day,'2026-12-30')
        self.assertEqual(r['reply_body'],'Done\n[possible credential omitted]')
        self.assertEqual(r['project_id'],'project')
        self.assertEqual(rows[1][1]['withheld'],'possible_credential')
        self.assertNotIn('hidden',str(rows))

    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.writer=Mock()
        self.items=[dict(id=k,updated=int(AT.timestamp()*1000),project=None) for k in ('first','second')]
        p=patch('chatgpt_native.known_chats',return_value={'first','second'})
        p.start()
        self.addCleanup(p.stop)

    def sync(self):
        s=Sync(self.writer,self.root)
        s.end=END
        return s

    def test_no_checkpoint_on_partial_or_failed_receipt(self):
        s=self.sync()
        self.assertRaises(PermissionError,s.start,'account',self.items[:1])
        s.start('account',self.items)
        s.accept(sample())
        self.assertRaises(ValueError,s.finish)
        self.assertFalse(s.path.exists())
        s.accept(dict(id='second',messages=[]))
        with patch('chatgpt_native.neon_row',return_value={'n':0}):
            self.assertRaises(RuntimeError,s.finish)
        self.assertFalse(s.path.exists())
        with patch('chatgpt_native.neon_row',return_value={'n':2}):
            s.finish()
        self.assertTrue(s.path.exists())
        self.assertNotIn('Check it',s.path.read_text())
        self.assertRaises(PermissionError,self.sync().start,'other',self.items)
        self.assertEqual(self.sync().start('account',self.items),[])
        later=self.sync()
        later.end=datetime(2027,1,4,tzinfo=timezone.utc)
        self.items[0]['updated']+=1000
        self.assertEqual(later.start('account',self.items),['first'])

    def test_failed_run_keeps_the_chats_it_read(self):
        s=self.sync()
        s.start('account',self.items)
        s.accept(sample())
        with patch('chatgpt_native.neon_row',return_value={'n':2}) as sql:
            s.handle(dict(kind='error',reason='HTTP429'))
        sql.assert_called_once()
        self.assertEqual(self.writer.send.call_args.args[3][2:],[0,'HTTP429'])
        self.assertEqual(json.loads(s.status.read_text())['state'],'HTTP429')
        self.assertEqual(self.sync().start('account',self.items),['second'])
        unstarted=self.sync()
        with patch('chatgpt_native.neon_row') as sql:
            unstarted.finish('SignIn')
            sql.assert_not_called()

    def test_preview_no_database_writes(self):
        (self.root/'chatgpt-preview').touch()
        s=self.sync()
        s.start('account',self.items)
        s.accept(sample())
        s.accept(dict(id='second',messages=[]))
        with patch('chatgpt_native.neon_row') as sql:
            s.finish()
            sql.assert_not_called()
        self.writer.send.assert_not_called()
        self.assertFalse(s.path.exists())
        self.assertEqual(json.loads(s.status.read_text())['turns'],2)

    def test_claude_rechecks_briefly_and_keeps_exact_times(self):
        from claude_native import ClaudeSync
        s=ClaudeSync(self.writer,self.root)
        s.end=END
        at='2026-12-29T11:30:00.123456+00:00'
        s.start('account',self.items)
        s.accept(dict(id='first',title='',messages=[dict(role='user',at=at,text='Hello',id='u1')]))
        s.skip('second','HTTP500')
        with patch('chatgpt_native.neon_row',return_value={'n':1}) as sql:
            s.finish()
        provider,day,items=sql.call_args.args[3]
        self.assertEqual((provider,day),('claude','2026-12-30'))
        self.assertEqual([json.loads(items)[0][k] for k in ('sent_at','topic')],[at,'Claude'])
        self.assertEqual(self.writer.send.call_args.args[0],'claude-web')
        self.assertEqual(self.writer.send.call_args.args[3][2:],[1,'ChatsUnreadable'])
        # Read chats older than the recheck window stay closed. The unread one is tried again.
        later=ClaudeSync(self.writer,self.root)
        later.end=END
        self.assertEqual(later.start('account',self.items),['second'])
        from chatgpt_native import stamp
        self.assertRaises(ValueError,stamp,'2026-12-29T11:30:00')


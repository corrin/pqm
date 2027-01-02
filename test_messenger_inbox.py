from datetime import datetime
import unittest
from unittest.mock import patch

from messenger_inbox import NZ, age, choose, preview, stamp, title
from messenger_native import process

NOW = int(datetime(2027,1,2,16,0,tzinfo=NZ).timestamp()*1000)
MINUTE = 60000


def shown(ms, author, text):
    at = datetime.fromtimestamp(ms/1000,NZ)
    return dict(day=f'{at.day} {at:%B %Y},',clock=f'{at:%H:%M}',author=author,text=text)


class Inbox(unittest.TestCase):
    def setUp(self):
        self.state = dict(owner='1',name='Self',chats={'2':dict(peer='Known Person')},
                          known={'10':['2',NOW-9*MINUTE,False,None]},pending={})
        self.new = [['20',NOW-50*MINUTE],['21',NOW-40*MINUTE]]
        self.private = dict(path='/e2ee/t/77',lines=['New Person','hello','·','40m'])
        self.messages = [shown(NOW-50*MINUTE,'New','hi'),shown(NOW-40*MINUTE,'You','hello')]

    def run_once(self, chats, found, groups=(), now=NOW):
        snapshot = dict(account='1',groups=[[['10',NOW-9*MINUTE]],*groups])
        with patch('messenger_native.save_private'),patch('messenger_native.deliver',side_effect=lambda c,s,rows:len(rows)) as send:
            plan = process(self.state,dict(kind='plan',snapshot=snapshot,chats=chats),now,None)
            opened = {c['path'] for c in plan['open']}
            result = process(self.state,dict(kind='finish',snapshot=snapshot,captures={},chats=chats,
                found=[dict(c) for c in found if c['path'] in opened]),now,None)
        return opened,result,[r for call in send.call_args_list for r in call.args[2]]

    def test_new_encrypted_chat_is_added_once(self):
        found = [dict(path='/e2ee/t/77',state='Captured',messages=self.messages)]
        opened,result,rows = self.run_once([self.private],found,[self.new])
        self.assertEqual(opened,{'/e2ee/t/77'})
        self.assertEqual([(r['message_id'],r['chat_id'],r['from_me'],r['person_id'],r['person']) for r in rows],
                         [('20','77',False,None,'New Person'),('21','77',True,'1','Self')])
        self.assertEqual((result['pending'],result['error']),(0,None))
        opened,_,rows = self.run_once([self.private],found,[self.new])
        self.assertEqual((opened,rows),(set(),[]))

    def test_two_chats_with_the_same_times_are_not_guessed(self):
        other = dict(self.private,path='/e2ee/t/88',lines=['Other','hey','·','40m'])
        found = [dict(path=p,state='Captured',messages=self.messages) for p in ('/e2ee/t/77','/e2ee/t/88')]
        _,result,rows = self.run_once([self.private,other],found,[self.new])
        self.assertEqual((rows,result['pending'],result['error']),([],2,'UnmappedHistory'))
        self.assertEqual(self.run_once([self.private,other],found,[self.new])[0],set())

    def test_single_match_waits_for_every_candidate(self):
        other = dict(self.private,path='/e2ee/t/88',lines=['Other','hey','·','40m'])
        found = [dict(path='/e2ee/t/77',state='Captured',messages=self.messages[1:]),dict(path='/e2ee/t/88',state='NoMessages')]
        _,result,rows = self.run_once([self.private,other],found,[self.new[1:]])
        self.assertEqual((rows,result['error']),([],'ChatUnavailable'))
        self.assertTrue(self.run_once([self.private,other],found,[self.new[1:]])[0])

    def test_group_keeps_each_sender(self):
        chat = dict(path='/t/99',lines=['Team','Ann: yes','·','5m'])
        found = [dict(path='/t/99',state='Captured',messages=[shown(NOW-6*MINUTE,'Bob','lunch?'),
                 shown(NOW-5*MINUTE,'Ann','yes'),shown(NOW-5*MINUTE,'Ann','yes')])]
        _,_,rows = self.run_once([chat],found)
        self.assertEqual([(r['person'],r['person_id'],r['is_group'],r['chat']) for r in rows],
                         [('Bob',None,True,'Team'),('Ann',None,True,'Team'),('Ann',None,True,'Team')])
        self.assertEqual(len({r['message_id'] for r in rows}),3)
        self.assertEqual(self.run_once([chat],found)[0],set())

    def test_repeated_text_is_noticed_and_keeps_old_ids(self):
        chat = dict(path='/t/99',lines=['Ann','ok','·','5m'])
        old = shown(NOW-5*MINUTE,'Ann','ok')
        _,_,first = self.run_once([chat],[dict(path='/t/99',state='Captured',messages=[old])])
        later = NOW+120*MINUTE
        again = [dict(path='/t/99',state='Captured',messages=[old,shown(later-3*MINUTE,'Ann','ok')])]
        opened,_,rows = self.run_once([dict(chat,lines=['Unread message:','Ann','ok','·','3m'])],again,now=later)
        self.assertEqual(opened,{'/t/99'})
        self.assertEqual(rows[0]['message_id'],first[0]['message_id'])
        self.assertEqual(len({r['message_id'] for r in rows}),2)

    def test_failed_read_is_reported_and_retried(self):
        chat = dict(path='/t/99',lines=['Ann','ok','·','5m'])
        for _ in range(2):
            opened,result,_ = self.run_once([chat],[dict(path='/t/99',state='NoMessages')])
            self.assertEqual((opened,result['error']),({'/t/99'},'ChatUnavailable'))

    def test_old_chats_stay_closed(self):
        chats = [dict(path='/t/99',lines=['Ann','ok','·','9w'])]
        self.assertEqual(choose(self.state,dict(groups=[]),chats,NOW),[])

    def test_rows_and_dates(self):
        unread = ['Unread message:','Ann','hello','·','1d']
        self.assertEqual(title(unread),'Ann')
        self.assertEqual(preview(unread),preview(['Ann','hello','·','2d']))
        self.assertEqual(age(unread),(86400000,2*86400000))
        friday = datetime(2027,1,1,12,43,tzinfo=NZ).timestamp()*1000
        self.assertEqual(stamp('Friday','12:43',NOW),friday)
        self.assertEqual(stamp('1 January 2027,','12:43',NOW),friday)
        self.assertEqual(stamp('Saturday','12:43',NOW),datetime(2026,12,26,12,43,tzinfo=NZ).timestamp()*1000)
        self.assertEqual(stamp('','12:43',NOW),datetime(2027,1,2,12,43,tzinfo=NZ).timestamp()*1000)
        self.assertIsNone(stamp('1 January 1970,','12:00',NOW))


if __name__ == '__main__':
    unittest.main()

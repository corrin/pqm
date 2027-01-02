import json
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from messenger_sync import prepare, START_MS
from messenger_native import WINDOW, align, plan, process, replay
from messenger_sync import digest


class Enrollment(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'messages.zip'
        self.refs = [dict(account_id='1',chat_id='2',person_id=str(i+1),message_id=str(i+10),
                          sec=START_MS//1000+i,from_me=i==0) for i in range(2)]
        self.messages = [dict(senderName='Peer' if i else 'Self',messageId=str(i+10),
                              text='test',timestamp=START_MS+1000*i+12) for i in range(3)]
        self.messages.append(dict(self.messages[0],timestamp=START_MS-1,messageId='9'))

    def prepare(self):
        with ZipFile(self.path,'w') as z:
            z.writestr('messages/chat.json',json.dumps(dict(threadName='Example',
                participants=['Self','Peer'],messages=self.messages)))
            z.writestr('export_report.json',json.dumps(dict(threads=dict(exported=1,failed=0),
                messages=dict(written=len(self.messages),decodeFailures=0,
                              excludedDisappearingAndRaven=0,skippedByReason={}))))
        return prepare(self.path,self.refs,'1')

    def test_add_only_missing_in_range(self):
        state,rows = self.prepare()
        self.assertEqual(set(state['known']),{'10','11','12'})
        self.assertEqual([r['message_id'] for r in rows],['12'])
        self.assertEqual(rows[0]['person_id'],'2')
        self.assertNotIn('test',json.dumps(state))

    def test_direction_conflict(self):
        self.messages[1]['senderName']='Self'
        with self.assertRaisesRegex(ValueError,'ReferenceConflict'):
            self.prepare()

    def test_secret_and_replay(self):
        self.messages[2]['text']='password: example'
        _,rows=self.prepare()
        self.assertNotIn('body',rows[0])
        self.refs.append(dict(self.refs[1],message_id='12',sec=START_MS//1000+2))
        self.assertEqual(self.prepare()[1],[])

    def live(self):
        state,_=self.prepare()
        snapshot=dict(account='1',groups=[[['12',START_MS+2012],['13',START_MS+61000]]])
        now=START_MS+72000
        visible=[dict(clock='00:00',author='Peer',text='test'),
                 dict(clock='00:01',author='You',text='finished')]
        return state,snapshot,now,visible

    def test_anchor_and_replay(self):
        state,snap,now,visible=self.live()
        request=dict(snapshot=snap,kind='finish',captures={'2':dict(state='Captured',messages=visible)})
        with patch('messenger_native.deliver',return_value=1) as deliver, patch('messenger_native.save_private'):
            outcome=process(state,request,now,None)
            self.assertEqual(outcome['added'],1)
            row,=deliver.call_args.args[2]
            self.assertEqual((row['message_id'],row['body'],row['from_me']),('13','finished',True))
            self.assertEqual(process(state,request,now,None)['added'],0)
            deliver.assert_called_once()

    def test_unopened_chat_remains_pending_beyond_window(self):
        state,snap,now,visible=self.live()
        with patch('messenger_native.save_private'),patch('messenger_native.deliver') as send:
            req=dict(snapshot=snap,kind='finish',captures={'2':dict(state='UnknownPeer')})
            self.assertEqual(process(state,req,now,None)['error'],'ChatUnavailable')
            send.assert_not_called()
        state['through']=now+WINDOW*2
        work,_,_=plan(state,snap,now+WINDOW*2)
        self.assertEqual(work[0]['missing'],['13'])

    def test_unverified_identity_or_clock_stops_delivery(self):
        state,snap,now,visible=self.live()
        job=plan(state,snap,now)[0][0]
        self.assertFalse(align(state,job,[dict(visible[0],text='other'),visible[1]]))
        self.assertFalse(align(state,job,[visible[0],dict(visible[1],clock='00:02')]))
        self.assertFalse(align(state,job,visible[1:]))
        with self.assertRaisesRegex(ValueError,'AccountMismatch'):
            plan(state,dict(snap,account='3'),now)
        with self.assertRaisesRegex(ValueError,'HistoryUnavailable'):
            plan(state,dict(snap,groups=[]),now)

    def test_same_minute_requires_complete_order_and_prior_anchor(self):
        state,snap,now,visible=self.live()
        snap['groups'][0].append(['14',START_MS+62000])
        job=plan(state,snap,now)[0][0]
        visible.append(dict(clock='00:01',author='Peer',text='thanks'))
        self.assertEqual([r['message_id'] for r in align(state,job,visible)],['13','14'])
        self.assertFalse(align(state,job,visible[1:]))
        self.assertFalse(align(state,job,visible[:2]))
        state['known']['13']=['2',START_MS+61000,True,digest('finished')]
        job['missing']=['14']
        self.assertFalse(align(state,job,visible[1:]))
        self.assertFalse(align(state,job,[visible[0],visible[2],visible[1]]))
        job['entries'][-1][1]=START_MS+61000
        self.assertFalse(align(state,job,visible))

    def test_replay_compares_held_out_message_without_saving(self):
        state,snap,now,visible=self.live()
        state['known']['13']=['2',START_MS+61000,True,digest('finished')]
        req=dict(snapshot=snap,kind='finish',captures={'2':dict(state='Captured',messages=visible)})
        with patch('messenger_native.save_private') as save,patch('messenger_native.deliver') as upload:
            self.assertTrue(replay(state,req,now)['matched'])
            save.assert_not_called()
            upload.assert_not_called()

    def test_unknown_thread_and_offline_gap(self):
        state,snap,now,visible=self.live()
        state['through']=START_MS
        snap['groups'].append([['90',now]])
        with patch('messenger_native.save_private'),patch('messenger_native.deliver',return_value=1):
            req=dict(snapshot=snap,kind='finish',captures={'2':dict(state='Captured',messages=visible)})
            result=process(state,req,now+WINDOW*2,None)
            self.assertEqual(result['error'],'UnmappedHistory')
            self.assertEqual(state['pending'],{'90':now})

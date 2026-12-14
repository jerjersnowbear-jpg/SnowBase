import tempfile, os, datetime as dt, concurrent.futures, unittest
from pathlib import Path
from edf import server
class TestDining(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); server.DB=str(Path(self.tmp.name)/'test.sqlite3'); server.init()
  d=server.today()+dt.timedelta(days=1)
  while d.weekday()>4: d+=dt.timedelta(days=1)
  self.b={'day':str(d),'slot':'11:00','host':'Test Host','diners':[{'name':'Test Guest','meal':'s1','beverage':'Water','notes':''}]}
 def tearDown(self): self.tmp.cleanup()
 def book(self):
  try:
   with server.connect() as c:
    c.execute('BEGIN IMMEDIATE'); return server.create(c,self.b)
  except ValueError as e: return str(e)
 def test_simultaneous(self):
  with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex: results=list(ex.map(lambda _:self.book(),range(10)))
  self.assertEqual(sum(isinstance(r,dict) for r in results),1); self.assertEqual(sum('already reserved' in r for r in results if isinstance(r,str)),9)
 def test_invalid_meal_is_atomic(self):
  self.b['diners'].append({'name':'Test Two','meal':'not-published','beverage':'Coffee','notes':''}); self.assertIn('no longer available',self.book()); self.b['diners'].pop(); self.assertIsInstance(self.book(),dict)
 def test_individual_orders_persist(self):
  self.b['diners'].append({'name':'Test Two','meal':'s2','beverage':'  Iced tea  ','notes':'Test note'})
  r=self.book(); self.assertIsInstance(r,dict)
  with server.connect() as c:
   import json
   saved=json.loads(c.execute('SELECT data FROM reservations WHERE id=?',(r['id'],)).fetchone()[0])
  self.assertEqual([(d['name'],d['mealName'],d['beverage']) for d in saved['diners']],[('Test Guest','Herb-roasted chicken','Water'),('Test Two','Grilled salmon','Iced tea')])
 def test_missing_beverage_is_atomic(self):
  self.b['diners'][0]['beverage']='   '; self.assertIsInstance(self.book(),str)
  self.b['diners'][0]['beverage']='No beverage'; self.assertIsInstance(self.book(),dict)
 def test_cancel_releases_slot(self):
  r=self.book(); self.assertIsInstance(r,dict)
  with server.connect() as c: c.execute("UPDATE reservations SET status='Cancelled' WHERE id=?",(r['id'],))
  self.assertIsInstance(self.book(),dict)
 def test_weekly_dates(self):
  m={'id':'w','type':'weekly','name':'Test','description':'','start':'2026-12-14','end':'2026-12-20','active':True}; server.config_validate('menus',[m]); self.assertTrue(server.available(m,'2026-12-20')); self.assertFalse(server.available(m,'2026-12-21'))
 def test_two_email_copies(self):
  from unittest.mock import patch, MagicMock
  self.b['confirmationEmail']='guest@example.test'; r=self.book()
  env={'EDF_SMTP_HOST':'test.invalid','EDF_SMTP_FROM':'sender@example.test','EDF_NOTIFY_TO':'staff@example.test','EDF_SMTP_MODE':'ssl','EDF_SMTP_USER':''}
  with patch.dict(os.environ,env), patch.object(server.smtplib,'SMTP_SSL') as fake:
   smtp=fake.return_value.__enter__.return_value
   self.assertEqual(server.send_notification(r['id']),{'emailStatus':'Sent','guestEmailStatus':'Sent'})
   messages=[call.args[0] for call in smtp.send_message.call_args_list]
   self.assertEqual([str(m['To']) for m in messages],['staff@example.test','guest@example.test'])
   for m in messages:
    for token in [r['id'],r['day'],r['slot'],'Test Guest','Herb-roasted chicken','Water']: self.assertIn(token,m.get_content())
   server.send_notification(r['id']); self.assertEqual(smtp.send_message.call_count,2)
 def test_invalid_email_and_duplicate_slot(self):
  self.b['confirmationEmail']='bad address'; self.assertIn('valid confirmation email',self.book()); self.b['confirmationEmail']='guest@example.test'; self.assertIsInstance(self.book(),dict); self.assertIn('already reserved',self.book())
  with server.connect() as c: self.assertEqual(c.execute('SELECT count(*) FROM email_outbox').fetchone()[0],1)
 def test_same_recipient(self):
  from unittest.mock import patch
  with patch.dict(os.environ,{'EDF_NOTIFY_TO':'staff@example.test'}):
   self.b['confirmationEmail']='staff@example.test'; r=self.book()
   with server.connect() as c: self.assertEqual(c.execute('SELECT guest_status FROM email_outbox WHERE reservation_id=?',(r['id'],)).fetchone()[0],'Same as staff')
if __name__=='__main__': unittest.main()

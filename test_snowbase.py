import base64, concurrent.futures, datetime as dt, json, os, tempfile, threading, unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import snowbase as sb

class Integration(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.old=sb.DATA; sb.DATA=Path(self.tmp.name)/'data'
  self.env=patch.dict(os.environ,{'EDF_ADMIN_PASSWORD':'test-password-only-1234','EDF_SMTP_HOST':'','EDF_NOTIFY_TO':''});self.env.start();sb.init()
  self.server=sb.ThreadingHTTPServer(('127.0.0.1',0),sb.Handler); self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
  self.base='http://127.0.0.1:'+str(self.server.server_port);self.admin='Basic '+base64.b64encode(b'staff:test-password-only-1234').decode()
  d=sb.edf.today()+dt.timedelta(days=1)
  while d.weekday()>4:d+=dt.timedelta(days=1)
  self.day=str(d);self.b={'day':self.day,'slot':'11:00','host':'Fictional host','diners':[{'name':'Fictional guest','meal':'s1','beverage':'Water','notes':''}]}
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.thread.join();self.env.stop();sb.DATA=self.old;self.tmp.cleanup()
 def call(self,path,b=None,auth=None,origin=None):
  headers={'Content-Type':'application/json'} if b is not None else {}
  if auth:headers['Authorization']=auth
  if origin:headers['Origin']=origin
  req=Request(self.base+path,data=json.dumps(b).encode() if b is not None else None,headers=headers)
  try:
   with urlopen(req,timeout=10) as r:return r.status,json.loads(r.read())
  except HTTPError as e:return e.code,json.loads(e.read())
 def project(self,p):
  c,r=self.call('/api/snowbase/admin/create',{'name':p},self.admin);self.assertEqual(c,201);return 'Bearer '+r['apiKey']
 def path(self,p,action):return '/api/snowbase/projects/'+p+'/items/records/'+action
 def test_cross_device(self):
  self.assertEqual(self.call('/api/public?day='+self.day)[1]['taken'],[])
  c,r=self.call('/api/book',self.b);self.assertEqual(c,201)
  self.assertIn('11:00',self.call('/api/public?day='+self.day)[1]['taken'])
  self.assertEqual(self.call('/api/book',self.b)[0],409)
  self.assertEqual(self.call('/api/admin/day?day='+self.day)[0],401)
  c,a=self.call('/api/admin/day?day='+self.day,auth=self.admin);self.assertEqual(a['reservations'][0]['id'],r['id']);self.assertEqual(a['reservations'][0]['diners'][0]['beverage'],'Water')
  self.assertNotIn('Fictional guest',json.dumps(self.call('/api/public?day='+self.day)[1]))
 def test_concurrent_http(self):
  with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:codes=list(ex.map(lambda _:self.call('/api/book',self.b)[0],range(10)))
  self.assertEqual(codes.count(201),1);self.assertEqual(codes.count(409),9)
 def test_projects_and_versions(self):
  a=self.project('alpha');b=self.project('bravo');p=self.path('alpha','put');record={'id':'a','value':{'count':1},'version':0}
  self.assertEqual(self.call(p,record,b)[0],401);self.assertEqual(self.call(p,record)[0],401)
  self.assertEqual(self.call(p,record,a)[1]['version'],1);self.assertEqual(self.call(p,record,a)[0],409)
  record['version']=1;record['value']['count']=2;self.assertEqual(self.call(p,record,a)[1]['version'],2)
  self.assertEqual(self.call(self.path('bravo','list'),auth=b)[1]['records'],[])
  self.assertEqual(self.call(self.path('alpha','get'),{'id':'a'},a)[1]['value']['count'],2)
  self.assertEqual(self.call(self.path('alpha','delete'),{'id':'a','version':2},a)[0],200)
 def test_rotate_and_admin(self):
  self.assertEqual(self.call('/api/snowbase/admin/projects')[0],401);a=self.project('alpha')
  c,r=self.call('/api/snowbase/admin/rotate',{'name':'alpha'},self.admin);self.assertEqual(c,200)
  self.assertEqual(self.call(self.path('alpha','list'),auth=a)[0],401)
  self.assertEqual(self.call(self.path('alpha','list'),auth='Bearer '+r['apiKey'])[0],200)
 def test_backup(self):
  a=self.project('alpha');self.call(self.path('alpha','put'),{'id':'one','version':0,'value':{'x':7}},a);self.call('/api/book',self.b)
  dest=sb.backup(Path(self.tmp.name)/'backup');self.assertTrue((dest/'manifest.json').exists())
  with sb.db(dest/'edf.sqlite3') as c:self.assertEqual(c.execute('select count(*) from reservations').fetchone()[0],1)
  with sb.db(dest/'projects/alpha.sqlite3') as c:self.assertEqual(c.execute('select count(*) from records').fetchone()[0],1)
 def test_browser_origin(self):
  self.assertEqual(self.call('/api/book',self.b,origin='https://untrusted.example')[0],403)
  self.assertEqual(self.call('/api/book',self.b,origin=self.base)[0],201)
 def test_pages(self):
  for path,marker in [('/','SNOWBASE SHARED SERVER'),('/console','SnowBase')]:
   with urlopen(self.base+path) as r:self.assertIn(marker,r.read().decode())
if __name__=='__main__':unittest.main()

"""Executive dining prototype: standard-library HTTP + SQLite. Local evaluation only."""
import os, json, sqlite3, secrets, hmac, base64, re, datetime as dt
import smtplib, ssl
from email.message import EmailMessage
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parent
DB=os.getenv('EDF_DB',str(ROOT/'dining.sqlite3'))
TZ=ZoneInfo(os.getenv('EDF_TZ','America/New_York'))
DEFAULT={'slots':['11:00','11:30','12:00','12:30','13:00'],'maxParty':8,'weekdays':[1,2,3,4,5]}
SAMPLE=[{'id':'s1','type':'seasonal','name':'Herb-roasted chicken','description':'Roasted vegetables and potatoes','start':'','end':'','active':True},{'id':'s2','type':'seasonal','name':'Grilled salmon','description':'Rice pilaf and seasonal vegetables','start':'','end':'','active':True},{'id':'s3','type':'seasonal','name':'Garden grain bowl','description':'Quinoa, greens and roasted vegetables','start':'','end':'','active':True}]
def today(): return dt.datetime.now(TZ).date()
class ClosingConnection(sqlite3.Connection):
 def __exit__(self,*args):
  try: return super().__exit__(*args)
  finally: self.close()
def connect():
 c=sqlite3.connect(DB,timeout=15,factory=ClosingConnection); c.row_factory=sqlite3.Row; return c
def init():
 with connect() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS reservations (id TEXT PRIMARY KEY, day TEXT NOT NULL, slot TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL); CREATE UNIQUE INDEX IF NOT EXISTS one_slot ON reservations(day,slot) WHERE status != 'Cancelled'; CREATE TABLE IF NOT EXISTS email_outbox (reservation_id TEXT PRIMARY KEY, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0);''')
  if 'guest_status' not in {r[1] for r in c.execute('PRAGMA table_info(email_outbox)')}:
   c.execute("ALTER TABLE email_outbox ADD COLUMN guest_status TEXT NOT NULL DEFAULT 'Not requested'")
  start=today()-dt.timedelta(days=today().weekday()); week=[{'id':'w1','type':'weekly','name':'Braised beef','description':'Mashed potatoes and green beans','start':str(start),'end':str(start+dt.timedelta(days=6)),'active':True}]
  c.executemany('INSERT OR IGNORE INTO config VALUES (?,?)', [('settings',json.dumps(DEFAULT)),('menus',json.dumps(SAMPLE+week))])
def get(c,k): return json.loads(c.execute('SELECT value FROM config WHERE key=?',(k,)).fetchone()[0])
def dayval(s):
 if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s): raise ValueError('Invalid date.')
 return dt.date.fromisoformat(s)
def available(m,d): return m['active'] and (not m['start'] or m['start']<=d) and (not m['end'] or m['end']>=d)
def clean(v,n=150,required=True):
 if not isinstance(v,str) or len(v.strip())>n or (required and not v.strip()): raise ValueError('Please check required text fields.')
 return v.strip()
def config_validate(k,v):
 if k=='settings':
  slots=v['slots']; days=v['weekdays']; maxp=v['maxParty']
  if not isinstance(slots,list) or not 1<=len(slots)<=48 or len(set(slots))!=len(slots) or any(not isinstance(s,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',s) for s in slots): raise ValueError('Enter unique 24-hour times.')
  if not isinstance(maxp,int) or not 1<=maxp<=40 or not isinstance(days,list) or not days or any(type(d)!=int or not 0<=d<=6 for d in days): raise ValueError('Invalid party size or service days.')
  return {'slots':sorted(slots),'weekdays':sorted(set(days)),'maxParty':maxp}
 if not isinstance(v,list) or len(v)>300: raise ValueError('Invalid menu.')
 out=[]; ids=set()
 for m in v:
  mid=clean(m['id'],80); typ=m['type']; start=m.get('start',''); end=m.get('end','')
  if mid in ids or typ not in ('seasonal','weekly') or type(m['active'])!=bool: raise ValueError('Invalid menu entry.')
  if start: dayval(start)
  if end: dayval(end)
  if typ=='weekly' and (not start or not end or (dayval(end)-dayval(start)).days!=6): raise ValueError('Weekly menu requires seven consecutive dates.')
  if start and end and end<start: raise ValueError('Menu end precedes start.')
  ids.add(mid); out.append({'id':mid,'type':typ,'name':clean(m['name'],100),'description':clean(m.get('description',''),400,False),'start':start,'end':end,'active':m['active']})
 return out
def valid_email(value):
 value=clean(value,254,False)
 if value and not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}",value): raise ValueError('Enter a valid confirmation email address.')
 return value

def create(c,b):
 d=b['day']; date=dayval(d); slot=b['slot']; s=get(c,'settings'); now=dt.datetime.now(TZ)
 if date<now.date() or (date-now.date()).days>365 or (date.weekday()+1)%7 not in s['weekdays'] or slot not in s['slots'] or (date==now.date() and slot<=now.strftime('%H:%M')): raise ValueError('This service time is not available.')
 diners=b['diners']; menu={m['id']:m for m in get(c,'menus') if available(m,d)}
 if not isinstance(diners,list) or not 1<=len(diners)<=s['maxParty']: raise ValueError('Invalid party size.')
 meals=[]
 for x in diners:
  if x['meal'] not in menu: raise ValueError('A selected meal is no longer available. Refresh the menu.')
  m=menu[x['meal']]; meals.append({'name':clean(x['name'],100),'meal':m['id'],'mealName':m['name'],'menuType':m['type'],'beverage':clean(x.get('beverage'),100),'notes':clean(x.get('notes',''),250,False)})
 r={'id':secrets.token_hex(6).upper(),'day':d,'slot':slot,'host':clean(b['host'],100),'diners':meals,'status':'Confirmed','confirmationEmail':valid_email(b.get('confirmationEmail',''))}
 try: c.execute('INSERT INTO reservations VALUES (?,?,?,?,?)',(r['id'],d,slot,r['status'],json.dumps(r)))
 except sqlite3.IntegrityError: raise ValueError('That slot is already reserved. Choose another time.')
 guest_status='Pending' if r['confirmationEmail'] else 'Not requested'
 if r['confirmationEmail'] and r['confirmationEmail'].lower()==os.getenv('EDF_NOTIFY_TO','').lower(): guest_status='Same as staff'
 c.execute("INSERT INTO email_outbox(reservation_id,status,guest_status) VALUES (?, 'Pending', ?)",(r['id'],guest_status))
 return r

def email_message(r,role="staff"):
 recipient=r["confirmationEmail"] if role=="guest" else os.getenv('EDF_NOTIFY_TO','')
 sender=os.environ['EDF_SMTP_FROM']
 msg=EmailMessage(); msg['From']=sender; msg['To']=recipient
 msg['Subject']='EDF reservation confirmed | '+r['id']
 msg['Message-ID']='<edf-'+r['id']+'-'+role+'@'+sender.rsplit('@',1)[-1]+'>'
 lines=['Executive Dining Facility - Reservation confirmed','', 'Reservation number: '+r['id'], 'Date: '+r['day'], 'Time: '+r['slot']+' ('+str(TZ)+')','Host: '+r['host'], 'Number of diners: '+str(len(r['diners'])),'','Individual orders:']
 for i,d in enumerate(r['diners'],1):
  lines.extend(['',str(i)+'. '+d['name'],'Food: '+d['mealName'],'Beverage: '+(d.get('beverage') or 'Not recorded')])
 # Dietary notes are intentionally retained in the staff roster, not sent to email.
 msg.set_content('\n'.join(lines)); return msg

def send_one(reservation_id,role):
 col="guest_status" if role=="guest" else "status"
 # Claim once in SQLite; never send a notification before booking commits.
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute(f'SELECT e.{col} AS status,r.data,r.status AS booking_status FROM email_outbox e JOIN reservations r ON r.id=e.reservation_id WHERE e.reservation_id=?',(reservation_id,)).fetchone()
  if not row: return 'Not queued'
  if row['status'] not in ('Pending','Failed','Not configured'): return row['status']
  if row['booking_status']=='Cancelled':
   c.execute(f"UPDATE email_outbox SET {col}='Cancelled' WHERE reservation_id=?",(reservation_id,)); return 'Cancelled'
  if not os.getenv('EDF_SMTP_HOST') or not os.getenv('EDF_SMTP_FROM') or (role=='staff' and not os.getenv('EDF_NOTIFY_TO')):
   c.execute(f"UPDATE email_outbox SET {col}='Not configured' WHERE reservation_id=?",(reservation_id,)); return 'Not configured'
  c.execute(f"UPDATE email_outbox SET {col}='Sending',attempts=attempts+1 WHERE reservation_id=?",(reservation_id,)); r=json.loads(row['data'])
 status='Failed'
 try:
  mode=os.getenv('EDF_SMTP_MODE','ssl'); host=os.environ['EDF_SMTP_HOST']; ctx=ssl.create_default_context(); port=int(os.getenv('EDF_SMTP_PORT','465' if mode=='ssl' else '587'))
  if mode not in ('ssl','starttls'): raise ValueError('Invalid SMTP mode')
  client=smtplib.SMTP_SSL(host,port,timeout=12,context=ctx) if mode=='ssl' else smtplib.SMTP(host,port,timeout=12)
  with client as smtp:
   if mode=='starttls': smtp.ehlo(); smtp.starttls(context=ctx); smtp.ehlo()
   if os.getenv('EDF_SMTP_USER'): smtp.login(os.environ['EDF_SMTP_USER'],os.environ['EDF_SMTP_PASSWORD'])
   try:
    smtp.send_message(email_message(r,role)); status='Sent'
   except smtplib.SMTPResponseException: status='Failed'
   except (OSError,smtplib.SMTPException): status='Uncertain'
 except (OSError,smtplib.SMTPException,ValueError,KeyError): pass
 with connect() as c: c.execute(f'UPDATE email_outbox SET {col}=? WHERE reservation_id=?',(status,reservation_id))
 return status
def send_notification(reservation_id):
 return {'emailStatus':send_one(reservation_id,'staff'),'guestEmailStatus':send_one(reservation_id,'guest')}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def send_json(self,obj,code=200):
  data=json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(data)
 def staff(self):
  expected='Basic '+base64.b64encode(('staff:'+os.environ['EDF_ADMIN_PASSWORD']).encode()).decode()
  return hmac.compare_digest(self.headers.get('Authorization',''),expected)
 def route(self,method):
  p=urlparse(self.path); q=parse_qs(p.query); path=p.path
  if method=='GET' and path=='/':
   data=(ROOT/'index.html').read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(data); return
  if path.startswith('/api/admin/') and not self.staff(): return self.send_json({'error':'Staff sign-in required.'},401)
  b=None
  if method=='POST':
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=200000: raise ValueError('Invalid request size.')
   b=json.loads(self.rfile.read(n))
  with connect() as c:
   if method=='GET' and path=='/api/public':
    d=q.get('day',[str(today())])[0]; dayval(d); return self.send_json({'settings':get(c,'settings'),'menus':[m for m in get(c,'menus') if available(m,d)],'taken':[r[0] for r in c.execute("SELECT slot FROM reservations WHERE day=? AND status!='Cancelled'",(d,))],'today':str(today()),'now':dt.datetime.now(TZ).strftime('%H:%M')})
   if method=='POST' and path=='/api/book':
    c.execute('BEGIN IMMEDIATE'); r=create(c,b); c.commit(); statuses=send_notification(r['id']); return self.send_json({'id':r['id'],**statuses},201)
   if method=='GET' and path=='/api/admin/day':
    d=q.get('day',[str(today())])[0]; dayval(d); return self.send_json({'settings':get(c,'settings'),'menus':get(c,'menus'),'reservations':[{**json.loads(r[0]),'emailStatus':r[1] or 'Not queued','guestEmailStatus':r[2] or 'Not requested'} for r in c.execute('SELECT r.data,e.status,e.guest_status FROM reservations r LEFT JOIN email_outbox e ON r.id=e.reservation_id WHERE r.day=? ORDER BY r.slot',(d,))]})
   if method=='POST' and path=='/api/admin/email':
    return self.send_json(send_notification(b['id']))
   if method=='POST' and path=='/api/admin/config':
    k=b['key'];
    if k not in ('settings','menus'): raise ValueError('Invalid setting.')
    v=config_validate(k,b['value']); c.execute('BEGIN IMMEDIATE'); c.execute('UPDATE config SET value=? WHERE key=?',(json.dumps(v),k)); c.commit(); return self.send_json({'ok':True})
   if method=='POST' and path=='/api/admin/status':
    status=b['status'];
    if status not in ('Confirmed','Seated','Completed','Cancelled','No show'): raise ValueError('Invalid status.')
    c.execute('BEGIN IMMEDIATE'); row=c.execute('SELECT data FROM reservations WHERE id=?',(b['id'],)).fetchone()
    if not row: raise ValueError('Reservation not found.')
    r=json.loads(row[0]);
    if r['status']=='Cancelled' and status!='Cancelled': raise ValueError('Cancelled reservations cannot be reopened.')
    r['status']=status; c.execute('UPDATE reservations SET status=?,data=? WHERE id=?',(status,json.dumps(r),r['id'])); c.commit(); return self.send_json({'ok':True})
  self.send_json({'error':'Not found.'},404)
 def handle_route(self,m):
  try: self.route(m)
  except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as e: self.send_json({'error':str(e) if isinstance(e,ValueError) else 'Invalid request.'},409 if 'already reserved' in str(e) else 400)
  except sqlite3.Error: self.send_json({'error':'Database unavailable. Please retry.'},503)
 def do_GET(self): self.handle_route('GET')
 def do_POST(self): self.handle_route('POST')
if __name__=='__main__':
 if len(os.getenv('EDF_ADMIN_PASSWORD',''))<12: raise SystemExit('Set EDF_ADMIN_PASSWORD to at least 12 characters.')
 init(); host=os.getenv('EDF_HOST','127.0.0.1'); port=int(os.getenv('EDF_PORT','8080')); print(f'Local evaluation server: http://{host}:{port}',flush=True); ThreadingHTTPServer((host,port),Handler).serve_forever()

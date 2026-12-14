"""SnowBase 0.1: single-node, self-hosted application storage and EDF module."""
import argparse, base64, contextlib, datetime as dt, hashlib, hmac, json, os, re, secrets, sqlite3, sys
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from http.server import ThreadingHTTPServer
from edf import server as edf

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('SNOWBASE_DATA', ROOT / 'data')).resolve()
NAME = re.compile(r'[a-z][a-z0-9_-]{0,47}\Z')
KEY = re.compile(r'[A-Za-z0-9_.-]{1,100}\Z')

def utc(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def name(v):
    if not isinstance(v,str) or not NAME.fullmatch(v): raise ValueError('Use 1–48 lowercase letters, numbers, underscores or hyphens, starting with a letter.')
    return v
def key(v):
    if not isinstance(v,str) or not KEY.fullmatch(v): raise ValueError('Invalid record key.')
    return v
@contextlib.contextmanager
def db(path):
    c=sqlite3.connect(path, timeout=15)
    c.row_factory=sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys=ON')
        with c: yield c
    finally: c.close()
def catalog(): return db(DATA/'catalog.sqlite3')
def project_db(p): return db(DATA/'projects'/(name(p)+'.sqlite3'))
def init():
    DATA.mkdir(parents=True,exist_ok=True,mode=0o700); (DATA/'projects').mkdir(exist_ok=True,mode=0o700)
    edf.DB=str(DATA/'edf.sqlite3'); edf.init()
    with catalog() as c:
        c.execute('PRAGMA journal_mode=WAL'); c.execute('CREATE TABLE IF NOT EXISTS projects (name TEXT PRIMARY KEY, token_hash TEXT NOT NULL, created TEXT NOT NULL)')
    with edf.connect() as c: c.execute('PRAGMA journal_mode=WAL')
def create_project(p):
    p=name(p)
    if p=='edf': raise ValueError('edf is reserved for the dining module.')
    token='sb_'+secrets.token_urlsafe(32)
    with catalog() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM projects WHERE name=?',(p,)).fetchone(): raise Conflict('Project exists.')
        with project_db(p) as q:
            q.execute('PRAGMA journal_mode=WAL'); q.execute('CREATE TABLE IF NOT EXISTS records (collection TEXT NOT NULL, id TEXT NOT NULL, value TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(collection,id))')
        c.execute('INSERT INTO projects VALUES (?,?,?)',(p,digest(token),utc()))
    return {'project':p,'apiKey':token,'warning':'Store this server-side. It will not be displayed again.'}
def rotate(p):
    token='sb_'+secrets.token_urlsafe(32)
    with catalog() as c:
        if c.execute('UPDATE projects SET token_hash=? WHERE name=?',(digest(token),name(p))).rowcount!=1: raise Missing('Project not found.')
    return {'project':p,'apiKey':token,'warning':'Old API key revoked.'}
def authorized(p,header):
    if not header.startswith('Bearer ') or len(header)>200: return False
    with catalog() as c: row=c.execute('SELECT token_hash FROM projects WHERE name=?',(p,)).fetchone()
    return bool(row and hmac.compare_digest(row[0],digest(header[7:])))
class Conflict(ValueError): pass
class Missing(ValueError): pass
def decode(row): return {'id':row['id'],'value':json.loads(row['value']),'version':row['version'],'updated':row['updated']}
def records(p,collection,action,b=None):
    name(collection)
    with project_db(p) as c:
        if action=='list': return {'records':[decode(r) for r in c.execute('SELECT * FROM records WHERE collection=? ORDER BY id LIMIT 100',(collection,))], 'limit':100}
        rid=key(b['id'])
        if action=='get':
            r=c.execute('SELECT * FROM records WHERE collection=? AND id=?',(collection,rid)).fetchone()
            if not r: raise Missing('Record not found.')
            return decode(r)
        if type(b.get('version')) is not int or b['version']<0: raise ValueError('Supply the expected version (0 for a new record).')
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT version FROM records WHERE collection=? AND id=?',(collection,rid)).fetchone()
        actual=old[0] if old else 0
        if actual!=b['version']: raise Conflict('Record version changed. Read it and retry.')
        if action=='delete':
            if not old: raise Missing('Record not found.')
            c.execute('DELETE FROM records WHERE collection=? AND id=?',(collection,rid)); return {'deleted':True}
        if action!='put': raise Missing('Unknown action.')
        if not isinstance(b.get('value'),dict): raise ValueError('Value must be a JSON object.')
        value=json.dumps(b['value'],ensure_ascii=False,allow_nan=False)
        if len(value.encode())>65536: raise ValueError('Maximum record size is 64 KiB.')
        version=actual+1; stamp=utc()
        c.execute('INSERT INTO records VALUES (?,?,?,?,?) ON CONFLICT(collection,id) DO UPDATE SET value=excluded.value,version=excluded.version,updated=excluded.updated',(collection,rid,value,version,stamp))
        return {'id':rid,'value':b['value'],'version':version,'updated':stamp}
def backup(destination):
    destination=Path(destination).resolve()
    if destination.exists(): raise ValueError('Backup destination must not exist.')
    if destination==DATA or DATA in destination.parents: raise ValueError('Back up outside the active data directory.')
    destination.mkdir(parents=True,mode=0o700)
    (destination/'projects').mkdir(mode=0o700)
    # Each SQLite database is individually consistent, even during writes.
    for src in [DATA/'catalog.sqlite3',DATA/'edf.sqlite3',*sorted((DATA/'projects').glob('*.sqlite3'))]:
        target=destination/src.relative_to(DATA)
        with db(src) as c, db(target) as out:
            c.backup(out)
            if out.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise RuntimeError('Backup integrity check failed.')
    (destination/'manifest.json').write_text(json.dumps({'created':utc(),'version':'0.1.0','note':'Independent snapshots; stop service for a coordinated backup.'},indent=2))
    return destination

class Handler(edf.Handler):
    def end_headers(self):
        self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY'); self.end_headers_base()
    def end_headers_base(self): super().end_headers()
    def html(self,path):
        b=path.read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n=int(self.headers.get('Content-Length','0'))
        if not 0<n<=200000 or self.headers.get_content_type()!='application/json': raise ValueError('Send a JSON object of at most 200000 bytes.')
        b=json.loads(self.rfile.read(n))
        if not isinstance(b,dict): raise ValueError('JSON object required.')
        return b
    def route(self,method):
        u=urlparse(self.path); path=u.path
        if method=='POST':
            # No cross-origin writes from web browsers. Reverse proxy must preserve Host.
            origin=self.headers.get('Origin'); host=self.headers.get('Host','')
            if origin and (urlparse(origin).scheme not in ('http','https') or urlparse(origin).netloc!=host): return self.send_json({'error':'Cross-origin writes are disabled.'},403)
            if self.headers.get_content_type()!='application/json': return self.send_json({'error':'JSON required.'},415)
        if method=='GET' and path=='/console': return self.html(ROOT/'console.html')
        if method=='GET' and path=='/api/snowbase/health': return self.send_json({'status':'ok','version':'0.1.0','database':'SQLite','edf':'enabled'})
        if path.startswith('/api/snowbase/admin/'):
            if not self.staff(): return self.send_json({'error':'Staff sign-in required.'},401)
            if method=='GET' and path.endswith('/projects'):
                with catalog() as c: rows=[dict(r) for r in c.execute('SELECT name,created FROM projects ORDER BY name')]
                for p in rows:
                    with project_db(p['name']) as c: p['records']=c.execute('SELECT count(*) FROM records').fetchone()[0]
                return self.send_json({'projects':rows,'edf':{'database':'edf.sqlite3','enabled':True}})
            if method=='POST' and path.endswith('/create'): return self.send_json(create_project(self.body()['name']),201)
            if method=='POST' and path.endswith('/rotate'): return self.send_json(rotate(self.body()['name']))
            raise Missing('Unknown admin endpoint.')
        if path.startswith('/api/snowbase/projects/'):
            parts=path.split('/')
            if len(parts)!=8: raise Missing('Unknown endpoint.')
            _,_,_,_,p,collection,_,action=parts
            if parts[6]!='records': raise Missing('Unknown endpoint.')
            name(p); name(collection)
            if not authorized(p,self.headers.get('Authorization','')): return self.send_json({'error':'Invalid project API key.'},401)
            if method=='GET' and action=='list': return self.send_json(records(p,collection,'list'))
            if method=='POST' and action in ('get','put','delete'): return self.send_json(records(p,collection,action,self.body()))
            raise Missing('Unknown record action.')
        return super().route(method)
    def handle_route(self,m):
        try: self.route(m)
        except Conflict as e: self.send_json({'error':str(e)},409)
        except Missing as e: self.send_json({'error':str(e)},404)
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as e: self.send_json({'error':str(e) if isinstance(e,ValueError) else 'Invalid request.'},409 if 'already reserved' in str(e) else 400)
        except sqlite3.Error: self.send_json({'error':'Database unavailable. Please retry.'},503)

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    s=sub.add_parser('serve'); s.add_argument('--host',default='127.0.0.1'); s.add_argument('--port',type=int,default=8080); s.add_argument('--allow-insecure-lan',action='store_true')
    b=sub.add_parser('backup'); b.add_argument('destination')
    a=p.parse_args()
    if a.cmd=='backup':
        if not (DATA/'catalog.sqlite3').exists(): raise SystemExit('No SnowBase data found.')
        print('Backup:',backup(a.destination)); return
    if len(os.environ.get('EDF_ADMIN_PASSWORD',''))<16: raise SystemExit('Set EDF_ADMIN_PASSWORD to a strong password of at least 16 characters.')
    if a.host not in ('127.0.0.1','localhost') and not a.allow_insecure_lan: raise SystemExit('For trusted LAN demo only, add --allow-insecure-lan. Use an approved HTTPS deployment for other access.')
    init(); print(f'SnowBase console: http://{a.host}:{a.port}/console\nEDF: http://{a.host}:{a.port}/',flush=True)
    ThreadingHTTPServer((a.host,a.port),Handler).serve_forever()
if __name__=='__main__': main()

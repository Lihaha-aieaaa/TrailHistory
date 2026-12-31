"""Anonymous verification of one CommonTraces item. No login, discovery or local payloads."""
import hashlib,http.client,io,json,re,time,zlib
from html.parser import HTMLParser

SITE='https://commontraces.org'
FILES='https://files.commontraces.org'
ID=re.compile('[a-zA-Z0-9]{1,40}')
LIMIT=10*1024**2

def identifier(value):
    match=re.fullmatch(r'(?:https://commontraces[.]org/item/)?([a-zA-Z0-9]{1,40})(?:[.]jsonl)?/?',value)
    if not match:raise ValueError('Invalid CommonTraces ID or item URL')
    return match[1]

def _unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):raise ValueError()
    return obj

def fingerprint(body,harness):
    """Match CommonTraces msgs_sha, including order, nested tool arguments and IDs.
    A fresh session ID and title are assigned by the site on upload.
    """
    lines=io.BytesIO(body)
    def parse(raw):
        obj=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
        if not isinstance(obj,dict):raise ValueError()
        return obj
    header=parse(lines.readline())
    if (set(header)-{'type','id','harness','name','model'} or header.get('type')!='session'
            or header.get('harness')!=harness or not all(isinstance(v,str) for v in header.values())):
        raise ValueError()
    sha=hashlib.sha256(b'[')
    count=0
    for line in lines:
        row=parse(line)
        if set(row)!={'type','message'} or row['type']!='message':raise ValueError()
        msg=row['message']
        if (not isinstance(msg,dict) or msg.get('role') not in ('user','assistant','system','tool')
                or msg.get('attachments')):raise ValueError()
        if count:sha.update(b', ')
        sha.update(json.dumps(msg,sort_keys=True,ensure_ascii=False,allow_nan=False).encode())
        count+=1
    if count<2:raise ValueError()
    sha.update(b']')
    return sha.hexdigest(),header.get('model')

def _get(host,path,limit):
    """Anonymous TLS GET, with no redirects, environment credentials or cookies."""
    conn=http.client.HTTPSConnection(host,timeout=10)
    try:
        conn.request('GET',path,headers={'Accept-Encoding':'identity','Cache-Control':'no-cache'})
        reply=conn.getresponse()
        if reply.status!=200 or reply.getheader('Content-Encoding','identity') not in ('identity','gzip'):
            raise ValueError()
        body=bytearray()
        end=time.monotonic()+25
        while True:
            chunk=reply.read1(65536)
            if not chunk:break
            if len(body)+len(chunk)>limit+65536 or time.monotonic()>end:raise ValueError()
            body.extend(chunk)
        if reply.length:raise ValueError()
        if body.startswith(b'\x1f\x8b'):
            decoder=zlib.decompressobj(31)
            body=decoder.decompress(body,limit+1)
            if not decoder.eof or decoder.unused_data:raise ValueError()
        if len(body)>limit:raise ValueError()
        return bytes(body)
    finally:conn.close()

class _Trace(HTMLParser):
    def __init__(self):
        super().__init__()
        self.entries=[]
    def handle_starttag(self,tag,attrs):
        if tag=='div' and ('id','trace') in attrs:self.entries.append(_unique(attrs))

def verify(item,harness,expected):
    if not ID.fullmatch(item):raise ValueError()
    try:
        # No index lag or signed links to private drafts.
        page=_Trace()
        page.feed(_get('commontraces.org','/item/'+item,1024**2).decode('utf-8'))
        page.close()
        entry,=page.entries
        if (entry.get('data-kind')!='trace' or entry.get('data-dl')!='/item/'+item+'.jsonl'
                or 'data-drop' in entry or 'data-csrf' in entry):return 'unavailable'
        src=entry.get('data-src','')
        match=re.fullmatch(re.escape(FILES)+r'(/traces/([a-f0-9]{2})/([a-f0-9]{64})[.]jsonl[.]gz)',src)
        if not match or match[2]!=match[3][:2]:return 'unavailable'
        # Do not fetch unrelated traces or construct a URL from a local hash.
        if match[3]!=expected[0]:return 'unmatched'
        body=_get('files.commontraces.org',match[1],LIMIT)
        return 'verified' if fingerprint(body,harness)==expected else 'unmatched'
    except (ValueError,TypeError,RecursionError,OSError,http.client.HTTPException,zlib.error):
        return 'unavailable'

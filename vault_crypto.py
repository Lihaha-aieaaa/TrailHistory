"""An encrypted file holds just one visible discussion. No keyring or client needed.

Format 1 fixes its KDF and limits. The public key allows unattended writes, not
verification of the writer's identity. Never interpret recovered text as commands.
"""
import hmac,json,os,sys,zlib
from pathlib import Path

MAGIC=b'TH-DISCUSSION\x01'
PLAIN=4*1024*1024
LIMIT=PLAIN+8192

class Missing(RuntimeError):pass

def library():
    folder=Path(__file__).resolve().with_name('vault-libs-1')
    if folder.is_dir():
        if folder.resolve()!=folder:raise Missing('PyNaCl')
        if str(folder) not in sys.path:sys.path.insert(0,str(folder))
    try:
        from nacl import public,pwhash,exceptions
        return public,pwhash,exceptions
    except (ImportError,OSError):raise Missing('PyNaCl') from None

def _key(password,salt):
    public,pwhash,_=library()
    if not isinstance(password,str) or not 12<=len(password.strip())<=1024 or len(salt)!=16:raise ValueError()
    return public.PrivateKey(pwhash.argon2id.kdf(32,password.encode(),salt,opslimit=2,memlimit=64*1024**2))

def generate(password):
    salt=os.urandom(16)
    return salt,bytes(_key(password,salt).public_key)

def encrypt(salt,key,record):
    public,_,_=library()
    header=MAGIC+salt+key
    payload=json.dumps(record,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    if len(payload)>PLAIN:raise ValueError()
    return header+public.SealedBox(public.PublicKey(key)).encrypt(zlib.compress(payload))

def decrypt(data,password):
    public,_,errors=library()
    start=len(MAGIC)
    if not data.startswith(MAGIC) or not start+96<len(data)<=LIMIT:raise ValueError()
    private=_key(password,data[start:start+16])
    if not hmac.compare_digest(bytes(private.public_key),data[start+16:start+48]):raise ValueError()
    try:
        packed=public.SealedBox(private).decrypt(data[start+48:])
        stream=zlib.decompressobj()
        raw=stream.decompress(packed,PLAIN+1)
        if not stream.eof or stream.unused_data or len(raw)>PLAIN:raise ValueError()
        return json.loads(raw)
    except (errors.CryptoError,zlib.error,ValueError,RecursionError):raise ValueError() from None

"""One pass over the selected, already cleaned STS records. Never read client logs."""
import collections,json,re
from pathlib import Path

# Preserve the project-relative suffix. Match both native and JSON-escaped Windows paths.
# Do not consume the explanation that follows a bare account directory.
# A space in the account is allowed only before a path separator.
HOME=r"""(?:/(?:Users|home)/|[a-z]:[\\/]+Users[\\/]+)(?:[^/\\\s"'<>|:;,?]+(?: [^/\\\s"'<>|:;,?]+){1,7}(?=[/\\])|[^/\\\s"'<>|:;,?]+)"""
EMAIL=r'(?<![a-z0-9_.+-])[a-z0-9_.+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,}'
PHONE=r'(?<![0-9])(?:\+?86[ -]?)?1[3-9][0-9][ -]?[0-9]{4}[ -]?[0-9]{4}(?![0-9])'
MASK=re.compile(f'(?P<home>{HOME})|(?P<email>{EMAIL})|(?P<phone>{PHONE})',re.I)
LINK=re.compile(r'https?://[^\s"<>]*[?#][^\s"<>]+',re.I)
WITHHOLD=re.compile(r"(?:不要|请勿|禁止|别|不允许|不得|切勿|严禁|不能|不想|拒绝|请别|不)[^\n，。！？,.!?]{0,12}(?:分享|上传|记录|留档|公开)|do not (?:record|log|share|upload)|"
                    r"密码|口令|验证码|住址|银行卡|护照|私人通信|心理咨询|"
                    r"\b(?:authorization|cookie|passphrase|token|pwd)\s*[:=]\s*\S|"
                    r"(?<!\w)\d{17}[\dX](?!\w)|[\x00-\x08\x0b-\x1f\x7f]",re.I)
# Inspect credential-bearing URLs before masking an email-like suffix.
AUTH_TEXT=re.compile(r"""(?:\b[a-z][a-z0-9+.-]*://[^\s/<>"'@]+@|"""
                     r"""(?:^|\s)(?:-u|--(?:proxy-)?user(?:=|\s+))\s*["']?[^:\s"']+:[^\s"']+)""",re.I)
CREDENTIAL=re.compile(r'(?:^|[_-])(?:api[_-]?key|token|access[_-]?token|secret|password|passphrase|private[_-]?key|authorization|cookies?|pwd|passcode)$',re.I)
MEDIA_FIELD=re.compile(r'(?:attachments|images|image_url|image_file|image_data|input_image)',re.I)
TOKENS=re.compile(r'\[TH_(?:HOME|EMAIL|PHONE|LOCAL|CALL)_[0-9]+\]')
MEDIA=re.compile(r'(?i)"(?:attachments|images|image_url|image_file|image_data|input_image)"|data:image|iVBORw0KGgo|/9j/4|R0lGOD|UklGR[A-Za-z0-9+/]{6,}|\.images/|(?<![a-z0-9+/])[a-z0-9+/]{500}')
# Code in a trace can construct or test a URL prefix. Ignore only complete
# empty literals, bounded prefix tests and regex alternatives, never the rest
# of a line. Keep every field, signature and long encoded-run check in place.
IMAGE_CODE=re.compile(r"""(?ix)
    (?P<quote>['"])data:image/(?:png|jpe?g|svg\+xml|webp|gif);base64,\\*(?P=quote)
    | \.startswith\(\s*(?P<q>['"])data:image/png;base64,iVBOR\\*(?P=q)\s*\)
    | (?<=\|)data:image(?=\|)
""")
def contains_media(obj):
    text=json.dumps(obj)
    if not MEDIA.search(text):return False
    return bool(MEDIA.search(IMAGE_CODE.sub(' ',text)))

def account_rule():
    user=Path.home().name
    return re.compile(r'(?<![a-z0-9])'+re.escape(user)+r'(?![a-z0-9])',re.I) if user else None

def unsafe(r,text,account=None):
    account=account or account_rule()
    return bool((account and account.search(text)) or LINK.search(text) or WITHHOLD.search(text)
                or AUTH_TEXT.search(text) or r.BLOCK.search(text) or MASK.search(text))

def unique(pairs):
    data=dict(pairs)
    if len(data)!=len(pairs):raise ValueError('Duplicate JSON field')
    return data

REDACTED=re.compile(r'\[[A-Z][A-Z_]*_[0-9]+\]')

def update_shape(digest,obj):
    """Pin ordered records, roles, tool identities and argument keys, not editable strings."""
    def argument(value):
        if isinstance(value,str):return ''
        if isinstance(value,list):return [argument(x) for x in value]
        if isinstance(value,dict):return {k:argument(v) for k,v in value.items()}
        return value
    if 'message' in obj and isinstance(obj['message'],dict):
        msg=dict(obj['message'])
        obj=dict(obj,message=msg)
        for key in ('content','reasoningContent'):
            if isinstance(msg.get(key),str):msg[key]=''
        if 'toolCalls' in msg:
            calls=[]
            for call in msg['toolCalls']:
                fn=dict(call['function'])
                if 'arguments' in fn:
                    args=fn['arguments']
                    if isinstance(args,str) and args.lstrip().startswith(('{','[')):
                        args=json.dumps(argument(json.loads(args,object_pairs_hook=unique)),sort_keys=True)
                    else:args=argument(args)
                    fn['arguments']=args
                calls.append(dict(call,function=fn))
            msg['toolCalls']=calls
    digest.update(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n')

class Review:
    def __init__(self,r,mask=False,terms=(),index=None):
        self.r=r
        self.mask=mask
        self.index=index
        self.account=account_rule()
        self.last_request=0
        self.custom=None
        if terms:
            if len(terms)>100 or any(not isinstance(v,str) or not v.strip() or not v.isprintable() or len(v)>240 or REDACTED.search(v) for v in terms):
                raise ValueError('Invalid local masks')
            words=sorted(set(terms),key=lambda s:(-len(s),s))
            self.custom=re.compile('(?P<local>'+'|'.join(map(re.escape,words))+')',re.I)
        self.calls={}
        self.gaps=set()
        self.responded=False
        self.known=set()
        self.counts=collections.Counter()
        self.replacements={}
        self.findings=[]
        self.last_output=0
        self.last_reply=0
        self.last_call=0
        self.lines=0

    def substitute(self,m):
        return self.alias(m.lastgroup.upper(),m[0])

    def alias(self,tag,raw):
        key=(tag,raw.casefold() if tag=='LOCAL' else raw)
        if key not in self.replacements:
            self.counts[tag]+=1
            self.replacements[key]=f'[TH_{tag}_{self.counts[tag]}]'
        self.counts['masked']+=1
        return self.replacements[key]

    def text(self,value):
        if not isinstance(value,str):return value
        if self.mask:
            if AUTH_TEXT.search(value):self.block()
            if not self.custom and TOKENS.search(value):self.block()
            if self.custom and (LINK.search(value) or WITHHOLD.search(value)):self.block()
            if self.custom:
                # Existing aliases are part of the trace's structure.
                pieces=[]
                start=0
                for item in REDACTED.finditer(value):
                    pieces.extend((self.custom.sub(self.substitute,value[start:item.start()]),item[0]))
                    start=item.end()
                value=''.join(pieces)+self.custom.sub(self.substitute,value[start:])
            else:
                if ('?' in value or '#' in value) and LINK.search(value):self.block()
                value=MASK.sub(self.substitute,value)
        if '[TH_' in value:self.counts['aliases']+=len(TOKENS.findall(value))
        if self.index:self.index.add(value,self.lines,self.role)
        return value

    def block(self):
        if self.findings[-1:]!=[self.lines]:self.findings.append(self.lines)

    def check(self,value):
        if isinstance(value,str):return unsafe(self.r,value,self.account)
        if isinstance(value,list):return any(self.check(v) for v in value)
        if isinstance(value,dict):
            for k,v in value.items():
                if MEDIA_FIELD.fullmatch(k):raise ValueError('Unexpected media field')
                if CREDENTIAL.search(k) and v:return True
                if self.check(k) or self.check(v):return True
            return False
        return isinstance(value,int) and not isinstance(value,bool) and bool(MASK.fullmatch(str(value)))

    def call_id(self,entry,key):
        # Mask the entire opaque ID on both sides. Never drop a phone finding
        # in message text, a nonstandard identifier, or an external recheck.
        value=entry.get(key)
        if self.mask and not self.custom and isinstance(value,str):
            if value.startswith('[TH_CALL_'):self.block()
            elif re.fullmatch(r'call_[0-9a-f]{32}',value) and MASK.search(value):
                entry[key]=self.alias('CALL',value)
        return entry.get(key)

    def argument(self,value):
        # Tool arguments are often JSON inside JSON. Preserve escaping and typed values.
        if isinstance(value,list):return [self.argument(x) for x in value]
        if isinstance(value,dict):return {k:self.argument(v) for k,v in value.items()}
        return self.text(value)

    def accept(self,obj,n):
        self.lines=n
        msg=obj.get('message')
        if not isinstance(msg,dict):
            if n!=1 or obj.get('type')!='session':raise ValueError('Invalid session record')
            if self.check(obj):self.findings.append(n)
            return
        role=msg.get('role')
        if role not in ('user','assistant','tool','system'):raise ValueError('Unknown message role')
        self.role=role
        for field in ('content','reasoningContent'):
            if field in msg:msg[field]=self.text(msg[field])
        content=msg.get('content')
        if role in ('user','assistant') and isinstance(content,str) and content.strip():
            self.counts[role]+=1
            if role=='assistant':
                self.last_reply=n
                if self.last_request and REDACTED.sub('',content).strip():self.responded=True
            elif REDACTED.sub('',content).strip():self.last_request=n
        if role=='tool':
            cid=self.call_id(msg,'toolCallId')
            self.last_output=n
            if isinstance(cid,str) and cid in self.calls:
                del self.calls[cid]
                self.counts['pairs']+=1
            else:
                self.gaps.add(n)
                self.counts['unmatched']+=1
        calls=msg.get('toolCalls',[])
        if not isinstance(calls,list) or (calls and role!='assistant'):raise ValueError('Invalid tool calls')
        for call in calls:
            if not isinstance(call,dict) or not isinstance(call.get('function'),dict):raise ValueError('Invalid tool call')
            self.last_call=n
            cid=self.call_id(call,'id')
            if not isinstance(cid,str) or not cid.strip() or cid in self.known:
                self.gaps.add(n)
                self.counts['unmatched']+=1
            else:
                self.calls[cid]=n
                self.known.add(cid)
            fn=call.get('function',{})
            args=fn.get('arguments')
            if isinstance(args,str) and args.lstrip().startswith(('{','[')):
                try:payload=json.loads(args,object_pairs_hook=unique)
                except json.JSONDecodeError:
                    self.block()
                    continue
                if payload is not None:
                    if self.mask or self.index:
                        edited=self.argument(payload)
                        if edited!=payload:fn['arguments']=json.dumps(edited,ensure_ascii=False)
                        payload=edited
                    if self.check(payload):self.block()
                    continue
            if 'arguments' in fn:fn['arguments']=self.argument(args)
        if self.check(obj):self.block()

    def summary(self,unsure):
        tagged={u.get('line') for u in unsure if isinstance(u,dict) and type(u.get('line')) is int and 1<=u['line']<=self.lines}
        gaps=self.gaps.union(self.calls.values())
        for line in (self.last_request,max(self.last_call,self.last_output)):
            if line and line>=self.last_reply:gaps.add(line)
        return dict(responded=self.responded,gap_lines=sorted(gaps),user=self.counts['user'],assistant=self.counts['assistant'],pairs=self.counts['pairs'],
                    unmatched=self.counts['unmatched']+len(self.calls),
                    reply_after_tools=self.last_reply>max(self.last_output,self.last_call),
                    reply_after_request=self.last_reply>self.last_request,
                    masked=self.counts['masked'],aliases=self.counts['aliases'],blocked=self.findings,
                    unsure=sorted(tagged),unsure_count=len(unsure))

class VerifiedView(Review):
    """Index a byte-identical local copy for the viewer, never an edit or send."""
    def __init__(self,r,index):
        super().__init__(r,index=index)

    def check(self,value):
        # Role, media, structure and both document hashes remain mandatory.
        # The current sensitive-text rules run again before every edit and draft.
        return False

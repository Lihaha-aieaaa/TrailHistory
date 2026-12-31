"""Local-only prompt decisions. Tags and retry keys may use only the approved text."""
import hashlib,os,re,subprocess,unicodedata

REASONS=frozenset(('stored','masked','private','credential','context','too_long','unavailable',
                   'child','disabled','opt_out','scanner_unavailable'))
# A changed rule also invalidates external edits based on an older review.
REFUSAL_VERSION='v3'
_HAN=re.compile(r'[\u3400-\u9fff]')
_NEG=r'(?:禁止|[别別勿]|不(?:允[许許]|[要许許得能想])?|[请請切]勿|[严嚴]禁|拒[绝絕]|[无無]需)[^，。！？,.!?]{0,24}'
_HISTORY=r'(?:日志|日誌|[历歷]史|[记記][忆憶])'
_STOP_RECORD=re.compile(r'(?:停止|暫停|暂停|停下|中止|终止|終止)(?:本次|这次|這次|自动|自動)?(?:記錄|记录|留档|留檔|存档|存檔)|'
                        r'\b(?:stop|pause|disable)\s+(?:recording|logging|saving|archiving|capturing)\b',re.I)
_NO_RECORD=re.compile(_NEG+r'(?:[记紀纪記][录錄]|[留存][档檔]|存储|儲存|保存(?!文件|檔案)|保留|留存|收[录錄]|采集|收集|'
                      r'[记記][下住忆憶]|归档|歸檔|留痕|存下|(?:[写寫][入进進到]|加入|放入|存入)(?:你的|我的|本地)?'+_HISTORY+r')|'
                      r'(?:[别別勿]|不要)(?:存|[记記])(?=我|[这這]|对话|對話|$|[，。,.!！\s])|'
                      r'(?:[关關][掉闭閉]|停用|禁用|排除在)(?:[这這][一]?[次轮輪段条條])?(?:[记記][录錄]|留[档檔])')
_NO_SHARE=re.compile(_NEG+r'(?:分享|上[传傳]|公[开開]|外[发發传傳]|转发|轉發|发布|發佈|發布|同步|用[于於](?:训练|訓練))|'
                     r'(?:[别別勿]|不要)[传傳](?=我|[这這]|$|[，。,.!！\s])|(?:[请請]|[务務]必|需要)保密|'
                     r'(?:[仅僅]限|只允[许許]|只能在|[只仅僅]在)本[地机機](?:处理|處理|使用|保留|保存|查看|(?=[，。！？,.!?；;]|$))')
_EN=r"(?<![a-z])(?:do\s+not|don['’]t|never)\s+(?:ever\s+)?"
_NO_RECORD_EN=re.compile(_EN+r'(?:record|log|store|save|archive|capture|retain|keep|collect|remember|write\s+this\s+down|'
                         r'(?:include|add|write)\s+[^.!?\n]{1,48}\s+(?:in|to)\s+(?:(?:the|your|my)\s+)?(?:logs?|history|memory))(?![a-z])|'
                         r'\b(?:avoid|refrain\s+from)\s+(?:recording|logging|storing|saving|archiving)\b|'
                         r'\boff\s+the\s+record\b|\bno\s+(?:logging|recording|archiving)\b(?=\s*(?:please\b|[,.!?]|$))')
_NO_SHARE_EN=re.compile(_EN+r'(?:share|upload|publish|sync|send|export|forward)(?![a-z])|'
                        r'\bkeep\s+(?:this|it)(?:\s+(?:conversation|session|message))?\s+(?:local|private|confidential)\b|'
                        r'\b(?:for\s+local\s+use\s+only|no\s+(?:uploads?|uploading|sharing|publishing))\b')
# Copy-specific opt-outs do not change prompt retention or sharing permissions.
_NO_BACKUP=re.compile(r'(?:'+_NEG+r'|(?:[关關][掉闭閉]|停用|禁用|取消|跳[过過])(?:自[动動])?)(?:[备備]份|[备備]存)')
_NO_BACKUP_EN=re.compile(
    r"\b(?:never|no|do\s+not|don['’]?t|skip|disable|avoid|refrain\s+from|turn\s+off|stop|must\s+not|should\s+not)"
    r"\s+(?:(?!share\b|upload\b|publish\b|send\b|sync\b)(?:\w+\s+){0,4})"
    r"back(?:ing|ed)?(?:\s+\w+){0,5}\s*ups?\b")
_CONTROL=re.compile(r'[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]')
_CONTEXT=re.compile(r'<[/!]?(?:system|developer|environment_context|app-context|image|attachment|instructions)\b|'
                    r'^\s*#+\s*AGENTS\.md\b|\[Image #|data:[^\n]*base64',re.I|re.M)
_PRIVATE=re.compile(r'密码|密碼|口令|密钥|密鑰|令牌|隐私|隱私|学' r'号|學號|身份' r'证|身分證|心理' r'课|心理課|心理咨询|心理諮詢|'
                    r'手机' r'号|手機號|私人|邮箱|郵箱|验证码|驗證碼|住址|银行卡|銀行卡|护照|護照|'
                    r'(?:[a-z]:[\\/]+users[\\/]|~[\\/])|(?<!\d)1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)',re.I)
_CREDENTIAL=re.compile(r'(?<![a-z0-9])(?:password|passphrase|passcode|secret|cookies?|authorization|ssh-rsa|bearer|'
                       r'api[_ -]?key|tokens?|pwd|private[_ -]?key)(?![a-z0-9])|'
                       r'\b[a-z][a-z0-9+.-]*://[^\s/<>"\x27@]+@|(?:^|\s)(?:-u|--(?:proxy-)?user(?:=|\s+))\S*\s*\S+:\S+',re.I)
# Only narrow programming phrases exempt the word. A second credential is still checked.
_METRIC=re.compile(r'(?<![a-z0-9_-])(?:tokens?[ _-]*(?:counts?|counter|counting|usage|budget|limit|length)(?![a-z0-9])|'
                   r'tokens?\s*(?:计数|計數|统计|統計|数量|數量|用量|消耗|预算|預算|上限|长度|長度)|'
                   r'(?:count|counting)\s+tokens?(?![a-z0-9]|\s*[:=]))',re.I)
_URL=re.compile(r'https?://[^\s"<>，。！？；、]*[?&#][^\s"<>，。！？；、]*',re.I)
_DIGITS=re.compile(r'\d{12,}')
_INVISIBLE=re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]')

def refusal(text,*,backup=False):
    """Use the same explicit vetoes during capture and on the cleaned trace."""
    if not text:return ''
    normalized=_INVISIBLE.sub('',unicodedata.normalize('NFKC',text))
    if _STOP_RECORD.search(normalized):return 'record'
    local=False
    if _HAN.search(normalized):
        compact=''.join(normalized.split())
        if _STOP_RECORD.search(compact) or _NO_RECORD.search(normalized) or (compact!=normalized and _NO_RECORD.search(compact)):return 'record'
        if backup and _NO_BACKUP.search(compact):return 'record'
        local=_NO_SHARE.search(normalized) or (compact!=normalized and _NO_SHARE.search(compact))
    english=normalized.lower()
    if _NO_RECORD_EN.search(english):return 'record'
    if backup and _NO_BACKUP_EN.search(english):return 'record'
    if local or _NO_SHARE_EN.search(english):return 'share'
    return ''

def disabled(r):
    try:(r.HOME/'prompts.disabled').lstat()
    except FileNotFoundError:return False
    except OSError:pass
    return True

def allowed_at(r,stamp):
    if disabled(r):return False
    if stamp is None:return True
    path=r.HOME/'prompts.since'
    if not os.path.lexists(path):return True
    start=r.cached(path,{}).get('ms')
    return type(stamp) in (int,float) and type(start)==int and start>0 and stamp>start

def candidate(r,text,*,veto=None):
    if not isinstance(text,str) or not text.strip():return '','unavailable'
    if len(text)>8000:return '','too_long'
    if (veto if veto is not None else refusal(text))=='record':return '','opt_out'
    text=text.replace('\r\n','\n').strip()
    if _CONTROL.search(text) or _CONTEXT.search(text):return '','context'
    normalized=unicodedata.normalize('NFKC',text)
    if _INVISIBLE.search(normalized) or _PRIVATE.search(normalized):return '','private'
    if _CREDENTIAL.search(_METRIC.sub(' ',normalized)):return '','credential'
    account=r.account_rule()
    if r.BLOCK.search(normalized) or (account and account.search(normalized)):return '','private'
    # Omit the full URL including the path. Do not preserve per-value aliases or digests.
    masked=_DIGITS.sub('[NUMBER]',_URL.sub('[URL]',text))
    if masked==text:
        if _DIGITS.search(normalized) or _URL.search(normalized):return '','private'
        return text,'stored'
    if not re.search(r'\w',_DIGITS.sub('',_URL.sub('',text))):return '','private'
    final=unicodedata.normalize('NFKC',masked)
    if (_URL.search(final) or _DIGITS.search(final) or r.BLOCK.search(final)
            or (account and account.search(final))):return '','private'
    return masked,'masked'

def screened(r,text,reason):
    if text:
        try:r.scan(text.encode('utf-8'))
        except r.SourceBlocked:return '','credential'
        except (OSError,RuntimeError,subprocess.TimeoutExpired,UnicodeError):return '','scanner_unavailable'
    return text,reason

def prepare(r,raw,event,existing,child):
    """Return approved text, reason, retry key and local sharing veto. None means duplicate."""
    if not allowed_at(r,event.get('event_ms')):return '','disabled',None,True
    if len(raw)>8000:return '','too_long',None,True
    veto=refusal(raw)
    if veto=='record' or (veto and r.REPO):return '','opt_out',None,True
    if event.get('_prompt_omitted'):return '','context',None,True
    if child:return '','child',None,bool(veto)
    text,reason=candidate(r,raw,veto=veto)
    repeat=None
    if text and event.get('turn_id') not in (None,''):
        repeat=hashlib.sha256(text.encode()).hexdigest()
        if existing.get('accepted_prompt')==repeat and (not veto or existing.get('share_blocked')):return None
    text,reason=screened(r,text,reason)
    return text,reason,repeat if text else None,bool(veto)

def restrict_session(r,link):
    # Even when a child is identified late, do not let another round of the
    # same original bypass the refusal. Never move a newer cursor backwards.
    key=r.HOME/'current'/r.fingerprint(link['agent']+'|'+link['session'])
    if not os.path.lexists(key):return
    state=r.cached(key)
    if state and not state.get('share_blocked'):
        r.write(key,dict(state,share_blocked=True))
        if state.get('round')!=link.get('round'):
            latest=r.relationship(state.get('round'))
            if latest.get('session')==link['session'] and latest.get('agent')==link['agent']:
                path=r.HOME/'links'/(latest['round']+'.json')
                r.write(path,dict(r.read(path),share_blocked=True))

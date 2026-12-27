"""User-mediated review hints. No client, filesystem or upload capability."""
import json,secrets

MAX_ITEMS=100
MAX_PICK=20
INSTRUCTION='请只按下列代号、类别、行号和计数挑出最值得人工核对的遮盖候选，优先考虑可识别个人的信息。不要猜名字，不要读取文件、运行工具或上传。只返回 JSON，原样带回 review，mask 填至多 20 个给出的代号，不确定时返回空数组。不要附加解释或代码围栏。'

def candidates(api,reader,report,index):
    """Keep the local terms in memory. Initial detections may already have been masked."""
    catalog={}
    seen={}
    last=None
    # Only parse the flagged lines, once per line even when several spans were flagged.
    for n,label,value in sorted(api.findings(report),key=lambda row:row[0]):
        if (n not in reader.categories or label=='OTHER' or not isinstance(value,str) or
                not 3<=len(value)<=240 or not value.isprintable() or value!=value.strip() or
                api.PLACEHOLDER.search(value)):continue
        if n!=last:
            values=tuple(reader.editable(n))
            last=n
        if not any(value in text for text in values):continue
        key=value.casefold()
        if key not in seen:
            if len(seen)>MAX_ITEMS:break
            code='P'+str(len(seen)+1)
            catalog[code]=dict(term=value,kind=label,lines=[],count=0,flags=[])
            seen[key]=code
        item=catalog[seen[key]]
        item['count']+=1
        if n not in item['lines']:item['lines'].append(n)
    for (_,term),item in index.items.items():
        if len(term)<3 or not term.strip() or api.PLACEHOLDER.search(term) or term.casefold() in seen:continue
        seen[term.casefold()]=item['id']
        flags=list(item['flags'])
        if term.count('@')>1:flags.append('multiple_at')
        if item['kind']=='filename' and term.lower().endswith(('.png','.jpg','.jpeg','.gif','.webp','.svg','.mp4','.mov','.webm','.wav','.mp3')):
            flags.append('media_suffix')
        catalog[item['id']]=dict(term=term,kind=item['kind'],flags=flags,count=item['count'],
                                  lines=item['positions'],more=item['more'])
    return catalog

def offer(catalog,summary,*,truncated=False):
    if any(summary.get(k) for k in ('blocked','local_only','superseded')):raise ValueError('Blocked review')
    rows=[]
    # Prefer flags and unusual names to common project directories. Never export a literal value.
    for code,row in sorted(catalog.items(),key=lambda p:(not p[0].startswith('P'),not p[1]['flags']))[:MAX_ITEMS]:
        rows.append(dict(id=code,kind=row['kind'],flags=row['flags'],count=row['count'],lines=row['lines'][:6],
                         more=bool(row.get('more') or len(row['lines'])>6)))
    return dict(format='trailhistory.review-hints/2',review=secrets.token_hex(10),items=rows,
                truncated=bool(truncated or len(catalog)>MAX_ITEMS),
                flagged_lines=summary.get('unsure',[])[:20],gaps=summary.get('gap_lines',[])[:20])

def prompt(packet,tr):
    template=dict(review=packet['review'],mask=[])
    return '\n'.join([tr(INSTRUCTION),json.dumps(packet,separators=(',',':')),json.dumps(template,separators=(',',':'))])

def parse(raw,packet):
    """No free-form model text, filenames, replacement strings, commands or extra fields."""
    def unique(pairs):
        result=dict(pairs)
        if len(result)!=len(pairs):raise ValueError
        return result
    if not isinstance(raw,str) or len(raw)>4096 or not packet:raise ValueError
    try:reply=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,RecursionError):raise ValueError from None
    if not isinstance(reply,dict) or set(reply)!={'review','mask'} or reply['review']!=packet['review']:raise ValueError
    allowed={item['id'] for item in packet['items']}
    ids=reply['mask']
    if (not isinstance(ids,list) or len(ids)>MAX_PICK or
            any(not isinstance(k,str) or k not in allowed for k in ids) or len(set(ids))!=len(ids)):raise ValueError
    return ids

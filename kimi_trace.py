"""Read the main Kimi Code wire log once. No debug requests, profile text or other agents."""
import json

def require(ok):
    if not ok:raise ValueError('Kimi Code 会话不完整或工作区无法核对。')

def hidden(item):
    return isinstance(item,dict) and bool(item.get('synthetic') or item.get('ignored'))

def main_input(row):
    """None identifies automatic input. An unknown origin permits metadata only."""
    origin=row.get('origin')
    kind=origin.get('kind') if isinstance(origin,dict) else None
    if hidden(row) or kind not in (None,'','user'):return None
    parts=row.get('input')
    if isinstance(parts,list):
        visible=[x for x in parts if not hidden(x)]
        if parts and not visible:return None
        if kind!='user':return ''
        return '\n'.join(x['text'] for x in visible if isinstance(x,dict) and x.get('type')=='text' and isinstance(x.get('text'),str))
    return parts if kind=='user' and isinstance(parts,str) else ''

def project(r,link,rows,workspace,cwd):
    yield dict(type='session',harness='kimi-code',cwd=str(cwd))
    last=None
    for last,msg in messages(link,rows,workspace,cwd):
        yield dict(type='message',message=msg)
    require(last is not None and r.turn_key('kimi',link['session'],last)==link['round'])

def messages(link,rows,workspace,cwd,*,selected=None):
    meta=next(rows)
    require(meta.get('type')=='metadata' and meta.get('protocol_version')=='1.5')
    bound=False
    turn=None
    chosen=False
    step=None
    complete=0
    for row in rows:
        kind=row['type']
        require(kind!='metadata' and row.get('agentId','main')=='main')
        if kind=='changeNotifier.snapshot':
            require(row.get('workspacePrimaryByWorkspace')=={workspace:str(cwd)} and row.get('workspaceAdditionalDirs')==[])
            bound=True
        elif kind=='environment.set_binding':
            require(row.get('environmentId')=='local')
        elif kind=='turn.prompt':
            require(bound and turn is None and row.get('agentId')=='main' and row['origin']['kind']=='user')
            require(type(row['turnId']) in (int,str) and type(row['time']) is int)
            turn=str(row['turnId'])
            # Keep checking the workspace and turn boundaries for the entire wire.
            # Only the full-session converter may materialize more than one turn.
            chosen=selected is None or selected(turn)
            if not chosen:continue
            require(row['time']>=link['original']['since'] and (selected is None or not complete))
            text=main_input(row)
            require(text and text.strip())
            yield turn,dict(role='user',content=text)
        elif kind=='turn.ended':
            require(turn is not None and str(row['turnId'])==turn and step is None)
            if chosen:
                require(not hidden(row) and row.get('reason')=='completed')
                complete+=1
            turn=None
            chosen=False
        elif kind=='context.append_loop_event':
            event=row['event']
            require(turn is not None and isinstance(event,dict) and str(event.get('turnId',turn))==turn
                    and row.get('agentId')=='main')
            if not chosen:continue
            what=event['type']
            require(event.get('agentId','main')=='main')
            if hidden(row) or hidden(event):
                require(what=='content.part')
                continue
            if what=='step.begin':
                require(step is None)
                step=event['step']
                text_parts=[]
                calls=[]
                outputs=[]
                continue
            require(step is not None and event.get('step',step)==step)
            if what=='content.part':
                part=event['part']
                if part['type']=='text' and not hidden(part):text_parts.append(part['text'])
            elif what=='tool.call':
                args=event.get('argsRaw')
                if not isinstance(args,str):args=json.dumps(event['args'],ensure_ascii=False,allow_nan=False)
                calls.append(dict(id=event['toolCallId'],function=dict(name=event['name'],arguments=args)))
            elif what=='tool.result':
                require(not hidden(event['result']))
                output=event['result']['output']
                require(isinstance(output,str))
                outputs.append(dict(role='tool',toolCallId=event['toolCallId'],content=output))
            elif what=='step.end':
                msg=dict(role='assistant',content=''.join(text_parts))
                if calls:msg['toolCalls']=calls
                if calls or msg['content'].strip():yield turn,msg
                for result in outputs:yield turn,result
                step=None
    require(bound and complete and not chosen and step is None)

"""Read the main Kimi Code wire log once. No debug requests, profile text or other agents."""
import json

def require(ok):
    if not ok:raise ValueError('Kimi Code 会话不完整或工作区无法核对。')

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
            parts=row['input']
            text=parts if isinstance(parts,str) else '\n'.join(p['text'] for p in parts if p['type']=='text')
            require(text.strip())
            yield turn,dict(role='user',content=text)
        elif kind=='turn.ended':
            require(turn is not None and str(row['turnId'])==turn and step is None)
            if chosen:
                require(row.get('reason')=='completed')
                complete+=1
            turn=None
            chosen=False
        elif kind=='context.append_loop_event':
            event=row['event']
            require(turn is not None and isinstance(event,dict) and str(event.get('turnId',turn))==turn
                    and row.get('agentId')=='main')
            if not chosen:continue
            what=event['type']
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
                if part['type']=='text':text_parts.append(part['text'])
            elif what=='tool.call':
                args=event.get('argsRaw')
                if not isinstance(args,str):args=json.dumps(event['args'],ensure_ascii=False,allow_nan=False)
                calls.append(dict(id=event['toolCallId'],function=dict(name=event['name'],arguments=args)))
            elif what=='tool.result':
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

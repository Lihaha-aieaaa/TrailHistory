"""Small, entirely synthetic local client logs for offline tests. Never send to a service."""
import hashlib,json

def sample(kind,sid,cwd):
    text=lambda s:dict(type='text',text=s)
    ask='Check the failing parser test and report what changed.'
    answer='Ran the parser test. It passed after the follow-up change.'
    if kind=='claude':
        return [dict(type=role,sessionId=sid,cwd=cwd,message=dict(role=role,content=blocks))
                for role,blocks in [('user',[text(ask)]),('assistant',[dict(type='thinking',thinking='omitme'),text(answer)])]]
    if kind=='gemini':
        return [dict(projectHash=hashlib.sha256(cwd.encode()).hexdigest(),sessionId=sid),
                dict(id='1',type='user',content=ask),dict(id='2',type='gemini',content=answer,thoughts=[dict(subject='omitme')])]
    events=[]
    def add(kind,data,append=False):
        event=dict(seq=len(events),time=1000+len(events),type=kind,data=data)
        if append:event['surfaceOp']='append'
        events.append(event)
    def reply(blocks):
        add('assistant/message',dict(turn=1,step=1,message=dict(role='assistant',content=blocks),stream=['omitme']),True)
    add('turn/start',dict(turn=1))
    add('step/start',dict(turn=1,step=1))
    add('system/message',dict(message=dict(content=[text('omitme')])),True)
    add('user/message',dict(source=dict(kind='user'),content=[text(ask),dict(type='image',attachment='omitme')]),True)
    call=dict(id='run123',name='shell',arguments='{"cmd":"pytest -q"}')
    reply([dict(type='reasoning',text='omitme'),dict(type='tool-call',**call)])
    add('tool/call',dict(callId=call['id'],name=call['name'],arguments=call['arguments']))
    add('tool/result',dict(turn=1,step=1,message=dict(role='tool',toolCallId=call['id'],content=[text('one test failed')])),True)
    add('step/end',dict(turn=1,step=1))
    add('step/start',dict(turn=1,step=2))
    reply([text(answer)])
    events[-1]['data']['step']=2
    add('step/end',dict(turn=1,step=2))
    add('turn/end',dict(turn=1,reason=dict(kind='completed')))
    return [dict(type='session',id=sid,version=4,cwd=cwd,createdAt=1000,isSeeded=False,delegationDepth=0),*events]

def encoded(rows):return ''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows).encode()

def kimi_wire(root):
    def loop(t,**data):return dict(type='context.append_loop_event',event=dict(type=t,**data))
    rows=[dict(type='metadata',protocol_version='1.5'),
          dict(type='changeNotifier.snapshot',workspacePrimaryByWorkspace=dict(wd_1=str(root)),workspaceAdditionalDirs=[]),
          dict(type='profile.bind',systemPrompt='fixture-not-for-export'),
          dict(type='turn.prompt',time=500,turnId=0,input=[dict(type='text',text='Check the parser test and explain the result.')],
               origin=dict(kind='user')),
          loop('step.begin',step=1,turnId='0'),
          loop('tool.call',name='Read',args={'path':'demo.py'},turnId='0',step=1,toolCallId='test1'),
          loop('tool.result',toolCallId='test1',result=dict(output='value=1')),
          loop('step.end',turnId='0',step=1,finishReason='tool_use'),
          loop('step.begin',step=2,turnId='0'),
          loop('content.part',part=dict(type='think',text='fixture-not-for-export'),step=2,turnId='0'),
          loop('content.part',part=dict(type='text',text='I checked the parser and verified the result.'),step=2,turnId='0'),
          loop('step.end',turnId='0',step=2,finishReason='end_turn'),
          dict(type='turn.ended',turnId=0,reason='completed',continuation='none')]
    return [row if not i else dict(row,agentId='main') for i,row in enumerate(rows)]


def agy_db(path,workspace,*,parent=None):
    """Minimal steps and metadata in the agy 1.6 SQLite shape."""
    import sqlite3
    from contextlib import closing
    def varint(n):
        return bytes([n]) if n<128 else bytes([128|n%128])+varint(n>>7)
    def part(number,item):
        b=item.encode() if isinstance(item,str) else item
        return varint(number*8+2)+varint(len(b))+b
    meta=part(7,workspace.as_uri())+(part(5,parent) if parent else b'')
    call=part(1,'verify')+part(2,'Read')+part(3,'{"path":"demo.py"}')
    rows=[(0,14,3,part(19,part(2,'Check the parser after the latest change.')+part(9,part(25,'omitme.png')))),
          (1,15,3,part(20,part(3,'omitme')+part(7,call))),
          (2,132,3,part(5,part(4,part(1,'verify')))+part(140,part(2,part(1,'Result = 1')))),
          (3,15,3,part(20,part(1,'The parser test passed with the new input.')))]
    with closing(sqlite3.connect(path)) as db:
        db.executescript('''CREATE TABLE trajectory_meta (idx INTEGER);
        CREATE TABLE trajectory_metadata_blob (data BLOB);
        CREATE TABLE steps (idx INTEGER PRIMARY KEY,step_type INTEGER,status INTEGER,step_payload BLOB);''')
        db.execute('INSERT INTO trajectory_metadata_blob VALUES (?)',(meta,))
        db.executemany('INSERT INTO steps VALUES (?,?,?,?)',rows)
        db.commit()


def harness_db(path,sid,cwd):
    """Only the indexed columns read in a v3 Harness store, plus a second unrelated session."""
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript('''PRAGMA application_id=1146310723;
        PRAGMA user_version=3;
        CREATE TABLE sessions (session_id TEXT UNIQUE,cwd TEXT,header TEXT,head_segment_id INTEGER UNIQUE,inherited_count INTEGER);
        CREATE TABLE segments (segment_id INTEGER PRIMARY KEY,parent_id INTEGER,base_seq INTEGER);
        CREATE TABLE cold_segments (segment_id INTEGER PRIMARY KEY);
        CREATE TABLE events (segment_id INTEGER,seq INTEGER,type TEXT,time INTEGER,surface_op TEXT,source_seqs TEXT,
                             ignorable INTEGER,codec INTEGER,data,UNIQUE(segment_id,seq));''')
        rows=sample('deepseek',sid,str(cwd))
        header=rows[0]
        header.pop('type')
        db.execute('INSERT INTO sessions VALUES (?,?,?,?,0)',(sid,str(cwd),json.dumps(header),1))
        db.execute('INSERT INTO sessions VALUES ("other","elsewhere","{}",2,0)')
        db.execute('INSERT INTO segments VALUES (1,NULL,0)')
        db.execute('INSERT INTO segments VALUES (2,NULL,0)')
        db.executemany('INSERT INTO events VALUES (1,?,?,?,?,NULL,NULL,0,?)',
            [(row['seq'],row['type'],row['time'],row.get('surfaceOp'),json.dumps(row['data'])) for row in rows[1:]])
        db.execute('INSERT INTO events VALUES (2,0,"other",0,NULL,NULL,NULL,255,"omitme")')
        db.commit()

def zcode_db(path,sid,root):
    """0.18.4 subset. A second session and hidden context must never get exported."""
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript('''
            CREATE TABLE session(id PRIMARY KEY,directory,parent_id,task_type,time_updated,version,
                owner_project_path,time_deleted,revert,last_outcome);
            CREATE TABLE turn_usage(session_id,turn_id,user_message_id,started_at,status,completed_at,PRIMARY KEY(session_id,turn_id));
            CREATE TABLE message(session_id,id PRIMARY KEY,sequence,data);
            CREATE INDEX msgseq ON message(session_id,sequence);
            CREATE TABLE part(session_id,message_id,sequence,data);
            CREATE INDEX parts ON part(session_id,message_id,sequence);
            CREATE TABLE session_input(session_id,promoted_message_id,kind,status,payload);
            CREATE TABLE tool_usage(session_id,turn_id,tool_call_id,completed_at,exit_code,tool_name);
        ''')
        cwd=str(root)
        prompt='Check the parser test and explain the result.'
        db.execute("INSERT INTO session VALUES(?,?,NULL,'interactive',510,'0.18.4',?,NULL,NULL,'completed')",(sid,cwd,cwd))
        db.execute("INSERT INTO turn_usage VALUES(?,'q','m0',500,'completed',510)",(sid,))
        db.execute("INSERT INTO message VALUES('outside','other',0,'omitme')")
        def add(n,body,*parts):
            msg='m'+str(n)
            db.execute('INSERT INTO message VALUES(?,?,?,?)',(sid,msg,n,json.dumps(body)))
            for idx,item in enumerate(parts):db.execute('INSERT INTO part VALUES(?,?,?,?)',(sid,msg,idx,json.dumps(item)))
        user=dict(role='user',anchor=dict(origin='realUser',turnId='q'),contextSnapshot=dict(envInfo=dict(cwd=cwd)),
                  metadata=dict(conversationInputIntent=dict(kind='sendText',text=prompt)))
        add(0,user,dict(type='text',text=prompt))
        add(1,dict(role='user',anchor=dict(origin='synthetic',turnId='q'),synthetic=True),dict(type='text',text='omitme'))
        reply=dict(role='assistant',anchor=dict(turnId='q'),parentID='m0',path=dict(cwd=cwd))
        add(2,dict(reply,finish='tool-calls'),dict(type='step-start'),dict(type='reasoning',text='omitme'),
            dict(type='tool',tool='Read',callID='t1',state=dict(status='completed',input={'path':'demo.py'},output='value=1',metadata='omitme')),
            dict(type='step-finish',reason='tool-calls'))
        add(3,dict(reply,finish='stop'),dict(type='text',text='I checked the parser and verified the result.'))
        db.commit()

def opencode_db(path,sid,root):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript('''
            CREATE TABLE session(id TEXT PRIMARY KEY,directory,parent_id,version,workspace_id,time_archived,time_compacting,revert);
            CREATE TABLE message(id TEXT PRIMARY KEY,session_id,time_created,data);
            CREATE INDEX messages ON message(session_id,time_created,id);
            CREATE TABLE part(id TEXT PRIMARY KEY,session_id,message_id,time_created,data);
            CREATE INDEX parts ON part(session_id);
            CREATE TABLE session_message(id TEXT PRIMARY KEY,session_id);
            CREATE INDEX v2 ON session_message(session_id);
        ''')
        db.execute('INSERT INTO session VALUES (?,?,NULL,"1.18.15",NULL,NULL,NULL,NULL)',(sid,str(root)))
        db.execute('INSERT INTO message VALUES ("elsewhere","other",0,"omitme")')
        db.execute('INSERT INTO part VALUES ("elsewhere","other","elsewhere",0,"omitme")')
        def add(n,role,*parts,**extra):
            mid='msg_00'+str(n)
            msg=dict(role=role,time=dict(created=n*10,completed=n*10+9),**extra)
            db.execute('INSERT INTO message VALUES (?,?,?,?)',(mid,sid,n*10,json.dumps(msg)))
            for i,part in reversed(list(enumerate(parts))):
                db.execute('INSERT INTO part VALUES (?,?,?,?,?)',(f'prt_{n}{i}',sid,mid,n*10+i,json.dumps(part)))
        add(1,'user',dict(type='text',text='Check the parser in demo.js and explain.'),
            dict(type='text',text='omitme',synthetic=True),dict(type='file',url='omitme'))
        base=dict(parentID='msg_001',path=dict(cwd=str(root)),modelID='gpt-5')
        add(2,'assistant',dict(type='reasoning',text='omitme'),
            dict(type='tool',tool='bash',callID='test-1',state=dict(status='completed',
                 input=dict(command='node --check demo.js'),output='parser OK',metadata=dict(extra='omitme'))),
            finish='tool-calls',**base)
        add(3,'assistant',dict(type='text',text='The parser '),dict(type='text',text='passed.'),
            dict(type='text',text='omitme',ignored=True),finish='stop',**base)
        db.commit()

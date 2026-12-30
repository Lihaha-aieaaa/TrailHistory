"""Install the optional JS bridge from a portable update (older clients allow Python payloads)."""
import json,sys

def stream(r,deliver):
    # The client may exit before a prior Git write completes. Drain already
    # received events in order on EOF without persisting a queue of prompts.
    source=sys.stdin.buffer
    settings=r.BASE/'settings.json'
    def version():
        meta=r.host.regular_file(settings)
        return meta.st_ino,meta.st_size,meta.st_mtime_ns
    initial=version()
    while raw:=source.readline(262145):
        if len(raw)>262144 or version()!=initial:return
        try:event=json.loads(raw)
        except (ValueError,RecursionError):continue
        if isinstance(event,dict):deliver(event)

BRIDGE=rb'''// OpenCode project hook. No SDK dependency, provider calls, log files or database reads.
import {spawn} from "node:child_process";
import {createHash,randomUUID} from "node:crypto";
import {existsSync,readFileSync,realpathSync} from "node:fs";
import {isAbsolute,join,relative,sep} from "node:path";
import {fileURLToPath} from "node:url";

const directory=fileURLToPath(new URL("./",import.meta.url));
const recorder=join(directory,"recorder.py");
const disabled=()=>["uninstalled","maintenance"].some(name=>existsSync(join(directory,name)));
const sessionId=v=>typeof v==="string" && /^ses_[A-Za-z0-9_-]{1,90}$/.test(v);
const messageId=v=>typeof v==="string" && /^msg_[A-Za-z0-9_-]{1,90}$/.test(v);
const hidden=p=>p?.synthetic || p?.ignored;
const visible=p=>p.type==="text" && !hidden(p) && typeof p.text==="string";
function read(name){return JSON.parse(readFileSync(join(directory,name),"utf8"))}

function connect(cwd,project,schema){
  if(disabled() || !isAbsolute(cwd) || realpathSync(cwd)!==cwd || realpathSync(project)!==project)return;
  const settings=read("settings.json");
  const entries=existsSync(join(directory,"projects.json")) ? Object.values(read("projects.json")) : [];
  const cfg=[settings,...entries].find(c=>c.root===project && c.opencode===true && !c.archived);
  if(!cfg || !isAbsolute(settings.python))return;
  const rel=relative(project,cwd);
  const first=rel.split(sep)[0];
  if(rel && (isAbsolute(rel) || first===".." || !cfg.scope?.includes(first) || cfg.scope_types?.[first]==="file"))return;
  const sessions=new Map();
  const launches=new Map();
  let channel,timer;
  const draining=new Set();
  function remember(map,key,value){
    if(!map.has(key) && map.size>=128)map.delete(map.keys().next().value);
    map.set(key,value);
    return value;
  }
  function send(s,event,details={}){
    const payload=JSON.stringify({cwd,project,schema,event,session:s.id,turn:s.turn,parent:s.parent,
                                 parentTurn:s.parentTurn,model:s.model,...details});
    if(disabled() || payload.length>65536)return;
    if(!channel || !channel.writable){
      const p=spawn(settings.python,["-IB",recorder,"opencode","--stream"],
                    {stdio:["pipe","ignore","ignore"],windowsHide:true,detached:schema===2});
      const pipe=p.stdin;
      function stop(){if(channel===pipe)channel=undefined}
      const drained=new Promise(done=>{p.once("error",done);p.once("exit",done)});
      draining.add(drained);
      drained.then(()=>draining.delete(drained));
      p.on("error",stop);
      pipe?.on("error",stop);
      p.on("exit",stop);
      channel=pipe;
    }
    if(!channel)return;
    channel.write(payload+"\n");
    clearTimeout(timer);
    if((event==="stop" || event==="interrupt") && ![...sessions.values()].some(t=>t.started))close();
    else{timer=setTimeout(close,10000);timer.unref?.()}
  }
  function close(){clearTimeout(timer);channel?.end();channel=undefined}
  async function flush(){
    close();
    if(!draining.size)return;
    let limit;
    try{
      await Promise.race([Promise.all([...draining]),new Promise(done=>{limit=setTimeout(done,5000)})]);
    }finally{clearTimeout(limit)}
  }
  function finish(s,success){
    sessions.delete(s.id);
    send(s,success ? "stop" : "interrupt",{reply:s.reply===true,background:s.background});
  }
  function report(s,tool,input,metadata,failed){
    if(!input)return;
    const data={tool,failed};
    if(tool==="bash"){
      if(typeof input.command!=="string" || input.command.length>32768)return;
      data.command=input.command;
      if(input.workdir!==undefined)data.workdir=input.workdir;
      if(Number.isInteger(metadata?.exit))data.code=metadata.exit;
    }else if(tool==="write" || tool==="edit"){
      if(typeof input.filePath!=="string")return;
      data.path=input.filePath;
    }else if(tool==="apply_patch"){
      const files=metadata?.files;
      if(!Array.isArray(files) || !files.length || files.length>128)return;
      data.paths=files.map(f=>f.filePath);
      if(!data.paths.every(path=>typeof path==="string"))return;
    }else return;
    send(s,"tool",data);
  }
  function start(s){
    if(!s.bound || !s.turn || s.started)return;
    const launch=launches.get(s.id);
    if(s.parent && launch?.parent===s.parent)s.parentTurn=launch.turn;
    launches.delete(s.id);
    s.started=true;
    const prompt=s.parent ? undefined : s.prompt;
    delete s.prompt;
    return send(s,"start",{prompt});
  }
  return {cfg,sessions,launches,remember,send,start,finish,report,flush};
}

export function attach({directory:cwd},project){
  const bridge=connect(cwd,project,1);
  if(!bridge)return {};
  const {cfg,sessions,launches,remember,send,start,finish,report}=bridge;
  function chat({sessionID:id},out){
    const m=out.message;
    if(!sessionId(id) || m?.role!=="user" || m.sessionID!==id || !messageId(m.id))return;
    const prior=sessions.get(id);
    if(prior?.turn===m.id)return;
    // Some hooks supply parts before their route IDs. Honor an explicit
    // automatic marker there, but only read text with both IDs verified.
    const parts=Array.isArray(out.parts) ? out.parts.filter(p=>p && (p.sessionID==null || p.sessionID===id)
                                                          && (p.messageID==null || p.messageID===m.id)) : undefined;
    if(parts && out.parts.length && !parts.length)return;
    const automatic=hidden(m) || (parts?.length && parts.every(p=>hidden(p) || (p.type==="compaction" && p.auto===true)));
    // A child can receive its task as synthetic input, even before its parent
    // is reported. Never let it replace a real turn awaiting session.updated.
    if(automatic && (prior?.turn || (prior?.bound && !prior.parent)))return;
    if(prior?.started)send(prior,"interrupt");
    const s=remember(sessions,id,{id,bound:prior?.bound,parent:prior?.parent,turn:m.id,
                                 model:m.model?.modelID,seen:new Set()});
    if(automatic)s.childOnly=true;
    else if(!s.parent && parts){
      const text=parts.filter(p=>p.sessionID===id && p.messageID===m.id && visible(p));
      if(text.reduce((n,p)=>n+p.text.length,0)<=8000)s.prompt=text.map(p=>p.text).join("");
    }
    // A resumed session reports its parent and project after chat.message.
    return start(s);
  }
  // A shell environment is scoped to this execution only. Avoid handing a
  // ticket to arbitrary scripts, compound commands, substitutions or pipes.
  const commands=new Map();
  function before({tool,sessionID:id,callID},out){
    const s=sessions.get(id);
    const cmd=out.args?.command;
    if(tool!=="bash" || !s?.started || typeof callID!=="string" || !callID ||
       typeof cmd!=="string" || cmd.length>16384 || /[\r\n\x00]/.test(cmd))return;
    const plain=cmd.trim().replace(/'[^']*'|"(?:\\.|[^"\\$\x60])*"/g,"Q");
    if(/['"$\x60;&|<>()#\\]/.test(plain))return;
    const hit=/^(codex|gemini|claude|dsh)(?:\.exe|\.cmd)?\s+(?:exec|e|-p|--print|--prompt)\s+\S/i.exec(plain);
    if(!hit)return;
    const name=hit[1].toLowerCase();
    const target=name==="dsh" ? "deepseek" : name;
    if(cfg[target]!==true)return;
    remember(commands,id+":"+callID,{s,target});
  }
  function shell({sessionID:id,callID,cwd:folder},out){
    const key=id+":"+callID;
    const call=commands.get(key);
    commands.delete(key);
    if(!call || cwd!==folder || sessions.get(id)!==call.s || disabled() || !out.env)return;
    const ticket=randomUUID();
    const hash=createHash("sha256").update(id).digest("hex").slice(0,32);
    out.env.TRAILHISTORY_OC_CALL=[call.target,hash,ticket].join(":");
    send(call.s,"launch",{ticket});
  }
  function event({event:{type,properties:p}}){
    const id=p?.sessionID;
    if(!sessionId(id))return;
    let s=sessions.get(id);
    if(type==="session.created" || type==="session.updated"){
      const info=p.info;
      if(info?.id!==id || info.directory!==cwd || info.workspaceID || info.parentID===id ||
         (info.parentID!=null && !sessionId(info.parentID)) || (s?.bound && info.parentID!==s.parent)){
        sessions.delete(id);
        return;
      }
      if(!s || (s.childOnly && !info.parentID))s=remember(sessions,id,{id});
      s.parent=info.parentID ?? undefined;
      s.bound=true;
      return start(s);
    }
    if(!s?.started)return;
    if(type==="session.idle" || type==="session.error"){
      return finish(s,type==="session.idle" && s.done);
    }
    if(type==="message.updated"){
      const m=p.info;
      if(m?.role!=="assistant" || m.sessionID!==id || m.parentID!==s.turn || !messageId(m.id))return;
      if(m.path?.cwd!==cwd){
        sessions.delete(id);
        return send(s,"interrupt");
      }
      s.assistant=m.id;
      s.model=m.modelID;
      s.done=m.finish==="stop" && !!m.time?.completed && !m.error;
      return;
    }
    if(type!=="message.part.updated")return;
    const part=p.part;
    if(!s.assistant || part?.messageID!==s.assistant || part.sessionID!==id)return;
    if(visible(part) && part.text.trim())s.reply=true;
    if(part.type!=="tool" || typeof part.id!=="string" || s.seen.has(part.id))return;
    const {status,input,metadata}=part.state ?? {};
    const tool=part.tool;
    if(tool==="task" && status==="running" && metadata?.parentSessionId===id && sessionId(metadata.sessionId)){
      const child=metadata.sessionId;
      if(!sessions.get(child)?.started)remember(launches,child,{parent:id,turn:s.turn});
      return;
    }
    if(!["completed","error"].includes(status) || !input || s.seen.size>=4096)return;
    s.seen.add(part.id);
    return report(s,tool,input,metadata,status==="error");
  }
  const safe=handler=>async (...args)=>{try{await handler(...args)}catch{}};
  return {"chat.message":safe(chat),event:safe(event),"tool.execute.before":safe(before),"shell.env":safe(shell)};
}

// v2 uses a location-scoped event stream. Only a delivered, previously seen
// user item opens a turn. System inbox items include background child results.
export function attachV2(ctx,project){
  const cwd=ctx.location.directory;
  const bridge=connect(cwd,project,2);
  if(!bridge || ctx.location.workspaceID || !ctx.location.project?.id)return;
  const {sessions,launches,remember,start,finish,report,flush}=bridge;
  const pending=new Map();
  const abort=new AbortController();
  const types=["session.inbox.enqueued","session.inbox.delivered","session.step.started","session.step.ended",
               "session.tool.input.started","session.tool.called","session.tool.progress","session.tool.success",
               "session.tool.error","session.text.ended","location.shutdown"];
  async function handle(type,d){
    const id=d?.sessionID;
    if(!sessionId(id))return;
    const s=sessions.get(id);
    if(type==="session.inbox.enqueued"){
      if(d.item?.type!=="user" || !messageId(d.inboxID) || disabled())return;
      const info=await ctx.session.get({sessionID:id});
      const parent=info.parentID;
      if(info.id!==id || info.projectID!==ctx.location.project.id || info.location?.directory!==cwd ||
         info.location.workspaceID || parent===id || (parent!=null && !sessionId(parent)))return;
      const childOnly=hidden(d.item) || hidden(d.item.payload);
      if(childOnly && !parent)return;
      const text=d.item.payload?.text;
      remember(pending,d.inboxID,{id,bound:true,parent:parent??undefined,childOnly,turn:d.inboxID,model:info.model?.id,
               prompt:!parent && typeof text==="string" && text.length<=8000 ? text : undefined});
      return;
    }
    if(type==="session.inbox.delivered"){
      const item=pending.get(d.inboxID);
      pending.delete(d.inboxID);
      if(!item || item.id!==id || s?.turn===item.turn || (item.childOnly && s?.started))return;
      if(s?.started)finish(s,false);
      start(remember(sessions,id,item));
      return;
    }
    if(!s?.started || !messageId(d.assistantMessageID))return;
    if(type==="session.step.started"){
      // A duplicate or overlapping step cannot take over the active step.
      if(s.assistant && (!s.nextStep || s.assistant===d.assistantMessageID))return;
      s.nextStep=false;
      s.assistant=d.assistantMessageID;
      s.model=d.model?.id;
      s.tools??=new Map();
      return;
    }
    if(type==="session.step.ended"){
      if(s.assistant!==d.assistantMessageID)return;
      if(d.finish==="tool-calls")s.nextStep=true;
      else finish(s,d.finish==="stop");
      return;
    }
    if(type==="session.text.ended"){
      if(s.assistant===d.assistantMessageID && typeof d.text==="string" && d.text.trim())s.reply=true;
      return;
    }
    if(typeof d.id!=="string" || d.id.length>256)return;
    // A call accepted by an earlier step may complete during the next one.
    const key=d.assistantMessageID+":"+d.id;
    if(type==="session.tool.input.started"){
      if(s.assistant!==d.assistantMessageID || s.tools.has(key))return;
      if(d.name==="subagent")s.background=true;
      if(["shell","write","edit","apply_patch","subagent"].includes(d.name))
        remember(s.tools,key,{tool:d.name==="shell" ? "bash" : d.name,model:s.model});
      return;
    }
    const op=s.tools?.get(key);
    if(!op)return;
    if(type==="session.tool.called"){
      const {command,workdir,filePath}=d.input??{};
      op.input={command,workdir,filePath};
    }else if(type==="session.tool.progress" && op.tool==="subagent"){
      const child=d.metadata?.sessionID;
      if(sessionId(child) && child!==id && !sessions.has(child))remember(launches,child,{parent:id,turn:s.turn});
    }else if(type==="session.tool.success" || type==="session.tool.error"){
      s.tools.delete(key);
      report({...s,model:op.model},op.tool,op.input,d.metadata,type==="session.tool.error");
    }
  }
  async function pump(){
    for await(const e of ctx.event.subscribe({types,signal:abort.signal})){
      if(e.location?.directory!==cwd || e.location.workspaceID)continue;
      if(e.type==="location.shutdown" || disabled())break;
      try{await handle(e.type,e.data)}catch{}
    }
  }
  // The v2 server terminates live plugin processes on teardown. Drain only
  // pending project writes on disposal. No synchronous work on a model turn.
  const finished=pump().catch(()=>{}).finally(flush);
  return async ()=>{abort.abort();await finished};
}
'''

import {execFile} from "node:child_process";
import {createHmac,randomUUID} from "node:crypto";
import {readFileSync,statSync,realpathSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {isAbsolute,relative,resolve,sep} from "node:path";

const config=new URL("./settings.json",import.meta.url);
const settings=JSON.parse(readFileSync(config,"utf8"));
export const name = settings.plugin ?? "trail-history";
export const inject = ["tools","workingDirectory"];
const registry=new URL("./projects.json",import.meta.url);
const readOnly=new Set(["read","read_file","glob","grep","list_dir","list_files","view_image"]);
// Only recognizable public IDs may cross the process boundary. Harness also
// accepts arbitrary deployment names. Never forward a route or its provider.
const publicModel=/^(?:gpt-(?:[1-9]\d?(?:\.\d{1,2})?o?|oss)(?:-(?:codex|mini|nano|pro|chat|max|latest|spark|astra|terra|sol|luna|preview)){0,2}|o[1-9](?:-mini|-pro)?|deepseek-(?:chat|reasoner|flash|[rv]\d{1,2}(?:\.\d{1,2})?(?:-flash|-pro|-lite|-preview)?)|claude-(?:opus|sonnet|haiku)-\d{1,2}(?:[.-]\d{1,2})?(?:\[1m\])?|gemini-\d{1,2}(?:\.\d{1,2})?-(?:pro|flash)(?:-lite|-preview|-low|-medium|-high){0,2}|kimi-k\d{1,2}(?:\.\d{1,2})?(?:-code)?|glm-\d{1,2}(?:\.\d{1,2})?(?:-air|-flash)?)(?:-20\d\d-?(?:0[1-9]|1[012])-?(?:0[1-9]|[12]\d|3[01]))?$/;
let stamp="",roots=[];
function revision(file){
  const stat=statSync(file,{throwIfNoEntry:false,bigint:true});
  return stat ? String(stat.ino)+"-"+stat.mtimeNs+"-"+stat.size : "none";
}
function monitored(cwd){
  const projects=revision(registry);
  const rev=revision(config)+":"+projects;
  if(stamp!==rev){
    const main=JSON.parse(readFileSync(config,"utf8"));
    const entries=projects==="none" ? [] : Object.values(JSON.parse(readFileSync(registry,"utf8")));
    roots=[main,...entries].filter(item=>!item.archived && (item.deepseek===undefined || item.deepseek===true));
    stamp=rev;
  }
  if(!roots.length)return false;
  const absolute=realpathSync(cwd);
  // Cheap first filter only. The recorder validates every component and the project identity.
  return roots.some(({root,scope,scope_types})=>{
    const path=relative(root,absolute);
    if(!path)return true;
    const first=path.split(sep,1)[0];
    return !isAbsolute(path) && first!==".." && scope?.includes(first) && scope_types?.[first]!=="file";
  });
}
// A higher-level working directory is not permission to record that conversation.
// Only route a single structured edit. The Python side checks scope and file identity.
function externalEdit(cwd,kind,exec,session){
  if(kind!=="PostToolUse" || !["edit","write","str_replace_editor","write_file","apply_patch","fileedit","multiedit"].includes(String(exec.name).toLowerCase()))return;
  const values=exec.arguments??{};
  if("workdir" in values)return;
  const fields=["path","file_path"].filter(key=>key in values);
  if(!fields.length || fields.some(k=>typeof values[k]!=="string"||!values[k]||values[k].split(/[\\/]/).includes("..")))return;
  const paths=new Set(fields.map(key=>resolve(cwd,values[key])));
  if(paths.size!==1)return;
  const [path]=paths;
  const inside=(base,child)=>{
    const local=relative(base,child);
    return local && !isAbsolute(local) && local.split(sep,1)[0]!=="..";
  };
  if(roots.filter(({root})=>inside(cwd,root)&&inside(root,path)).length!==1)return;
  return {cwd,session_id:String(session.id),hook_event_name:kind,tool_name:exec.name,tool_input:{path}};
}
// Recognize a single, foreground invocation. Never interpret the command or
// forward its arguments. Other shells still use normal two-sided receipts.
function directCodex(cmd,pwsh) {
  if(typeof cmd!=="string" || cmd.length>16384 || /[\r\n\0]/.test(cmd))return false;
  const line=pwsh ? cmd.trim().replace(/^&[ \t]+/,"") : cmd.trim().replace(/\s*<\s*(?:\/dev\/null|NUL)\s*$/i,"");
  const match=/^(?:"(?:[^"\x60]*[\\/])?codex(?:\.exe|\.cmd)?"|'(?:[^']*[\\/])?codex(?:\.exe|\.cmd)?'|(?:[^\s"';&|<>()\x60]*[\\/])?codex(?:\.exe|\.cmd)?)\s+(?:exec|e)\s+(.+)$/i.exec(line);
  if(!match || /\$\(|\$\{|[\x60]/.test(line.split(/\s+(?:exec|e)\s+/i,1)[0]))return false;
  // Allow shell punctuation inside a quoted prompt, but not pipelines,
  // redirects, substitutions or a second command outside that argument.
  const args=match[1].replace(/'(?:[^']*)'|"(?:\\.|[^"\\$\x60])*"/g,"Q");
  return !/['"$\x60;&|<>()#\\]/.test(args) &&
    !/(?:^|\s)(?:--help|--version|-h|-V)(?:\s|$)|^help(?:\s|$)/.test(args);
}
// The recorder only uses the last four test counters. Keep the rest of
// terminal output (and all non-text blocks) inside the Harness process.
function testCounters(content) {
  if(!Array.isArray(content))return "";
  let tail="";
  for(let i=content.length-1;i>=0 && tail.length<6000;i--){
    const block=content[i];
    if(block?.type==="text" && typeof block.text==="string")
      tail=(block.text.slice(-6000)+"\n"+tail).slice(-6000);
  }
  return (tail.match(/(?:ℹ|#) (?:tests|pass|fail|skipped) \d{1,6}\b/g)??[]).slice(-4).join("\n");
}
function status(result) {
  const v=result.value??{};
  const codes=[v.exitCode,v.exit_code].filter(n=>n!==undefined);
  return {
    exit_code:codes.length && codes.every(n=>Number.isSafeInteger(n) && n===codes[0]) ? codes[0] : null,
    tool_error:result.isError===true,
    denied:v.sandbox?.denied===true, runner_failed:v.sandbox?.runnerFailed===true,
    timed_out:v.timedOut===true, aborted:v.aborted===true || v.stopped!=null || v.signal!=null
  };
}
export function apply(ctx){
  // Cordis removes provisions at disposal. A loader and a manual patch can
  // import different revisions of this module in the very same host.
  if(ctx.get?.("trailHistoryBridge",false))return;
  ctx.provide?.("trailHistoryBridge",true);
  const bundles=ctx.get?.("profileContext")?.startedBundles;
  const desktop=Array.isArray(bundles) && bundles.includes("@deepseek-ai/dsh-desktop-host");
  const headless=Array.isArray(bundles) && bundles.includes("@deepseek-ai/dsh-headless");
  const profile=desktop===headless ? undefined : desktop ? "desktop" : "headless";
  const turns=new WeakMap(),steps=new WeakMap(),inFlight=new WeakMap(),tickets=new Map();
  // Harness keeps the opaque token when a middleware copies the envelope.
  // Only weak keys are safe here. Older hosts may supply just the execution.
  function executionKey(exec){
    const token=exec.token;
    return (token && typeof token==="object") ||
      (typeof token==="symbol" && Symbol.keyFor(token)===undefined) ? token : exec;
  }
  // Scope these to one registration. Never keep prompts or tool outputs for replay.
  const open=new Map(),writes=new Set();
  // Session-scoped equality only. Keys die on reload. Keep neither the
  // command nor an offline-guessable prompt fingerprint in a local file.
  const comparisonKey=randomUUID(),failed=new Map();
  function ticket(exec,session,cwd,cmd) {
    const item={id:randomUUID()};
    if(!/^(?:bash|pwsh|shell|exec|exec_command|terminal)$/i.test(exec.name) ||
       exec.arguments?.background || exec.arguments?.run_in_background || !directCodex(cmd,/^pwsh$/i.test(exec.name)))return item;
    const key=createHmac("sha256",comparisonKey).update(JSON.stringify(
      [stamp,session.id,cwd,exec.arguments?.workdir??"",cmd.trim()])).digest("hex");
    item.invocation={target:"codex"};
    // Concurrent identical launches cannot reliably identify a retry.
    let overlap=false;
    for(const active of tickets.values())if(active.key===key){active.ambiguous=true;overlap=true;}
    const prior=failed.get(key);
    failed.delete(key);
    if(!overlap && prior && Date.now()-prior.time>=0 && Date.now()-prior.time<600000)
      item.invocation.retry_of=prior.id;
    item.key=key;
    item.ambiguous=overlap;
    return item;
  }
  function current(agent,turn=turns.get(agent?.session)){
    const step=steps.get(agent);
    if(step && step.session===agent.session && step.turn===turn)return step;
    if(turn===undefined && agent?.session){
      // A reload between dispatch and completion loses the in-memory step.
      // Only an open, client-reported turn can restore that link. No model guess.
      try {
        const pos=agent.ctx?.agents?.turnBoundaryOf(agent.session);
        if(pos?.openTurnStartSeq!=null && Number.isSafeInteger(pos.lastTurn) && pos.lastTurn>0)
          turn=pos.lastTurn;
      } catch {} // Older hosts have no projection.
    }
    return {turn};
  }
  ctx.effect?.(()=>async()=>{
    // Cordis awaits disposal. Drain received events, not live tools that may
    // themselves be performing the update. Mark only turns still open here.
    await Promise.allSettled(writes);
    for(const item of open.values()){
      try {if(monitored(item.cwd))await deliver({...item,hook_event_name:"BridgeGap"});}catch {}
    }
    open.clear();
  });
  ctx.on("agent/status",({agent,status})=>{
    if(status==="idle" && agent?.session)open.delete(String(agent.session.id));
  });
  // An optional shell service keeps older Harness versions usable. No global env changes.
  ctx.inject?.(["shellEnv"],runtime=>runtime.shellEnv.register({
    name,variables:{DSH_TRAIL_CALL:{description:"Opaque project history invocation identifier"}},
    resolve:exec=>tickets.has(exec.token??exec)?{DSH_TRAIL_CALL:tickets.get(exec.token??exec).id}:{}
  }));
  async function notify(agent,kind,{exec={},result={},message,step=current(agent)}={}){
    try {
      if (!agent?.session) return;
      const session=agent.session;
      const cwd=resolve(ctx.workingDirectory.get(session) || session.header?.cwd || "/");
      if (exec.host || ctx.workingDirectory.host?.(session)) return;
      if(!monitored(cwd)){
        if(!roots.length)return;
        const edit=externalEdit(cwd,kind,exec,session);
        if(edit)await deliver(edit);
        return;
      }
      const prompt=(message?.content??[]).filter(c=>c.type==="text" && typeof c.text==="string").map(c=>c.text).join("\n");
      if(message&&!prompt)return;
      const arg=exec.arguments ?? {};
      const cmd=arg.cmd ?? arg.command ?? arg.script;
      const origin=session.header?.origin ?? "harness";
      if(kind==="PreToolUse"){
        if(tickets.size>=512)tickets.delete(tickets.keys().next().value);
        tickets.set(exec.token??exec,ticket(exec,session,cwd,cmd));
      }
      const item=tickets.get(exec.token??exec);
      const outcome=status(result);
      if(kind==="PostToolUse" && item?.invocation && !item.ambiguous &&
         (outcome.denied || outcome.runner_failed || outcome.timed_out || outcome.aborted ||
          outcome.tool_error || (outcome.exit_code!==null && outcome.exit_code!==0))){
        if(failed.size>=128)failed.delete(failed.keys().next().value);
        failed.set(item.key,{time:Date.now(),id:item.id});
      }
      // Background launches and completions after a reload may have no
      // invocation. They still carry private arguments, never test scripts.
      const hideCommand=item?.invocation || directCodex(cmd,/^pwsh$/i.test(exec.name));
      const msg={cwd,tool_use_id:item?.id,invocation:item?.invocation,prompt:origin==="subagent"?"":prompt,session_origin:origin,
        harness_profile:profile,
        parent_session:origin==="subagent"?session.header?.parentSession:undefined,session_id:String(session.id),
        turn_id:Number.isSafeInteger(step.turn) && step.turn>=0 ? String(step.turn) : "",
        model:step.session===session?step.model:undefined,
        model_filtered:step.session===session?step.filtered:undefined,
        hook_event_name:kind,tool_name:exec.name,tool_input:{command:!hideCommand && typeof cmd==="string"?cmd.slice(0,4096):"",
          path:arg.path,file_path:arg.file_path,workdir:arg.workdir},
        tool_response:hideCommand?outcome:{exit_code:outcome.exit_code,
          tool_error:outcome.tool_error || outcome.denied || outcome.runner_failed || outcome.timed_out || outcome.aborted,
          output:cmd?testCounters(result.content):""}};
      if(kind==="Stop"){
        if(open.get(msg.session_id)?.turn_id===msg.turn_id)open.delete(msg.session_id);
      }else if(Number.isSafeInteger(step.turn) && step.turn>=0 && turns.get(session)===step.turn){
        open.set(msg.session_id,{cwd,session_id:msg.session_id,turn_id:msg.turn_id});
      }
      await deliver(msg);
    } catch {} // Recording must not change the tool outcome.
  }
  async function deliver(msg){
    const write=new Promise(done=>{
      const child=execFile(settings.python,["-IB",fileURLToPath(new URL("./recorder.py",import.meta.url)),"deepseek"],{timeout:10000},done);
      child.stdin.on("error",()=>{});child.stdin.end(JSON.stringify(msg));
    });
    writes.add(write);
    try {await write;} finally {writes.delete(write);}
  }
  ctx.on("agent/pre-step",async ({agent,turn,messages=[],modelSelection},next)=>{
    if(agent?.session){
      const first=turns.get(agent.session)!==turn;
      turns.set(agent.session,turn);
      const step={session:agent.session,turn};
      steps.set(agent,step);
      // The proposal is frozen before each step, including tool continuations.
      // agent.model.current() may already point to a future selection.
      const id=modelSelection?.model;
      if(Number.isSafeInteger(turn) && turn>=0 && typeof id==="string" && id.length<=48 && publicModel.test(id))step.model=id;
      else if(id!=null && id!=="")step.filtered=true;
      if(agent.session.header?.origin==="subagent"){
        if(first) await notify(agent,"UserPromptSubmit",{step});
        return next();
      }
      for(const message of messages){
        if(message.role!=="user" || message.source?.kind!=="user") continue;
        await notify(agent,"UserPromptSubmit",{message,step});
      }
    }
    return next();
  });
  ctx.on("tools/pre-execute",async(exec,next)=>{
    // A late completion still belongs to the step that dispatched it.
    if(exec.agent?.session)inFlight.set(executionKey(exec),current(exec.agent));
    const cmd=exec.arguments?.command??exec.arguments?.cmd??exec.arguments?.script;
    if(typeof cmd==="string" && /(?:^|[\s/\\;&|'"])(?:codex|dsh|kimi|zcode|claude|gemini|antigravity|agy|opencode)(?:\.exe|\.cmd)?(?:[\s'"]|$)/i.test(cmd)){
      await notify(exec.agent,"PreToolUse",{exec});
    }
    return next();
  });
  ctx.on("tools/post-execute",async(exec,result,next)=>{
    const key=executionKey(exec),step=inFlight.get(key);
    inFlight.delete(key);
    if(step?.session && step.session!==exec.agent?.session){
      tickets.delete(exec.token??exec);
      return next();
    }
    if(!readOnly.has(String(exec.name).toLowerCase()))await notify(exec.agent,"PostToolUse",{exec,result,step});
    tickets.delete(exec.token??exec);
    return next();
  });
  ctx.on("agent/turn-stopping",({agent,turn})=>{
    const step=current(agent,turn);
    if(steps.get(agent)===step)steps.delete(agent);
    return notify(agent,"Stop",{step});
  });
}

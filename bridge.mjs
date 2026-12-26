import {execFile} from "node:child_process";
import {randomUUID} from "node:crypto";
import {readFileSync,statSync,realpathSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {isAbsolute,relative,resolve,sep} from "node:path";

const settings=JSON.parse(readFileSync(new URL("./settings.json",import.meta.url),"utf8"));
export const name = settings.plugin ?? "trail-history";
export const inject = ["tools","workingDirectory"];
const registry=new URL("./projects.json",import.meta.url);
const readOnly=new Set(["read","read_file","glob","grep","list_dir","list_files","view_image"]);
let stamp="",roots=[];
function monitored(cwd){
  const stat=statSync(registry,{throwIfNoEntry:false,bigint:true});
  const rev=stat ? String(stat.ino)+"-"+stat.mtimeNs+"-"+stat.size : "none";
  if(stamp!==rev){
    const entries=stat ? Object.values(JSON.parse(readFileSync(registry,"utf8"))) : [];
    roots=[settings,...entries].filter(item=>!item.archived);
    stamp=rev;
  }
  const absolute=realpathSync(cwd);
  // Cheap first filter only. The recorder validates every component and the project identity.
  return roots.some(({root,scope,scope_types})=>{
    const path=relative(root,absolute);
    if(!path)return true;
    const first=path.split(sep,1)[0];
    return !isAbsolute(path) && first!==".." && scope?.includes(first) && scope_types?.[first]!=="file";
  });
}
export function apply(ctx){
  const turns=new WeakMap(),tickets=new Map();
  // An optional shell service keeps older Harness versions usable. No global env changes.
  ctx.inject?.(["shellEnv"],runtime=>runtime.shellEnv.register({
    name,variables:{DSH_TRAIL_CALL:{description:"Opaque project history invocation identifier"}},
    resolve:exec=>tickets.has(exec.token??exec)?{DSH_TRAIL_CALL:tickets.get(exec.token??exec)}:{}
  }));
  async function notify(agent,kind,exec={},result={},prompt=""){
    try {
      if (!agent?.session) return;
      const session=agent.session;
      const cwd=resolve(ctx.workingDirectory.get(session) || session.header?.cwd || "/");
      if (exec.host || ctx.workingDirectory.host?.(session) || !monitored(cwd)) return;
      const arg=exec.arguments ?? {};
      const cmd=arg.cmd ?? arg.command ?? arg.script;
      const origin=session.header?.origin ?? "harness";
      if(kind==="PreToolUse"){
        if(tickets.size>=512)tickets.delete(tickets.keys().next().value);
        tickets.set(exec.token??exec,randomUUID());
      }
      const {exitCode,exit_code}=result.value??{};
      const conflict=exitCode!==undefined && exit_code!==undefined && exitCode!==exit_code;
      const msg={cwd,tool_use_id:tickets.get(exec.token??exec),prompt:origin==="subagent"?"":prompt,session_origin:origin,
        parent_session:origin==="subagent"?session.header?.parentSession:undefined,session_id:String(session.id),turn_id:String(turns.get(session)??0),
        hook_event_name:kind,tool_name:exec.name,tool_input:{command:typeof cmd==="string"?cmd.slice(0,4096):"",
          path:arg.path,file_path:arg.file_path,workdir:arg.workdir},
        tool_response:{exit_code:conflict?null:(exitCode??exit_code??null),tool_error:!!result.isError,
          output:(result.content??[]).filter(c=>c.type==="text").map(c=>c.text).join("\n").slice(-6000)}};
      await new Promise(done=>{
        const child=execFile(settings.python,["-IB",fileURLToPath(new URL("./recorder.py",import.meta.url)),"deepseek"],{timeout:10000},done);
        child.stdin.on("error",()=>{});child.stdin.end(JSON.stringify(msg));
      });
    } catch {} // Recording must not change the tool outcome.
  }
  ctx.on("agent/pre-step",async ({agent,turn,messages=[]},next)=>{
    if(agent?.session){
      const first=turns.get(agent.session)!==turn;
      turns.set(agent.session,turn);
      if(agent.session.header?.origin==="subagent"){
        if(first) await notify(agent,"UserPromptSubmit");
        return next();
      }
      for(const message of messages){
        if(message.role!=="user" || message.source?.kind!=="user") continue;
        const prompt=(message.content??[]).filter(c=>c.type==="text" && typeof c.text==="string").map(c=>c.text).join("\n");
        if(prompt) await notify(agent,"UserPromptSubmit",{},{},prompt);
      }
    }
    return next();
  });
  ctx.on("tools/pre-execute",async(exec,next)=>{
    const cmd=exec.arguments?.command??exec.arguments?.cmd??exec.arguments?.script;
    if(typeof cmd==="string" && /(?:^|[\s/\\;&|"])(?:codex|dsh|kimi|zcode|claude|gemini|antigravity|agy)(?:\.exe|\.cmd)?(?:[\s"]|$)/i.test(cmd)){
      await notify(exec.agent,"PreToolUse",exec);
    }
    return next();
  });
  ctx.on("tools/post-execute",async(exec,result,next)=>{
    if(!readOnly.has(String(exec.name).toLowerCase()))await notify(exec.agent,"PostToolUse",exec,result);
    tickets.delete(exec.token??exec);
    return next();
  });
  ctx.on("agent/turn-stopping",({agent})=>notify(agent,"Stop"));
}

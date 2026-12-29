// Exercise the shipped plugin against Cordis-shaped events, without an account or a running client.
import assert from "node:assert/strict";
import {copyFileSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

const dir=realpathSync(mkdtempSync(join(tmpdir(),"trail-bridge-")));
try {
  const root=join(dir,"中文 project"),src=join(root,"src"),second=join(dir,"second");
  for(const name of [root,src,join(root,"outside"),second])mkdirSync(name);
  copyFileSync(new URL("../bridge.mjs",import.meta.url),join(dir,"bridge.mjs"));
  writeFileSync(join(dir,"settings.json"),JSON.stringify({python:process.argv[2] || "python3",
    root,scope:["src"],scope_types:{src:"directory"}}));
  writeFileSync(join(dir,"recorder.py"),[
    "from pathlib import Path","import sys,json","assert sys.argv[1]=='deepseek'",
    "with Path(__file__).with_name('records.jsonl').open('a') as f:",
    "    print(json.dumps(json.load(sys.stdin.buffer)),file=f)"].join("\n"));
  const rows=()=>readFileSync(join(dir,"records.jsonl"),"utf8").trim().split("\n").map(line=>JSON.parse(line));
  const hooks={};
  let shell;
  const plugin=await import(pathToFileURL(join(dir,"bridge.mjs")));
  plugin.apply({on:(key,fn)=>{hooks[key]=fn;},workingDirectory:{get:s=>s.header.cwd},
    inject:(keys,fn)=>fn({shellEnv:{register:spec=>{shell=spec;}}})});
  const next=async()=>"continued";
  const session={id:"session-a",header:{cwd:src}};
  const call=(s,t)=>hooks["agent/pre-step"]({agent:{session:s},turn:t,
    messages:[{role:"user",source:{kind:"user"},content:[{type:"text",text:"fixture"}]}]},next);
  assert.equal(await call(session,1),"continued");
  assert.equal(rows()[0].prompt,"fixture");
  assert.ok(!("harness_profile" in rows()[0]));
  // The market entry and a manual YAML registration can coexist by mistake.
  // Only one recorder should own a host, even while the first one is mounting.
  const scoped=await import(pathToFileURL(join(dir,"bridge.mjs"))+"?second");
  function profile(bundles){
    const services=new Map([["profileContext",{startedBundles:bundles,name:"private-name",dir:"private-dir"}]]);
    const live=[];
    const mount=mod=>mod.apply({
      get:k=>services.get(k),
      provide:(k,v)=>{assert.ok(!services.has(k));services.set(k,v);},
      workingDirectory:{get:s=>s.header.cwd},
      on:(name,fn)=>{if(name==="agent/pre-step")live.push(fn);}
    });
    mount(plugin);
    mount(scoped);
    assert.equal(live.length,1);
    return live[0];
  }
  const desktop="@deepseek-ai/dsh-desktop-host",cli="@deepseek-ai/dsh-headless";
  const verifyProfiles=async()=>{
    for(const [bundles,expected] of [[[desktop],"desktop"],[[cli],"headless"],[[desktop,cli],undefined],
      [["@private/other"],undefined],[null,undefined]]){
      const emit=profile(bundles);
      const before=rows().length;
      await emit({agent:{session},turn:22,messages:[
        {role:"assistant",content:[{type:"text",text:"private-reply"},{type:"thinking",text:"private-thought"}]},
        {role:"user",source:{kind:"system"},content:[{type:"text",text:"private-injection"}]},
        {role:"user",source:{kind:"user"},content:[{type:"text",text:"profile check"},
          {type:"reasoning",text:"private-reasoning"},{type:"image",text:"private-image"}]}]},next);
      assert.equal(rows().length,before+1);
      const last=rows().at(-1);
      assert.equal(last.harness_profile,expected);
      assert.equal(last.prompt,"profile check");
      assert.doesNotMatch(JSON.stringify(last),/private-|@private|@deepseek-ai/);
    }
  };
  const sub={id:"b",header:{origin:"subagent",parentSession:"session-a",cwd:root}};
  await call(sub,2);await call(sub,2);
  assert.equal(rows().length,2);
  assert.equal(rows()[1].parent_session,session.id);
  assert.equal(rows()[1].prompt,"");
  for(const cmd of ["codex exec fixture","gemini -p fixture","agy -p fixture","opencode run fixture"]){
    const exec={agent:{session},token:{},name:"shell",arguments:{command:cmd}};
    assert.equal(await hooks["tools/pre-execute"](exec,next),"continued");
    const ticket=shell.resolve(exec).DSH_TRAIL_CALL;
    assert.match(ticket,/^[a-f0-9-]{36}$/);
    assert.equal(ticket,rows().at(-1).tool_use_id);
    assert.deepEqual(shell.resolve({token:{}}),{});
    assert.equal(await hooks["tools/post-execute"](exec,{value:{exitCode:3}},next),"continued");
    assert.deepEqual(shell.resolve(exec),{});
    assert.equal(rows().at(-1).tool_use_id,ticket);
    assert.equal(rows().at(-1).tool_response.exit_code,3);
  }
  // A direct foreground Codex attempt carries no prompt, command or terminal text.
  const launch=async(command,agent={session},extra={})=>{
    const exec={agent,name:"bash",token:{},arguments:{command,...extra}};
    await hooks["tools/pre-execute"](exec,next);
    return exec;
  };
  const command='"$HOME/.local/bin/codex" exec --sandbox read-only "check private-marker" </dev/null';
  const firstTry=await launch(command);
  const firstTicket=shell.resolve(firstTry).DSH_TRAIL_CALL;
  assert.equal(rows().at(-1).invocation?.target,"codex");
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-marker/);
  const fail=async exec=>hooks["tools/post-execute"](exec,{
    isError:false,value:{exitCode:1,sandbox:{denied:true,mode:"workspace-write"}},
    content:[{type:"text",text:"private-output exit=0"}]},next);
  await fail(firstTry);
  assert.equal(rows().at(-1).tool_response.denied,true);
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-output|private-marker|workspace-write/);
  await call(session,7);
  const secondTry=await launch(command,{session},{sandbox_permissions:"approval",justification:"private-why"});
  assert.equal(rows().at(-1).invocation.retry_of,firstTicket);
  assert.notEqual(shell.resolve(secondTry).DSH_TRAIL_CALL,firstTicket);
  await hooks["tools/post-execute"](secondTry,{value:{exitCode:0},content:[{type:"text",text:"private-output"}]},next);
  assert.equal(rows().at(-1).tool_response.exit_code,0);
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-output|private-why|private-marker/);
  const independent=await launch(command);
  assert.ok(!rows().at(-1).invocation.retry_of);
  await fail(independent);
  for(const [cmd,s] of [[command+"2",session],[command,sub],[command.replace("private-marker","other"),session]]){
    const another=await launch(cmd,{session:s});
    assert.ok(!rows().at(-1).invocation?.retry_of);
    await hooks["tools/post-execute"](another,{value:{exitCode:0}},next);
  }
  for(const cmd of ["echo codex exec test","codex --version","codex exec --help",
    "codex exec foo && echo done","codex exec x | cat","codex exec x; true","codex exec $(echo test)"]){
    const another=await launch(cmd);
    await hooks["tools/post-execute"](another,{value:{exitCode:1}},next);
    assert.equal(rows().at(-1).invocation,undefined,cmd);
  }
  const slowCall=await launch("codex exec 'check one'");
  await hooks["tools/post-execute"](slowCall,{value:{exitCode:null,timedOut:true,stderr:{text:"private-output"}}},next);
  assert.equal(rows().at(-1).tool_response.timed_out,true);
  const stopped=await launch("codex exec 'check two'");
  await hooks["tools/post-execute"](stopped,{value:{exitCode:null,aborted:true}},next);
  assert.equal(rows().at(-1).tool_response.aborted,true);
  const parallel="codex exec 'same check'";
  const left=await launch(parallel),right=await launch(parallel);
  await Promise.all([fail(left),fail(right)]);
  const nextTask=await launch(parallel);
  assert.ok(!rows().at(-1).invocation.retry_of);
  await hooks["tools/post-execute"](nextTask,{value:{exitCode:0}},next);
  // Ignore status-looking text and background launches. A fresh prompt is not a retry.
  const quoted=await launch("'codex' exec 'node --check src/index.js'");
  assert.ok(shell.resolve(quoted).DSH_TRAIL_CALL);
  assert.equal(rows().at(-1).invocation?.target,"codex");
  await hooks["tools/post-execute"](quoted,{value:{exitCode:0},
    content:[{type:"text",text:"[sandbox: file access denied] [exit code: 1]"}]},next);
  assert.equal(rows().at(-1).tool_response.denied,false);
  assert.equal(rows().at(-1).tool_response.exit_code,0);
  const background=await launch(command,{session},{background:true});
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-marker/);
  await hooks["tools/post-execute"](background,{value:{kind:"promoted"}},next);
  assert.ok(!rows().at(-1).invocation);
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-marker/);
  // A reload/eviction can leave only PostToolUse. Never fall back to
  // forwarding a Codex prompt or fabricate a new attempt in that case.
  await fail({agent:{session},name:"bash",token:{},arguments:{command}});
  assert.ok(!rows().at(-1).invocation);
  assert.doesNotMatch(JSON.stringify(rows().at(-1)),/private-marker|private-output/);
  await hooks["tools/post-execute"]({agent:{session},name:"bash",arguments:{command:"node --test"}},
    {value:{exitCode:1},content:[
      {type:"text",text:"private-output\n# tests 3\n# pass 2\n# fail 1\n# skipped 0\nprivate-marker"},
      {type:"reasoning",text:"private-reasoning"}]},next);
  const safe=rows().at(-1);
  assert.equal(safe.tool_response.exit_code,1);
  assert.doesNotMatch(JSON.stringify(safe),/private-/);
  assert.match(safe.tool_response.output,/# tests 3[\s\S]*# fail 1/);
  const conflicting={agent:{session},name:"shell",arguments:{command:"pytest"}};
  await hooks["tools/post-execute"](conflicting,{value:{exitCode:0,exit_code:1}},next);
  assert.equal(rows().at(-1).tool_response.exit_code,null);
  for(const issue of [{timedOut:true},{aborted:true},{sandbox:{runnerFailed:true}},{sandbox:{denied:true}}]){
    await hooks["tools/post-execute"](conflicting,{value:{exitCode:0,...issue}},next);
    assert.equal(rows().at(-1).tool_response.tool_error,true);
  }
  await hooks["tools/post-execute"](conflicting,{value:{exitCode:1}},next);
  assert.equal(rows().at(-1).tool_response.tool_error,false);
  const count=rows().length;
  for(const cwd of [dir,join(root,"outside"),second])await call({id:"ignored",header:{cwd}},1);
  await hooks["tools/post-execute"]({agent:{session},name:"read_file"},{},next);
  assert.equal(rows().length,count);
  const register=flag=>writeFileSync(join(dir,"projects.json"),JSON.stringify({extra:{root:second,scope:[],archived:flag}}));
  register(false);
  await call({id:"registered",header:{cwd:second}},1);
  register(true);
  await call({id:"archived",header:{cwd:second}},2);
  assert.equal(rows().length,count+1);
  assert.equal(rows().at(-1).session_id,"registered");
  await hooks["agent/turn-stopping"]({agent:{session}});
  assert.equal(rows().at(-1).hook_event_name,"Stop");
  const parent={id:"parent",header:{cwd:dir}};
  const post=(args)=>hooks["tools/post-execute"]({agent:{session:parent},name:"edit",arguments:args},
    {content:[{type:"text",text:"omit tool output"}]},next);
  const before=rows().length;
  await post({file_path:join(src,"item.py"),command:"omit command",contents:"omit change"});
  const last=rows().at(-1);
  assert.deepEqual(last,{cwd:dir,session_id:"parent",hook_event_name:"PostToolUse",tool_name:"edit",tool_input:{path:join(src,"item.py")}});
  await post({path:join(second,"other.py")});
  await post({path:join(src,"item.py"),file_path:join(src,"other.py")});
  await post({path:join(src,"item.py"),workdir:dir});
  assert.equal(rows().length,before+1);
  const settings=join(dir,"settings.json");
  const primary=JSON.parse(readFileSync(settings,"utf8"));
  const toggle=(main,extra)=>{
    writeFileSync(settings,JSON.stringify({...primary,deepseek:main}));
    writeFileSync(join(dir,"projects.json"),JSON.stringify({extra:{root:second,scope:[],deepseek:extra}}));
  };
  const other={id:"second",header:{cwd:second}};
  toggle(false,true);
  await call(session,3);
  await post({path:join(src,"not-recorded.py")});
  assert.equal(rows().length,before+1);
  await call(other,3);
  assert.equal(rows().at(-1).session_id,"second");
  toggle(true,false);
  await call(other,4);
  await post({path:join(second,"not-recorded.py")});
  assert.equal(rows().length,before+2);
  await call(session,4);
  assert.equal(rows().at(-1).session_id,"session-a");
  const mainAgent={session},childAgent={session:sub};
  const step=(agent,turn,model,prompt=false)=>hooks["agent/pre-step"]({agent,turn,
    modelSelection:{model,provider:"never-export-this-provider",other:"private-selection"},
    messages:prompt?[{role:"user",source:{kind:"user"},content:[{type:"text",text:"fixture"}]}]:[]},next);
  const tool=agent=>({agent,token:{},name:"edit",arguments:{path:"demo.py"}});
  const done=exec=>hooks["tools/post-execute"](exec,{value:{}},next);
  const latest=()=>rows().at(-1);
  const first=rows().length;
  // Context access in Harness is not permission to record replies or reasoning.
  assert.equal(hooks["agent/assistant-stream"],undefined);
  const guarded={session:{id:"context",header:{cwd:src}}};
  const hidden={type:"reasoning",get text(){throw new Error("unexpected reasoning access");}};
  let inspected=false;
  await hooks["agent/pre-step"]({agent:guarded,turn:1,messages:[
    {role:"assistant",get content(){inspected=true;return [{type:"text",text:"private-reply"}];}},
    {role:"user",source:{kind:"tool"},content:[{type:"text",text:"private-tool"}]},
    {role:"user",source:{kind:"user"},content:[hidden,{type:"text",text:"visible prompt"}]},
  ]},next);
  assert.equal(inspected,false);
  assert.equal(rows().length,first+1);
  assert.equal(latest().prompt,"visible prompt");
  assert.doesNotMatch(JSON.stringify(latest()),/private-reply|private-tool|reasoning/);
  const beforeSelection=rows().length;
  await step(mainAgent,11,"deepseek-v4-flash",true);
  assert.equal(latest().model,"deepseek-v4-flash");
  await step(childAgent,11,"claude-sonnet-4-6");
  assert.equal(latest().model,"claude-sonnet-4-6");
  assert.equal(latest().prompt,"");
  const slow=tool(mainAgent);
  await hooks["tools/pre-execute"](slow,next);
  assert.equal(rows().length,beforeSelection+2);
  await step(mainAgent,11,"deepseek-v4-pro");
  await done(tool(mainAgent));
  assert.equal(latest().model,"deepseek-v4-pro");
  await done(tool(childAgent));
  assert.equal(latest().model,"claude-sonnet-4-6");
  await done(tool({session}));
  assert.ok(!("model" in latest()));
  await step(mainAgent,12,"gpt-5.4",true);
  await done(slow);
  assert.equal(latest().turn_id,"11");
  assert.equal(latest().model,"deepseek-v4-flash");
  await hooks["agent/turn-stopping"]({agent:mainAgent,turn:11});
  assert.equal(latest().turn_id,"11");
  assert.ok(!("model" in latest()));
  await done(tool(mainAgent));
  assert.equal(latest().model,"gpt-5.4");
  const started={...tool(mainAgent),token:Symbol("dsh.tool.execution"),name:"shell",arguments:{command:"codex exec fixture"}};
  await hooks["tools/pre-execute"](started,next);
  assert.equal(latest().model,"gpt-5.4");
  await hooks["agent/pre-step"]({agent:mainAgent,turn:12},next);
  await done({...started});
  assert.equal(latest().model,"gpt-5.4");
  const delayed=await launch(command,mainAgent);
  const delayedID=shell.resolve(delayed).DSH_TRAIL_CALL;
  await step(mainAgent,13,"deepseek-chat",true);
  await done({...delayed});
  assert.equal(latest().turn_id,"12");
  assert.equal(latest().tool_use_id,delayedID);
  assert.equal(shell.resolve(delayed).DSH_TRAIL_CALL,undefined);
  await hooks["agent/pre-step"]({agent:mainAgent,turn:13},next);
  await done(tool(mainAgent));
  assert.ok(!("model" in latest()));
  await step(mainAgent,13,"deepseek-chat",true);
  assert.equal(latest().model,"deepseek-chat");
  const foreign=await launch(command,mainAgent);
  const size=rows().length;
  await done({...foreign,agent:childAgent});
  assert.equal(rows().length,size);
  assert.deepEqual(shell.resolve(foreign),{});
  await step(mainAgent,14,"deepseek-flash",true);
  assert.equal(latest().model,"deepseek-flash");
  await step(mainAgent,24,"gpt-6.3-astra",true);
  assert.equal(latest().model,"gpt-6.3-astra");
  for(const model of ["gpt-10.2-preview","deepseek-v10.1-pro","claude-sonnet-10-1","gemini-10.5-flash-preview","glm-10.2","kimi-k10.1-code"]){
    await step(mainAgent,24,model,true);
    assert.equal(latest().model,model);
  }
  for(const model of ["default","auto","work-alias","deepseek-v4-private","deepseek-v4-pro\n","deepseek-flash-tenant",
    "company/deepseek-v4-pro","gpt-5.4-private","https://example.invalid/model",{id:"deepseek-chat"}]){
    await step(mainAgent,13,model,true);
    assert.ok(!("model" in latest()));
    assert.equal(latest().model_filtered,true);
  }
  await step(childAgent,12,"deepseek-reasoner");
  await hooks["agent/turn-stopping"]({agent:childAgent,turn:12});
  assert.equal(latest().model,"deepseek-reasoner");
  await done(tool(childAgent));
  assert.ok(!("model" in latest()));
  const outside={session:parent};
  await step(outside,1,"deepseek-v4-pro");
  await done({agent:outside,name:"edit",arguments:{file_path:join(src,"demo.py")}});
  assert.deepEqual(latest(),{cwd:dir,session_id:"parent",hook_event_name:"PostToolUse",tool_name:"edit",tool_input:{path:join(src,"demo.py")}});
  const emitted=JSON.stringify(rows().slice(first));
  assert.doesNotMatch(emitted,/never-export|private-selection|work-alias|company\/deepseek|-private|example\.invalid/);
  const enabledCount=rows().length;
  writeFileSync(settings,JSON.stringify({...primary,deepseek:false}));
  await call(session,5);
  let touched=false;
  await hooks["agent/pre-step"]({agent:{session},turn:6,
    messages:[{role:"user",source:{kind:"user"},get content(){touched=true;return [];}}]},next);
  assert.equal(touched,false);
  assert.equal(rows().length,enabledCount);
  writeFileSync(settings,JSON.stringify({...primary,deepseek:true}));
  function instance() {
    const handlers={};
    let close;
    plugin.apply({on:(key,fn)=>{handlers[key]=fn;},workingDirectory:{get:s=>s.header.cwd},
      effect:setup=>{close=setup();}});
    return {handlers,close};
  }
  const firstInstance=instance(),old=firstInstance.handlers;
  const prepare=(agent,turn)=>old["agent/pre-step"]({agent,turn,modelSelection:{model:"deepseek-flash"},
    messages:[{role:"user",source:{kind:"user"},content:[{type:"text",text:"one turn"}]}]},next);
  const parentLive={session},childLive={session:sub};
  await prepare(parentLive,71);
  await prepare(childLive,4);
  await prepare(outside,4);
  const current=rows().length;
  const running={agent:parentLive,token:{},name:"bash",arguments:{command:"node --test"}};
  await old["tools/pre-execute"](running,next);
  const writing=old["tools/post-execute"](running,{value:{exitCode:1}},next);
  await firstInstance.close();
  const sent=rows().slice(current);
  assert.equal(sent[0].tool_response.exit_code,1);
  await writing;
  const gaps=sent.filter(r=>r.hook_event_name==="BridgeGap");
  assert.deepEqual(gaps.map(g=>g.turn_id).sort(),["4","71"]);
  for(const g of gaps)assert.deepEqual(Object.keys(g).sort(),["cwd","hook_event_name","session_id","turn_id"]);
  const fresh=instance();
  await fresh.handlers["tools/post-execute"]({agent:{session},name:"bash",arguments:{command:"node --test"}},{value:{exitCode:0}},next);
  assert.equal(latest().turn_id,"");
  const resumed={session,ctx:{agents:{turnBoundaryOf:()=>({lastTurn:71,openTurnStartSeq:8})}}};
  await fresh.handlers["tools/post-execute"]({agent:resumed,name:"bash",arguments:{command:"node --test"}},{value:{exitCode:0}},next);
  assert.equal(latest().turn_id,"71");
  assert.ok(!("model" in latest()));
  await fresh.handlers["agent/turn-stopping"]({agent:resumed,turn:71});
  const closedCount=rows().length;
  await fresh.close();
  assert.equal(rows().length,closedCount);
  await verifyProfiles();
  const pwsh={name:"pwsh",token:Symbol(),agent:mainAgent,
    arguments:{command:"& 'C:\\Program Files\\Codex\\codex.exe' exec --sandbox read-only 'private-pwsh'"}};
  await hooks["tools/pre-execute"](pwsh,next);
  assert.equal(latest().invocation?.target,"codex");
  await fail(pwsh);
  assert.equal(latest().tool_response.denied,true);
  assert.doesNotMatch(JSON.stringify(latest()),/private-pwsh|private-output/);
  const multi=await launch("codex exec 'one' & echo other");
  await fail(multi);
  assert.ok(!latest().invocation);
  console.log("Routing, subagents, invocation IDs, model isolation and reload continuity OK");
} finally {rmSync(dir,{recursive:true,force:true});}

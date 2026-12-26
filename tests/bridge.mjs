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
  const sub={id:"b",header:{origin:"subagent",parentSession:"session-a",cwd:root}};
  await call(sub,2);await call(sub,2);
  assert.equal(rows().length,2);
  assert.equal(rows()[1].parent_session,session.id);
  assert.equal(rows()[1].prompt,"");
  for(const cmd of ["codex exec fixture","gemini -p fixture","agy -p fixture"]){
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
  const conflicting={agent:{session},name:"shell",arguments:{command:"pytest"}};
  await hooks["tools/post-execute"](conflicting,{value:{exitCode:0,exit_code:1}},next);
  assert.equal(rows().at(-1).tool_response.exit_code,null);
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
  writeFileSync(settings,JSON.stringify({...primary,deepseek:false}));
  await call(session,5);
  let touched=false;
  await hooks["agent/pre-step"]({agent:{session},turn:6,
    messages:[{role:"user",source:{kind:"user"},get content(){touched=true;return [];}}]},next);
  assert.equal(touched,false);
  assert.equal(rows().length,before+3);
  console.log("Bridge routing, selected scopes, subagents and per-invocation IDs OK");
} finally {rmSync(dir,{recursive:true,force:true});}

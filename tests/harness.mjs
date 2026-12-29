// Mounted only by tests/harness.py in a fresh, non-interactive profile.
import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {execFileSync} from "node:child_process";
import {homedir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";

export const name = "trail-local-check";
export const inject = ["tools", "shellEnv", "agents", "agentDefaultModel", "workingDirectory"];

export function apply(ctx) {
  // Fail before using the host or changing grants if this probe is ever
  // mounted outside the disposable home created by the Python test.
  const temp = process.env.TRAIL_HARNESS_TEST;
  if (!temp || homedir() !== join(temp, "home") || process.cwd() !== join(temp, "sample")
      || fileURLToPath(import.meta.url) !== join(temp, "probe.mjs")) return;
  const exit = ctx.get("appExit");
  async function run() {
    await ctx.get("loader").await();
    assert.equal(ctx.shellEnv.list().filter(v => v.key === "DSH_TRAIL_CALL").length, 1);
    const {agent} = await ctx.agents.create({
      sessionId: "session-" + randomUUID(), meta: {cwd: process.cwd()},
      agentOptions: {...ctx.agentDefaultModel.currentSelection()},
    });
    await agent.whenIdle();
    ctx.get("permissionPresets").set(agent.session, "read-only");
    assert.equal(ctx.workingDirectory.get(agent.session), process.cwd());
    async function check(command, code) {
      const batch = await ctx.tools.execute({
        agent, calls: [{type: "tool-call", id: "call-" + randomUUID(), name: "bash",
                         arguments: JSON.stringify({command, description: "Check the temporary project"})}],
        signal: AbortSignal.timeout(15000),
      });
      assert.equal(batch.results[0].result.value?.exitCode, code);
    }
    await check("node --check src/broken.mjs", 1);
    await check("node --check src/verify.mjs", 0);
    await check('test -z "$DSH_TRAIL_CALL"', 0);
    await check('test -n "$DSH_TRAIL_CALL" && test -n "$DSH_SESSION_ID" # codex', 0);
    await check('test -n "$DSH_TRAIL_CALL" && test -n "$DSH_SESSION_ID" # opencode', 0);
    // The deliberate missing binary tests launch failures, never a real Codex client.
    const missing = "./not-installed/codex exec --sandbox read-only --local-check";
    await check(missing, 127);
    await check(missing, 127);
    // Change only the temporary project's grant, with this same host alive.
    const setBridge = option => execFileSync(join(homedir(), ".local/bin/trail-history"),
      ["clients", option, "deepseek"], {timeout: 10000});
    setBridge("--disable");
    await check('test -z "$DSH_TRAIL_CALL" # codex', 0);
    await check("node --check src/verify.mjs", 0);
    setBridge("--enable");
    await check('test -n "$DSH_TRAIL_CALL" # codex', 0);
    console.log("TRAIL_OK");
  }
  run().then(() => exit(0), error => {console.error(error); exit(1);});
}

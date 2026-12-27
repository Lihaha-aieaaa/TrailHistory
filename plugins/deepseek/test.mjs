// No Harness account, network or real TrailHistory installation required.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {chmodSync, linkSync, mkdirSync, mkdtempSync, readFileSync, realpathSync,
        rmSync, symlinkSync, unlinkSync, writeFileSync} from "node:fs";
import {homedir, tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {apply, inject, name} from "./index.mjs";

if (!process.argv[2]) {
  const home = realpathSync(mkdtempSync(join(tmpdir(), "trail-harness-")));
  try {
    const child = spawnSync(process.execPath, [fileURLToPath(import.meta.url), home], {
      cwd: home, stdio: "inherit", env: {...process.env, HOME: home, USERPROFILE: home}
    });
    if (child.error) throw child.error;
    assert.equal(child.status, 0);
  } finally {
    rmSync(home, {recursive: true, force: true});
  }
} else {
  process.umask(0o077);
  const home = process.argv[2];
  assert.ok(home.startsWith(join(realpathSync(tmpdir()), "trail-harness-")));
  assert.equal(realpathSync(homedir()), home);
  assert.equal(realpathSync(process.cwd()), home);
  assert.equal(name, "trail-history");
  assert.deepEqual(inject, ["tools", "workingDirectory"]);
  const read = file => readFileSync(new URL(file, import.meta.url), "utf8");
  const pkg = JSON.parse(read("./package.json"));
  const patch = read(pkg.dsh.bundle.patch);
  assert.ok(patch.includes("id: " + name) && patch.includes("name: " + pkg.name));
  for (const lang of ["zh", "en"]) assert.ok(JSON.parse(read("./locale/" + lang + ".json")).meta.title);

  const base = join(home, ".local", "share");
  const marker = join(base, "trail-history-desktop-store");
  const store = join(base, "trail-history");
  const log = [], seen = [];
  const ctx = {on: key => seen.push(key), logger: () => ({warn: msg => log.push(msg)})};
  async function check(expected) {
    log.length = seen.length = 0;
    await apply(ctx);
    assert.deepEqual(seen, expected ? [expected] : []);
    assert.equal(log.length, expected ? 0 : 1);
    assert.ok(!log.join("").includes(home));
    assert.ok(!log.join("").includes("private error"));
  }
  function create(dir, body) {
    mkdirSync(dir, {recursive: true, mode: 0o700});
    writeFileSync(join(dir, "manifest.json"), JSON.stringify({runtime:["bridge.mjs", "recorder.py"]}));
    writeFileSync(join(dir, "settings.json"), "{}");
    writeFileSync(join(dir, "recorder.py"), "");
    writeFileSync(join(dir, "bridge.mjs"), body);
  }
  writeFileSync(join(home, "bridge.mjs"), 'export function apply(ctx){ctx.on("cwd")}');
  await check();
  await apply({});
  await apply({logger: {}});
  await apply({logger: () => {throw Error("logging unavailable")}});
  create(store, 'export function apply(ctx){ctx.on("default")}');
  await check("default");
  writeFileSync(join(store, "bridge.mjs"), 'export function apply(ctx){ctx.on("reloaded-module")}');
  await check("reloaded-module");
  for (const flag of ["uninstalled", "maintenance"]) {
    writeFileSync(join(store, flag), "1");
    await check();
    unlinkSync(join(store, flag));
  }
  const other = join(base, "custom-store");
  create(other, 'export function apply(ctx){ctx.on("custom")}');
  for (const value of ["../share/custom-store", "a/b", other, "", "a".repeat(65), "custom-store\n.."]) {
    writeFileSync(marker, value);
    await check();
  }
  writeFileSync(marker, "custom-store\n");
  await check("custom");
  const registry = join(other, "projects.json");
  linkSync(join(other, "settings.json"), registry);
  await check();
  unlinkSync(registry);
  if (process.platform !== "win32") {
    symlinkSync(join(store, "settings.json"), registry);
    await check();
    unlinkSync(registry);
    chmodSync(other, 0o777);
    await check();
    chmodSync(other, 0o700);
  }
  await check("custom");
  for (const body of ['{"runtime":["recorder.py"]}', "not-json"]) {
    writeFileSync(join(other, "manifest.json"), body);
    await check();
  }
  create(join(base, "broken"), 'throw Error("private error")');
  writeFileSync(marker, "broken");
  await check();
  console.log("Harness bundle: installation, selected store, privacy and failure isolation passed");
}

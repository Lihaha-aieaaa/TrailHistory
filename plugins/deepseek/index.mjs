// Load the bridge that was installed together with the local recorder. The
// project, profile and plugin options cannot provide paths or executables.
import {lstatSync, readFileSync, realpathSync} from "node:fs";
import {homedir} from "node:os";
import {join, relative} from "node:path";
import {pathToFileURL} from "node:url";

export const name = "trail-history";
export const inject = ["tools", "workingDirectory"];

function localEntry() {
  const local = join(realpathSync(homedir()), ".local");
  const base = join(local, "share");
  const marker = join(base, "trail-history-desktop-store");
  const direct = (path, directory = false) => {
    const s = lstatSync(path);
    if (relative(realpathSync(path), path) !== "" ||
        (directory ? !s.isDirectory() : !s.isFile() || s.nlink !== 1) ||
        (process.platform !== "win32" && (s.uid !== process.getuid() || s.mode & 0o022))) {
      throw new Error("Unsafe local installation");
    }
    return s;
  };
  direct(local, true);
  direct(base, true);
  let folder = "trail-history";
  if (lstatSync(marker, {throwIfNoEntry: false})) {
    if (direct(marker).size > 64) return;
    folder = readFileSync(marker, "utf8").trim();
    if (!/^[a-z][a-z0-9_-]{0,62}$/.test(folder)) return;
  }
  const store = join(base, folder);
  direct(store, true);
  for (const flag of ["uninstalled", "maintenance"]) {
    if (lstatSync(join(store, flag), {throwIfNoEntry: false})) return;
  }
  for (const file of ["manifest.json", "settings.json", "recorder.py"]) {
    direct(join(store, file));
  }
  const registry = join(store, "projects.json");
  if (lstatSync(registry, {throwIfNoEntry: false})) direct(registry);
  const manifest = JSON.parse(readFileSync(join(store, "manifest.json"), "utf8"));
  if (!Array.isArray(manifest.runtime) || !manifest.runtime.includes("bridge.mjs") ||
      !manifest.runtime.includes("recorder.py")) return;
  // The host may reuse its ESM cache across a hot update. Resolve the new
  // local bridge once on mount. No directory polling or reload in a live turn.
  const target = join(store, "bridge.mjs");
  const url = pathToFileURL(target);
  const stat = direct(target);
  url.searchParams.set("rev", [stat.ino, stat.mtimeMs, stat.size].join("-"));
  return url.href;
}

export async function apply(ctx) {
  try {
    const entry = localEntry();
    if (entry) {
      const bridge = await import(entry);
      if (typeof bridge.apply === "function") return await bridge.apply(ctx);
    }
  } catch {
    // Missing, inconsistent or unreadable installs must not prevent Harness boot.
    // Do not log local paths, credentials, raw exception text or session data.
  }
  try {
    if (typeof ctx.logger === "function") {
      ctx.logger(name)?.warn?.("TrailHistory unavailable. Check the local installation and reload this profile.");
    }
  } catch {
    // A missing or broken host logger should not block the rest of the profile.
  }
}

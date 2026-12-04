import { spawnSync } from "node:child_process";
import { relative } from "node:path";

function git(args, options = {}) {
  return spawnSync("git", args, {
    encoding: "utf8",
    windowsHide: true,
    env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GCM_INTERACTIVE: "never" },
    ...options,
  });
}

function update() {
  const root = git(["rev-parse", "--show-toplevel"]);
  if (root.status !== 0 || relative(root.stdout.trim(), process.cwd()) !== "") {
    console.warn("Git update skipped. Start from a Git clone with Git installed to receive updates.");
    return;
  }
  const branch = git(["branch", "--show-current"]);
  const changes = git(["status", "--porcelain", "--untracked-files=no"]);
  if (branch.status !== 0 || branch.stdout.trim() !== "main" || changes.status !== 0 || changes.stdout.trim()) {
    console.warn("Git update skipped. A clean main branch is required for automatic updates.");
    return;
  }

  // Limit the network wait without interrupting a checkout that is writing local files.
  const fetch = git(["fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main"], { timeout: 20000 });
  if (fetch.status !== 0) {
    console.warn("Could not fetch origin/main. Starting the installed version.");
    return;
  }
  const merge = git(["merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", "refs/remotes/origin/main"]);
  if (merge.status !== 0) {
    console.warn("Automatic update could not fast-forward the checkout.", merge.stderr?.trim() || "");
    return;
  }
  console.log(merge.stdout.trim());
}

update();

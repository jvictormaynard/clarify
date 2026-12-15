// Install the pinned hook tools and the Git hooks for this clone.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
function run(command, args, allowed = [0]) {
  const result = spawnSync(command, args, { cwd: root, stdio: "inherit", windowsHide: true });
  if (result.error?.code === "ENOENT") {
    console.error(`${command} is not installed. See https://mise.jdx.dev/getting-started.html`);
    process.exit(1);
  }
  if (!allowed.includes(result.status)) process.exit(result.status ?? 1);
}

run("mise", ["trust", "--quiet"]);
run("mise", ["install"]);
// Git ignores hk while the previous hook directory is still configured. Status 5 means unset.
run("git", ["config", "--local", "--unset-all", "core.hooksPath"], [0, 5]);
run("mise", ["exec", "--", "hk", "install", "--mise"]);

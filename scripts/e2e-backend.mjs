// Starts the backend for the Playwright tests: a fresh temporary database, the synthetic ROM
// in a temporary folder, and the built dashboard served from the same origin.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const port = process.env.E2E_PORT ?? "8765";
const tmp = mkdtempSync(join(tmpdir(), "twin-e2e-"));
const romRoot = join(tmp, "rom");

const built = spawnSync(
  "uv",
  ["run", "--directory", join(root, "precompute"), "precompute", "synthetic", "--rom-root", romRoot],
  { stdio: "inherit", shell: false },
);
if (built.status !== 0) process.exit(built.status ?? 1);

const server = spawn(
  "uv",
  [
    "run", "--directory", join(root, "backend"), "twin", "serve",
    "--db", join(tmp, "twin.sqlite"),
    "--rom-root", romRoot,
    "--port", port,
    "--frontend-dist", join(root, "frontend", "dist"),
  ],
  { stdio: "inherit", shell: false },
);

const stop = () => {
  server.kill();
  try { rmSync(tmp, { recursive: true, force: true }); } catch { /* files may be locked */ }
};
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
server.on("exit", (code) => process.exit(code ?? 0));

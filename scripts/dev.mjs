// `npm run dev`: the backend on :8000 and the Vite dev server on :5173 (proxying /api).
import { spawn } from "node:child_process";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const procs = [
  spawn("uv", ["run", "--directory", resolve(root, "backend"), "twin", "serve"], { stdio: "inherit" }),
  spawn("npm", ["run", "dev", "--workspace", "frontend"], { stdio: "inherit", cwd: root, shell: true }),
];
const stop = () => procs.forEach((p) => p.kill());
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
procs.forEach((p) => p.on("exit", stop));

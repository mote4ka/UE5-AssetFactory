import { homedir } from "node:os";
import { resolve } from "node:path";
import { run } from "@tauri-apps/cli";

const args = process.argv.slice(2);
if (args[0] === "build") {
  // Rust panic locations can embed the developer's Cargo registry and checkout paths.
  const flags = process.env.CARGO_ENCODED_RUSTFLAGS?.split("\x1f")
    ?? process.env.RUSTFLAGS?.trim().split(/\s+/).filter(Boolean) ?? [];
  for (const [prefix, replacement] of [[homedir(), "/builder"], [resolve(".."), "/assetfactory"]]) {
    flags.push("--remap-path-prefix=" + prefix + "=" + replacement);
    if (process.platform === "win32") flags.push("--remap-path-prefix=\\\\?\\" + prefix + "=" + replacement);
  }
  process.env.CARGO_ENCODED_RUSTFLAGS = flags.join("\x1f");
}
await run(args, "npm run tauri");

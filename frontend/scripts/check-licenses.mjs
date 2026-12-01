// Licence check for what ships to browsers: the production dependency tree only.
// Fails on copyleft / non-commercial / unknown licences (same policy as the backend).
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const ALLOWED = /^(MIT|ISC|BSD-2-Clause|BSD-3-Clause|Apache-2\.0|0BSD|CC0-1\.0|Unlicense|BlueOak-1\.0\.0|Python-2\.0)$/;
const tree = JSON.parse(execFileSync("npm", ["ls", "--omit=dev", "--all", "--json"], { encoding: "utf8" }));
const seen = new Map();
const walk = (deps) => {
  for (const [name, info] of Object.entries(deps ?? {})) {
    if (seen.has(`${name}@${info.version}`) || info.missing) continue;
    const file = join("node_modules", name, "package.json");
    if (!existsSync(file)) continue; // optional peer / other-platform binary: not installed, not shipped
    const pkg = JSON.parse(readFileSync(file, "utf8"));
    const lic = typeof pkg.license === "string" ? pkg.license : pkg.license?.type ?? "UNKNOWN";
    seen.set(`${name}@${info.version}`, lic);
    walk(info.dependencies);
  }
};
walk(tree.dependencies);
const bad = [...seen].filter(([, lic]) => !lic.replace(/[()]/g, "").split(/\s+OR\s+/).some((l) => ALLOWED.test(l.trim())));
for (const [p, l] of seen) console.log(`${l.padEnd(14)} ${p}`);
if (bad.length) {
  console.error(`\nNot allowed: ${bad.map(([p, l]) => `${p} (${l})`).join(", ")}`);
  process.exit(1);
}
console.log(`\nLicence check passed: ${seen.size} production packages.`);

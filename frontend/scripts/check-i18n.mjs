// i18n checks: (1) ar and en have the same keys, (2) every static t("key") used in the
// code exists, (3) no hard-coded user-visible text in JSX (letters between tags).
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../src/", import.meta.url).pathname;
const flat = (o, p = "") =>
  Object.entries(o).flatMap(([k, v]) => (typeof v === "object" ? flat(v, `${p}${k}.`) : [`${p}${k}`]));
const ar = new Set(flat(JSON.parse(readFileSync(join(root, "i18n/locales/ar.json"), "utf8"))));
const en = new Set(flat(JSON.parse(readFileSync(join(root, "i18n/locales/en.json"), "utf8"))));
const problems = [];
for (const k of ar) if (!en.has(k)) problems.push(`missing in en: ${k}`);
for (const k of en) if (!ar.has(k)) problems.push(`missing in ar: ${k}`);

const files = [];
const walk = (d) => readdirSync(d).forEach((f) => (statSync(join(d, f)).isDirectory() ? walk(join(d, f)) : files.push(join(d, f))));
walk(root);
// Text allowed in JSX: symbols, digits, language names shown in their own language.
const ALLOWED = new Set(["العربية", "English", "0123456789", "٠١٢٣٤٥٦٧٨٩"]);
for (const f of files.filter((x) => /\.tsx?$/.test(x) && !x.includes(".test."))) {
  const src = readFileSync(f, "utf8");
  for (const m of src.matchAll(/\bt\(\s*["'`]([a-z_]+(?:\.[a-z_]+)+)["'`]/g)) {
    if (!en.has(m[1])) problems.push(`${f.replace(root, "")}: unknown key ${m[1]}`);
  }
  if (!f.endsWith(".tsx")) continue;
  for (const m of src.matchAll(/(?<!=)>([^<>{}]*)</g)) {
    const text = m[1].trim();
    const code = /[\n;=()[\]"'`|&?:]/.test(m[1]); // TypeScript generics, not JSX text
    if (!code && /[A-Za-z\u0600-\u06FF]{2,}/.test(text) && !ALLOWED.has(text)) {
      problems.push(`${f.replace(root, "")}: hard-coded text "${text.slice(0, 40)}"`);
    }
  }
}
if (problems.length) {
  console.error(problems.join("\n"));
  process.exit(1);
}
console.log(`i18n ok: ${en.size} keys in ar and en, ${files.length} source files checked`);

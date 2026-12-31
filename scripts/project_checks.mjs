// What `make check-project` requires of the code in the generated project, so that nothing in it is
// there only to be loaded. scripts/project_checks.sh runs it, and scripts/project_checks_test.mjs
// tests that each check refuses what it is for. Nothing here is timed.
//
// usage: node project_checks.mjs imports PROJECT ESBUILD
//        node project_checks.mjs modules PROJECT COVERAGE
//        node project_checks.mjs behavior PROJECT WORK
//        node project_checks.mjs copies PROJECT
//
// PROJECT holds `repo` and `node_modules`. COVERAGE holds what V8 wrote for every test process, and
// WORK is an empty directory for changed copies.
import { spawn, spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

/** Something in the project that is not as it has to be. */
export class Refused extends Error {}

/** Every file below `top` with one of these endings, as sorted paths from `top`. */
export function filesBelow(top, ...endings) {
  if (!existsSync(top)) return [];
  const all = readdirSync(top, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile());
  return all.map((entry) => relative(top, join(entry.parentPath, entry.name))).filter((path) => endings.some((ending) => path.endsWith(ending))).sort();
}

const read = (...parts) => readFileSync(join(...parts), "utf8");
/** The modules of packages that can run. The others have only types, and are never loaded. */
export const packageModules = (project) => filesBelow(join(project, "node_modules"), ".js", ".mjs", ".cjs");
/** What the project itself has, its tests included. */
const ownModules = (project) => filesBelow(join(project, "repo"), ".ts").filter((path) => /^(src|test)\//.test(path));

// --- Imports ------------------------------------------------------------------------------------------

/** Turns files into JavaScript. With `keep` every import stays that is not marked as a type. Without it
 *  esbuild leaves out each imported name that is never used as a value. */
function transformed(esbuild, top, paths, out, keep) {
  const settings = JSON.stringify({ compilerOptions: { verbatimModuleSyntax: keep, target: "esnext" } });
  const done = spawnSync(esbuild, [...paths, `--outdir=${out}`, `--outbase=${top}`, "--loader:.js=ts", `--tsconfig-raw=${settings}`, "--log-level=warning"], { cwd: top, encoding: "utf8" });
  if (done.status !== 0 || done.stderr !== "") throw new Refused(`esbuild cannot read the project: ${done.stderr.slice(0, 500)}`);
}

/** Refuses an import that is not marked as a type and has a name which nothing uses as a value. */
export function checkImports(project, esbuild) {
  const work = mkdtempSync(join(tmpdir(), "redline-imports-"));
  try {
    const wrong = [];
    let count = 0;
    for (const [part, paths] of [["repo", ownModules(project)], ["node_modules", [...packageModules(project), ...filesBelow(join(project, "node_modules"), ".ts").filter((path) => !path.endsWith(".d.ts"))]]]) {
      const top = join(project, part);
      const [kept, used] = [join(work, part, "kept"), join(work, part, "used")];
      if (paths.length === 0) continue;
      transformed(esbuild, top, paths, kept, true);
      transformed(esbuild, top, paths, used, false);
      for (const path of paths) {
        const at = path.replace(/\.ts$/, ".js");
        if (read(kept, at) !== read(used, at)) wrong.push(`${part}/${path}: ${firstDifference(read(kept, at), read(used, at))}`);
      }
      count += paths.length;
    }
    if (count === 0) throw new Refused("there is no module to check");
    if (wrong.length > 0) throw new Refused(`${wrong.length} modules import something as a value that they do not use as one:\n  ${wrong.slice(0, 5).join("\n  ")}`);
    return `every imported value is used in ${count} modules`;
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

function firstDifference(kept, used) {
  const [a, b] = [kept.split("\n"), used.split("\n")];
  return a.find((line, i) => line !== b[i]).trim().slice(0, 200);
}

// --- Modules ------------------------------------------------------------------------------------------

/** Whether a module only passes on what others have. It has no function that could run. */
export function onlyPassesOn(source) {
  const rest = source.replace(/\/\*[\s\S]*?\*\/|\/\/.*/g, "").replace(/\b(?:export\s*(?:\*|\{[^}]*\})\s*from|import)\s*"[^"]*"\s*;?/g, "");
  return rest.trim() === "";
}

/** The functions of one script that ran. The first that V8 names is the script's own top, and what
 *  prepares a class while the module is evaluated is no function that anybody called. */
export function functionsThatRan(script) {
  return script.functions.slice(1).filter((one) => one.ranges[0].count > 0 && one.functionName !== "<static_initializer>");
}

/** Refuses a package module of which no function ran in the whole suite. */
export function checkModules(project, coverage) {
  const root = `${pathToFileURL(realpathSync(join(project, "node_modules"))).href}/`;
  const ran = new Map();
  let tests = 0;
  for (const name of readdirSync(coverage).filter((path) => path.endsWith(".json"))) {
    const { result } = JSON.parse(read(coverage, name));
    if (result.some((script) => script.url.endsWith(".test.ts"))) tests += 1;
    for (const script of result) {
      if (!script.url.startsWith(root)) continue;
      const path = decodeURIComponent(script.url.slice(root.length));
      ran.set(path, (ran.get(path) ?? 0) + functionsThatRan(script).length);
    }
  }
  const wanted = filesBelow(join(project, "repo", "test"), ".test.ts").length;
  if (tests === 0 || tests !== wanted) throw new Refused(`the coverage is of ${tests} test files, and the project has ${wanted}`);
  const modules = packageModules(project).filter((path) => !onlyPassesOn(read(project, "node_modules", path)));
  const idle = modules.filter((path) => !ran.get(path));
  if (idle.length > 0) throw new Refused(`${idle.length} package modules have no function that any test calls:\n  ${idle.slice(0, 5).join("\n  ")}`);
  if (modules.length === 0) throw new Refused("there is no package module to check");
  return `a function of each of ${modules.length} package modules ran in ${tests} test files`;
}

// --- Behavior -----------------------------------------------------------------------------------------

/** One wrong result for each kind of package code. The text has to be there exactly once. */
export const CHANGES = [
  { kind: "nodes", file: "page-kit/dom/node.js", from: "before ? this.childNodes.indexOf(before) : this.childNodes.length", to: "this.childNodes.length" },
  { kind: "attributes", file: "page-kit/attributes/attribute-map.js", from: "if (this.#values.delete(name.toLowerCase()))", to: "if (this.#values.has(name.toLowerCase()))" },
  { kind: "queries", file: "page-kit/selectors/match.js", from: '">": (element) => [element.parentElement]', to: '">": (element) => [element]' },
  { kind: "events", file: "page-kit/events/dispatch.js", from: "if (state.stopped) return;", to: "" },
  { kind: "text", file: "page-kit/markup/entities.js", from: 'lt: "<"', to: 'lt: ">"' },
  { kind: "forms", file: "page-kit/elements/input.js", from: "    this.#value = null;\n    this.#checked = null;", to: "    this.#checked = null;" },
  { kind: "focus", file: "page-kit/focus/move-focus.js", from: "document.focused = element;", to: "" },
  { kind: "rendering", file: "view-kit/content.js", from: 'typeof child === "boolean"', to: "child === true" },
  { kind: "updates", file: "view-kit/instances/children.js", from: "keyed.set(one.key, one)", to: "others.push(one)" },
  { kind: "cleanup", file: "view-kit/hooks/use-effect.js", from: "slot.end = () => control.abort();", to: "slot.end = () => {};" },
  { kind: "find", file: "screen-kit/names/accessible-name.js", from: "if (own !== null) return own;", to: "" },
  { kind: "parse", file: "data-kit/schema/list.js", from: "if (!found.ok) return within(i, found);", to: "if (!found.ok) return found;" },
  { kind: "validate", file: "data-kit/schema/one-of.js", from: "values.includes(input)", to: "values.length > 0" },
  { kind: "query", file: "data-kit/query/from.js", from: "from(rows.filter(test))", to: "from(rows)" },
  { kind: "links", file: "data-kit/links.js", from: "title: titleOf(item)", to: "title: name" },
  { kind: "format", file: "text-kit/format/few.js", from: "const more = texts.length - most;", to: "const more = 0;" },
  { kind: "escape", file: "text-kit/markup/escape.js", from: '"<": "&lt;"', to: '"<": "<"' },
  { kind: "store", file: "store-kit/emitter.js", from: 'signal?.addEventListener("abort", stop, { once: true });', to: "" },
  { kind: "history", file: "store-kit/history/undo.js", from: "present: line.past.at(-1)", to: "present: line.present" },
  { kind: "schedule", file: "flow-kit/each-limited.js", from: "Math.min(limit, items.length)", to: "items.length" },
  { kind: "retry", file: "flow-kit/retry.js", from: "n > times", to: "n > 1" },
];

/** How many changes are tried at once. */
const COPIES = 4;

/** What the tests say about each kind of operation. For each, one test file that says it is run. */
const SAID = ["is described", "is checked", "is stored", "is changed", "can be taken back", "is loaded", "is shown while it is loaded", "is reported", "is printed", "is selected", "is shown for", "is listed", "is edited"];

/** The first test file, in the order of paths, for every kind of operation. */
export function sampleOf(project) {
  const texts = filesBelow(join(project, "repo", "test"), ".test.ts").map((path) => [path, read(project, "repo", "test", path)]);
  const found = SAID.map((words) => {
    const one = texts.find(([, text]) => text.includes(`  it("${words} `));
    if (!one) throw new Refused(`no test says that something ${words}`);
    return `test/${one[0]}`;
  });
  return [...new Set(found)].sort();
}

/** Whether every one of `files` passes. Nothing of the caller's is inherited. */
function passes(home, files) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ["--test", "--test-reporter=tap", ...files], { cwd: join(home, "repo"), env: { PATH: "/usr/bin:/bin", LC_ALL: "C", TZ: "UTC" }, stdio: ["ignore", "pipe", "ignore"], timeout: 120_000 });
    let said = "";
    child.stdout.on("data", (some) => (said += some));
    child.on("error", reject);
    child.on("close", (status, signal) => {
      const count = (what) => Number(said.match(new RegExp(`^# ${what} (\\d+)$`, "m"))?.[1] ?? Number.NaN);
      // A run that was cut off, or that found no test, says nothing about the change.
      if (signal !== null || !(count("tests") > 0) || count("cancelled") !== 0) reject(new Refused("the tests did not run to their end"));
      else resolve(status === 0 && count("fail") === 0);
    });
  });
}

/** A copy of what the tests need: the project, and the packages that have code. */
function copyOf(project, home) {
  mkdirSync(home);
  for (const part of ["src", "test", "package.json"]) cpSync(join(project, "repo", part), join(home, "repo", part), { recursive: true });
  for (const name of new Set(packageModules(project).map((path) => path.split("/")[0]))) cpSync(join(project, "node_modules", name), join(home, "node_modules", name), { recursive: true });
}

/** Refuses the project unless every one of `changes`, made alone in a copy, makes a test fail. The
 *  tests have to pass before and after, so that no failure has another reason. */
export async function checkBehavior(project, work, changes = CHANGES, files = sampleOf(project)) {
  // Without a file, Node.js would look for tests by itself.
  if (files.length === 0 || changes.length === 0) throw new Refused("there is no test to run, or nothing to change");
  const missed = [];
  const waiting = changes.values();
  // Each works in a copy of its own, and takes the next change when it is done with one.
  const worker = async (n) => {
    const home = join(work, `copy-${n}`);
    copyOf(project, home);
    if (!(await passes(home, files))) throw new Refused("the tests do not pass before anything is changed");
    for (const { kind, file, from, to } of waiting) {
      const path = join(home, "node_modules", file);
      const text = existsSync(path) ? readFileSync(path, "utf8") : "";
      if (text.split(from).length !== 2) throw new Refused(`${kind}: what has to be changed is not in ${file} exactly once`);
      writeFileSync(path, text.replace(from, () => to));
      if (await passes(home, files)) missed.push(`${kind}: ${file}`);
      writeFileSync(path, text);
    }
    if (!(await passes(home, files))) throw new Refused("the tests do not pass after every change was taken back");
  };
  // The first to fail is reported once all have ended, so that none still writes to its copy.
  const ends = await Promise.allSettled(Array.from({ length: Math.min(COPIES, changes.length) }, (_, n) => worker(n)));
  const failed = ends.find((end) => end.status === "rejected");
  if (failed) throw failed.reason;
  if (missed.length > 0) throw new Refused(`${missed.length} wrong results are not noticed by any test:\n  ${missed.sort().join("\n  ")}`);
  return `${changes.length} wrong results, each noticed by ${files.length} test files`;
}

// --- Copies -------------------------------------------------------------------------------------------

const WORDS = new Set(
  "async await break case catch class const continue default delete do else export extends false finally for from function get if import in instanceof let new null of return set static super switch this throw true try typeof undefined void while yield".split(" "),
);

/** A module without what a copy could differ in: comments, spaces, and what things are called. Every name
 *  and text becomes a number, by when it is first seen. */
export function alike(source) {
  const seen = new Map();
  const token = /\/\*.*?\*\/|\/\/[^\n]*|\s+|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|#?[\p{L}_$][\p{L}\p{N}_$]*|\d[\w.]*|./gsu;
  return [...source.matchAll(token)]
    .map(([part]) => {
      if (/^(\s|\/\*|\/\/)/.test(part)) return "";
      if (WORDS.has(part) || !/^["'#\p{L}_$]/u.test(part)) return part;
      if (!seen.has(part)) seen.set(part, seen.size);
      return `~${seen.get(part)}`;
    })
    .filter((part) => part !== "")
    .join(" ");
}

/** Refuses two package modules that are the same but for their names. */
export function checkCopies(project) {
  const modules = packageModules(project);
  const by = Map.groupBy(modules, (path) => alike(read(project, "node_modules", path)));
  const same = [...by.values()].filter((paths) => paths.length > 1);
  if (modules.length === 0) throw new Refused("there is no package module to check");
  if (same.length > 0) throw new Refused(`${same.length} package modules are there more than once:\n  ${same.map((paths) => paths.join(" = ")).join("\n  ")}`);
  return `no two of ${modules.length} package modules are the same`;
}

const CHECKS = { imports: checkImports, modules: checkModules, behavior: checkBehavior, copies: checkCopies };

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [name, ...args] = process.argv.slice(2);
  if (!Object.hasOwn(CHECKS, name ?? "")) {
    console.error("usage: node project_checks.mjs imports|modules|behavior|copies PROJECT ...");
    process.exit(2);
  }
  try {
    console.log(`ok   ${await CHECKS[name](...args)}`);
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
    console.error(`FAIL ${name}: ${error.message}`);
    process.exit(1);
  }
}

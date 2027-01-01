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

const REPORTER = new URL("./project_checks_reporter.mjs", import.meta.url).href;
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

/** The test file that a process ran, or null for one that ran none, such as the one that starts the others.
 *  WANTED has the URLs of the project's own test files. */
function testOf(result, wanted) {
  const tests = result.map((script) => script.url).filter((url) => /\.test\.[cm]?[jt]sx?(?:[?#]|$)/.test(url));
  if (tests.length > 1) throw new Refused("one process ran more than one test file, or one file twice");
  if (tests.length === 1 && !wanted.has(tests[0])) throw new Refused("the coverage is of a test file that the project does not have");
  return tests[0] ?? null;
}

/** Refuses a package module of which no function ran in the whole suite. Only what the processes of the test
 *  files ran counts, and there has to be exactly one for each. */
export function checkModules(project, coverage) {
  const root = `${pathToFileURL(realpathSync(join(project, "node_modules"))).href}/`;
  const tests = realpathSync(join(project, "repo", "test"));
  const wanted = new Set(filesBelow(tests, ".test.ts").map((path) => pathToFileURL(join(tests, path)).href));
  const [ran, seen] = [new Set(), new Set()];
  for (const name of readdirSync(coverage).filter((path) => path.endsWith(".json"))) {
    const { result } = JSON.parse(read(coverage, name));
    const test = testOf(result, wanted);
    if (test === null) continue;
    if (seen.has(test)) throw new Refused(`two processes ran ${test.slice(test.lastIndexOf("/") + 1)}`);
    seen.add(test);
    for (const script of result) {
      if (script.url.startsWith(root) && functionsThatRan(script).length > 0) ran.add(decodeURIComponent(script.url.slice(root.length)));
    }
  }
  if (wanted.size === 0 || seen.size !== wanted.size) throw new Refused(`the coverage is of ${seen.size} test files, and the project has ${wanted.size}`);
  const modules = packageModules(project).filter((path) => !onlyPassesOn(read(project, "node_modules", path)));
  const idle = modules.filter((path) => !ran.has(path));
  if (idle.length > 0) throw new Refused(`${idle.length} package modules have no function that any test calls:\n  ${idle.slice(0, 5).join("\n  ")}`);
  if (modules.length === 0) throw new Refused("there is no package module to check");
  return `a function of each of ${modules.length} package modules ran in ${seen.size} test files`;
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
  { kind: "ids", file: "data-kit/schema/record-id.js", from: " && input >= 0", to: "" },
  { kind: "validate", file: "data-kit/schema/one-of.js", from: "values.includes(input)", to: "values.length > 0" },
  { kind: "query", file: "data-kit/query/from.js", from: "from(rows.filter(test))", to: "from(rows)" },
  { kind: "links", file: "data-kit/links.js", from: "title: titleOf(item)", to: "title: name" },
  { kind: "format", file: "text-kit/format/few.js", from: "const more = texts.length - most;", to: "const more = 0;" },
  { kind: "escape", file: "text-kit/markup/escape.js", from: '"<": "&lt;"', to: '"<": "<"' },
  { kind: "store", file: "store-kit/emitter.js", from: 'signal?.addEventListener("abort", stop, { once: true });', to: "" },
  { kind: "history", file: "store-kit/history/undo.js", from: "present: line.past.at(-1)", to: "present: line.present" },
  { kind: "another way", file: "store-kit/history/timeline.js", from: "present: next, future: []", to: "present: next, future: [present]" },
  { kind: "addresses", file: "route-kit/address/read.js", from: "String(id) === digits", to: 'digits !== ""' },
  { kind: "records", file: "route-kit/records/find-page.js", from: "waiting.push(...page.links());", to: "if (page === home) waiting.push(...page.links());" },
  { kind: "circles", file: "route-kit/records/find-page.js", from: "if (seen.has(page.address)) continue;", to: "" },
  { kind: "opening", file: "route-kit/views/record-links.js", from: "onFollow(address);", to: "onFollow(pages[0].address);" },
  { kind: "going back", file: "route-kit/views/visit-buttons.js", from: "Back: undo(visits)", to: "Back: { ...visits, present: visits.past[0] ?? visits.present }" },
  { kind: "another record", file: "route-kit/views/linked-records.js", from: "{ ...props, key: props.home.address }", to: "props" },
  { kind: "no link left", file: "route-kit/views/linked-records.js", from: "(pages.length > 0 || moved)", to: "pages.length > 0" },
  { kind: "schedule", file: "flow-kit/each-limited.js", from: "Math.min(limit, items.length)", to: "items.length" },
  { kind: "retry", file: "flow-kit/retry.js", from: "n > times", to: "n > 1" },
];

/** How many changes are tried at once. */
const COPIES = 4;

/** What the tests say about each kind of operation. For each, one test file that says it is run. */
export const SAID = ["is described", "is checked", "is stored", "is changed", "can be taken back", "is loaded", "is shown while it is loaded", "is reported", "is printed", "is selected", "is shown for", "is listed", "is edited", "leads to", "refuses an address", "leads back", "has a page", "goes round"];

/** The first test file, in the order of paths, for every kind of operation. */
export function sampleOf(project) {
  const texts = filesBelow(join(project, "repo", "test"), ".test.ts").map((path) => [path, read(project, "repo", "test", path)]);
  const found = SAID.map((words) => {
    const one = texts.find(([, text]) => text.includes(`  it("${words} `));
    if (!one) throw new Refused(`no test says that something ${words}`);
    return `test/${one[0]}`;
  });
  // A module that prints what it is linked to, and has no card to open a link in, gets the titles in another way.
  const says = (text, words) => text.includes(`  it("${words} `);
  const named = texts.find(([, text]) => says(text, "is printed") && says(text, "keeps what") && !says(text, "leads to"));
  if (!named) throw new Refused("no test is about links that are only named");
  return [...new Set([...found, `test/${named[0]}`])].sort();
}

/** What became of every case of `files`: {cases, failed, problem}, with the names of all and of the failed
 *  ones, and the first thing that is no failure of a case. Nothing of the caller's is inherited. */
function outcomes(home, files) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ["--test", `--test-reporter=${REPORTER}`, ...files], { cwd: join(home, "repo"), env: { PATH: "/usr/bin:/bin", LC_ALL: "C", TZ: "UTC" }, stdio: ["ignore", "pipe", "ignore"], timeout: 120_000 });
    let text = "";
    child.stdout.on("data", (some) => (text += some));
    child.on("error", reject);
    child.on("close", (status, signal) => {
      let said;
      try {
        said = JSON.parse(text);
      } catch {
        said = null;
      }
      // A run that was cut off says nothing about the change.
      if (signal !== null || said === null) return reject(new Refused("the tests did not run to their end"));
      const problems = [...said.problems];
      const failed = said.cases.filter((one) => one.failed).map((one) => one.name).sort();
      // Every file's own process says how many cases it had.
      const each = said.files.map(({ path, counts }) => `${path} ${counts.tests}`).sort();
      const want = files.map((path) => `${path} ${said.cases.filter((one) => one.name.startsWith(`${path} > `)).length}`).sort();
      if (JSON.stringify(each) !== JSON.stringify(want) || each.some((one) => one.endsWith(" 0"))) problems.push("a test file did not report every one of its cases");
      if (status !== (failed.length > 0 ? 1 : 0)) problems.push(`Node.js exited with ${status}, and ${failed.length} cases failed`);
      resolve({ cases: said.cases.map((one) => one.name).sort(), failed, problem: problems[0] ?? null });
    });
  });
}

/** A copy of what the tests need: the project, and the packages that have code. */
function copyOf(project, home) {
  mkdirSync(home);
  for (const part of ["src", "test", "package.json"]) cpSync(join(project, "repo", part), join(home, "repo", part), { recursive: true });
  for (const name of new Set(packageModules(project).map((path) => path.split("/")[0]))) cpSync(join(project, "node_modules", name), join(home, "node_modules", name), { recursive: true });
}

/** Refuses the project unless every one of `changes`, made alone in a copy, makes a case fail. The same
 *  cases have to run as before: a module that can no longer be loaded has no wrong result. All have to
 *  pass before and after, so that no failure has another reason. */
export async function checkBehavior(project, work, changes = CHANGES, files = sampleOf(project)) {
  // Without a file, Node.js would look for tests by itself.
  if (files.length === 0 || changes.length === 0) throw new Refused("there is no test to run, or nothing to change");
  const missed = [];
  let total = 0;
  const waiting = changes.values();
  // Each works in a copy of its own, and takes the next change when it is done with one.
  const worker = async (n) => {
    const home = join(work, `copy-${n}`);
    copyOf(project, home);
    const before = await outcomes(home, files);
    if (before.problem !== null || before.failed.length > 0) throw new Refused(`the tests do not pass before anything is changed: ${before.problem ?? before.failed[0]}`);
    total = before.cases.length;
    const asBefore = (now) => JSON.stringify(now.cases) === JSON.stringify(before.cases);
    for (const { kind, file, from, to } of waiting) {
      const path = join(home, "node_modules", file);
      const text = existsSync(path) ? readFileSync(path, "utf8") : "";
      if (text.split(from).length !== 2) throw new Refused(`${kind}: what has to be changed is not in ${file} exactly once`);
      writeFileSync(path, text.replace(from, () => to));
      const now = await outcomes(home, files);
      writeFileSync(path, text);
      if (now.problem !== null) throw new Refused(`${kind}: the change to ${file} breaks the tests themselves: ${now.problem}`);
      if (!asBefore(now)) throw new Refused(`${kind}: with the change to ${file} the tests have other cases`);
      if (now.failed.length === 0) missed.push(`${kind}: ${file}`);
    }
    const after = await outcomes(home, files);
    if (after.problem !== null || after.failed.length > 0 || !asBefore(after)) throw new Refused("the tests do not pass after every change was taken back");
  };
  // The first to fail is reported once all have ended, so that none still writes to its copy.
  const ends = await Promise.allSettled(Array.from({ length: Math.min(COPIES, changes.length) }, (_, n) => worker(n)));
  const failed = ends.find((end) => end.status === "rejected");
  if (failed) throw failed.reason;
  if (missed.length > 0) throw new Refused(`${missed.length} wrong results are not noticed by any test:\n  ${missed.sort().join("\n  ")}`);
  return `${changes.length} wrong results, each noticed by one or more of the ${total} cases in a sample of ${files.length} test files`;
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

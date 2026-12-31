// Tests that each check in project_checks.mjs refuses what it is for, and nothing else. The projects
// here are made up and tiny. The packages of the real one are tested by scripts/project_checks.sh.
//
// usage: node --test project_checks_test.mjs   with ESBUILD naming the pinned program
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, it } from "node:test";
import { alike, checkBehavior, checkCopies, checkImports, checkModules, functionsThatRan, onlyPassesOn, sampleOf } from "./project_checks.mjs";

const { ESBUILD } = process.env;
let top;
beforeEach(() => {
  top = realpathSync(mkdtempSync(join(tmpdir(), "redline-checks-")));
});
afterEach(() => rmSync(top, { recursive: true, force: true }));

const PACKAGE = '{ "type": "module", "main": "./index.js" }\n';
const TEST = 'import assert from "node:assert/strict";\nimport { it } from "node:test";\nimport { sum } from "sum-kit";\nit("adds", () => { assert.equal(sum(1, 2), 3); });\n';
const SOUND = {
  "repo/package.json": '{ "type": "module" }\n',
  "repo/src/a.ts": 'import { sum } from "sum-kit";\nimport type { A } from "./b.ts";\nexport const a = (x: A): number => sum(x.n, 1);\n',
  "repo/src/b.ts": "export interface A { n: number }\nexport class B { n = 1 }\n",
  "repo/test/a.test.ts": TEST,
  "node_modules/sum-kit/package.json": PACKAGE,
  "node_modules/sum-kit/index.js": '/** All of it. */\nexport { sum } from "./sum.js";\n',
  "node_modules/sum-kit/sum.js": "export const sum = (a, b) => a + b;\n",
  "node_modules/sum-kit/index.d.ts": "export declare function sum(a: number, b: number): number;\n",
};

function project(files = {}) {
  for (const [path, text] of Object.entries({ ...SOUND, ...files })) {
    mkdirSync(dirname(join(top, path)), { recursive: true });
    writeFileSync(join(top, path), text);
  }
  return top;
}

describe("imports", () => {
  it("passes when every value is used and every type is marked", () => {
    assert.equal(checkImports(project(), ESBUILD), "every imported value is used in 5 modules");
  });

  const WRONG = {
    "that nothing uses": ["repo/src/a.ts", 'import { sum } from "sum-kit";\nexport const a = 1;\n'],
    "of which one of two is not used": ["repo/src/a.ts", 'import { a, b } from "./c.ts";\nexport const c = a;\n'],
    "that is only used as a type": ["repo/src/a.ts", 'import { B } from "./b.ts";\nexport const a = (x: B): number => x.n;\n'],
    "in a test": ["repo/test/a.test.ts", `import { a } from "../src/a.ts";\n${TEST}`],
    "in a package with code": ["node_modules/sum-kit/sum.js", 'import { other } from "./other.js";\nexport const sum = (a, b) => a + b;\n'],
    "in a package with TypeScript source": ["node_modules/more-kit/src/a.ts", 'import { b } from "./b.ts";\nexport const a = 1;\n'],
    "only named in a comment and a text": ["repo/src/a.ts", 'import { sum } from "sum-kit";\n// sum(1, 2)\nexport const a = "sum";\n'],
  };
  for (const [what, [path, text]] of Object.entries(WRONG)) {
    it(`refuses an import ${what}`, () => {
      assert.throws(() => checkImports(project({ [path]: text }), ESBUILD), (error) => error.message.includes("1 modules import") && error.message.includes(path));
    });
  }

  it("keeps an import without a name, a type marked by itself, and a value that is passed on", () => {
    const files = { "repo/src/a.ts": 'import "./b.ts";\nimport { type A, B } from "./b.ts";\nimport * as all from "./b.ts";\nexport { B as C } from "./b.ts";\nexport const a = (x: A): B => Object.assign(new B(), x);\nexport const b = { all };\n' };
    checkImports(project(files), ESBUILD);
  });

  it("refuses a module that cannot be read, and a project without any", () => {
    assert.throws(() => checkImports(project({ "repo/src/a.ts": "export const = ;\n" }), ESBUILD), /cannot read the project/);
    assert.throws(() => checkImports(join(top, "nowhere"), ESBUILD), /no module to check/);
  });
});

/** Runs the tests of a project as project_checks.sh does, and gives where the coverage is. */
function covered(home) {
  const out = join(top, "coverage");
  const done = spawnSync(process.execPath, ["--test", "test/a.test.ts"], { cwd: join(home, "repo"), env: { PATH: "/usr/bin:/bin", NODE_V8_COVERAGE: out }, encoding: "utf8" });
  assert.equal(done.status, 0, done.stdout);
  return out;
}

describe("modules", () => {
  it("passes when a function of each ran, and asks nothing of an index", () => {
    const home = project();
    assert.equal(checkModules(home, covered(home)), "a function of each of 1 package modules ran in 1 test files");
  });

  it("refuses one that is not loaded, and one of which only the top ran", () => {
    const idle = "export const idle = () => 1;\n";
    let home = project({ "node_modules/sum-kit/idle.js": idle });
    assert.throws(() => checkModules(home, covered(home)), /1 package modules have no function that any test calls:\n {2}sum-kit\/idle\.js$/);
    rmSync(join(top, "coverage"), { recursive: true });
    home = project({ "node_modules/sum-kit/idle.js": `${idle}export class Idle { static n = 1; run() {} }\nexport const list = [1, 2, 3];\n`, "node_modules/sum-kit/index.js": 'export { sum } from "./sum.js";\nexport { idle } from "./idle.js";\n' });
    assert.throws(() => checkModules(home, covered(home)), /1 package modules have no function/);
  });

  it("refuses coverage that is not of the whole suite", () => {
    const home = project();
    const out = covered(home);
    project({ "repo/test/b.test.ts": TEST });
    assert.throws(() => checkModules(home, out), /the coverage is of 1 test files, and the project has 2/);
    mkdirSync(join(top, "empty"));
    assert.throws(() => checkModules(home, join(top, "empty")), /the coverage is of 0 test files/);
  });

  it("does not take the top of a script or the static part of a class for a function", () => {
    const one = (functionName, count) => ({ functionName, ranges: [{ startOffset: 0, endOffset: 9, count }] });
    assert.deepEqual(functionsThatRan({ functions: [one("", 1), one("<static_initializer>", 1), one("a", 0), one("", 2), one("b", 1)] }).map((f) => f.functionName), ["", "b"]);
  });

  it("knows an index from a module with anything else", () => {
    for (const text of ['export * from "./a.js";\n', '/** All. */\nimport "./a.js";\nexport { a, b as c } from "./b.js";\n', ""]) assert.equal(onlyPassesOn(text), true, text);
    for (const text of ['export * from "./a.js";\nconst a = 1;\n', 'import { a } from "./a.js";\na();\n', "export const a = 1;\n", 'export { a };\n']) assert.equal(onlyPassesOn(text), false, text);
  });
});

describe("behavior", () => {
  const change = (from, to, file = "sum-kit/sum.js") => ({ kind: "sums", file, from, to });
  const check = (home, ...changes) => checkBehavior(home, mkdtempSync(join(top, "work-")), changes, ["test/a.test.ts"]);

  it("passes when a test notices every change, and leaves the project as it was", async () => {
    const home = project();
    assert.equal(await check(home, change("a + b", "a - b"), change("a + b", "a"), change("sum =", "total =")), "3 wrong results, each noticed by 1 test files");
    assert.match(checkCopies(home), /^no two of 2/);
    const done = spawnSync(process.execPath, ["--test", "test/a.test.ts"], { cwd: join(home, "repo"), env: { PATH: "/usr/bin:/bin" } });
    assert.equal(done.status, 0);
  });

  it("refuses a change that no test notices", async () => {
    await assert.rejects(check(project(), change("a + b", "a - b"), change("a + b", "b + a")), /1 wrong results are not noticed by any test:\n {2}sums: sum-kit\/sum\.js$/);
  });

  it("refuses a change that is nowhere, or in two places", async () => {
    await assert.rejects(check(project(), change("a * b", "a")), /not in sum-kit\/sum\.js exactly once/);
    await assert.rejects(check(project(), change("a", "b")), /not in sum-kit\/sum\.js exactly once/);
    await assert.rejects(check(project(), change("a", "b", "sum-kit/none.js")), /not in sum-kit\/none\.js exactly once/);
  });

  it("refuses tests that fail without any change, and tests that are not there", async () => {
    await assert.rejects(check(project({ "node_modules/sum-kit/sum.js": "export const sum = (a, b) => a * b;\n" }), change("a * b", "a")), /do not pass before anything is changed/);
    await assert.rejects(checkBehavior(project(), mkdtempSync(join(top, "work-")), [change("a + b", "a")], []), /there is no test to run/);
    await assert.rejects(checkBehavior(project(), mkdtempSync(join(top, "work-")), [], ["test/a.test.ts"]), /nothing to change/);
    await assert.rejects(checkBehavior(project(), mkdtempSync(join(top, "work-")), [change("a + b", "a")], ["test/none.test.ts"]), /do not pass before|did not run to their end/);
  });

  it("needs a test for every kind of operation", () => {
    assert.throws(() => sampleOf(project()), /no test says that something is described/);
  });
});

describe("copies", () => {
  const LIST = "/** The first. */\nexport const first = (list) => {\n  const [one] = list;\n  return one ?? \"none\";\n};\n";
  const module = (text) => project({ "node_modules/sum-kit/one.js": LIST, "node_modules/sum-kit/two.js": text });

  it("refuses a module that is there again under other names", () => {
    const COPIES = {
      "the same": LIST,
      "other names, comments and spaces": "// Other words.\nexport const head = (items) => { const [item] = items; return item ?? 'nothing'; };\n".replaceAll("'", '"'),
    };
    for (const [what, text] of Object.entries(COPIES)) assert.throws(() => checkCopies(module(text)), /1 package modules are there more than once:\n {2}sum-kit\/one\.js = sum-kit\/two\.js$/, what);
  });

  it("does not refuse a module that only looks alike", () => {
    const OTHERS = ["export const last = (list) => {\n  const [one] = list;\n  return one || \"none\";\n};\n", "export const first = (list) => {\n  const [one] = list;\n  return list ?? \"none\";\n};\n", "export const first = (list) => {\n  const [one] = list;\n  return one ?? 0;\n};\n"];
    for (const text of OTHERS) assert.match(checkCopies(module(text)), /^no two of 4 package modules/);
  });

  it("keeps which name is which, and numbers and signs", () => {
    assert.equal(alike("a(b, a)"), alike("x(y, x)"));
    assert.notEqual(alike("a(b, a)"), alike("x(y, y)"));
    assert.notEqual(alike("a + 1"), alike("a + 2"));
    assert.notEqual(alike("a.b"), alike("a?.b"));
    assert.notEqual(alike("a; // one\nb;"), alike("a; // one\nb();"));
    assert.equal(alike("this.#a = `x ${b}`;"), alike("this.#c = `y ${d}`; // z"));
  });
});

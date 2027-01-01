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
import { pathToFileURL } from "node:url";
import { alike, checkBehavior, checkCopies, checkImports, checkModules, functionsThatRan, onlyPassesOn, SAID, sampleOf } from "./project_checks.mjs";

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

  /** Coverage of made-up processes, each given as the files of the project that it loaded. */
  function processes(home, ...each) {
    const out = mkdtempSync(join(top, "made-up-"));
    const functions = [{ functionName: "", ranges: [{ startOffset: 0, endOffset: 99, count: 1 }] }, { functionName: "sum", ranges: [{ startOffset: 0, endOffset: 9, count: 1 }] }];
    each.forEach((paths, n) => writeFileSync(join(out, `coverage-${n}.json`), JSON.stringify({ result: paths.map((path) => ({ url: pathToFileURL(join(home, path)).href, functions })) })));
    return out;
  }
  const [A, B, SUM] = ["repo/test/a.test.ts", "repo/test/deep/b.test.ts", "node_modules/sum-kit/sum.js"];

  it("needs one process for each test file, and no other test file", () => {
    const home = project({ [B]: TEST });
    assert.match(checkModules(home, processes(home, [A, SUM], [B], [])), /in 2 test files$/);
    const WRONG = [
      [[[A, SUM], [A, SUM]], /two processes ran a\.test\.ts/],
      [[[A, SUM], [A, SUM], [B]], /two processes ran a\.test\.ts/],
      [[[A, SUM]], /of 1 test files, and the project has 2/],
      [[[A, B, SUM]], /one process ran more than one test file/],
      [[[A, A, SUM], [B]], /one process ran more than one test file/],
      [[[A, SUM], [B], ["repo/test/c.test.ts"]], /a test file that the project does not have/],
      [[[A, SUM], ["elsewhere/test/deep/b.test.ts"]], /a test file that the project does not have/],
      [[[A, SUM], ["node_modules/sum-kit/b.test.js"]], /a test file that the project does not have/],
    ];
    for (const [each, message] of WRONG) assert.throws(() => checkModules(home, processes(home, ...each)), message);
  });

  it("does not count what ran in a process without a test file", () => {
    const home = project();
    assert.throws(() => checkModules(home, processes(home, [A], [SUM])), /1 package modules have no function that any test calls:\n {2}sum-kit\/sum\.js$/);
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

  it("passes when a case notices every change, and leaves the project as it was", async () => {
    const home = project();
    assert.equal(await check(home, change("a + b", "a - b"), change("a + b", "a"), change("a + b", "a.b.c")), "3 wrong results, each noticed by one or more of the 1 cases in a sample of 1 test files");
    assert.match(checkCopies(home), /^no two of 2/);
    const done = spawnSync(process.execPath, ["--test", "test/a.test.ts"], { cwd: join(home, "repo"), env: { PATH: "/usr/bin:/bin" } });
    assert.equal(done.status, 0);
  });

  it("refuses a change that no test notices", async () => {
    await assert.rejects(check(project(), change("a + b", "a - b"), change("a + b", "b + a")), /1 wrong results are not noticed by any test:\n {2}sums: sum-kit\/sum\.js$/);
  });

  // The tests of a project whose module decides how they are run.
  const by = (body) => ({ "repo/test/a.test.ts": `import assert from "node:assert/strict";\nimport { after, describe, it } from "node:test";\nimport { sum } from "sum-kit";\n${body}` });
  const NOTICES = 'it("adds", () => assert.equal(sum(1, 2), 3));\n';

  it("does not take for a noticed result what keeps the tests from running as before", async () => {
    const BROKEN = {
      "an export that is gone": [{}, "sum =", "total =", /breaks the tests themselves: test\/a\.test\.ts did not load/],
      "a module that cannot be read": [{}, "a + b", "a +", /did not load/],
      "a module that throws when it is loaded": [{}, "export const sum = (a, b) => a + b;", "throw new Error();", /did not load/],
      "a process that ends in a case": [{}, "a + b", "process.exit(1)", /breaks the tests themselves/],
      "a process that ends in a case as if all were well": [{}, "a + b", "process.exit(0)", /breaks the tests themselves|other cases/],
      "an error after the last case": [{}, "a + b", "(setImmediate(() => { throw new Error(); }), a + b)", /breaks the tests themselves/],
      "a status of its own": [{}, "a + b", "((process.exitCode = 3), a + b)", /breaks the tests themselves/],
      "other cases": [by(`${NOTICES}for (let i = 0; i < sum(1, 1); i++) it(\`has \${i}\`, () => {});\n`), "a + b", "a - b", /the tests have other cases/],
      "a case with another name": [by(`${NOTICES}it(\`has \${sum(1, 1)}\`, () => {});\n`), "a + b", "a - b", /the tests have other cases/],
      "a case that is left out": [by(`${NOTICES}it("is there", { skip: sum(1, 1) !== 2 }, () => {});\n`), "a + b", "a - b", /is there: left out/],
      "a case that is still to do": [by(`${NOTICES}it("is there", { todo: sum(1, 1) !== 2 }, () => {});\n`), "a + b", "a - b", /is there: left out/],
      "a hook that fails": [by('describe("all", () => { after(() => assert.equal(sum(1, 2), 3)); it("is there", () => {}); });\n'), "a + b", "a - b", /all: hookFailed/],
      "a group that fails by itself": [by('it("is there", () => {});\ndescribe("all", () => { it("too", () => {}); assert.equal(sum(1, 2), 3); });\n'), "a + b", "a - b", /breaks the tests themselves|other cases/],
      "a case that is cancelled": [by('it("adds", { signal: sum(1, 2) === 3 ? undefined : AbortSignal.abort() }, () => {});\n'), "a + b", "a - b", /breaks the tests themselves/],
      "a case that takes too long": [by('it("adds", { timeout: 200 }, () => sum(1, 2) === 3 ? undefined : new Promise((done) => setTimeout(done, 2000)));\n'), "a + b", "a - b", /adds: testTimeoutFailure/],
    };
    // Some at a time: each starts several processes.
    const each = Object.entries(BROKEN).entries();
    const worker = async () => {
      for (const [n, [what, [files, from, to, message]]] of each) {
        const home = join(top, `project-${n}`);
        for (const [path, text] of Object.entries({ ...SOUND, ...files })) {
          mkdirSync(dirname(join(home, path)), { recursive: true });
          writeFileSync(join(home, path), text);
        }
        await assert.rejects(check(home, change(from, to)), message, what);
      }
    };
    await Promise.all([worker(), worker(), worker()]);
  });

  it("refuses tests that leave a case out, or have none, before anything is changed", async () => {
    for (const body of [`${NOTICES}it.skip("is there", () => {});\n`, `${NOTICES}it.todo("is there");\n`, "sum(1, 2);\n", 'describe("all", () => {});\nsum(1, 2);\n']) {
      await assert.rejects(check(project(by(body)), change("a + b", "a - b")), /do not pass before anything is changed/, body);
    }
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

  it("needs a test about links that are named and cannot be opened", () => {
    const saying = (...words) => words.map((one) => `  it("${one} it", () => {});\n`).join("");
    const all = { "repo/test/b.test.ts": saying(...SAID, "keeps what") };
    assert.throws(() => sampleOf(project(all)), /no test is about links that are only named/);
    assert.deepEqual(sampleOf(project({ ...all, "repo/test/c.test.ts": saying("is printed", "keeps what") })), ["test/b.test.ts", "test/c.test.ts"]);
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

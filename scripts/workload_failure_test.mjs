// Tests what scripts/typescript.sh says about a failed workload, with made-up results and a program that
// stands in for Redline. No workload runs.
//
// usage: node --test workload_failure_test.mjs   (needs `make tools`)
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { fileURLToPath } from "node:url";
import { describeFailure, REASONS, STEPS } from "./workload_failure.mjs";

const here = (path) => fileURLToPath(new URL(path, import.meta.url));
const SECRET = "/private/secret 987654321";
const result = (failure) => JSON.stringify({ host: SECRET, iterations: [{ failure: null, total_ns: 987654321 }, { steps: [{ step: "build", duration_ns: 987654321 }], failure }] }, null, 2);

it("knows exactly the steps and reasons that Redline has", () => {
  const steps = readFileSync(here("../src/typescript.blood"), "utf8").match(/pub const STEPS:[\s\S]*?\n\]/)[0];
  assert.deepEqual(STEPS, [...[...steps.matchAll(/id: "([^"]+)"/g)].map((one) => one[1]), "cleanup"]);
  const codes = readFileSync(here("../src/exec.blood"), "utf8").match(/pub fn Reason\.code[\s\S]*?\n\}/)[0];
  assert.deepEqual(REASONS, [...codes.matchAll(/=> "([^"]+)"/g)].map((one) => one[1]));
});

it("gives the step and the reason, and nothing else of the result", () => {
  for (const step of STEPS) for (const reason of REASONS) assert.equal(describeFailure(result({ step, reason, category: "test", detail: SECRET })), `step ${step}, reason ${reason}`);
});

it("does not repeat what it does not know", () => {
  for (const other of [SECRET, "timed_out\n/private/secret", "", null, 987654321, ["timed_out"], { toString: "timed_out" }, undefined]) {
    assert.equal(describeFailure(result({ step: other, reason: other })), "step unknown, reason unknown");
    assert.equal(describeFailure(result({ step: "build", reason: other })), "step build, reason unknown");
  }
  for (const text of ["", SECRET, "null", "{}", '{"iterations": 1}', '{"iterations": [null]}', result(null), result({ step: "build" }).slice(0, -9)]) assert.equal(describeFailure(text), "the result names no failure");
});

it("is what the check prints when the workload fails, and the check fails", () => {
  const top = mkdtempSync(join(tmpdir(), "redline-failure-"));
  try {
    const redline = join(top, "redline");
    for (const [text, said] of [[result({ step: "test-related", reason: "timed_out", detail: SECRET }), "step test-related, reason timed_out"], [SECRET, "the result names no failure"]]) {
      writeFileSync(join(top, "result"), text);
      writeFileSync(redline, `#!/bin/sh\ncat '${top}/result'\nexit 1\n`, { mode: 0o755 });
      const done = spawnSync("/bin/sh", [here("typescript.sh"), redline, redline], { env: { PATH: "/usr/bin:/bin", HOME: top, TMPDIR: top }, encoding: "utf8" });
      assert.deepEqual([done.status, done.stdout, done.stderr], [1, "", `FAIL typescript: the workload failed: ${said}\n`]);
    }
  } finally {
    rmSync(top, { recursive: true, force: true });
  }
});

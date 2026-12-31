// A reporter for Node.js's own test runner, for loaded_scripts.py. It gives what outcomes-reporter.mjs gives
// for Vitest: names and outcomes only, and no time. Besides, what each file's own process counted: a file in
// which no case ran is reported as one test that passed, just like a case that has the file's path as its name.
import { relative } from "node:path";

export default async function* (events) {
  const files = new Map(), names = new Map(), unhandled = [], summaries = [];
  let last;
  for await (const { type, data } of events) {
    if (type === "test:summary" && data.file === undefined) last = data;
    if (type === "test:summary" && data.file !== undefined) summaries.push({ path: relative(process.cwd(), data.file), success: data.success, counts: data.counts });
    if (!["test:start", "test:pass", "test:fail"].includes(type)) continue;
    const path = relative(process.cwd(), data.file ?? "");
    if (!files.has(path)) {
      files.set(path, { path, state: "", errors: [], tests: [] });
      names.set(path, []);
    }
    const file = files.get(path), above = names.get(path);
    // Every test starts after the one around it. Its result comes after those of the tests inside it.
    if (type === "test:start") {
      above.splice(data.nesting, Infinity, data.name);
      continue;
    }
    const name = [...above.slice(0, data.nesting), data.name].join(" > ");
    const errors = type === "test:fail" ? [String(data.details?.error?.message ?? "failed")] : [];
    if (data.details?.type === "suite") {
      file.errors.push(...errors.map((e) => `${name}: ${e}`));
      continue;
    }
    // Node.js reports a file as a test of that name when it has none, or when it did not end well.
    if (data.nesting === 0 && data.name === path) file.errors.push(...(errors.length ? errors : ["it has no test"]));
    file.tests.push({ name, state: errors.length ? "failed" : data.skip !== undefined ? "skipped" : data.todo !== undefined ? "todo" : "passed", errors });
  }
  const tests = [...files.values()].flatMap((f) => f.tests), count = (state) => tests.filter((t) => t.state === state).length;
  for (const file of files.values()) {
    const has = (state) => file.tests.some((t) => t.state === state);
    file.state = file.errors.length || has("failed") ? "failed" : has("passed") ? "passed" : "skipped";
  }
  const c = last?.counts;
  if (!c || c.tests !== tests.length || c.passed !== count("passed") || c.skipped !== count("skipped") || c.todo !== count("todo") || c.failed + c.cancelled !== count("failed")) unhandled.push("Node.js counts other tests than it reports");
  yield JSON.stringify({ reason: last?.success ? "passed" : "failed", unhandled_errors: unhandled, summaries, files: [...files.values()] });
}

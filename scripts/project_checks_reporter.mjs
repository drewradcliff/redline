// A reporter for Node.js's own test runner, for project_checks.mjs. It gives every case with its outcome, and
// apart from them whatever else went wrong. Node.js reports a file that cannot be loaded, or that does not end
// well, as one more failed test with the file's path as its name. That is no case.
import { relative } from "node:path";

export default async function* (events) {
  const cases = [], problems = [], files = [], names = new Map();
  let last;
  for await (const { type, data } of events) {
    const path = data?.file === undefined ? undefined : relative(process.cwd(), data.file);
    if (type === "test:summary") {
      if (path === undefined) last = data;
      else files.push({ path, counts: data.counts });
    }
    if (!["test:start", "test:pass", "test:fail"].includes(type)) continue;
    if (!names.has(path)) names.set(path, []);
    const above = names.get(path);
    // Every test starts after the one around it. Its result comes after those of the tests inside it.
    if (type === "test:start") {
      above.splice(data.nesting, Infinity, data.name);
      continue;
    }
    const name = [path, ...above.slice(0, data.nesting), data.name].join(" > ");
    const why = type === "test:fail" ? (data.details?.error?.failureType ?? "unknown") : null;
    if (path === undefined || (data.nesting === 0 && data.name === path)) {
      problems.push(`${path} did not load, has no case or did not end well`);
      continue;
    }
    // A group or a case fails with those inside it. Only a case's own code can notice something.
    if (why !== null && why !== "testCodeFailure" && why !== "subtestsFailed") problems.push(`${name}: ${why}`);
    if (data.details?.type === "suite") {
      if (why === "testCodeFailure") problems.push(`${name}: the group itself failed`);
      if (data.skip !== undefined || data.todo !== undefined) problems.push(`${name}: left out`);
      continue;
    }
    if (data.skip !== undefined || data.todo !== undefined) problems.push(`${name}: left out`);
    cases.push({ name, failed: why === "testCodeFailure" });
  }
  const counts = last?.counts;
  if (!counts || counts.cancelled !== 0 || counts.skipped !== 0 || counts.todo !== 0) problems.push("a case was cancelled or left out, or the run has no end");
  yield JSON.stringify({ files, cases, problems });
}

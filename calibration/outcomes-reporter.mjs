// A Vitest reporter for held_out.py. Vitest's own reporters all include durations. This one passes on
// names and outcomes only, so that no time of the held-out project is written or shown anywhere.
import { writeFileSync } from "node:fs";

export default class {
  onTestRunEnd(modules, unhandledErrors, reason) {
    const said = (errors) => errors.map((e) => e.message ?? String(e));
    const report = { reason, unhandled_errors: said(unhandledErrors), files: [] };
    for (const file of modules) {
      const tests = [...file.children.allTests()].map((t) => {
        const { state, errors } = t.result();
        return { name: t.fullName, state: t.options.mode === "todo" ? "todo" : state, errors: said(errors ?? []) };
      });
      const suites = [...file.children.allSuites()].flatMap((s) => said(s.errors()));
      report.files.push({ path: file.relativeModuleId, state: file.state(), errors: [...said(file.errors()), ...suites], tests });
    }
    writeFileSync(process.env.REDLINE_OUTCOMES, JSON.stringify(report));
  }
}

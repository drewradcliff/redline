// Says in which step a failed TypeScript workload ended, and why, from Redline's JSON result. Only the
// step IDs and reason codes below are ever printed: logs are public, and anything else in a result, its
// times and texts included, stays there. scripts/typescript.sh uses it. It decides nothing.
//
// usage: node workload_failure.mjs RESULT
import { readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

/** STEPS of src/typescript.blood, and `cleanup`, which is not a step. */
export const STEPS = ["create-worktree", "find-code", "change-type", "typecheck-broken", "fix-type", "typecheck-fixed", "test-one-broken", "fix-logic", "test-one-fixed", "test-related", "build", "review-diff", "remove-worktree", "cleanup"];
/** Reason.code of src/exec.blood. */
export const REASONS = ["spawn_failed", "timed_out", "nonzero_exit", "unexpected_exit", "incorrect_result", "io_error"];

export function describeFailure(text) {
  let failure;
  try {
    failure = JSON.parse(text).iterations.find((one) => one.failure)?.failure;
  } catch {
    failure = undefined;
  }
  if (!failure) return "the result names no failure";
  const step = STEPS.includes(failure.step) ? failure.step : "unknown";
  const reason = REASONS.includes(failure.reason) ? failure.reason : "unknown";
  return `step ${step}, reason ${reason}`;
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  let text = "";
  try {
    text = readFileSync(process.argv[2], "utf8");
  } catch {}
  console.log(describeFailure(text));
}

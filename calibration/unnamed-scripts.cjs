// Node.js loads this first in every process and worker whose scripts loaded_scripts.py counts. V8's coverage
// tells only the length of a script that a program made from text. This writes down the text itself, by the
// number that the coverage gives the script, and nothing about any other script.
"use strict";
const { appendFileSync } = require("node:fs");
const { Session } = require("node:inspector");
const { threadId } = require("node:worker_threads");

// Kept from before a test can replace it.
const { stringify } = JSON;
const file = `${process.env.REDLINE_UNNAMED}/unnamed-${process.pid}-${threadId}.jsonl`;
// The process that only starts the others has neither an inspector nor coverage. Anywhere else a missing
// inspector is an error.
if (!process.execArgv.includes("--test")) {
  const session = new Session();
  session.connect();
  session.on("Debugger.scriptParsed", ({ params: { scriptId, url } }) => {
    if (url === "") {
      session.post("Debugger.getScriptSource", { scriptId }, (error, said) => appendFileSync(file, stringify([scriptId, error ? null : said.scriptSource]) + "\n"));
    }
  });
  session.post("Debugger.enable");
  // Otherwise a `debugger` statement would stop the thread for good.
  session.post("Debugger.setSkipAllPauses", { skip: true });
}

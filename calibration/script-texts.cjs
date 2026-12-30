// Node.js loads this first in every process and worker whose scripts loaded_scripts.py counts. V8's coverage
// tells only the length of a script. This writes down the text itself, as V8 compiled it, by the number that
// the coverage gives the script. A text that several of them compile is written once, under its digest.
"use strict";
const { Buffer } = require("node:buffer");
const { createHash } = require("node:crypto");
const { writeFileSync } = require("node:fs");
const { Session } = require("node:inspector");
const { threadId } = require("node:worker_threads");

// Kept from before a test can replace it.
const { stringify } = JSON;
const place = process.env.REDLINE_TEXTS;
const file = `${place}/scripts-${process.pid}-${threadId}.jsonl`;

// In UTF-16, as V8 counts it. UTF-8 cannot hold every text: half of a surrogate pair would change.
const keep = (text) => {
  const data = Buffer.from(text, "utf16le");
  const sha256 = createHash("sha256").update(data).digest("hex");
  try {
    writeFileSync(`${place}/${sha256}.txt`, data, { flag: "wx" });
  } catch (error) {
    if (error.code !== "EEXIST") throw error;
  }
  return sha256;
};

// The process that only starts the others has neither an inspector nor coverage. Anywhere else a missing
// inspector is an error.
if (!process.execArgv.includes("--test")) {
  const session = new Session();
  session.connect();
  session.on("Debugger.scriptParsed", ({ params: { scriptId, url, isModule, scriptLanguage } }) => {
    // WebAssembly has no text, and V8's coverage does not list it.
    if (url.startsWith("node:") || scriptLanguage === "WebAssembly") return;
    session.post("Debugger.getScriptSource", { scriptId }, (error, said) => writeFileSync(file, stringify([scriptId, url, isModule === true, error ? null : keep(said.scriptSource)]) + "\n", { flag: "a" }));
  });
  session.post("Debugger.enable");
  // Otherwise a `debugger` statement would stop the thread for good.
  session.post("Debugger.setSkipAllPauses", { skip: true });
}

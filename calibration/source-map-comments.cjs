// Finds the source map comments at the end of scripts, for loaded_scripts.py, which does not count them.
//
// usage: node --experimental-vm-modules source-map-comments.cjs PLACE ASKED ANSWER
//
// ASKED has [[digest, whether it is a module], ...]. PLACE holds the texts that script-texts.cjs wrote. ANSWER
// gets one list of [start, end] for each, in UTF-16 units. No script is run: each is at most compiled.
//
// What counts as one is ECMA-426's definition. At the end means that only whitespace and comments follow, or
// besides those the two braces with which Vitest closes a module that it put into a function. Only the comment
// itself is reported: not the end of its line, and no other comment, such as sourceURL or vitestCache.
"use strict";
const { readFileSync, writeFileSync } = require("node:fs");
const vm = require("node:vm");

const MARK = /\/[/*][#@]\s*sourceMappingURL=/g;
const SOURCE_MAP = /^[#@]\s*sourceMappingURL=\S*?\s*$/;
const TRIVIA = /\s+|\/\/[^\n\r\u2028\u2029]*|\/\*[^]*?\*\//y;
const WRAPPED = /^'use strict';async \([\w$,]*\)=>\{\{/;

function compiles(text, isModule) {
  try {
    if (isModule) new vm.SourceTextModule(text);
    else vm.compileFunction(text, ["exports", "require", "module", "__filename", "__dirname"]);
    return true;
  } catch (error) {
    if (error.name !== "SyntaxError") throw error;
    return false;
  }
}

// The comments from AT to END, or null if there is anything else than comments and whitespace.
function comments(text, at, end) {
  const found = [];
  while (at < end) {
    TRIVIA.lastIndex = at;
    const said = TRIVIA.exec(text);
    if (said === null) return null;
    const next = at + said[0].length;
    if (said[0].startsWith("//")) found.push([at, next, said[0].slice(2)]);
    if (said[0].startsWith("/*")) found.push([at, next, said[0].slice(2, -2)]);
    at = next;
  }
  return at === end ? found : null;
}

function atTheEnd(text, isModule) {
  const end = WRAPPED.test(text) && text.endsWith("\n}}") ? text.length - 2 : text.length;
  // V8 decides whether two characters begin a comment. A control character is an error in code, but allowed
  // in a string, a template, a regular expression and another comment.
  const matters = (at) => !compiles(text.slice(0, at) + "\x01\x01" + text.slice(at + 2), isModule);
  // In `//*` and `///` the comment begins one character earlier, and is another one. A space after that
  // first character would leave a division without its second number, or an open regular expression. But
  // a `/` that ends a comment or a regular expression is a whole token, and a space after it changes nothing.
  const apart = (at) => text[at - 1] !== "/" || compiles(text.slice(0, at) + " " + text.slice(at), isModule);
  for (const { index: at } of text.matchAll(MARK)) {
    const found = comments(text, at, end);
    if (found === null) continue;
    if (!compiles(text, isModule)) throw new Error("a script cannot be compiled again");
    if (!matters(at) || !apart(at)) continue;
    return found.filter(([, , body]) => SOURCE_MAP.test(body)).map(([from, to]) => [from, to]);
  }
  return [];
}

const [place, asked, answer] = process.argv.slice(2);
const found = JSON.parse(readFileSync(asked, "utf8")).map(([sha256, isModule]) => atTheEnd(readFileSync(`${place}/${sha256}.txt`, "utf16le"), isModule));
writeFileSync(answer, JSON.stringify(found));

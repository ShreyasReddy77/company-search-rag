// Lets `node --test` read .tsx and .json, and imports without an ending, as Next.js does.
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const compilerOptions = {
  module: ts.ModuleKind.ESNext,
  target: ts.ScriptTarget.ES2022,
  jsx: ts.JsxEmit.ReactJSX,
};

registerHooks({
  resolve(name, context, next) {
    if (!/^\.\.?\//.test(name) || /\.\w+$/.test(name)) return next(name, context);
    try {
      return next(`${name}.ts`, context);
    } catch {
      return next(`${name}.tsx`, context);
    }
  },
  load(url, context, next) {
    if (url.endsWith(".json")) {
      const source = `export default ${readFileSync(fileURLToPath(url), "utf8")}`;
      return { format: "module", shortCircuit: true, source };
    }
    if (!/\.tsx?(\?|$)/.test(url)) return next(url, context);
    const source = readFileSync(fileURLToPath(url), "utf8");
    return { format: "module", shortCircuit: true, source: ts.transpileModule(source, { compilerOptions }).outputText };
  },
});

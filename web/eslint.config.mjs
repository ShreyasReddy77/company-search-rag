import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

// What a model or a document wrote must never become HTML.
const answersArePlainText = { rules: { "react/no-danger": "error" } };

export default defineConfig([...nextVitals, ...nextTypescript, answersArePlainText, globalIgnores([".next/**", "next-env.d.ts"])]);

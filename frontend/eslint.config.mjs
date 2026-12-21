// Frontend lint (BR-3). `pnpm lint`, `make lint` and CI run it; the edit hook
// (.claude/hooks/frontend_rules.py) applies the import rule and file length on each edit.
//
// The limits below are pinned by tests/test_frontend_lint_contract.py: changing one is Tier 1.
// Exemptions may only shrink (same test):
// - complexity, max-depth, max-lines-per-function: one
//   `// eslint-disable-next-line <rule> -- #<issue>` above each function that was over the limit
//   when the rule came in. An unused directive is an error, so a stale exemption shows up.
// - api-import: the files in lint-exemptions.json, which imported the API client or called fetch
//   when the rule came in.
import { readFileSync } from "node:fs";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";

const exemptions = JSON.parse(
  readFileSync(new URL("./lint-exemptions.json", import.meta.url), "utf8"),
);

const API_MESSAGE =
  "Components don't call the API: go through a hook in hooks/ (TanStack Query) and the BFF.";

export default tseslint.config(
  {
    ignores: [".next/**", "node_modules/**", ".pnpm-store/**", "e2e-output/**", "next-env.d.ts"],
  },
  {
    linterOptions: { reportUnusedDisableDirectives: "error" },
  },
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { parser: tseslint.parser },
    plugins: { "react-hooks": reactHooks },
    rules: {
      complexity: ["error", 10],
      "max-depth": ["error", 4],
      "max-lines-per-function": [
        "error",
        { max: 150, skipBlankLines: true, skipComments: true },
      ],
      "react-hooks/exhaustive-deps": "error",
    },
  },
  {
    files: ["components/**/*.{ts,tsx}", "app/**/*.{ts,tsx}"],
    ignores: ["app/api/**", ...exemptions["api-import"]],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: ["@/lib/api-client", "**/lib/api-client", "@/app/api/*", "**/app/api/**"],
              message: API_MESSAGE,
            },
          ],
        },
      ],
      "no-restricted-globals": ["error", { name: "fetch", message: API_MESSAGE }],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "fetch", message: API_MESSAGE },
        { object: "globalThis", property: "fetch", message: API_MESSAGE },
      ],
    },
  },
  // PLANTED (BR-3a CI gate, #129): violations on purpose. Never merge: reverted after CI.
  { files: ["lib/_planted_directive.ts"], rules: { complexity: ["error", 50] } },
);

// ESLint do chat web (src/nexus_ai/web): JavaScript puro, sem build, rodando no navegador.
import js from "@eslint/js";
import globals from "globals";

export default [
  {
    ignores: [".venv/**", "data/**", "node_modules/**"],
  },
  js.configs.recommended,
  {
    files: ["src/nexus_ai/web/**/*.js"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      globals: globals.browser,
    },
    rules: {
      // `x == null` cobre null e undefined de propósito.
      eqeqeq: ["error", "always", { null: "ignore" }],
      "no-var": "error",
      "prefer-const": "error",
    },
  },
  {
    files: ["eslint.config.js"],
    languageOptions: { globals: globals.node },
  },
];

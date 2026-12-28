// Mistakes in React and accessibility. TypeScript's own check is `npm run typecheck`:
// typescript-eslint, and with it eslint-config-next's ready-made sets, cannot load
// beside TypeScript 7 yet, so the plugins are named here and the files are read by
// the parser that comes with Next.
import { createRequire } from "node:module";
import nextPlugin from "@next/eslint-plugin-next";
import a11y from "eslint-plugin-jsx-a11y";
import hooks from "eslint-plugin-react-hooks";

const parser = createRequire(import.meta.url)("next/dist/compiled/babel/eslint-parser");

const config = [
  { ignores: [".next*/**", "node_modules/**", "public/**", "test-output/**", "next-env.d.ts"] },
  {
    files: ["app/**/*.{ts,tsx}", "components/**/*.{ts,tsx}", "lib/**/*.{ts,tsx}"],
    languageOptions: {
      parser,
      parserOptions: { requireConfigFile: false, sourceType: "module", babelOptions: { presets: ["next/babel"], caller: { supportsTopLevelAwait: true } } },
    },
    plugins: { "@next/next": nextPlugin, "jsx-a11y": a11y, "react-hooks": hooks },
    rules: {
      ...nextPlugin.configs["core-web-vitals"].rules,
      ...a11y.flatConfigs.recommended.rules,
      // Pictures come from the API behind the sign-in, already in two sizes, so next/image has nothing to add.
      "@next/next/no-img-element": "off",
      // "The photo you took" says what it is.
      "jsx-a11y/img-redundant-alt": "off",
      "jsx-a11y/label-has-associated-control": ["error", { depth: 4 }],
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
      "no-debugger": "error", "no-dupe-keys": "error", "no-unreachable": "error", "no-self-compare": "error",
      "no-unsafe-finally": "error", "no-constant-binary-expression": "error", "no-loss-of-precision": "error", "eqeqeq": ["error", "always", { null: "ignore" }],
    },
  },
];

export default config;

// Shared ESLint config for Node/NestJS packages (service-kit and target services).
import js from "@eslint/js";
import globals from "globals";
import tseslint from "typescript-eslint";

export function nodeConfig(tsconfigRootDir) {
  return tseslint.config(
    { ignores: ["dist", "coverage", "eslint.config.js"] },
    {
      files: ["**/*.ts"],
      extends: [js.configs.recommended, ...tseslint.configs.strictTypeChecked],
      languageOptions: {
        globals: globals.node,
        parserOptions: { projectService: true, tsconfigRootDir },
      },
      rules: {
        // Nest injects by class type, so "type-only" imports of injectables would break DI.
        "@typescript-eslint/consistent-type-imports": "off",
        "@typescript-eslint/no-extraneous-class": "off",
        "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
        // Nest option types are declared as classes but are plain objects at runtime.
        "@typescript-eslint/no-unsafe-class-instance-assignment": "off",
      },
    },
    {
      // supertest response bodies are untyped; asserting on them is the point of the tests.
      files: ["test/**/*.ts"],
      rules: {
        "@typescript-eslint/no-unsafe-member-access": "off",
        "@typescript-eslint/no-unsafe-assignment": "off",
        "@typescript-eslint/no-unsafe-argument": "off",
      },
    },
  );
}

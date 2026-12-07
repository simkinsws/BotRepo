/* Test helper for the keyboard-mapping tests (not a test file itself). The module's sources use extensionless
   relative imports (the Vite / TypeScript convention); Node's own TypeScript support needs the ".ts" ending. This
   in-process resolve hook adds it for relative imports made from .ts files. It only affects the test process that
   imports it (node --test runs each test file in its own process). Import it first, then load the module with
   `await import(...)`. */
import { registerHooks } from "node:module";

registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith(".") && !/\.[cm]?[jt]sx?$/.test(specifier) && context.parentURL?.endsWith(".ts")) {
      return next(`${specifier}.ts`, context);
    }
    return next(specifier, context);
  },
});

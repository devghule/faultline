import swc from "unplugin-swc";
import { defineConfig } from "vitest/config";

// SWC compiles Nest's decorators with emitDecoratorMetadata, which esbuild cannot.
export default defineConfig({
  plugins: [swc.vite({ module: { type: "es6" } })],
  test: { environment: "node", env: { OTEL_SDK_DISABLED: "true", LOG_LEVEL: "silent" } },
});

/**
 * Preload entry: `node --import @faultline/service-kit/otel dist/main.js`
 *
 * Registers the OpenTelemetry ESM loader hook, then starts the SDK, before any
 * application module (express, pg, ioredis, pino, ...) is loaded, so those get patched.
 */
import { register } from "node:module";

import { startTelemetry } from "./sdk.js";

if (process.env.OTEL_SDK_DISABLED !== "true") {
  register("@opentelemetry/instrumentation/hook.mjs", import.meta.url);
  startTelemetry();
}

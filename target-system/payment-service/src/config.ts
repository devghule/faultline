import { baseEnvSchema, parseEnv } from "@faultline/service-kit";
import { z } from "zod";

const schema = baseEnvSchema.extend({
  PORT: z.coerce.number().int().positive().default(8082),
  SERVICE_NAME: z.string().default("payment-service"),
  DATABASE_URL: z.url(),
  DB_POOL_MAX: z.coerce.number().int().positive().default(10),
  GATEWAY_URL: z.url(),
  /** Per-attempt timeout for the gateway call. */
  GATEWAY_TIMEOUT_MS: z.coerce.number().int().positive().default(2000),
  /** Extra attempts; safe because the gateway is idempotent per payment id. */
  GATEWAY_RETRIES: z.coerce.number().int().nonnegative().default(1),
});

export type Config = z.infer<typeof schema>;
export const CONFIG = Symbol("CONFIG");
export const loadConfig = (env: NodeJS.ProcessEnv = process.env): Config => parseEnv(schema, env);

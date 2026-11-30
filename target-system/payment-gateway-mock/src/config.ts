import { baseEnvSchema, parseEnv } from "@faultline/service-kit";
import { z } from "zod";

const schema = baseEnvSchema.extend({
  PORT: z.coerce.number().int().positive().default(8085),
  SERVICE_NAME: z.string().default("payment-gateway-mock"),
  /** Typical processing time of the "vendor", plus up to this much random jitter. */
  GATEWAY_LATENCY_MS: z.coerce.number().int().nonnegative().default(80),
  GATEWAY_JITTER_MS: z.coerce.number().int().nonnegative().default(40),
  /** Share of charges declined (card refused): normal business outcome, not an error. */
  GATEWAY_DECLINE_RATE: z.coerce.number().min(0).max(1).default(0.03),
});

export type Config = z.infer<typeof schema>;
export const CONFIG = Symbol("CONFIG");
export const loadConfig = (env: NodeJS.ProcessEnv = process.env): Config => parseEnv(schema, env);

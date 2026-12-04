import { baseEnvSchema, parseEnv } from "@faultline/service-kit";
import { z } from "zod";

const schema = baseEnvSchema.extend({
  PORT: z.coerce.number().int().positive().default(8083),
  SERVICE_NAME: z.string().default("inventory-service"),
  DATABASE_URL: z.url(),
  DB_POOL_MAX: z.coerce.number().int().positive().default(10),
  REDIS_URL: z.url(),
  CACHE_TTL_SECONDS: z.coerce.number().int().positive().default(30),
  RESTOCK_INTERVAL_SECONDS: z.coerce.number().int().nonnegative().default(60),
  RESTOCK_THRESHOLD: z.coerce.number().int().nonnegative().default(1000),
  RESTOCK_TARGET: z.coerce.number().int().positive().default(10000),
});

export type Config = z.infer<typeof schema>;
export const CONFIG = Symbol("CONFIG");
export const loadConfig = (env: NodeJS.ProcessEnv = process.env): Config => parseEnv(schema, env);

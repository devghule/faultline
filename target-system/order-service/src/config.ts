import { baseEnvSchema, parseEnv } from "@faultline/service-kit";
import { z } from "zod";

const schema = baseEnvSchema.extend({
  PORT: z.coerce.number().int().positive().default(8081),
  SERVICE_NAME: z.string().default("order-service"),
  DATABASE_URL: z.url(),
  DB_POOL_MAX: z.coerce.number().int().positive().default(10),
  INVENTORY_URL: z.url(),
  PAYMENT_URL: z.url(),
  RABBITMQ_URL: z.string().startsWith("amqp"),
  INVENTORY_TIMEOUT_MS: z.coerce.number().int().positive().default(1500),
  /** Above payment-service's own worst case (2 gateway attempts x 2 s + backoff). */
  PAYMENT_TIMEOUT_MS: z.coerce.number().int().positive().default(5000),
  OUTBOX_POLL_MS: z.coerce.number().int().positive().default(500),
  OUTBOX_BATCH: z.coerce.number().int().positive().default(50),
});

export type Config = z.infer<typeof schema>;
export const CONFIG = Symbol("CONFIG");
export const loadConfig = (env: NodeJS.ProcessEnv = process.env): Config => parseEnv(schema, env);

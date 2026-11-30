import { z } from "zod";

/** Parses process.env with a Zod schema and fails fast with a readable message. */
export function parseEnv<S extends z.ZodType>(
  schema: S,
  env: NodeJS.ProcessEnv = process.env,
): z.infer<S> {
  const result = schema.safeParse(env);
  if (!result.success) {
    const details = result.error.issues
      .map((i) => `  ${i.path.join(".")}: ${i.message}`)
      .join("\n");
    throw new Error(`Invalid environment configuration:\n${details}`);
  }
  return result.data;
}

/** Variables every target service has. */
export const baseEnvSchema = z.object({
  PORT: z.coerce.number().int().positive(),
  SERVICE_NAME: z.string().min(1),
  SERVICE_VERSION: z.string().default("0.0.0"),
  LOG_LEVEL: z.enum(["trace", "debug", "info", "warn", "error", "silent"]).default("info"),
});

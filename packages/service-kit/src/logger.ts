import type { LoggerService } from "@nestjs/common";
import { pino, type Logger } from "pino";

/**
 * JSON logger. The OTel pino instrumentation adds trace_id/span_id to every record and
 * forwards it to the collector, so logs and traces are linked in Grafana.
 */
export const logger: Logger = pino({
  level: process.env.LOG_LEVEL ?? "info",
  base: undefined,
  timestamp: pino.stdTimeFunctions.isoTime,
  formatters: { level: (label) => ({ level: label }) },
});

/** Routes NestJS framework logs through pino. */
export class PinoNestLogger implements LoggerService {
  constructor(private readonly pino: Logger = logger) {}

  log(message: unknown, ...rest: unknown[]): void {
    this.write("info", message, rest);
  }
  error(message: unknown, ...rest: unknown[]): void {
    this.write("error", message, rest);
  }
  warn(message: unknown, ...rest: unknown[]): void {
    this.write("warn", message, rest);
  }
  debug(message: unknown, ...rest: unknown[]): void {
    this.write("debug", message, rest);
  }
  verbose(message: unknown, ...rest: unknown[]): void {
    this.write("trace", message, rest);
  }

  private write(
    level: "info" | "error" | "warn" | "debug" | "trace",
    message: unknown,
    rest: unknown[],
  ): void {
    // Nest's startup logs list modules and routes; the fault-switch ones must not reach the logs.
    if (typeof message === "string" && /chaos/i.test(message)) return;
    // Nest passes the context name as the last string argument.
    const context = typeof rest.at(-1) === "string" ? (rest.at(-1) as string) : undefined;
    const fields = context ? { context } : {};
    if (message instanceof Error) {
      this.pino[level]({ ...fields, err: message }, message.message);
    } else {
      this.pino[level](fields, typeof message === "string" ? message : JSON.stringify(message));
    }
  }
}

import {
  Controller,
  type DynamicModule,
  Get,
  HttpCode,
  Inject,
  Module,
  type ModuleMetadata,
  Res,
} from "@nestjs/common";
import type { Response } from "express";

export interface HealthCheck {
  name: string;
  check: () => Promise<void>;
}

export const HEALTH_CHECKS = Symbol("HEALTH_CHECKS");

const CHECK_TIMEOUT_MS = 1000;

async function runCheck(c: HealthCheck): Promise<{ name: string; ok: boolean; error?: string }> {
  let timer: NodeJS.Timeout | undefined;
  try {
    await Promise.race([
      c.check(),
      new Promise((_, reject) => {
        timer = setTimeout(() => {
          reject(new Error("timeout"));
        }, CHECK_TIMEOUT_MS);
      }),
    ]);
    return { name: c.name, ok: true };
  } catch (err) {
    return { name: c.name, ok: false, error: err instanceof Error ? err.message : String(err) };
  } finally {
    clearTimeout(timer);
  }
}

@Controller()
export class HealthController {
  constructor(@Inject(HEALTH_CHECKS) private readonly checks: HealthCheck[]) {}

  /** Liveness: the process is up. */
  @Get("healthz")
  @HttpCode(200)
  live(): { status: "ok" } {
    return { status: "ok" };
  }

  /** Readiness: every dependency answers within 1 s. */
  @Get("readyz")
  async ready(@Res() res: Response): Promise<void> {
    const results = await Promise.all(this.checks.map(runCheck));
    const ok = results.every((r) => r.ok);
    res.status(ok ? 200 : 503).json({ status: ok ? "ready" : "not_ready", checks: results });
  }
}

export interface HealthModuleOptions {
  imports?: ModuleMetadata["imports"];
  inject?: (string | symbol | (abstract new (...args: never[]) => unknown))[];
  useFactory: (...deps: never[]) => HealthCheck[];
}

@Module({})
export class HealthModule {
  static register(options: HealthModuleOptions): DynamicModule {
    return {
      module: HealthModule,
      imports: options.imports ?? [],
      controllers: [HealthController],
      providers: [
        { provide: HEALTH_CHECKS, useFactory: options.useFactory, inject: options.inject ?? [] },
      ],
    };
  }
}

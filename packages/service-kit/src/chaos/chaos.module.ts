import { timingSafeEqual } from "node:crypto";

import {
  BadRequestException,
  type CallHandler,
  type CanActivate,
  Controller,
  Delete,
  type DynamicModule,
  type ExecutionContext,
  Get,
  HttpCode,
  HttpException,
  Inject,
  Injectable,
  Module,
  type ModuleMetadata,
  type NestInterceptor,
  NotFoundException,
  type OnModuleDestroy,
  Param,
  Post,
  Body,
  UnauthorizedException,
  UseGuards,
} from "@nestjs/common";
import { APP_INTERCEPTOR } from "@nestjs/core";
import type { Request } from "express";
import type pg from "pg";
import { type Observable, throwError } from "rxjs";

import { logger } from "../logger.js";
import { LockContention, PoolHog } from "./db-faults.js";
import { MemoryHog } from "./resource-faults.js";
import {
  type ActiveFault,
  activateFaultSchema,
  faultParamsSchema,
  FaultRegistry,
  type FaultType,
  matchesPath,
} from "./faults.js";

export interface ChaosOptions {
  /** Fault types this service supports. */
  supported: FaultType[];
  /** Needed for slow_query / pool_exhaustion. */
  db?: { pool: pg.Pool; connectionString: string; lockableTables: string[] };
}

export const CHAOS_OPTIONS = Symbol("CHAOS_OPTIONS");

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const chaosEnabled = () => process.env.CHAOS_ENABLED === "true";

/** X-Chaos-Token must match CHAOS_TOKEN (constant-time compare). */
@Injectable()
export class ChaosTokenGuard implements CanActivate {
  canActivate(ctx: ExecutionContext): boolean {
    if (!chaosEnabled()) throw new NotFoundException(); // the API does not exist outside chaos mode
    const expected = process.env.CHAOS_TOKEN ?? "";
    const given = ctx.switchToHttp().getRequest<Request>().header("x-chaos-token") ?? "";
    const a = Buffer.from(given);
    const b = Buffer.from(expected);
    if (expected.length < 12 || a.length !== b.length || !timingSafeEqual(a, b))
      throw new UnauthorizedException();
    return true;
  }
}

/** Starts and stops the DB-side faults as faults are added and removed. */
@Injectable()
export class FaultRunner implements OnModuleDestroy {
  private readonly running = new Map<string, LockContention | PoolHog | MemoryHog>();

  constructor(
    readonly registry: FaultRegistry,
    @Inject(CHAOS_OPTIONS) private readonly options: ChaosOptions,
  ) {
    registry.onChange((event, fault) => {
      if (event === "start") this.start(fault);
      else void this.stop(fault.id);
    });
  }

  validate(type: FaultType, params: unknown): unknown {
    if (!this.options.supported.includes(type)) {
      throw new BadRequestException({
        statusCode: 400,
        message: `fault ${type} not supported by this service`,
      });
    }
    const parsed = faultParamsSchema[type].safeParse(params);
    if (!parsed.success) {
      throw new BadRequestException({
        statusCode: 400,
        message: "invalid params",
        issues: parsed.error.issues,
      });
    }
    if (
      type === "slow_query" &&
      !this.options.db?.lockableTables.includes((parsed.data as { table: string }).table)
    ) {
      throw new BadRequestException({ statusCode: 400, message: "table not lockable" });
    }
    return parsed.data;
  }

  async onModuleDestroy(): Promise<void> {
    await Promise.all([...this.running.keys()].map((id) => this.stop(id)));
  }

  private start(fault: ActiveFault): void {
    const db = this.options.db;
    let runner: LockContention | PoolHog | MemoryHog | undefined;
    if (fault.type === "memory_leak") runner = new MemoryHog(fault as ActiveFault<"memory_leak">);
    if (db && fault.type === "slow_query")
      runner = new LockContention(db.connectionString, fault as ActiveFault<"slow_query">);
    if (db && fault.type === "pool_exhaustion")
      runner = new PoolHog(db.pool, fault as ActiveFault<"pool_exhaustion">);
    if (!runner) return;
    runner.start();
    this.running.set(fault.id, runner);
  }

  private async stop(id: string): Promise<void> {
    const runner = this.running.get(id);
    this.running.delete(id);
    await runner?.stop();
  }
}

/**
 * Applies request-level faults inside normal request handling (after routing), so their effects
 * look like real failures: latency appears in the route's server span; injected errors carry the
 * route template on metrics and a generic error body, and never mention the fault.
 */
@Injectable()
export class ChaosInterceptor implements NestInterceptor {
  constructor(private readonly registry: FaultRegistry) {}

  async intercept(ctx: ExecutionContext, next: CallHandler): Promise<Observable<unknown>> {
    if (ctx.getType() !== "http") return next.handle();
    const req = ctx.switchToHttp().getRequest<Request>();
    if (req.path.startsWith("/chaos") || req.path === "/healthz" || req.path === "/readyz")
      return next.handle();

    for (const f of [
      ...this.registry.active("latency"),
      ...this.registry.active("upstream_timeout"),
    ]) {
      if (!matchesPath(f.params.path_prefix, req.path)) continue;
      const jitter = "jitter_ms" in f.params ? Math.random() * f.params.jitter_ms : 0;
      await sleep(f.params.ms + jitter);
    }

    for (const f of this.registry.active("error_rate")) {
      if (!matchesPath(f.params.path_prefix, req.path) || Math.random() >= f.params.ratio) continue;
      const status = f.params.status;
      logger.error(
        { err: { type: "Error", message: "request failed" } },
        "unhandled error while processing request",
      );
      // Throw instead of writing the response here: the exception filter then sends
      // exactly one response (writing it and returning EMPTY made Nest raise
      // EmptyError and try to respond a second time).
      return throwError(
        () =>
          new HttpException(
            {
              statusCode: status,
              message: status === 500 ? "Internal server error" : "Service unavailable",
            },
            status,
          ),
      );
    }
    return next.handle();
  }
}

@Controller("chaos/faults")
@UseGuards(ChaosTokenGuard)
export class ChaosController {
  constructor(private readonly runner: FaultRunner) {}

  @Post()
  activate(@Body() body: unknown): ActiveFault {
    const parsed = activateFaultSchema.safeParse(body);
    if (!parsed.success)
      throw new BadRequestException({ statusCode: 400, issues: parsed.error.issues });
    const { type, params, duration_s } = parsed.data;
    const valid = this.runner.validate(type, params);
    return this.runner.registry.add(type, valid as never, duration_s);
  }

  @Get()
  list(): ActiveFault[] {
    return this.runner.registry.list();
  }

  @Delete(":id")
  @HttpCode(204)
  stop(@Param("id") id: string): void {
    if (!this.runner.registry.remove(id)) throw new NotFoundException();
  }
}

export interface ChaosModuleOptions {
  imports?: ModuleMetadata["imports"];
  inject?: (string | symbol | (abstract new (...args: never[]) => unknown))[];
  useFactory: (...deps: never[]) => ChaosOptions;
}

/**
 * Fault switches (ADR 0006). The routes exist only when CHAOS_ENABLED=true; /chaos is never
 * instrumented or logged (see isIgnoredPath), so Faultline can only observe a fault's effects.
 */
@Module({})
export class ChaosModule {
  static register(options: ChaosModuleOptions): DynamicModule {
    return {
      module: ChaosModule,
      imports: options.imports ?? [],
      controllers: [ChaosController],
      providers: [
        { provide: CHAOS_OPTIONS, useFactory: options.useFactory, inject: options.inject ?? [] },
        { provide: FaultRegistry, useFactory: () => new FaultRegistry() },
        FaultRunner,
        ChaosTokenGuard,
        { provide: APP_INTERCEPTOR, useClass: ChaosInterceptor },
      ],
      exports: [FaultRegistry],
    };
  }
}

import type { CallHandler, ExecutionContext, NestInterceptor } from "@nestjs/common";
import type { Request } from "express";
import type { Observable } from "rxjs";

import { isIgnoredPath } from "../otel/ignored-paths.js";

interface Price {
  currency: string;
  amountCents: number;
}

/** The kind of slip a release really ships: an optional field assumed to be present. */
function priceLabel(price: Price | undefined): string {
  return `${(price as Price).currency} ${String((price as Price).amountCents / 100)}`;
}

/**
 * Bad-deploy fault (ADR 0009). A release built with RELEASE_DEFECT_RATE > 0 fails that share
 * of requests with a genuine TypeError, so it looks exactly like a regression shipped in that
 * version. The rate comes from the deployment's environment and is never put in telemetry;
 * the only visible clue is the service.version every signal already carries.
 */
export class ReleaseDefectInterceptor implements NestInterceptor {
  constructor(private readonly rate: number) {}

  intercept(ctx: ExecutionContext, next: CallHandler): Observable<unknown> {
    if (ctx.getType() === "http") {
      const req = ctx.switchToHttp().getRequest<Request>();
      if (!isIgnoredPath(req.path) && !req.path.startsWith("/chaos") && Math.random() < this.rate) {
        priceLabel(undefined);
      }
    }
    return next.handle();
  }
}

export function releaseDefectRate(env: NodeJS.ProcessEnv = process.env): number {
  const rate = Number(env.RELEASE_DEFECT_RATE ?? "0");
  return Number.isFinite(rate) ? Math.min(1, Math.max(0, rate)) : 0;
}

import type { NextFunction, Request, Response } from "express";

import { logger } from "../logger.js";
import { isIgnoredPath } from "../otel/ignored-paths.js";

/**
 * One structured log line per request, with the route template (never the raw path)
 * so logs stay low-cardinality. Probes and fault switches are never logged.
 */
export function requestLogger() {
  return (req: Request, res: Response, next: NextFunction): void => {
    if (isIgnoredPath(req.originalUrl)) {
      next();
      return;
    }
    const start = process.hrtime.bigint();
    res.on("finish", () => {
      const durationMs = Number(process.hrtime.bigint() - start) / 1e6;
      const route = (req.route as { path?: string } | undefined)?.path ?? "unmatched";
      const fields = {
        http: { method: req.method, route, status_code: res.statusCode },
        duration_ms: Math.round(durationMs * 10) / 10,
      };
      const msg = `${req.method} ${route} ${String(res.statusCode)}`;
      if (res.statusCode >= 500) logger.error(fields, msg);
      else if (res.statusCode >= 400) logger.warn(fields, msg);
      else logger.info(fields, msg);
    });
    next();
  };
}

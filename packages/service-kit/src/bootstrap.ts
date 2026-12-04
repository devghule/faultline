import type { INestApplication } from "@nestjs/common";
import { NestFactory } from "@nestjs/core";

import { AllExceptionsFilter } from "./http/exception-filter.js";
import { ReleaseDefectInterceptor, releaseDefectRate } from "./http/release-defect.js";
import { requestLogger } from "./http/request-logger.js";
import { logger, PinoNestLogger } from "./logger.js";

export interface BootstrapOptions {
  port: number;
  serviceName: string;
}

/** Applies the shared HTTP setup (logging, errors, shutdown hooks) to a Nest app. */
export function configureApp(app: INestApplication): INestApplication {
  app.use(requestLogger());
  app.useGlobalFilters(new AllExceptionsFilter());
  const defectRate = releaseDefectRate();
  if (defectRate > 0) app.useGlobalInterceptors(new ReleaseDefectInterceptor(defectRate));
  app.enableShutdownHooks();
  return app;
}

export async function bootstrapService(
  rootModule: unknown,
  opts: BootstrapOptions,
): Promise<INestApplication> {
  const app = await NestFactory.create(rootModule as never, {
    logger: new PinoNestLogger(),
    bufferLogs: true,
  });
  configureApp(app);
  await app.listen(opts.port, "0.0.0.0");
  logger.info({ port: opts.port, service: opts.serviceName }, "service listening");
  return app;
}

import { metrics } from "@opentelemetry/api";
import { readFileSync } from "node:fs";
import { hostname } from "node:os";
import { join } from "node:path";

import { getNodeAutoInstrumentations } from "@opentelemetry/auto-instrumentations-node";
import { OTLPLogExporter } from "@opentelemetry/exporter-logs-otlp-grpc";
import { OTLPMetricExporter } from "@opentelemetry/exporter-metrics-otlp-grpc";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-grpc";
import { defaultResource, resourceFromAttributes } from "@opentelemetry/resources";
import { BatchLogRecordProcessor } from "@opentelemetry/sdk-logs";
import { PeriodicExportingMetricReader } from "@opentelemetry/sdk-metrics";
import { NodeSDK } from "@opentelemetry/sdk-node";
import { ATTR_SERVICE_NAME, ATTR_SERVICE_VERSION } from "@opentelemetry/semantic-conventions";

import { isIgnoredPath } from "./ignored-paths.js";

export interface TelemetryOptions {
  serviceName: string;
  serviceVersion: string;
  namespace: string;
  environment: string;
  otlpEndpoint: string;
  metricExportIntervalMs: number;
}

/** Falls back to the package name in the working directory: "@faultline/order-service" -> "order-service". */
function packageServiceName(): string | undefined {
  try {
    const pkg = JSON.parse(readFileSync(join(process.cwd(), "package.json"), "utf8")) as {
      name?: string;
    };
    return pkg.name?.split("/").pop();
  } catch {
    return undefined;
  }
}

export function telemetryOptionsFromEnv(env: NodeJS.ProcessEnv = process.env): TelemetryOptions {
  return {
    serviceName:
      env.OTEL_SERVICE_NAME ?? env.SERVICE_NAME ?? packageServiceName() ?? "unknown-service",
    serviceVersion: env.SERVICE_VERSION ?? "0.0.0",
    namespace: env.SERVICE_NAMESPACE ?? "target",
    environment: env.DEPLOYMENT_ENV ?? "development",
    otlpEndpoint: env.OTEL_EXPORTER_OTLP_ENDPOINT ?? "http://localhost:4317",
    metricExportIntervalMs: Number(env.OTEL_METRIC_EXPORT_INTERVAL ?? 10_000),
  };
}

/** Starts the OpenTelemetry SDK: traces, metrics and logs over OTLP gRPC to the collector. */
export function startTelemetry(options: TelemetryOptions = telemetryOptionsFromEnv()): NodeSDK {
  // Emit stable semantic-convention names (e.g. http.server.request.duration in seconds).
  process.env.OTEL_SEMCONV_STABILITY_OPT_IN ??= "http,database";

  const url = options.otlpEndpoint;
  const sdk = new NodeSDK({
    resource: defaultResource().merge(
      resourceFromAttributes({
        [ATTR_SERVICE_NAME]: options.serviceName,
        [ATTR_SERVICE_VERSION]: options.serviceVersion,
        "service.namespace": options.namespace,
        "service.instance.id": hostname(),
        "deployment.environment.name": options.environment,
      }),
    ),
    traceExporter: new OTLPTraceExporter({ url }),
    metricReaders: [
      new PeriodicExportingMetricReader({
        exporter: new OTLPMetricExporter({ url }),
        exportIntervalMillis: options.metricExportIntervalMs,
      }),
    ],
    logRecordProcessors: [new BatchLogRecordProcessor({ exporter: new OTLPLogExporter({ url }) })],
    instrumentations: [
      getNodeAutoInstrumentations({
        // Noise or duplicates of the HTTP/Express spans.
        "@opentelemetry/instrumentation-fs": { enabled: false },
        "@opentelemetry/instrumentation-dns": { enabled: false },
        "@opentelemetry/instrumentation-net": { enabled: false },
        "@opentelemetry/instrumentation-nestjs-core": { enabled: false },
        // Express 5 routes through the `router` package, whose instrumentation emits one span per
        // middleware layer. Express's own instrumentation already covers request handlers.
        "@opentelemetry/instrumentation-router": { enabled: false },
        "@opentelemetry/instrumentation-express": { ignoreLayersType: ["middleware" as never] },
        "@opentelemetry/instrumentation-http": {
          ignoreIncomingRequestHook: (req) => isIgnoredPath(req.url),
        },
        // Only trace DB/cache calls made while serving a traced request or job.
        "@opentelemetry/instrumentation-pg": { requireParentSpan: true },
        "@opentelemetry/instrumentation-ioredis": { requireParentSpan: true },
      }),
    ],
  });

  sdk.start();

  // Resident memory, so leaks and memory pressure are visible (process.memory.rss).
  metrics
    .getMeter("service-kit")
    .createObservableGauge("process.memory.rss", { unit: "By", description: "Resident set size" })
    .addCallback((result) => {
      result.observe(process.memoryUsage().rss);
    });

  const shutdown = (): void => {
    sdk.shutdown().catch(() => undefined);
  };
  process.once("SIGTERM", shutdown);
  process.once("SIGINT", shutdown);
  return sdk;
}

import "reflect-metadata";

import { bootstrapService } from "@faultline/service-kit";

import { AppModule } from "./app.module.js";
import { loadConfig } from "./config.js";

const config = loadConfig();
await bootstrapService(AppModule, { port: config.PORT, serviceName: config.SERVICE_NAME });

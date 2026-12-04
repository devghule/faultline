import { ChaosModule, HealthModule } from "@faultline/service-kit";
import { Module } from "@nestjs/common";

import { CONFIG, loadConfig } from "./config.js";
import { GatewayController, GatewayService } from "./gateway.js";

@Module({
  imports: [
    ChaosModule.register({
      useFactory: () => ({ supported: ["latency", "error_rate", "upstream_timeout"] }),
    }),
    HealthModule.register({ useFactory: () => [] }),
  ],
  controllers: [GatewayController],
  providers: [{ provide: CONFIG, useFactory: () => loadConfig() }, GatewayService],
})
export class AppModule {}

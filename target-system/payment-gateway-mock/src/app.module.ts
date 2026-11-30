import { HealthModule } from "@faultline/service-kit";
import { Module } from "@nestjs/common";

import { CONFIG, loadConfig } from "./config.js";
import { GatewayController, GatewayService } from "./gateway.js";

@Module({
  imports: [HealthModule.register({ useFactory: () => [] })],
  controllers: [GatewayController],
  providers: [{ provide: CONFIG, useFactory: () => loadConfig() }, GatewayService],
})
export class AppModule {}

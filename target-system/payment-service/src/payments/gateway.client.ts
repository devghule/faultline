import { HttpError, requestJson } from "@faultline/service-kit";
import { Inject, Injectable } from "@nestjs/common";

import { CONFIG, type Config } from "../config.js";

export interface GatewayCharge {
  status: "approved" | "declined";
  gatewayRef: string;
  declineReason?: string;
}

export class GatewayUnavailableError extends Error {
  constructor(readonly reason: string) {
    super(`payment gateway unavailable: ${reason}`);
    this.name = "GatewayUnavailableError";
  }
}

/** Client for the third-party gateway. Timeouts and 5xx become GatewayUnavailableError. */
@Injectable()
export class GatewayClient {
  constructor(@Inject(CONFIG) private readonly config: Config) {}

  async charge(reference: string, amountCents: number, currency: string): Promise<GatewayCharge> {
    try {
      return await requestJson<GatewayCharge>(`${this.config.GATEWAY_URL}/charge`, {
        method: "POST",
        body: { reference, amountCents, currency },
        timeoutMs: this.config.GATEWAY_TIMEOUT_MS,
        retries: this.config.GATEWAY_RETRIES,
      });
    } catch (err) {
      if (err instanceof HttpError && err.status < 500) throw err; // our bug, not the vendor's
      const reason = err instanceof HttpError ? `http_${String(err.status)}` : "timeout_or_network";
      throw new GatewayUnavailableError(reason);
    }
  }
}

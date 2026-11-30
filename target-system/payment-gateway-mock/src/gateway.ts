import { randomUUID } from "node:crypto";

import { ZodValidationPipe } from "@faultline/service-kit";
import { Body, Controller, Inject, Injectable, Post, Res } from "@nestjs/common";
import type { Response } from "express";
import { z } from "zod";

import { CONFIG, type Config } from "./config.js";

export const chargeSchema = z.object({
  reference: z.string().min(1).max(64),
  amountCents: z.number().int().positive(),
  currency: z.string().length(3).default("INR"),
});
export type ChargeRequest = z.infer<typeof chargeSchema>;

export interface ChargeResult {
  reference: string;
  status: "approved" | "declined";
  gatewayRef: string;
  declineReason?: string;
}

const MAX_REMEMBERED = 10_000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Idempotent per `reference`, like real payment APIs: a retried charge returns the original result. */
@Injectable()
export class GatewayService {
  private readonly results = new Map<string, ChargeResult>();

  constructor(@Inject(CONFIG) private readonly config: Config) {}

  async charge(
    req: ChargeRequest,
    random: () => number = Math.random,
  ): Promise<{ result: ChargeResult; replay: boolean }> {
    await sleep(
      this.config.GATEWAY_LATENCY_MS + Math.floor(random() * this.config.GATEWAY_JITTER_MS),
    );

    const existing = this.results.get(req.reference);
    if (existing) return { result: existing, replay: true };

    const declined = random() < this.config.GATEWAY_DECLINE_RATE;
    const result: ChargeResult = {
      reference: req.reference,
      status: declined ? "declined" : "approved",
      gatewayRef: `gw_${randomUUID()}`,
      ...(declined ? { declineReason: "card_declined" } : {}),
    };
    this.remember(result);
    return { result, replay: false };
  }

  private remember(result: ChargeResult): void {
    if (this.results.size >= MAX_REMEMBERED) {
      const oldest = this.results.keys().next().value;
      if (oldest !== undefined) this.results.delete(oldest);
    }
    this.results.set(result.reference, result);
  }
}

@Controller()
export class GatewayController {
  constructor(private readonly gateway: GatewayService) {}

  @Post("charge")
  async charge(
    @Body(new ZodValidationPipe(chargeSchema)) body: ChargeRequest,
    @Res({ passthrough: true }) res: Response,
  ): Promise<ChargeResult> {
    const { result, replay } = await this.gateway.charge(body);
    res.status(replay ? 200 : 201);
    return result;
  }
}

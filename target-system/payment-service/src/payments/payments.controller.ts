import { ZodValidationPipe } from "@faultline/service-kit";
import { Body, Controller, Get, Param, ParseUUIDPipe, Post, Res } from "@nestjs/common";
import type { Response } from "express";

import { type CreatePayment, createPaymentSchema, type Payment } from "./payment.types.js";
import { PaymentsService } from "./payments.service.js";

@Controller("payments")
export class PaymentsController {
  constructor(private readonly payments: PaymentsService) {}

  /**
   * 201 approved (new) · 200 replay of a settled payment · 402 declined · 409 still in progress
   * (retry later) · 502 gateway unavailable (safe to retry with the same key).
   */
  @Post()
  async create(
    @Body(new ZodValidationPipe(createPaymentSchema)) body: CreatePayment,
    @Res({ passthrough: true }) res: Response,
  ): Promise<Payment> {
    const outcome = await this.payments.charge(body);
    switch (outcome.kind) {
      case "settled":
        if (outcome.payment.status === "declined") res.status(402);
        else res.status(outcome.replay ? 200 : 201);
        break;
      case "in_progress":
        res.status(409).setHeader("Retry-After", "1");
        break;
      case "gateway_unavailable":
        res.status(502);
        break;
    }
    return outcome.payment;
  }

  @Get(":id")
  get(@Param("id", new ParseUUIDPipe()) id: string): Promise<Payment> {
    return this.payments.get(id);
  }
}

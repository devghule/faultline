import { ZodValidationPipe } from "@faultline/service-kit";
import { Body, Controller, Get, Param, ParseUUIDPipe, Post, Res } from "@nestjs/common";
import type { Response } from "express";

import { type Order, type OrderStatus, type PlaceOrder, placeOrderSchema } from "./order.types.js";
import { OrdersService } from "./orders.service.js";

const STATUS_CODE: Record<OrderStatus, number> = {
  confirmed: 201,
  rejected_unknown_item: 422,
  rejected_out_of_stock: 409,
  payment_declined: 402,
  failed: 503, // a dependency was unavailable; the client may retry with a new order
  pending: 500,
};

@Controller("orders")
export class OrdersController {
  constructor(private readonly orders: OrdersService) {}

  @Post()
  async place(
    @Body(new ZodValidationPipe(placeOrderSchema)) body: PlaceOrder,
    @Res({ passthrough: true }) res: Response,
  ): Promise<Order> {
    const { order } = await this.orders.place(body);
    res.status(STATUS_CODE[order.status]);
    return order;
  }

  @Get(":id")
  get(@Param("id", new ParseUUIDPipe()) id: string): Promise<Order> {
    return this.orders.get(id);
  }
}

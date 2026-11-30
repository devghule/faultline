import { ZodValidationPipe } from "@faultline/service-kit";
import { Body, Controller, Delete, Get, HttpCode, Param, Post, Res } from "@nestjs/common";
import type { Response } from "express";

import { InventoryService } from "./inventory.service.js";
import {
  type Item,
  type Reservation,
  type ReservationRequest,
  reservationRequestSchema,
} from "./inventory.types.js";

@Controller()
export class InventoryController {
  constructor(private readonly inventory: InventoryService) {}

  @Get("items")
  listItems(): Promise<Item[]> {
    return this.inventory.listItems();
  }

  @Get("items/:sku")
  getItem(@Param("sku") sku: string): Promise<Item> {
    return this.inventory.getItem(sku);
  }

  /** 201 when created, 200 when the order already had a reservation (idempotent replay). */
  @Post("reservations")
  async reserve(
    @Body(new ZodValidationPipe(reservationRequestSchema)) body: ReservationRequest,
    @Res({ passthrough: true }) res: Response,
  ): Promise<Reservation> {
    const { reservation, created } = await this.inventory.reserve(body);
    res.status(created ? 201 : 200);
    return reservation;
  }

  @Get("reservations/:orderId")
  getReservation(@Param("orderId") orderId: string): Promise<Reservation> {
    return this.inventory.getReservation(orderId);
  }

  @Delete("reservations/:orderId")
  @HttpCode(204)
  release(@Param("orderId") orderId: string): Promise<void> {
    return this.inventory.release(orderId);
  }
}

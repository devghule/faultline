import { z } from "zod";

export interface Item {
  sku: string;
  name: string;
  priceCents: number;
  stock: number;
}

export const reservationRequestSchema = z.object({
  orderId: z.string().min(1).max(64),
  items: z
    .array(z.object({ sku: z.string().min(1).max(32), qty: z.number().int().positive().max(100) }))
    .min(1)
    .max(20),
});
export type ReservationRequest = z.infer<typeof reservationRequestSchema>;

export interface Reservation {
  orderId: string;
  status: "reserved" | "released";
  items: { sku: string; qty: number; priceCents: number }[];
  totalCents: number;
}

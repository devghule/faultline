import { z } from "zod";

export const placeOrderSchema = z.object({
  customerId: z.string().min(1).max(64),
  items: z
    .array(z.object({ sku: z.string().min(1).max(32), qty: z.number().int().positive().max(100) }))
    .min(1)
    .max(20),
});
export type PlaceOrder = z.infer<typeof placeOrderSchema>;

export type OrderStatus =
  | "pending"
  | "confirmed"
  | "rejected_unknown_item"
  | "rejected_out_of_stock"
  | "payment_declined"
  | "failed";

export interface Order {
  id: string;
  customerId: string;
  status: OrderStatus;
  totalCents: number | null;
  paymentId: string | null;
  failureReason: string | null;
  items: { sku: string; qty: number }[];
  createdAt: string;
}

/** Event published when an order is confirmed. Consumed by notification-worker. */
export interface OrderPlacedEvent {
  eventId: string;
  type: "order.placed";
  occurredAt: string;
  order: {
    id: string;
    customerId: string;
    totalCents: number;
    items: { sku: string; qty: number }[];
  };
}

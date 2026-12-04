import { z } from "zod";

export const createPaymentSchema = z.object({
  orderId: z.string().min(1).max(64),
  amountCents: z.number().int().positive(),
  currency: z.string().length(3).default("INR"),
  /** Defaults to orderId: one payment per order. */
  idempotencyKey: z.string().min(1).max(128).optional(),
});
export type CreatePayment = z.infer<typeof createPaymentSchema>;

export type PaymentStatus = "pending" | "approved" | "declined" | "failed";

export interface Payment {
  id: string;
  orderId: string;
  amountCents: number;
  currency: string;
  status: PaymentStatus;
  gatewayRef: string | null;
  failureReason: string | null;
  attempts: number;
}

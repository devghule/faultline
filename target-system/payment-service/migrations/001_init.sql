CREATE TABLE payments (
  id              uuid PRIMARY KEY,
  -- Callers send one key per logical payment (order-service uses the order id),
  -- so retries after timeouts can never charge twice.
  idempotency_key text NOT NULL UNIQUE,
  order_id        text NOT NULL,
  amount_cents    integer NOT NULL CHECK (amount_cents > 0),
  currency        char(3) NOT NULL,
  status          text NOT NULL CHECK (status IN ('pending', 'approved', 'declined', 'failed')),
  gateway_ref     text,
  failure_reason  text,
  attempts        integer NOT NULL DEFAULT 0,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX payments_order_id_idx ON payments (order_id);

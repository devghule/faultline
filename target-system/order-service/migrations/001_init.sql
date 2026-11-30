CREATE TABLE orders (
  id             uuid PRIMARY KEY,
  customer_id    text NOT NULL,
  status         text NOT NULL CHECK (status IN (
                   'pending', 'confirmed', 'rejected_unknown_item', 'rejected_out_of_stock',
                   'payment_declined', 'failed')),
  total_cents    integer,
  payment_id     uuid,
  failure_reason text,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE order_items (
  order_id uuid NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
  sku      text NOT NULL,
  qty      integer NOT NULL CHECK (qty > 0),
  PRIMARY KEY (order_id, sku)
);

-- Transactional outbox: events are written in the same transaction as the state change,
-- then published to RabbitMQ by a relay. An event can't be lost if the broker is down.
CREATE TABLE outbox (
  id            bigserial PRIMARY KEY,
  routing_key   text NOT NULL,
  message_id    text NOT NULL UNIQUE,
  payload       jsonb NOT NULL,
  trace_context jsonb NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  published_at  timestamptz,
  attempts      integer NOT NULL DEFAULT 0
);

CREATE INDEX outbox_unpublished_idx ON outbox (id) WHERE published_at IS NULL;

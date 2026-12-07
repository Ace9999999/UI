CREATE TABLE order_amendment (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES app_user(id),
    order_id UUID NOT NULL REFERENCES trade_order(id),
    idempotency_key VARCHAR(128) NOT NULL,
    previous_limit_price NUMERIC(24,8) NOT NULL CHECK (previous_limit_price > 0),
    new_limit_price NUMERIC(24,8) NOT NULL CHECK (new_limit_price > 0),
    reserve_before NUMERIC(24,8) NOT NULL CHECK (reserve_before >= 0),
    reserve_after NUMERIC(24,8) NOT NULL CHECK (reserve_after >= 0),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_order_amendment_user_key UNIQUE (user_id, idempotency_key)
);
CREATE INDEX ix_order_amendment_order_created ON order_amendment(order_id, created_at);

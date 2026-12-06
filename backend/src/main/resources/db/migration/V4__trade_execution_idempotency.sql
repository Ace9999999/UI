CREATE TABLE trade_execution (
    execution_id UUID PRIMARY KEY,
    order_id UUID NOT NULL REFERENCES trade_order(id),
    user_id UUID NOT NULL REFERENCES app_user(id),
    quantity NUMERIC(24,8) NOT NULL CHECK (quantity > 0),
    price NUMERIC(24,8) NOT NULL CHECK (price > 0),
    gross NUMERIC(24,8) NOT NULL CHECK (gross > 0),
    fee NUMERIC(24,8) NOT NULL CHECK (fee >= 0),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);
CREATE INDEX ix_trade_execution_order ON trade_execution(order_id);

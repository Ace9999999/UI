-- Manual funding review metadata; no payment processor integration or callback endpoint is added.
ALTER TABLE payment_deposit ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE payment_deposit ADD COLUMN IF NOT EXISTS manual_reference VARCHAR(128);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_deposit_manual_reference
    ON payment_deposit(manual_reference);
CREATE INDEX IF NOT EXISTS ix_payment_deposit_owner_created ON payment_deposit(user_id, created_at DESC);

ALTER TABLE payout_withdrawal ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE payout_withdrawal ADD COLUMN IF NOT EXISTS manual_reference VARCHAR(128);
CREATE INDEX IF NOT EXISTS ix_payout_withdrawal_owner_created ON payout_withdrawal(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_payout_withdrawal_status_created ON payout_withdrawal(status, created_at);

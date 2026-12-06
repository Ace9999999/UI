package com.ace999.trading.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "payment_callback_event")
public class PaymentCallbackEventEntity {
    @Id @Column(name = "provider_event_id", length = 128) private String providerEventId;
    @Column(name = "deposit_id", nullable = false) private UUID depositId;
    @Column(name = "payload_hash", nullable = false, length = 64) private String payloadHash;
    @Column(name = "processed_at", nullable = false) private Instant processedAt = Instant.now();
    protected PaymentCallbackEventEntity() {}
    public PaymentCallbackEventEntity(String providerEventId, UUID depositId, String payloadHash) {
        this.providerEventId = providerEventId; this.depositId = depositId; this.payloadHash = payloadHash;
    }
    public UUID getDepositId() { return depositId; }
    public String getPayloadHash() { return payloadHash; }
}

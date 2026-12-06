package db.migration;

import org.flywaydb.core.api.migration.BaseJavaMigration;
import org.flywaydb.core.api.migration.Context;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;

public class V3__payments_transfers_and_account_kinds extends BaseJavaMigration {
    @Override
    public void migrate(Context context) throws Exception {
        Connection connection = context.getConnection();
        List<String> oldUniqueConstraints = new ArrayList<>();
        String query = "SELECT tc.constraint_name "
                + "FROM information_schema.table_constraints tc "
                + "JOIN information_schema.key_column_usage kcu "
                + "ON tc.constraint_catalog = kcu.constraint_catalog "
                + "AND tc.constraint_schema = kcu.constraint_schema "
                + "AND tc.constraint_name = kcu.constraint_name "
                + "AND tc.table_name = kcu.table_name "
                + "WHERE lower(tc.table_name) = 'cash_account' "
                + "AND lower(tc.table_schema) = lower(current_schema()) "
                + "AND tc.constraint_type = 'UNIQUE' "
                + "GROUP BY tc.constraint_name "
                + "HAVING COUNT(*) = 2 "
                + "AND SUM(CASE WHEN lower(kcu.column_name) IN ('user_id','currency') THEN 1 ELSE 0 END) = 2";
        try (PreparedStatement statement = connection.prepareStatement(query); ResultSet rows = statement.executeQuery()) {
            while (rows.next()) oldUniqueConstraints.add(rows.getString(1));
        }
        if (oldUniqueConstraints.size() != 1) throw new IllegalStateException("Expected exactly one unique(user_id,currency) cash_account constraint; found " + oldUniqueConstraints);
        try (Statement statement = connection.createStatement()) {
            String constraint = oldUniqueConstraints.get(0).replace("\"", "\"\"");
            statement.execute("ALTER TABLE cash_account DROP CONSTRAINT \"" + constraint + "\"");
            statement.execute("ALTER TABLE cash_account ADD COLUMN account_kind VARCHAR(16) NOT NULL DEFAULT 'GENERAL'");
            statement.execute("ALTER TABLE cash_account ADD CONSTRAINT uq_account_user_currency_kind UNIQUE (user_id, currency, account_kind)");
            statement.execute("ALTER TABLE payment_deposit ADD COLUMN version BIGINT NOT NULL DEFAULT 0");
            statement.execute("CREATE TABLE payment_callback_event (provider_event_id VARCHAR(128) PRIMARY KEY, deposit_id UUID NOT NULL REFERENCES payment_deposit(id), payload_hash VARCHAR(64) NOT NULL, processed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now())");
            statement.execute("CREATE TABLE account_transfer (id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES app_user(id), source_account_id UUID NOT NULL REFERENCES cash_account(id), target_account_id UUID NOT NULL REFERENCES cash_account(id), currency VARCHAR(8) NOT NULL, amount NUMERIC(24,8) NOT NULL CHECK (amount > 0), status VARCHAR(16) NOT NULL, idempotency_key VARCHAR(128) NOT NULL, operator_id UUID, created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(), CONSTRAINT uq_transfer_user_idempotency UNIQUE (user_id, idempotency_key), CONSTRAINT ck_transfer_distinct_accounts CHECK (source_account_id <> target_account_id))");
        }
    }
}

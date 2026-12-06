-- Extend the existing app_user model without changing deployed V1.
-- A normalized column avoids database-specific expression-index syntax and prevents
-- case/whitespace variants from creating duplicate login identities. Existing
-- duplicates intentionally fail this migration and must be reviewed before rollout.
ALTER TABLE app_user ADD COLUMN email_normalized VARCHAR(320);
UPDATE app_user SET email_normalized = lower(trim(email));
ALTER TABLE app_user ALTER COLUMN email_normalized SET NOT NULL;
CREATE UNIQUE INDEX ux_app_user_email_normalized ON app_user(email_normalized);

-- Legacy users have no password hash until they complete an approved credential setup.
ALTER TABLE app_user ADD COLUMN password_hash VARCHAR(100);

CREATE TABLE auth_session (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  access_token_hash VARCHAR(64) NOT NULL UNIQUE,
  refresh_token_hash VARCHAR(64) NOT NULL UNIQUE,
  access_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
  refresh_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
  revoked BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
  updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);
CREATE INDEX ix_auth_session_user_active ON auth_session(user_id, revoked);
CREATE INDEX ix_auth_session_refresh_expiry ON auth_session(refresh_expires_at);

CREATE TABLE user_permission (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  permission_code VARCHAR(80) NOT NULL,
  granted_by VARCHAR(128),
  granted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
  CONSTRAINT uk_user_permission UNIQUE(user_id, permission_code)
);
CREATE INDEX ix_user_permission_user ON user_permission(user_id, permission_code);

CREATE TABLE admin_audit (
  id UUID PRIMARY KEY,
  operator_id VARCHAR(128) NOT NULL,
  action VARCHAR(80) NOT NULL,
  target_type VARCHAR(80) NOT NULL,
  target_id VARCHAR(128) NOT NULL,
  before_json TEXT,
  after_json TEXT,
  reason VARCHAR(500),
  created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);
CREATE INDEX ix_admin_audit_target_time ON admin_audit(target_type, target_id, created_at);

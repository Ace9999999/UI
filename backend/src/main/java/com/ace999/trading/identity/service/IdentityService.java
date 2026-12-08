package com.ace999.trading.identity.service;

import com.ace999.trading.identity.dto.AuthDtos;
import com.ace999.trading.identity.entity.AuthSession;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.entity.UserStatus;
import com.ace999.trading.identity.repository.AuthSessionRepository;
import com.ace999.trading.identity.repository.UserPermissionRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.Instant;
import java.math.BigDecimal;
import java.util.Base64;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

@Service
public class IdentityService {
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final Pattern LOGIN_ID = Pattern.compile("^[\\p{Alnum}][\\p{Alnum}._@+-]{2,189}$");
    private static final Set<String> DEFAULT_PERMISSIONS = Set.of(
            PermissionCode.USER_PROFILE_READ.name(), PermissionCode.ACCOUNT_READ.name(),
            PermissionCode.LEDGER_READ.name(), PermissionCode.MARKET_READ.name(),
            PermissionCode.ORDER_READ.name(), PermissionCode.KYC_SUBMIT.name(),
            PermissionCode.DEPOSIT_CREATE.name(), PermissionCode.DEPOSIT_READ.name(),
            PermissionCode.WITHDRAWAL_CREATE.name(), PermissionCode.WITHDRAWAL_READ.name(),
            PermissionCode.WITHDRAWAL_CANCEL.name());

    private final UserRepository users;
    private final AccountRepository accounts;
    private final AuthSessionRepository sessions;
    private final UserPermissionRepository permissions;
    private final PasswordEncoder passwordEncoder;
    private final JdbcTemplate jdbc;
    private final long accessMinutes;
    private final long refreshDays;

    public IdentityService(UserRepository users, AccountRepository accounts, AuthSessionRepository sessions,
                           UserPermissionRepository permissions, PasswordEncoder passwordEncoder,
                           JdbcTemplate jdbc,
                           @Value("${app.auth.access-token-minutes:15}") long accessMinutes,
                           @Value("${app.auth.refresh-token-days:14}") long refreshDays) {
        this.users = users;
        this.accounts = accounts;
        this.sessions = sessions;
        this.permissions = permissions;
        this.passwordEncoder = passwordEncoder;
        this.jdbc = jdbc;
        this.accessMinutes = accessMinutes;
        this.refreshDays = refreshDays;
        if (accessMinutes < 1 || refreshDays < 1) throw new IllegalArgumentException("token lifetime must be positive");
    }

    @Transactional
    public AuthDtos.TokenResponse register(AuthDtos.Credentials request) {
        String loginId = normalizeLoginId(request.loginId());
        validatePassword(request.password());
        if (users.findByEmailNormalized(loginId).isPresent()) throw new IdentityException(40901, "LOGIN_ID_UNAVAILABLE", "login identifier is unavailable");
        AppUserEntity user = new AppUserEntity(UUID.randomUUID(), loginId, Enums.UserStatus.REGISTERED, false, "VIP_0");
        user.setPasswordHash(passwordEncoder.encode(request.password()));
        try {
            users.saveAndFlush(user);
        } catch (DataIntegrityViolationException ex) {
            throw new IdentityException(40901, "LOGIN_ID_UNAVAILABLE", "login identifier is unavailable");
        }
        for (Enums.Currency currency : Enums.Currency.values()) {
            accounts.save(new AccountEntity(UUID.randomUUID(), user.getId(), currency, AccountKind.MAIN, BigDecimal.ZERO));
            accounts.save(new AccountEntity(UUID.randomUUID(), user.getId(), currency, AccountKind.TRADING, BigDecimal.ZERO));
        }
        for (String code : DEFAULT_PERMISSIONS) permissions.save(new UserPermission(UUID.randomUUID(), user.getId(), code, "SYSTEM:REGISTRATION"));
        return issueSession(user);
    }

    @Transactional
    public AuthDtos.TokenResponse login(AuthDtos.Credentials request) {
        String loginId = normalizeLoginId(request.loginId());
        AppUserEntity user = users.findByEmailNormalized(loginId).orElse(null);
        if (user == null || user.getPasswordHash() == null || !passwordEncoder.matches(request.password(), user.getPasswordHash())
                || user.getStatus() == Enums.UserStatus.FROZEN || user.getStatus() == Enums.UserStatus.CLOSED) {
            throw new IdentityException(40101, "INVALID_CREDENTIALS", "invalid login credentials");
        }
        return issueSession(user);
    }

    @Transactional
    public AuthDtos.TokenResponse refresh(String refreshToken) {
        String token = requireToken(refreshToken);
        AuthSession session = sessions.findActiveByRefreshHashForUpdate(hash(token))
                .orElseThrow(IdentityException::unauthorized);
        Instant now = Instant.now();
        if (!session.getRefreshExpiresAt().isAfter(now)) {
            session.revoke();
            throw IdentityException.unauthorized();
        }
        AppUserEntity user = users.findById(session.getUserId()).filter(this::canLogin)
                .orElseThrow(IdentityException::unauthorized);
        TokenPair pair = newTokenPair();
        session.rotate(hash(pair.accessToken()), hash(pair.refreshToken()), pair.accessExpiry(), pair.refreshExpiry());
        return new AuthDtos.TokenResponse(pair.accessToken(), pair.refreshToken(), Duration.ofMinutes(accessMinutes).toSeconds(), AuthDtos.UserProfile.from(user));
    }

    @Transactional
    public void logout(String accessToken) {
        String token = requireToken(accessToken);
        sessions.findActiveByAccessHashForUpdate(hash(token)).ifPresent(AuthSession::revoke);
    }

    @Transactional(readOnly = true)
    public AuthPrincipal authenticate(String accessToken) {
        if (accessToken == null || accessToken.isBlank() || accessToken.length() > 512) throw IdentityException.unauthorized();
        AuthSession session = sessions.findActiveByAccessHash(hash(accessToken)).orElseThrow(IdentityException::unauthorized);
        Instant now = Instant.now();
        if (!session.getAccessExpiresAt().isAfter(now) || !session.getRefreshExpiresAt().isAfter(now)) throw IdentityException.unauthorized();
        AppUserEntity user = users.findById(session.getUserId()).filter(this::canLogin).orElseThrow(IdentityException::unauthorized);
        Set<String> codes = permissions.findByUserIdOrderByPermissionCodeAsc(user.getId()).stream()
                .map(UserPermission::getPermissionCode).collect(java.util.stream.Collectors.toUnmodifiableSet());
        return new AuthPrincipal(user.getId(), session.getId(), UserStatus.valueOf(user.getStatus().name()), user.isTradeEnabled(), codes);
    }

    @Transactional(readOnly = true)
    public AuthDtos.UserProfile getProfile(UUID userId) {
        return AuthDtos.UserProfile.from(users.findById(userId).orElseThrow(IdentityException::notFound));
    }

    @Transactional(readOnly = true)
    public List<AuthDtos.PermissionView> getPermissions(UUID userId) {
        return permissions.findByUserIdOrderByPermissionCodeAsc(userId).stream().map(AuthDtos.PermissionView::from).toList();
    }

    @Transactional
    public void changePassword(UUID userId, AuthDtos.ChangePasswordRequest request) {
        validatePassword(request.newPassword());
        AppUserEntity user = users.findById(userId).orElseThrow(IdentityException::notFound);
        if (!passwordEncoder.matches(request.currentPassword(), user.getPasswordHash()))
            throw new IdentityException(40002, "CURRENT_PASSWORD_INVALID", "current password is incorrect");
        if (passwordEncoder.matches(request.newPassword(), user.getPasswordHash()))
            throw new IdentityException(40002, "PASSWORD_REUSE", "new password must differ from current password");
        user.setPasswordHash(passwordEncoder.encode(request.newPassword()));
        sessions.findByUserIdAndRevokedFalse(userId).forEach(AuthSession::revoke);
    }

    @Transactional
    public AuthDtos.PermissionSet changePermissions(UUID operatorId, UUID targetId, AuthDtos.PermissionChange change) {
        if (!users.existsById(targetId)) throw IdentityException.notFound();
        List<String> before = permissions.findByUserIdOrderByPermissionCodeAsc(targetId).stream().map(UserPermission::getPermissionCode).toList();
        List<String> grant = change.grant() == null ? List.of() : change.grant();
        List<String> revoke = change.revoke() == null ? List.of() : change.revoke();
        if (java.util.stream.Stream.concat(grant.stream(), revoke.stream()).anyMatch(code -> !PermissionCode.allCodes().contains(code)))
            throw new IdentityException(40001, "UNKNOWN_PERMISSION", "permission code is not recognized");
        if (targetId.equals(operatorId) && (revoke.contains(PermissionCode.USER_PERMISSION_ADMIN.name())
                || revoke.contains(PermissionCode.USER_STATUS_ADMIN.name())))
            throw new IdentityException(40902, "SELF_ADMIN_REVOKE_FORBIDDEN", "an administrator cannot revoke their own administration permissions through this endpoint");
        for (String code : grant) {
            if (!permissions.existsByUserIdAndPermissionCode(targetId, code))
                permissions.save(new UserPermission(UUID.randomUUID(), targetId, code, operatorId.toString()));
        }
        for (String code : revoke) permissions.deleteByUserIdAndPermissionCode(targetId, code);
        List<String> current = permissions.findByUserIdOrderByPermissionCodeAsc(targetId).stream().map(UserPermission::getPermissionCode).toList();
        String beforeJson = "{\"permissions\":[\"" + String.join("\",\"", before) + "\"]}";
        String afterJson = "{\"permissions\":[\"" + String.join("\",\"", current) + "\"]}";
        jdbc.update("insert into admin_audit(id,operator_id,action,target_type,target_id,before_json,after_json,reason,created_at) values(?,?,?,?,?,?,?,?,?)",
                UUID.randomUUID(), operatorId.toString(), "USER_PERMISSIONS_UPDATED", "app_user", targetId.toString(),
                beforeJson, afterJson, "permission grant/revoke via admin API", java.sql.Timestamp.from(Instant.now()));
        return new AuthDtos.PermissionSet(targetId, current);
    }

    @Transactional
    public AuthDtos.UserProfile changeUserStatus(UUID operatorId, UUID targetId, AuthDtos.UserStatusChange change) {
        AppUserEntity user = users.findById(targetId).orElseThrow(IdentityException::notFound);
        if (targetId.equals(operatorId) && change.status() != UserStatus.ACTIVE)
            throw new IdentityException(40902, "SELF_STATUS_CHANGE_FORBIDDEN", "an administrator cannot freeze or close their own account through this endpoint");
        UserStatus from = UserStatus.valueOf(user.getStatus().name());
        boolean tradeEnabledBefore = user.isTradeEnabled();
        UserStatus to = change.status();
        boolean allowed = switch (from) {
            case REGISTERED -> Set.of(UserStatus.KYC_PENDING, UserStatus.FROZEN, UserStatus.CLOSED).contains(to);
            case KYC_PENDING -> Set.of(UserStatus.KYC_APPROVED, UserStatus.FROZEN, UserStatus.CLOSED).contains(to);
            case KYC_APPROVED -> Set.of(UserStatus.ACTIVE, UserStatus.FROZEN, UserStatus.CLOSED).contains(to);
            case ACTIVE -> Set.of(UserStatus.FROZEN, UserStatus.CLOSED).contains(to);
            case FROZEN -> Set.of(UserStatus.ACTIVE, UserStatus.CLOSED).contains(to);
            case CLOSED -> false;
        };
        if (from != to && !allowed) throw new IdentityException(40903, "USER_STATUS_CONFLICT", "user status transition is not allowed");
        if (change.tradeEnabled() && to != UserStatus.ACTIVE)
            throw new IdentityException(40001, "TRADE_REQUIRES_ACTIVE_USER", "trading can only be enabled for an ACTIVE user");
        user.setStatus(Enums.UserStatus.valueOf(to.name()));
        user.setTradePermission(change.tradeEnabled());
        if (to == UserStatus.FROZEN || to == UserStatus.CLOSED)
            sessions.findByUserIdAndRevokedFalse(targetId).forEach(AuthSession::revoke);
        String beforeJson = "{\"status\":\"" + from.name() + "\",\"tradeEnabled\":" + tradeEnabledBefore + "}";
        String afterJson = "{\"status\":\"" + to.name() + "\",\"tradeEnabled\":" + change.tradeEnabled() + "}";
        jdbc.update("insert into admin_audit(id,operator_id,action,target_type,target_id,before_json,after_json,reason,created_at) values(?,?,?,?,?,?,?,?,?)",
                UUID.randomUUID(), operatorId.toString(), "USER_STATUS_UPDATED", "app_user", targetId.toString(),
                beforeJson, afterJson, change.reason(), java.sql.Timestamp.from(Instant.now()));
        return AuthDtos.UserProfile.from(user);
    }

    private boolean canLogin(AppUserEntity user) {
        return user.getStatus() != Enums.UserStatus.FROZEN && user.getStatus() != Enums.UserStatus.CLOSED;
    }

    private AuthDtos.TokenResponse issueSession(AppUserEntity user) {
        TokenPair pair = newTokenPair();
        sessions.save(new AuthSession(UUID.randomUUID(), user.getId(), hash(pair.accessToken()), hash(pair.refreshToken()), pair.accessExpiry(), pair.refreshExpiry()));
        return new AuthDtos.TokenResponse(pair.accessToken(), pair.refreshToken(), Duration.ofMinutes(accessMinutes).toSeconds(), AuthDtos.UserProfile.from(user));
    }

    private TokenPair newTokenPair() {
        Instant now = Instant.now();
        return new TokenPair(randomToken(), randomToken(), now.plus(Duration.ofMinutes(accessMinutes)), now.plus(Duration.ofDays(refreshDays)));
    }

    private static String randomToken() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    private static String hash(String token) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(digest);
        } catch (Exception ex) { throw new IllegalStateException("SHA-256 unavailable", ex); }
    }

    private static String normalizeLoginId(String raw) {
        if (raw == null) throw new IdentityException(40001, "INVALID_LOGIN_ID", "invalid login identifier");
        String value = raw.trim().toLowerCase(java.util.Locale.ROOT);
        if (!LOGIN_ID.matcher(value).matches()) throw new IdentityException(40001, "INVALID_LOGIN_ID", "invalid login identifier");
        return value;
    }

    private static String requireToken(String token) {
        if (token == null || token.isBlank() || token.length() > 512) throw IdentityException.unauthorized();
        return token;
    }

    private static void validatePassword(String password) {
        if (password == null || password.length() < 12 || password.length() > 128
                || password.getBytes(StandardCharsets.UTF_8).length > 72
                || password.chars().allMatch(Character::isWhitespace))
            throw new IdentityException(40001, "WEAK_PASSWORD", "password must be 12 to 128 characters and at most 72 UTF-8 bytes");
    }

    private record TokenPair(String accessToken, String refreshToken, Instant accessExpiry, Instant refreshExpiry) {}
}

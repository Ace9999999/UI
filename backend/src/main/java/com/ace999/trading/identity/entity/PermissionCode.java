package com.ace999.trading.identity.entity;

import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.Stream;

public enum PermissionCode {
    USER_PROFILE_READ,
    ACCOUNT_READ,
    LEDGER_READ,
    MARKET_READ,
    ORDER_READ,
    ORDER_CREATE,
    ORDER_CANCEL,
    ORDER_MODIFY,
    DEPOSIT_CREATE,
    DEPOSIT_READ,
    WITHDRAWAL_CREATE,
    WITHDRAWAL_READ,
    WITHDRAWAL_CANCEL,
    FUNDING_REVIEW,
    FUNDING_SETTLE,
    ACCOUNT_TRANSFER,
    ORDER_SETTLE_ADMIN,
    KYC_SUBMIT,
    USER_PERMISSION_ADMIN,
    USER_STATUS_ADMIN;

    public static Set<String> allCodes() {
        return Stream.of(values()).map(Enum::name).collect(Collectors.toUnmodifiableSet());
    }
}

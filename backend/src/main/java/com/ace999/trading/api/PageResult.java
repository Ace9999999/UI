package com.ace999.trading.api;

import java.util.List;

public record PageResult<T>(List<T> items, int page, int size, long totalElements, int totalPages) {
    public PageResult {
        items = List.copyOf(items);
    }

    public static <T> PageResult<T> of(List<T> items, int page, int size, long totalElements, int totalPages) {
        return new PageResult<>(items, page, size, totalElements, totalPages);
    }
}

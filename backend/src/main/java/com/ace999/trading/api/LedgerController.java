package com.ace999.trading.api;
import com.ace999.trading.domain.LedgerEntryEntity;import com.ace999.trading.repository.LedgerRepository;import org.springframework.web.bind.annotation.*;import java.util.*;
@RestController @RequestMapping("/api/v1/users/{userId}/ledger") public class LedgerController {private final LedgerRepository repo;public LedgerController(LedgerRepository repo){this.repo=repo;}@GetMapping public ApiResponse<List<LedgerEntryEntity>> list(@PathVariable UUID userId){return ApiResponse.success(repo.findByUserIdOrderByCreatedAtDesc(userId));}}

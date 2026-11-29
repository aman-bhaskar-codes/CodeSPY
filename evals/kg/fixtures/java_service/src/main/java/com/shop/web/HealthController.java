package com.shop.web;

import com.shop.service.Audit;
import org.springframework.web.bind.annotation.*;

@RestController
public class HealthController {
    @GetMapping("/health")
    public String health() {
        Audit.record("health");
        return "ok";
    }
}

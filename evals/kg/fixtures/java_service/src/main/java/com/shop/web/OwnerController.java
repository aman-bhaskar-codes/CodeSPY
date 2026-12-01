package com.shop.web;

import com.shop.service.OwnerService;
import com.shop.service.Audit;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/owners")
public class OwnerController {
    private final OwnerService owners = new OwnerService();

    @GetMapping("/{id}")
    public String show(int id) {
        Audit.record("show");
        return owners.find(id);
    }

    @PostMapping
    public String create(String name) {
        Audit.record("create");
        return owners.register(name);
    }
}

package com.shop.web;

import com.shop.service.PetService;
import com.shop.service.Audit;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/pets")
public class PetController {
    private final PetService pets = new PetService();

    @GetMapping
    public String list() {
        Audit.record("pets");
        return pets.all();
    }
}

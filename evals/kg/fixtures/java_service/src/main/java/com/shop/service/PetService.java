package com.shop.service;

public class PetService {
    public String all() {
        return query();
    }

    private String query() {
        return "pets";
    }
}

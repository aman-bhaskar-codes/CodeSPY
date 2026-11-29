package com.shop.service;

public class OwnerService {
    public String find(int id) {
        return load(id);
    }

    public String register(String name) {
        return load(name.length());
    }

    private String load(int id) {
        return "owner";
    }
}

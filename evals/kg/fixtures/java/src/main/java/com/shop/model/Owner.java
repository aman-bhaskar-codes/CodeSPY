package com.shop.model;

public class Owner {
    private String name;

    public Owner(String name) {
        this.name = name;
    }

    public String getName() {
        return name;
    }

    public String label() {
        return Format.title(getName()); // expect: title=src/main/java/com/shop/model/Format.java::Format.title; getName=src/main/java/com/shop/model/Owner.java::Owner.getName
    }
}

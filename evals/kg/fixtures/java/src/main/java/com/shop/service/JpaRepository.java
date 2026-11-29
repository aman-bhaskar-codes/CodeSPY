package com.shop.service;

import com.shop.model.Owner;

public class JpaRepository implements Repository {
    @Override
    public Owner save(Owner owner) {
        return owner;
    }

    @Override
    public Owner find(String name) {
        return new Owner(name); // expect: Owner=src/main/java/com/shop/model/Owner.java::Owner
    }
}

package com.shop.service;

import com.shop.model.Owner;

public interface Repository {
    Owner save(Owner owner);

    Owner find(String name);
}

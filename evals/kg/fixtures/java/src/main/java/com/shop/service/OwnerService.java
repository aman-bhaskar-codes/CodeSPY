package com.shop.service;

import com.shop.model.Format;
import com.shop.model.Owner;
import java.util.List;

public class OwnerService {
    private final Repository repo = new JpaRepository(); // expect: JpaRepository=src/main/java/com/shop/service/JpaRepository.java::JpaRepository

    public Owner register(String name) {
        Owner owner = new Owner(name); // expect: Owner=src/main/java/com/shop/model/Owner.java::Owner
        validate(owner); // expect: validate=src/main/java/com/shop/service/OwnerService.java::OwnerService.validate
        return repo.save(owner); // expect: save=src/main/java/com/shop/service/Repository.java::Repository.save
    }

    public List<String> labels(List<Owner> owners) {
        System.out.println(owners.size()); // expect: println=external; size=external
        return List.of(Format.title("x")); // expect: of=external; title=src/main/java/com/shop/model/Format.java::Format.title
    }

    private void validate(Owner owner) {
        if (owner.getName() == null) { // expect: getName=src/main/java/com/shop/model/Owner.java::Owner.getName
            throw new IllegalArgumentException("name"); // expect: IllegalArgumentException=external
        }
    }
}

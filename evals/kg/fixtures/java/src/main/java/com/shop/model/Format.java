package com.shop.model;

public final class Format {
    private Format() {}

    public static String title(String raw) {
        return raw.trim().toUpperCase(); // expect: trim=external; toUpperCase=external
    }
}

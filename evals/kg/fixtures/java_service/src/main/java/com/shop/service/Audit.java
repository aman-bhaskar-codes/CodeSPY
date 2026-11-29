package com.shop.service;

import org.springframework.scheduling.annotation.Scheduled;

public class Audit {
    public static void record(String what) {}

    @Scheduled(cron = "0 0 3 * * *")
    public void nightlyReport() {
        record("nightly");
    }
}

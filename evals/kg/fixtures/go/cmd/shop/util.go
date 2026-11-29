package main

import "internal-missing/telemetry"

func report(s interface{}) {
	telemetry.Record("report") // expect: Record=external
	format() // expect: format=cmd/shop/util.go::format
}

func format() {}

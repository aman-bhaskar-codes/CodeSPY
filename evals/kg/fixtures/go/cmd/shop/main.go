package main

import (
	"fmt"
	"strings"

	"example.com/shop/internal/pricing"
	"example.com/shop/internal/store"
)

func main() {
	s := store.New() // expect: New=internal/store/store.go::New
	s.Put("a", "1") // expect: Put=internal/store/store.go::Store.Put
	total := pricing.Total([]int{1, 2}) // expect: Total=internal/pricing/pricing.go::Total
	fmt.Println(strings.ToUpper("x"), total) // expect: Println=external; ToUpper=external
	report(s) // expect: report=cmd/shop/util.go::report
	var c *store.Cache
	c.Warm(nil) // expect: Warm=internal/store/cache.go::Cache.Warm
	_ = c.Get("k") // expect: Get=internal/store/cache.go::Cache.Get
	_ = s.Get("a") // expect: Get=internal/store/store.go::Store.Get
	handler.ServeHTTP(nil, nil) // expect: ServeHTTP=external
}

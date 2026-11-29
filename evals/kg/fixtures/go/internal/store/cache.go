package store

type Cache struct{ hot map[string]string }

func (c *Cache) Get(id string) string {
	return c.hot[id]
}

func (c *Cache) Warm(keys []string) {
	for _, k := range keys {
		c.hot[k] = c.fetch(k) // expect: fetch=internal/store/cache.go::Cache.fetch
	}
	_ = len(keys) // expect: len=external
}

func (c *Cache) fetch(k string) string {
	return k
}

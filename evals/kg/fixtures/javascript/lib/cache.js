class Cache {
  get(key) {
    return this.store.get(key); // expect: get=external
  }

  warm(keys) {
    return keys.map((k) => this.get(k)); // expect: map=external; get=lib/cache.js::Cache.get
  }
}

module.exports = { Cache };

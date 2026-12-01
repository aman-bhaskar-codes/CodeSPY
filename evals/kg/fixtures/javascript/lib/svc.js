const db = require('./db'); // expect: require=external
const { save: persist } = require('./db'); // expect: require=external
const { Cache } = require('./cache'); // expect: require=external

class Service {
  load(id) {
    return db.find(id); // expect: find=lib/db.js::find
  }

  store(row) {
    return persist(row); // expect: persist=lib/db.js::save
  }

  cached() {
    return new Cache(); // expect: Cache=lib/cache.js::Cache
  }

  run() {
    return this.load(1); // expect: load=lib/svc.js::Service.load
  }
}

function start(app) {
  const svc = new Service(); // expect: Service=lib/svc.js::Service
  svc.run(); // expect: run=lib/svc.js::Service.run
  app.listen(3000); // expect: listen=external
}

module.exports = { Service, start };

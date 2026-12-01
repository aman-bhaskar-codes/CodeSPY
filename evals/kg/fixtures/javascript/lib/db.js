const crypto = require('crypto'); // expect: require=external

function find(id) {
  return { id, token: crypto.randomUUID() }; // expect: randomUUID=external
}

function save(row) {
  return normalise(row); // expect: normalise=lib/db.js::normalise
}

function normalise(row) {
  return JSON.stringify(row); // expect: stringify=external
}

module.exports = { find, save };

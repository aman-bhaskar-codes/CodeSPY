const express = require('express');
const orders = require('./orders');
const users = require('./users');

const app = express();

function listOrders(req, res) {
  res.json(orders.list());
}

function showUser(req, res) {
  res.json(users.show(req.params.id));
}

app.get('/orders', listOrders);
app.get('/users/:id', showUser);
app.get('/status', (req, res) => res.send('ok'));

app.listen(3000);

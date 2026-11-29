import { Cart } from "./models";
import { add } from "./math";

export function main(): number {
  const cart = new Cart(); // expect: Cart=src/models.ts::Cart
  cart.add({ id: "a", price: 2 }); // expect: add=src/models.ts::Cart.add
  console.log(add(1, 2)); // expect: log=external; add=src/math.ts::add
  return cart.total(); // expect: total=src/models.ts::Cart.total
}

export interface Item {
  id: string;
  price: number;
}

export class Cart {
  private items: Item[] = [];

  add(item: Item): void {
    this.items.push(item); // expect: push=external
  }

  total(): number {
    return sum(this.items.map((i) => i.price)); // expect: sum=src/math.ts::sum; map=external
  }
}

import { sum } from "./math";

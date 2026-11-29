export function sum(values: number[]): number {
  return values.reduce((a, b) => add(a, b), 0); // expect: reduce=external; add=src/math.ts::add
}

export function add(a: number, b: number): number {
  return a + b;
}

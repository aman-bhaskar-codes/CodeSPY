import { helper, Box } from "./a/one";

export function run(): number {
  const box = new Box();
  return helper() + box.open();
}

import { Cat } from "./models/cat";
import { Dog } from "./models/dog";
import { fmt, render } from "./util";

export function pet(animal: Cat): string {
  animal.save();
  return fmt(animal.speak());
}

export function walk(animal: Dog): string {
  animal.save();
  return render(animal.speak());
}

export function both(): string {
  const c = new Cat();
  const d = new Dog();
  return pet(c) + walk(d);
}

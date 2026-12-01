/**
 * The workbench asks for worker *URLs* and options, not worker objects. Vite only bundles a worker
 * entry it can see in `new Worker(new URL(...))`, so this class (named `Worker` on purpose) records the
 * URL that Vite rewrote and hands it back later.
 */
export class Worker {
  constructor(
    public readonly url: URL | string,
    public readonly options?: WorkerOptions,
  ) {}
}

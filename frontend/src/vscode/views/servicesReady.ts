let markReady!: () => void;

/** Settles once `initialize()` has finished: from then on the `vscode` API can be used. */
export const servicesReady: Promise<void> = new Promise((resolve) => {
  markReady = resolve;
});

export function markServicesReady(): void {
  markReady();
}

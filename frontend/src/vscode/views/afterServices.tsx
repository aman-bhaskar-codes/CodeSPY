import { useEffect, useState, type ReactNode } from "react";
import { servicesReady } from "./servicesReady";

const defaultReady = () => servicesReady;

/**
 * A restored workbench opens the secondary side bar while its services are still starting, so a view body is
 * created before the `vscode` API is usable; a child that touches it on mount would throw and leave the view
 * empty ("Drag a view here to display"). Mount the children only once the services answer.
 */
export function AfterServices({
  children,
  whenReady = defaultReady,
}: {
  children: ReactNode;
  whenReady?: () => Promise<unknown>;
}) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let live = true;
    void whenReady().then(() => live && setReady(true));
    return () => {
      live = false;
    };
  }, [whenReady]);
  return ready ? <>{children}</> : null;
}

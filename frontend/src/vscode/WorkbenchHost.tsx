import { useEffect, useRef } from "react";
import { bootWorkbench } from "./bootstrap";

/** Mounts the workbench's container in the page; a remount (after an access change) moves it, never restarts it. */
export function WorkbenchHost() {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const { element } = bootWorkbench({
      chat: new URLSearchParams(window.location.search).get("chat") === "1",
    });
    host.current?.replaceChildren(element);
  }, []);
  return <div ref={host} style={{ height: "100vh" }} />;
}

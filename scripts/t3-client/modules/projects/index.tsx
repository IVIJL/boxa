// Projekty: the picker's own page over T3. Its session never leaves its origin.
import { FolderIcon } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useSyncExternalStore } from "react";

import { SharedTooltipTrigger } from "../../components/ui/shared-tooltip";
import { readBoxaSendConfig } from "../send/config";
import { pickerAt } from "../send/picker";
import { isPanelOpen, readPanelMessage, setPanelOpen, subscribePanel } from "./panel";
import { BOXES, BUTTON_HINT, CLOSED_TITLE, FRAME_TITLE, PANEL_LABEL, PROJECTS } from "./texts";

const TAG_SHOWN_MS = 6_000;
const GREEN = "#0a9980";

/** Loads the page anew, because the picker may have just created the thread and its Project. */
function loadPath(path: string): void {
  if (location.pathname !== path) location.assign(path);
}

/** For every sidebar of T3. Nothing without the Lab's settings. */
export function BoxaProjectsButton() {
  if (!readBoxaSendConfig()?.picker) return null;
  return (
    <SharedTooltipTrigger
      label={BUTTON_HINT}
      render={
        <button
          type="button"
          data-boxa-picker
          aria-haspopup="dialog"
          className="mx-2.5 mt-1 mb-1.75 flex shrink-0 cursor-pointer items-center gap-2 overflow-hidden rounded-lg border px-2.5 py-1.75"
          style={{
            background: `${GREEN}18`,
            borderColor: `${GREEN}45`,
            font: "600 13px/18px system-ui",
          }}
          onClick={() => setPanelOpen(true)}
        />
      }
    >
      <FolderIcon className="size-4 shrink-0" color={GREEN} aria-hidden />
      {PROJECTS}
      <span className="ms-auto text-2xs opacity-70">{BOXES}</span>
    </SharedTooltipTrigger>
  );
}

/** Mounted once above every route, so the shortcut works everywhere and the panel outlives the server. */
export function BoxaProjects({ openPath = loadPath }: { openPath?: (path: string) => void }) {
  const picker = readBoxaSendConfig()?.picker ?? null;
  const open = useSyncExternalStore(subscribePanel, isPanelOpen);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- listens for the shortcut on the window while the app is mounted
  useEffect(() => {
    if (picker === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (!event.altKey || !event.shiftKey || event.code !== "KeyP" || event.repeat) return;
      event.preventDefault();
      setPanelOpen(true);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [picker]);
  return picker !== null && open ? <Panel picker={picker} openPath={openPath} /> : null;
}

function Panel({
  picker,
  openPath,
}: {
  readonly picker: string;
  readonly openPath: (path: string) => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const quitting = useRef(false);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- only showModal() makes the browser's dialog modal and remember the focus
  useLayoutEffect(() => {
    dialogRef.current?.showModal();
  }, []);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- listens to the picker's page while the panel is open
  useEffect(() => {
    const onMessage = (event: MessageEvent<unknown>) => {
      const frame = frameRef.current?.contentWindow;
      if (!frame || event.source !== frame || event.origin !== picker) return;
      const message = readPanelMessage(event.data);
      switch (message?.type) {
        case "quitting":
          quitting.current = true;
          break;
        case "quit-cancelled":
          quitting.current = false;
          break;
        case "close":
          dialogRef.current?.close();
          break;
        case "thread":
          dialogRef.current?.close();
          openPath(message.path);
          break;
        case "quit":
          if (message.tag !== null) {
            document.title = `Boxa T3 ${message.tag}`;
            setTimeout(() => {
              document.title = CLOSED_TITLE;
            }, TAG_SHOWN_MS);
          }
          window.close();
          break;
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [picker, openPath]);
  return (
    <dialog
      ref={dialogRef}
      aria-label={PANEL_LABEL}
      className="m-0 h-dvh max-h-none w-screen max-w-none border-0 bg-transparent p-0"
      onCancel={(event) => {
        if (quitting.current) event.preventDefault();
      }}
      onClose={() => {
        setPanelOpen(false);
        pickerAt(picker).refresh();
      }}
    >
      {/* oxlint-disable-next-line react/iframe-missing-sandbox -- the picker needs its own origin, whose storage and cookies hold the session */}
      <iframe
        ref={frameRef}
        title={FRAME_TITLE}
        referrerPolicy="no-referrer"
        className="block size-full border-0"
        src={`${picker}/`}
      />
    </dialog>
  );
}

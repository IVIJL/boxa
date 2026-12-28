import type { ComponentProps } from "react";

import { ProviderStatusBanner } from "../../components/chat/ProviderStatusBanner";
import { ASLEEP, STARTING } from "./texts";

/** A sleeping Boxa is no fault, so it gets one quiet line. Everything else is T3's own banner. */
export function BoxaStatusBanner(props: ComponentProps<typeof ProviderStatusBanner>) {
  const message = props.status?.message;
  if (message !== ASLEEP && message !== STARTING) return <ProviderStatusBanner {...props} />;
  return (
    <div
      role="status"
      className="mx-auto my-1.5 rounded-lg px-3 py-1.25 text-xs"
      style={{ background: "#193e36", color: "#c8f4e3" }}
    >
      {message}
    </div>
  );
}

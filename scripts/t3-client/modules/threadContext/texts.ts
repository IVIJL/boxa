// What the user reads from this module, in one place. Boxa's copy is Czech only.
import type { PromptCache } from "./threadContext.logic";

export const LOCALE = "cs-CZ";

export const CACHE_LABEL = "Cache · odhad";
export const JUST_EXPIRED = "Právě vypršela";
export const expiredAgo = (minutes: number): string =>
  `Vypršela před ${minutes >= 60 ? `${Math.floor(minutes / 60)} h` : `${minutes} min`}`;
export const timeLeft = (minutes: number, until: string): string => `${minutes} min · do ${until}`;
export const CACHE_SOURCE: Record<PromptCache["source"], string> = {
  expiry: "Čas z T3",
  ttl: "Doba platnosti z T3",
  assumed: "T3 neuvedlo dobu platnosti. Počítám s 1 hodinou.",
};

export const SCALE = "stupnice Boxy";
export const scaleWithWindow = (window: string): string => `${SCALE} · okno modelu ${window}`;

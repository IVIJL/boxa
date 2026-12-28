// What the user reads from this module, in one place. Boxa's copy is Czech only, with the words of the
// compiled Lab where it says the same.

export const startQuestion = (name: string, compose: boolean): string =>
  `Spustit Boxu „${name}“ pro terminál?${compose ? "\nSpustí se i nastavený Docker Compose." : ""}`;
export const CHECKING_BOXA = "Ověřuji Boxu pro terminál…";
export const STARTING_BOXA = "Spouštím Boxu pro terminál…";
export const NOT_RUN = "Terminál není připravený nebo se změnil. Příkaz se neodeslal.";

export const OPENING = "Otevírám terminál…";
export const REFUSED = "Boxa zůstala vypnutá, terminál se neotevřel.";
export const NOT_OPENED = "Terminál se neotevřel. Zkontroluj Boxu v Projektech.";
export const ENDED = "Terminál se hned ukončil. Zkontroluj Boxu v Projektech.";
export const HOW_TO_WRITE = "K psaní zprávy se vrátíš klávesou Esc nebo kliknutím.";
export const TERMINAL_LABEL = "Terminál Boxy";

// What the user reads from this module, in one place. Boxa's copy is Czech only, with the words of the
// compiled Lab where it says the same.

export const NOT_SENT = "Zpráva nebyla odeslána";
export const CHANGED =
  "Zpráva, agent nebo oprávnění se během ověřování Boxy změnily. Zkontroluj je a odešli zprávu znovu.";
export const MODE_CHANGED =
  "Oprávnění se změnila, než zpráva odešla. Zkontroluj režim na obrazovce a odešli ji znovu.";
export const LEFT = "Vlákno se během ověřování Boxy změnilo. Zpráva zůstala v jeho konceptu.";
export const NO_PROJECT = "Projekt vlákna nesouhlasí s vybranou Boxou.";
export const STARTING = "Připravuji Boxu a ověřuji agenta…";
export const ASLEEP = "Boxa spí. Spustí se při odeslání zprávy.";

export const OFFLINE = "T3 Lab se nespojilo se službou Boxy. Otevři Lab zástupcem a zkus to znovu.";
export const NO_ANSWER =
  "Vypršel čas čekání na Boxu. Zkontroluj Projekty a zkus zprávu odeslat znovu.";
export const TERMINAL_NO_ANSWER = "Terminál neodpovídá. Zkontroluj stav v Projektech.";
export const NOT_REGISTERED = "Projekt už není v nabídce Boxy. Otevři Projekty a zkontroluj ho.";

export const HIGHER_RUNNING =
  "Běžící úloha má vyšší oprávnění než režim na obrazovce, proto zpráva neodešla. Zařaď ji do fronty, nebo úlohu nejdřív zastav.";
export const SERVER_KEEPS_MODE =
  "Běžící úloha má vyšší oprávnění až do svého konce. Zastav ji, nebo počkej a odešli zprávu znovu.";
export const KEPT_WITH_QUEUE =
  "Oprávnění zůstávají, protože by s nimi začala i zpráva ve frontě. Zastav úlohu nebo odeber zprávu z fronty a pak je změň.";
export const HIGHER_ON_HOST =
  "Agent na HOST smí běžet nejvýš v režimu Auto. Zpráva nebyla odeslána.";
export const HIGHER_WITH_HOST_QUEUE =
  "S těmito oprávněními by začala i zpráva pro HOST ve frontě. Nejdřív ji odešli nebo odeber.";

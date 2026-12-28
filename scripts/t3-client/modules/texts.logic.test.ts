// Boxa's modules speak Czech, with the words of the compiled Lab where both say the same.
import { expect, it } from "vite-plus/test";

import * as projects from "./projects/texts";
import * as send from "./send/texts";
import * as terminal from "./terminal/texts";
import compiledLab from "./testing/compiled.js.txt?raw";
import * as context from "./threadContext/texts";

const sources = import.meta.glob<string>("./**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});
const { LOCALE: _, CACHE_SOURCE, expiredAgo, timeLeft, scaleWithWindow, ...contextTexts } = context;
const { startQuestion, ...terminalTexts } = terminal;
const texts = Object.entries({
  ...send,
  ...terminalTexts,
  question: startQuestion("shop", true),
  ...projects,
  ...contextTexts,
  ...CACHE_SOURCE,
  expired: expiredAgo(75),
  expiredNow: expiredAgo(2),
  left: timeLeft(4, "19:17"),
  scale: scaleWithWindow("1m"),
});
const ENGLISH =
  /\b(the|is|was|not|your|this|and|has|with|before|message|permissions|agent's|expired|ago|sent|asleep|window|projects|boxes)\b/i;

it.each(texts)("%s is Czech: %s", (_name, text) => {
  expect(text).not.toMatch(ENGLISH);
});

it("says the same as the compiled Lab", () => {
  const { ASLEEP, STARTING, OFFLINE, NO_ANSWER, NOT_REGISTERED, NO_PROJECT } = send;
  const { CHECKING_BOXA, STARTING_BOXA } = terminal;
  const { BUTTON_HINT, PROJECTS, BOXES, PANEL_LABEL, FRAME_TITLE, CLOSED_TITLE } = projects;
  const { CACHE_LABEL, JUST_EXPIRED } = context;
  const shared = [
    ASLEEP,
    STARTING,
    OFFLINE,
    NO_ANSWER,
    NOT_REGISTERED,
    NO_PROJECT,
    send.TERMINAL_NO_ANSWER,
    CHECKING_BOXA,
    STARTING_BOXA,
    BUTTON_HINT,
    PROJECTS,
    BOXES,
    PANEL_LABEL,
    FRAME_TITLE,
    CLOSED_TITLE,
    CACHE_LABEL,
    JUST_EXPIRED,
    ...Object.values(CACHE_SOURCE),
  ];
  for (const text of shared) expect(compiledLab).toContain(text);
});

it("has no text outside texts.ts, except the names of the Lab", () => {
  const found = Object.entries(sources)
    .filter(([file]) => !/\/(testing|texts\.ts$)|\.test\./.test(file))
    .flatMap(([file, source]) => {
      const code = source.replace(/\/\*[\s\S]*?\*\/|(^|\s)\/\/.*$/gm, "");
      const strings =
        code.match(/(["'`])[A-ZÁ-Ž][^"'`\n]* [^"'`\n]*\1|>\s*[A-ZÁ-Ž][\w ]*<\//g) ?? [];
      return strings
        .filter((text) => !/^["`]Boxa (Lab"|T3 \$)/.test(text))
        .map((text) => `${file}: ${text}`);
    });
  expect(Object.keys(sources).length).toBeGreaterThan(15);
  expect(found).toEqual([]);
});

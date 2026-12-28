// The first import of the app's entry, because T3 reads its settings as soon as it starts.
import { seedLook } from "./look";

seedLook(
  document.querySelector('meta[name="boxa-lab"]')?.getAttribute("content") ?? null,
  () => localStorage,
);

// The table of all rounds in times.jsonl. Fails if the prepared package is slower than the compiled client.
const { say, check, finish, lines, OUT, fs } = require("./lib.cjs");
const all = lines(OUT + "times.jsonl");
const VARIANTS = ["compiled", "without", "with"];
const METRICS = { wake: "/wake", visible: "Enter to a visible reaction", cli: "Enter to the CLI" };
const at = (sorted, share) => {
  const place = (sorted.length - 1) * share;
  const low = Math.floor(place);
  return sorted[low] + ((sorted[low + 1] ?? sorted[low]) - sorted[low]) * (place - low);
};
const of = (variant, what, metric) => all.filter((row) => row.variant === variant && row.what === what).map((row) => row[metric]).sort((a, b) => a - b);
const table = ["| Send | Client | Count | " + Object.values(METRICS).map((name) => name + ", median / worst ms").join(" | ") + " |", "| --- | --- | --- | --- | --- | --- |"];
for (const what of [...new Set(all.map((row) => row.what))]) {
  for (const variant of VARIANTS) {
    const cells = Object.keys(METRICS).map((metric) => {
      const values = of(variant, what, metric);
      return `${Math.round(at(values, 0.5))} / ${values.at(-1)}`;
    });
    table.push(`| ${what} | ${variant} | ${of(variant, what, "wake").length} | ${cells.join(" | ")} |`);
  }
}
say(table.join("\n"));
fs.writeFileSync(OUT + "times.md", table.join("\n") + "\n");

for (const what of [...new Set(all.map((row) => row.what))]) {
  check(`${what}: at least 10 of each`, VARIANTS.every((variant) => of(variant, what, "wake").length >= 10));
  for (const metric of Object.keys(METRICS)) {
    const [then, now] = [of("compiled", what, metric), of("with", what, metric)];
    // The spread is the middle half of the compiled client's times, and never less than a frame.
    const spread = Math.max(17, at(then, 0.75) - at(then, 0.25));
    const [before, after] = [at(then, 0.5), at(now, 0.5)];
    check(`${what}, ${METRICS[metric]}: not slower than the compiled client`, after <= before + spread, `${Math.round(before)} -> ${Math.round(after)} ms, spread ${Math.round(spread)}`);
  }
}
const late = (variant) => at(of(variant, "first send after 8 s", "wake"), 0.5);
check("the preparation is what makes the first /wake fast", late("with") < late("without") / 3, `${late("without")} -> ${late("with")} ms`);
finish();

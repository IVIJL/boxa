// Fills today's compiled Lab: threads of every kind through T3's protocol, the rest by hand in the page.
const lib = require("./lib.cjs");
const { withRpc, randomUUID, query, settledRuns, runs, say } = lib;
(async () => {
  await withRpc(async (rpc, dispatch) => {
    const config = await rpc("server.getConfig", {});
    const projects = Object.fromEntries(query("select workspace_root root,project_id id from projection_projects where deleted_at is null").map((row) => [row.root.split("/").pop(), row.id]));
    const boxa = (name, driver) => config.providers.map((entry) => entry.instanceId).find((id) => id.startsWith(driver + "-p") && config.settings.projectSettingsOverrides[projects[name]]?.providerInstances?.[id]?.enabled);
    const wanted = [
      ["Claude in Boxa", "sample", boxa("sample", "claudeAgent")], ["Codex in Boxa", "sample", boxa("sample", "codex")],
      ["Claude on HOST", "sample", "claudeAgent-host"], ["Codex on HOST", "sample", "codex-host"],
      ["Finished work", "sample", boxa("sample", "claudeAgent")],
      ["Claude asleep", "second", boxa("second", "claudeAgent")], ["Codex asleep", "second", boxa("second", "codex")],
    ];
    for (const [title, project, instanceId] of wanted) {
      const models = config.providers.find((entry) => entry.instanceId === instanceId).models.map((model) => model.slug);
      const model = instanceId.startsWith("codex") ? models[0] : models.find((slug) => /sonnet/.test(slug)) ?? models[0];
      const threadId = randomUUID();
      await dispatch({ type: "thread.create", createdBy: "user", creationSource: "web", threadId, projectId: projects[project], title, modelSelection: { instanceId, model }, runtimeMode: "approval-required", interactionMode: "default", branch: null, worktreePath: null });
      if (project === "sample") {
        await dispatch({ type: "message.dispatch", createdBy: "user", creationSource: "web", threadId, messageId: randomUUID(), text: "First message to " + title, attachments: [], dispatchMode: { type: "start_immediately" } });
        await settledRuns(threadId, 1);
      }
      if (title === "Finished work") await dispatch({ type: "thread.settle", threadId, settledAt: new Date().toISOString() });
      say(title, instanceId.replace(/-p.*/, "-p…"), model, runs(threadId).map((run) => run.status).join());
    }
    say("claude models", JSON.stringify(config.providers.find((entry) => entry.instanceId === "claudeAgent-host").models.map((model) => [model.slug, model.capabilities ?? null])).slice(0, 900));
  });
  process.exit(0);
})().catch((error) => { console.error(error); process.exit(1); });

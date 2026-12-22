// Run: node --test tests/shipping_flow.test.mjs
// Plays goblins-ship against scripted agents, programs and files. Nothing real starts.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { posix } from "node:path";
import { test } from "node:test";

const source = readFileSync(new URL("../goblins/workflows/goblins-ship.ts", import.meta.url), "utf8");
const code = stripTypeScriptTypes(source).replace(
  /^import (\{[^}]*\}) from "([^"]+)";$/gm,
  (_line, names, name) => `const ${names} = MODULES[${JSON.stringify(name)}];`,
);

const STOP = Symbol("stop");
const UNANSWERED = Symbol("unanswered");
const REPOSITORY = "owner/example-shop";
const PULL_URL = `https://github.com/${REPOSITORY}/pull/7`;
const FIRST = "a".repeat(40);
const SECOND = "b".repeat(40);
const THIRD = "c".repeat(40);
const FOURTH = "d".repeat(40);
const MERGED = "e".repeat(40);
const LIMIT = "the agent's turn was cut short: You've hit your weekly limit";
const COMMIT_ADDRESS = "https://shop.example/version";
const SETTINGS = {
  accounts: [
    { instanceId: "claudeAgent_one", model: "large" },
    { instanceId: "codex", model: "other" },
    { instanceId: "claudeAgent_two", model: "large" },
  ],
  projects: {
    shop: {
      folder: "/work/example-shop",
      repository: REPOSITORY,
      manager: "manager-chat",
      merge: "allowed",
      deploy: "automatic",
      live: { commit: COMMIT_ADDRESS },
    },
  },
};

const picture = (width) => {
  const bytes = Buffer.alloc(40);
  Buffer.from("89504e470d0a1a0a0000000d49484452", "hex").copy(bytes);
  bytes.writeUInt32BE(width, 16);
  return bytes;
};
const effect = (work) => ({
  *[Symbol.iterator]() {
    return yield work;
  },
});
const Effect = {
  fn: (body) => body,
  gen: (body) => ({ [Symbol.iterator]: body }),
  tryPromise: ({ try: work, catch: wrap }) =>
    effect(async () => {
      try {
        return await work();
      } catch (error) {
        throw wrap(error);
      }
    }),
};
const Schema = new Proxy({}, { get: () => () => ({}) });
const Schedule = { exponential: () => ({}) };
const none = { isSome: false };
const some = (value) => ({ isSome: true, value });
const Option = {
  isNone: (option) => !option.isSome,
  isSome: (option) => option.isSome,
  getOrElse: (option, other) => (option.isSome ? option.value : other()),
};

// T3 refuses an option it does not know, which would pause the run.
const TAKEN = {
  agent: ["brief", "returns", "model", "project", "environment", "thread", "issue", "timeout", "quiet", "title", "workspace", "runtimeMode", "interactionMode"],
  ask: ["title", "choices", "kind", "data", "links", "timeout"],
  step: ["returns", "retry"],
  wait: ["until", "timeout"],
  start: ["key", "subject"],
  withdraw: ["run", "name", "reason"],
};
const checkOptions = (call, options) => assert.deepEqual(Object.keys(options).filter((key) => !TAKEN[call].includes(key)), []);

/** Runs a generator and hands each promise it waits for back to it. */
async function drive(running) {
  const iterator = running[Symbol.iterator]();
  let next = iterator.next();
  while (!next.done) {
    let answer;
    try {
      answer = await next.value();
    } catch (error) {
      next = iterator.throw(error);
      continue;
    }
    next = iterator.next(answer);
  }
  return next.value;
}

/** One made-up computer: its files, GitHub, T3 and chats, and what every run did there. */
function world(script = {}) {
  const calls = [];
  const settings = structuredClone(script.settings ?? SETTINGS);
  Object.assign(settings.projects.shop, script.shop);
  for (const key of script.without ?? []) delete settings.projects.shop[key];
  const files = {
    "/home/.goblins-ship.json": JSON.stringify(settings),
    "/home/.goblins-inbox.json": JSON.stringify({ threadId: "inbox-chat" }),
    ...script.files,
  };
  const pull = { state: "OPEN", headRefOid: "", mergeable: "MERGEABLE", mergeStateStatus: "CLEAN", mergeCommit: null, ...script.pull };
  const state = { calls, files, settings, pull, created: script.created ?? false, sent: [], stored: undefined, chats: script.chats ?? {}, shown: script.shown ?? {}, others: script.others ?? [] };

  const gh = (args) => {
    const [group, action] = args;
    if (group === "api" && args[1].includes(`compare/main...`)) {
      if (pull.headRefOid === "") throw new Error("gh: Not Found (HTTP 404)");
      return "1";
    }
    if (group === "api") return JSON.stringify(script.changed ?? ["app/cart.js"]);
    if (action === "list") return JSON.stringify(state.created ? [{ url: PULL_URL, isDraft: false }] : []);
    if (action === "create") {
      state.created = true;
      return PULL_URL;
    }
    if (action === "view") return JSON.stringify(pull);
    if (action === "comment" || action === "ready") return "";
    if (action === "merge") {
      const refusal = script.refusals?.shift();
      if (refusal !== undefined) {
        Object.assign(pull, refusal.pull);
        throw new Error(refusal.reason ?? "not mergeable");
      }
      const wanted = args[args.indexOf("--match-head-commit") + 1];
      if (wanted !== pull.headRefOid) throw new Error("Head branch was modified");
      Object.assign(pull, { state: "MERGED", mergeCommit: { oid: MERGED } });
      return "";
    }
    throw new Error(`no script for gh ${args.join(" ")}`);
  };
  const t3 = (args) => {
    const [group, action, id] = args;
    if (group === "workflow") return JSON.stringify(state.shown[id] ?? { run: { runId: id, status: "waiting", endedAt: null }, steps: [] });
    if (action === "show") {
      const chat = state.chats[id];
      if (chat === undefined) throw new Error("No such thread");
      const { waits, ...thread } = chat;
      if (waits?.length) thread.pendingRequestCount = waits.shift();
      return JSON.stringify({ thread: { settled: false, pendingRequestCount: 0, worktreePath: null, ...thread } });
    }
    if (action === "send") {
      state.sent.push({ to: id, text: args[3] });
      return JSON.stringify({ delivery: script.deliveries?.shift() ?? "started" });
    }
    if (action === "configure") return "{}";
    throw new Error(`no script for t3 ${args.join(" ")}`);
  };
  const git = (args) => {
    const answer = script.copies?.[args[1]];
    if (answer === undefined) throw new Error("not a git repository");
    return args[2] === "status" ? answer.status : answer.log;
  };

  state.modules = {
    "node:child_process": {
      execFile: (program, args, options, done) => {
        calls.push({ program, args, options });
        try {
          if (program === "/t3/program") {
            assert.equal(args[0], "/t3/bin.mjs");
            assert.equal(options.env.ELECTRON_RUN_AS_NODE, "1");
            done(null, t3(args.slice(1)), "");
          } else done(null, (program === "git" ? git : gh)(args), "");
        } catch (error) {
          done(error, "", error.message);
        }
      },
    },
    "node:crypto": { createHash },
    "node:fs/promises": {
      mkdir: async () => undefined,
      access: async (path) => {
        if (script.copies?.[path] === undefined) throw new Error("ENOENT");
      },
      readFile: async (path) => {
        if (files[path] === undefined) throw Object.assign(new Error(`ENOENT ${path}`), { code: "ENOENT" });
        return files[path];
      },
    },
    "node:os": { homedir: () => "/home" },
    "node:path": { join: posix.join },
  };
  state.fetch = async (address) => {
    calls.push({ fetched: address });
    const body = script.answers?.length > 1 ? script.answers.shift() : script.answers?.[0];
    if (body === undefined) return { ok: true, text: async () => (pull.state === "MERGED" ? `{"commit":"${MERGED}"}` : "{}") };
    return { ok: true, text: async () => body };
  };
  return state;
}

const page = "https://shop.example/";
const JOB = { project: "shop", title: "Fix the cart total", brief: "The cart total is wrong.", files: ["app/cart.js"] };
const built = { summary: "The total is right.", tests: "12 passed", blocked: "" };
const passed = { commit: "", blocking: [], later: [] };
const blocker = (problem, file = "app/cart.js", failingCase = "two items show one price") => ({ file, problem, failingCase });

/** Plays one workflow of the file in that world until it ends or waits for an unscripted answer. */
async function play(state, { workflow: name = "goblins-ship", payload = JOB, agents = {}, answers = {}, checks = ["passing"], heads = [FIRST], runId = "run1", standing = [], steps = {}, maxSleeps = 400 } = {}) {
  const names = [];
  const slept = [];
  const started = [];
  const asked = {};
  const said = [];
  const pushes = [...heads];
  const definitions = [];
  const once = (step) => {
    assert.ok(!names.includes(step), `two steps are named ${step}`);
    names.push(step);
  };
  const attempt = async (options, body) => {
    const tries = 1 + (options.retry?.times ?? 0);
    for (let count = 1; ; count++) {
      try {
        const value = await drive(body);
        assert.doesNotThrow(() => JSON.stringify(value));
        return { outcome: "done", value };
      } catch (error) {
        if (count === tries) return { outcome: "failed", reason: error.message };
      }
    }
  };
  const T3 = {
    title: () => effect(async () => undefined),
    tags: () => effect(async () => undefined),
    subject: () => effect(async () => undefined),
    within: (pool, limit, body) =>
      effect(async () => {
        state.calls.push({ entered: pool, ...limit });
        const value = await drive(body);
        state.calls.push({ left: pool });
        return value;
      }),
    stop: (reason) => effect(async () => { throw { [STOP]: reason }; }),
    sleep: (step, length) =>
      effect(async () => {
        once(step);
        slept.push([step, length]);
        if (slept.length > maxSleeps) throw { [STOP]: "slept too often" };
      }),
    ask: (step, question) =>
      effect(async () => {
        once(step);
        checkOptions("ask", question);
        asked[step] = question;
        const answer = answers[step.replace(/-.*/, "")]?.shift();
        if (answer === undefined) throw { [UNANSWERED]: step };
        if (answer === "withdrawn") return none;
        if (answer.pull) Object.assign(state.pull, answer.pull);
        return answer.pull ? none : some(answer);
      }),
    pullRequests: {
      wait: (step, target, options) =>
        effect(async () => {
          once(step);
          checkOptions("wait", options);
          const now = standing.shift();
          if (now === "timeout") return none;
          if (options.until === "closed") return some({ state: "merged", checks: "passing" });
          return some(now ?? { state: "open", checks: checks.length > 1 ? checks.shift() : checks[0] });
        }),
    },
    start: (definition, payload, options) =>
      effect(async () => {
        checkOptions("start", options);
        if (!started.some((run) => run.key === options.key)) started.push({ workflow: definition.name, payload, key: options.key });
        return { runId: options.key };
      }),
    withdraw: (options) =>
      effect(async () => {
        checkOptions("withdraw", options);
        state.calls.push({ withdrawn: options });
        return "withdrawn";
      }),
    runs: ({ status }) => effect(async () => state.others.filter((run) => run.status === status)),
    store: {
      entry: () => ({
        update: (change) =>
          effect(async () => {
            state.stored = change(state.stored === undefined ? none : some(state.stored));
            return some(state.stored);
          }),
      }),
    },
  };
  T3.step = Object.assign(() => assert.fail("a plain step pauses the run in silence"), {
    try: (step, options, body) =>
      effect(async () => {
        once(step);
        checkOptions("step", options);
        if (steps[step] !== undefined) return steps[step];
        return attempt(options, body);
      }),
  });
  T3.agent = Object.assign(() => assert.fail("a plain agent pauses the run in silence"), {
    try: (step, options) =>
      effect(async () => {
        once(step);
        checkOptions("agent", options);
        said.push({ step, ...options });
        state.calls.push({ agent: step });
        assert.ok(options.timeout, `${step} has no time limit`);
        const isNew = options.thread === undefined;
        const thread = options.thread ?? { threadId: `chat-${step}` };
        if (!isNew) for (const key of ["project", "model", "title", "workspace", "runtimeMode"]) assert.equal(options[key], undefined);
        const kind = step.replace(/-again-\d+$/, "").replace(/-\d+(?=-|$)/g, "");
        const list = agents[step] ?? agents[kind];
        let reply = Array.isArray(list) ? list.shift() : list;
        if (reply === undefined && isNew) reply = "ready";
        if (reply === undefined) throw new Error(`no script for the agent step ${step}`);
        if (reply.failed) return { outcome: "failed", reason: reply.failed, thread };
        if (/^(build|fix)/.test(kind) && !isNew && reply.pushes !== false && pushes.length) state.pull.headRefOid = pushes.shift();
        if (reply.saves) Object.assign(state.files, reply.saves(options.brief));
        const { pushes: _pushes, saves: _saves, ...value } = typeof reply === "string" ? { reply } : reply;
        if (value.commit === "") value.commit = state.pull.headRefOid;
        return { outcome: "done", value: typeof reply === "string" ? reply : value, thread };
      }),
  });
  T3.workflow = (own, options, body) => {
    const definition = { name: own, options, body };
    definitions.push(definition);
    return definition;
  };
  const process = { execPath: "/t3/program", argv: ["/t3/program", "/t3/bin.mjs"], env: { KEEP: "yes" } };
  new Function("T3", "Effect", "Schema", "Option", "Schedule", "MODULES", "process", "fetch", code)(T3, Effect, Schema, Option, Schedule, state.modules, process, state.fetch);
  const definition = definitions.find((one) => one.name === name);
  const outcome = { names, slept, started, asked, said, definitions };
  const end = async (how, reason) => {
    if (definition.options.onEnd) await drive(definition.options.onEnd(payload, { id: runId, outcome: how, ...(reason === undefined ? {} : { reason }) }));
  };
  try {
    const result = await drive(definition.body(payload, { id: runId }));
    await end("completed");
    return { ...outcome, result };
  } catch (error) {
    if (error?.[UNANSWERED]) return { ...outcome, waiting: error[UNANSWERED], end };
    if (error?.[STOP] === undefined) throw error;
    await end("stopped", error[STOP]);
    return { ...outcome, stopped: error[STOP] };
  }
}

const merges = (state) => state.calls.filter(({ program, args }) => program === "gh" && args[1] === "merge");
const briefOf = (run, step) => run.said.find((call) => call.step === step).brief;
const told = (run) => run.started.filter(({ workflow }) => workflow === "goblins-ship-tell").map(({ payload }) => payload);

test("a change that passes the first time is merged at the reviewed commit and proven live", async () => {
  const state = world();
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Live: Fix the cart total/);
  assert.deepEqual(merges(state).map(({ args }) => args), [
    ["pr", "merge", PULL_URL, "--merge", "--match-head-commit", FIRST],
  ]);
});

test("the flow opens the pull request itself from the pushed branch", async () => {
  const state = world();
  await play(state, { agents: { build: built, review: passed } });
  const { args } = state.calls.find(({ args: used }) => used?.[1] === "create");
  assert.equal(args[args.indexOf("--title") + 1], JOB.title);
  assert.match(args[args.indexOf("--body") + 1], /The total is right[\s\S]*12 passed/);
  assert.ok(!args.join(" ").includes(JOB.brief));
});

test("an open pull request of the branch is used instead of a second one", async () => {
  const state = world({ created: true });
  await play(state, { agents: { build: built, review: passed } });
  assert.ok(!state.calls.some(({ args }) => args?.[1] === "create"));
});

test("an existing branch goes on with an amended brief", async () => {
  const state = world({ pull: { headRefOid: FIRST } });
  const run = await play(state, { payload: { ...JOB, branch: "ship/cart" }, agents: { build: { ...built, pushes: false }, review: passed } });
  assert.match(run.result.line, /^Live/);
  assert.equal(run.said[0].workspace.baseRef, "origin/ship/cart");
  assert.match(briefOf(run, "build"), /already holds earlier work/);
});

for (const branch of ["main", "--upload-pack=x", "a b"]) {
  test(`a run never builds on the branch name ${branch}`, async () => {
    const run = await play(world(), { payload: { ...JOB, branch } });
    assert.match(run.stopped, /branch/);
    assert.deepEqual(run.said, []);
  });
}

test("a builder that pushed nothing is asked once more, then its words are the reason", async () => {
  const state = world();
  const silent = { ...built, summary: "Looks fine already.", pushes: false };
  const run = await play(state, { agents: { build: silent, "build-nudge": silent } });
  assert.match(run.stopped, /pushed nothing[\s\S]*Looks fine already/);
});

test("a builder that cannot finish ends the run with its own reason", async () => {
  const run = await play(world(), { agents: { build: { ...built, blocked: "The total cannot be reproduced on main.", pushes: false } } });
  assert.match(run.stopped, /cannot be reproduced on main/);
});

test("only findings with a failing case block, the others go on the pull request for later", async () => {
  const state = world();
  const review = { commit: "", blocking: [{ file: "app/cart.js", problem: "name is unclear", failingCase: " " }], later: ["add a test for zero"] };
  const run = await play(state, { agents: { build: built, review } });
  assert.match(run.result.line, /^Live/);
  const { args } = state.calls.find(({ args: used }) => used?.[1] === "comment");
  assert.match(args.join(" "), /name is unclear[\s\S]*add a test for zero/);
  assert.match(run.result.line, /2 notes for a later version/);
});

test("a fix is rechecked in the same review chat against the earlier blockers and changed lines only", async () => {
  const state = world({ changed: ["app/cart.js"] });
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: {
      build: built,
      review: [{ ...passed, blocking: [blocker("tax is lost")] }, { ...passed, blocking: [blocker("old menu is slow", "app/menu.js")] }],
      fix: { summary: "fixed", rejected: [] },
    },
  });
  assert.match(run.result.line, /^Live/);
  assert.equal(merges(state)[0].args.at(-1), SECOND);
  assert.match(briefOf(run, "review-2"), /tax is lost/);
  assert.match(briefOf(run, "review-2"), new RegExp(`${FIRST}\\.\\.\\.${SECOND}`));
  assert.equal(run.said.filter(({ step }) => step.startsWith("review-chat")).length, 1);
  assert.match(state.calls.filter(({ args }) => args?.[1] === "comment").at(-1).args.join(" "), /old menu is slow/);
});

test("a new finding still blocks when GitHub cut the list of changed files short", async () => {
  const state = world({ changed: Array.from({ length: 300 }, (_, index) => `app/${index}.js`) });
  const run = await play(state, {
    heads: [FIRST, SECOND, THIRD],
    agents: { build: built, fix: { summary: "fixed", rejected: [] }, review: [{ ...passed, blocking: [blocker("tax is lost")] }, { ...passed, blocking: [blocker("the menu broke", "app/menu.js")] }, passed] },
  });
  assert.match(briefOf(run, "fix-2"), /the menu broke/);
});

test("the reviewer never works in the builder's chat", async () => {
  const run = await play(world(), { agents: { build: built, review: passed } });
  const chat = (step) => run.said.find((call) => call.step === step).thread.threadId;
  assert.notEqual(chat("build"), chat("review-1"));
});

test("three fix rounds are the most, then the run stops and names what is open", async () => {
  const state = world();
  const run = await play(state, {
    heads: [FIRST, SECOND, THIRD, FOURTH],
    agents: { build: built, review: { ...passed, blocking: [blocker("tax is lost")] }, fix: { summary: "tried", rejected: [] } },
  });
  assert.match(run.stopped, /three fix rounds[\s\S]*tax is lost/);
  assert.equal(run.said.filter(({ step }) => step.startsWith("fix-")).length, 3);
  assert.deepEqual(merges(state), []);
});

test("failing checks go back to the builder before any review", async () => {
  const run = await play(world(), { heads: [FIRST, SECOND], checks: ["failing", "passing"], agents: { build: built, fix: { summary: "fixed", rejected: [] }, review: passed } });
  assert.match(run.result.line, /^Live/);
  assert.match(briefOf(run, "fix-1"), /checks fail/);
  assert.ok(run.names.indexOf("fix-1") < run.names.indexOf("review-chat"));
});

test("checks that never finish end the run with that reason", async () => {
  const run = await play(world(), { standing: ["timeout"], agents: { build: built } });
  assert.match(run.stopped, /checks did not finish/);
});

test("a fix that changed nothing and gave no reason ends with the builder's words", async () => {
  const run = await play(world(), { agents: { build: built, review: { ...passed, blocking: [blocker("tax is lost")] }, fix: { summary: "Nothing to do.", rejected: [], pushes: false } } });
  assert.match(run.stopped, /changed nothing[\s\S]*Nothing to do/);
});

const dispute = () => ({
  build: built,
  review: [{ ...passed, blocking: [blocker("tax is lost")] }, { ...passed, blocking: [blocker("tax is lost")] }],
  fix: { summary: "No.", rejected: ["tax is added at checkout"], pushes: false },
});

test("a builder and reviewer who disagree become a question for the manager, not a dead stop", async () => {
  const run = await play(world(), { agents: dispute() });
  assert.equal(run.waiting, "ruling-2");
  assert.match(briefOf(run, "review-2"), /tax is added at checkout/);
  const [message] = told(run);
  assert.equal(message.question, "ruling-2");
  assert.match(message.text, /tax is lost[\s\S]*tax is added at checkout/);
});

test("a ruling to accept the code merges it and keeps the finding for later", async () => {
  const state = world();
  const run = await play(state, { agents: dispute(), answers: { ruling: [{ choice: "Accept" }] } });
  assert.match(run.result.line, /^Live/);
  assert.equal(merges(state).length, 1);
});

test("a ruling to fix sends the builder back with it", async () => {
  const agents = dispute();
  agents.fix = [agents.fix, { summary: "fixed", rejected: [] }];
  agents.review.push(passed);
  const run = await play(world(), { heads: [FIRST, SECOND], agents, answers: { ruling: [{ choice: "Fix" }] } });
  assert.match(run.result.line, /^Live/);
  assert.match(briefOf(run, "fix-2"), /manager decided/);
});

test("a review of another commit is asked again and never merged", async () => {
  const state = world();
  const run = await play(state, { agents: { build: built, review: { ...passed, commit: SECOND }, "review-commit": { ...passed, commit: SECOND } } });
  assert.match(run.stopped, /did not check/);
  assert.deepEqual(merges(state), []);
});

test("without a stored merge permission the run asks, tells the manager and merges after the yes", async () => {
  const state = world({ without: ["merge"] });
  const agents = { build: built, review: passed };
  const waiting = await play(state, { agents });
  assert.equal(waiting.waiting, "yes-1-aaaaaaa");
  assert.deepEqual(merges(state), []);
  const [message] = told(waiting);
  assert.equal(message.question, "yes-1-aaaaaaa");
  assert.match(message.text, new RegExp(`${PULL_URL}[\\s\\S]*aaaaaaa`));
  assert.ok(waiting.started.some(({ workflow }) => workflow === "goblins-ship-watch"));
  const answered = await play(world({ without: ["merge"] }), { agents, answers: { yes: [{ choice: "Merge" }] } });
  assert.match(answered.result.line, /^Live/);
});

test("a yes is only good for the commit it was given for", async () => {
  const state = world({ without: ["merge"], refusals: [{ pull: { headRefOid: SECOND } }] });
  const run = await play(state, { agents: { build: built, review: passed }, answers: { yes: [{ choice: "Merge" }] } });
  assert.equal(run.waiting, "yes-2-bbbbbbb");
  assert.ok(run.names.includes("review-2"));
});

test("merge permission taken back during the run is respected", async () => {
  const state = world();
  const review = { ...passed, saves: () => {
    delete state.settings.projects.shop.merge;
    return { "/home/.goblins-ship.json": JSON.stringify(state.settings) };
  } };
  const run = await play(state, { agents: { build: built, review } });
  assert.equal(run.waiting, "yes-1-aaaaaaa");
});

test("hold ends the run without a merge and says how to go on", async () => {
  const state = world({ without: ["merge"] });
  const run = await play(state, { agents: { build: built, review: passed }, answers: { yes: [{ choice: "Hold" }] } });
  assert.match(run.stopped, /hold[\s\S]*ship\/fix-the-cart-total-run1/i);
  assert.deepEqual(merges(state), []);
});

test("a changed ask at the question goes back to the builder and is reviewed and asked again", async () => {
  const run = await play(world({ without: ["merge"] }), {
    heads: [FIRST, SECOND],
    agents: { build: built, review: passed, fix: { summary: "added", rejected: [] } },
    answers: { yes: [{ choice: "Change", reason: "Show the tax too" }] },
  });
  assert.equal(run.waiting, "yes-2-bbbbbbb");
  assert.match(briefOf(run, "fix-1"), /Show the tax too/);
  assert.match(briefOf(run, "review-2"), /Show the tax too/);
});

test("a part of the changed ask that is still missing blocks the merge", async () => {
  const state = world({ without: ["merge"] });
  const missing = { ...passed, blocking: [blocker("the tax is still missing", "")] };
  const run = await play(state, {
    heads: [FIRST, SECOND, THIRD],
    agents: { build: built, review: [passed, missing, passed], fix: { summary: "added", rejected: [] } },
    answers: { yes: [{ choice: "Change", reason: "Show the tax too" }] },
  });
  assert.match(briefOf(run, "fix-2"), /the tax is still missing/);
});

test("a changed ask the builder did not act on ends with that ask as open", async () => {
  const run = await play(world({ without: ["merge"] }), {
    agents: { build: built, review: passed, fix: { summary: "Nothing to do.", rejected: [], pushes: false } },
    answers: { yes: [{ choice: "Change", reason: "Show the tax too" }] },
  });
  assert.match(run.stopped, /Nothing to do[\s\S]*Show the tax too/);
});

test("a pull request merged elsewhere at the reviewed commit goes on to the live check", async () => {
  const state = world({ without: ["merge"] });
  const run = await play(state, { agents: { build: built, review: passed }, answers: { yes: [{ pull: { state: "MERGED", mergeCommit: { oid: MERGED } } }] } });
  assert.match(run.result.line, /^Live/);
  assert.deepEqual(merges(state), []);
});

for (const [name, pull, reason] of [
  ["merged elsewhere at another commit", { state: "MERGED", headRefOid: SECOND, mergeCommit: { oid: MERGED } }, /merged another way/],
  ["closed elsewhere", { state: "CLOSED" }, /closed/],
]) {
  test(`a pull request ${name} ends the run instead of waiting on`, async () => {
    const run = await play(world({ without: ["merge"] }), { agents: { build: built, review: passed }, answers: { yes: [{ pull }] } });
    assert.match(run.stopped, reason);
  });
}

test("the watcher closes the question once the pull request is merged or closed", async () => {
  const state = world();
  await play(state, { workflow: "goblins-ship-watch", payload: { run: "run1", question: "yes-1-aaaaaaa", folder: "/work/example-shop", url: PULL_URL } });
  assert.deepEqual(state.calls.find(({ withdrawn }) => withdrawn).withdrawn, { run: "run1", name: "yes-1-aaaaaaa", reason: "The pull request was merged or closed elsewhere." });
});

test("the watcher ends when the question was answered", async () => {
  const state = world({ shown: { run1: { run: { endedAt: null }, steps: [{ name: "yes-1-aaaaaaa", status: "completed" }] } } });
  const run = await play(state, { workflow: "goblins-ship-watch", standing: ["timeout"], payload: { run: "run1", question: "yes-1-aaaaaaa", folder: "/work/example-shop", url: PULL_URL } });
  assert.equal(run.stopped, undefined);
  assert.ok(!state.calls.some(({ withdrawn }) => withdrawn));
});

test("a branch that conflicts at the merge goes back to the builder", async () => {
  const state = world({ refusals: [{ pull: { mergeable: "CONFLICTING" } }] });
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: passed, fix: { summary: "merged main", rejected: [], saves: () => { state.pull.mergeable = "MERGEABLE"; return {}; } } },
  });
  assert.match(run.result.line, /^Live/);
  assert.match(briefOf(run, "fix-1"), /Merge main into the branch/);
  assert.equal(merges(state).at(-1).args.at(-1), SECOND);
});

test("a merge GitHub refuses ends with GitHub's reason", async () => {
  const run = await play(world({ refusals: Array(9).fill({ reason: "a review from the owner is required" }) }), { agents: { build: built, review: passed } });
  assert.match(run.stopped, /a review from the owner is required/);
});

test("merges in one repository take turns", async () => {
  const state = world();
  await play(state, { agents: { build: built, review: passed } });
  const entered = state.calls.findIndex((call) => call.entered);
  assert.deepEqual(state.calls[entered], { entered: `goblins-ship ${REPOSITORY}`, limit: 1 });
  assert.ok(state.calls.findIndex(({ args }) => args?.[1] === "merge") > entered);
  assert.ok(state.calls.findIndex((call) => call.left) > state.calls.findIndex(({ args }) => args?.[1] === "merge"));
});

test("a package waiting for a release is never called live", async () => {
  const run = await play(world({ shop: { deploy: "release" } }), { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged, waiting for release/);
});

test("without a live check in the settings the run says merged, not proven live", async () => {
  const run = await play(world({ without: ["live"] }), { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged, not proven live/);
});

for (const [name, answers] of [
  ["never names the merged commit", ["{}"]],
  ["already named it before the merge", [MERGED]],
]) {
  test(`an address that ${name} proves nothing`, async () => {
    const run = await play(world({ answers }), { agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged, not proven live/);
  });
}

const look = (saves, isLive = true) => ({ isLive, address: `${page}cart`, seen: "The total is right.", saves });
const bothPictures = (brief) => {
  const [phone, desktop] = brief.match(/\/home\/\S+\.png/g);
  return { [phone]: picture(390), [desktop]: picture(1280) };
};

test("a page is live only with real pictures of it", async () => {
  const run = await play(world({ shop: { live: { page } } }), { agents: { build: built, review: passed, live: look(bothPictures) } });
  assert.match(run.result.line, /^Live/);
  assert.deepEqual(run.result.pictures, ["/home/.goblins-ship/run1/look-1-phone.png", "/home/.goblins-ship/run1/look-1-desktop.png"]);
});

for (const [name, saves] of [
  ["no picture", () => ({})],
  ["a text file named as a picture", (brief) => Object.fromEntries(brief.match(/\/home\/\S+\.png/g).map((path) => [path, Buffer.from("a picture of the page, honestly, it is right here")]))],
  ["a picture that is too narrow", (brief) => Object.fromEntries(brief.match(/\/home\/\S+\.png/g).map((path) => [path, picture(200)]))],
]) {
  test(`${name} is no proof that a page is live`, async () => {
    const run = await play(world({ shop: { live: { page } } }), { agents: { build: built, review: passed, live: look(saves) } });
    assert.match(run.result.line, /^Merged, not proven live/);
    assert.equal(run.said.filter(({ step }) => /^live-\d/.test(step)).length, 4);
  });
}

test("a page elsewhere is no proof", async () => {
  const run = await play(world({ shop: { live: { page } } }), { agents: { build: built, review: passed, live: { ...look(bothPictures), address: "http://localhost:3000/cart" } } });
  assert.match(run.result.line, /^Merged, not proven live/);
});

test("deploy instructions are carried out inside the merge lock and its version is read back", async () => {
  const state = world({ shop: { deploy: "Run the deploy script." }, answers: ["1.4.0", "1.5.0"] });
  const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Live/);
  assert.match(briefOf(run, "deploy"), new RegExp(`${MERGED}[\\s\\S]*Run the deploy script`));
  const at = (found) => state.calls.findIndex(found);
  assert.ok(at((call) => call.entered) < at((call) => call.agent === "deploy"));
  assert.ok(at((call) => call.agent === "deploy") < at((call) => call.left));
});

test("a deploy that failed is reported as merged, not proven live", async () => {
  const run = await play(world({ shop: { deploy: "Run the deploy script." } }), { agents: { build: built, review: passed, deploy: { isDone: false, version: "", problem: "The host is down." } } });
  assert.match(run.result.line, /^Merged, not proven live[\s\S]*The host is down/);
});

test("a spent account waits and goes on in the same chat, once", async () => {
  const run = await play(world(), { agents: { build: [{ failed: LIMIT }, { failed: LIMIT }, built], review: passed } });
  assert.match(run.result.line, /^Live/);
  const turns = run.said.filter(({ step }) => /^build(-again|$)/.test(step));
  assert.equal(new Set(turns.map(({ thread }) => thread.threadId)).size, 1);
  assert.match(turns[1].brief, /do nothing twice/i);
  assert.equal(told(run).filter(({ text }) => /usage/.test(text)).length, 1);
  assert.deepEqual(run.slept.slice(0, 2).map(([, length]) => length), ["1 hour", "1 hour"]);
});

test("a run that is not urgent never takes another account", async () => {
  const state = world();
  await play(state, { agents: { build: [{ failed: LIMIT }, built], review: passed } });
  assert.ok(!state.calls.some(({ args }) => args?.includes("configure")));
});

test("an urgent run moves the same chat to the next account the project allows", async () => {
  const state = world({ shop: { never: ["codex"] } });
  state.settings.accounts[2].options = [{ id: "effort", value: "high" }];
  state.files["/home/.goblins-ship.json"] = JSON.stringify(state.settings);
  const run = await play(state, { payload: { ...JOB, urgent: true }, agents: { build: [{ failed: LIMIT }, built], review: passed } });
  assert.match(run.result.line, /^Live/);
  const moved = state.calls.filter(({ args }) => args?.includes("configure")).map(({ args }) => args.slice(1));
  assert.deepEqual(moved, [["thread", "configure", "chat-build-chat", "--provider", "claudeAgent_two", "--model", "large", "--option", "effort=high", "--json"]]);
  assert.ok(!run.slept.some(([step]) => step.startsWith("build")));
});

test("an unpaid bill is not a usage wait", async () => {
  const run = await play(world(), { agents: { build: [{ failed: "cut short: usage limit reached, payment past due" }] } });
  assert.match(run.stopped, /payment past due/);
});

test("work starts in an opened chat, so T3's second try can never start it twice", async () => {
  const run = await play(world({ shop: { live: { page }, deploy: "Run it." } }), { agents: { build: built, review: passed, deploy: { isDone: true, version: "", problem: "" }, live: look(bothPictures) } });
  for (const call of run.said.filter(({ thread }) => thread === undefined)) assert.match(call.brief, /Reply with the word ready/);
});

test("runs that share files take turns and the manager hears why", async () => {
  const others = [{ id: "other", status: "waiting" }];
  const state = world({ others });
  state.stored = { other: { repository: REPOSITORY, files: ["app"] }, gone: { repository: REPOSITORY, files: [] } };
  const run = await play(state, { agents: { build: built, review: passed }, maxSleeps: 1 });
  assert.equal(run.stopped, "slept too often");
  assert.deepEqual(run.said, []);
  assert.match(told(run)[0].text, /other[\s\S]*same files/);
  others.length = 0;
  const free = await play(state, { runId: "run2", agents: { build: built, review: passed } });
  assert.match(free.result.line, /^Live/);
  assert.deepEqual(Object.keys(state.stored), ["run2"]);
});

for (const [name, held, isShared] of [
  ["another folder", ["docs"], false],
  ["a longer name", ["app/cart.json"], false],
  ["a pattern over the folder", ["app/*.js"], true],
  ["no list, which means everything", [], true],
]) {
  test(`${name} ${isShared ? "counts" : "does not count"} as shared files`, async () => {
    const state = world({ others: [{ id: "other", status: "paused" }] });
    state.stored = { other: { repository: REPOSITORY, files: held } };
    const run = await play(state, { agents: { build: built, review: passed }, maxSleeps: isShared ? 1 : 400 });
    assert.equal(run.said.length === 0, isShared);
  });
}

for (const [name, change, reason] of [
  ["an unknown project", { payload: { ...JOB, project: "other" } }, /no project named other/],
  ["the inbox as manager", { shop: { manager: "inbox-chat" } }, /inbox/],
  ["a misspelt setting", { shop: { nevr: ["codex"] } }, /nevr/],
  ["a builder it must never use", { shop: { never: ["codex"], builder: { instanceId: "codex", model: "other" } } }, /never/],
  ["another word for merge", { shop: { merge: "yes" } }, /merge/],
  ["a live address that is no address", { shop: { live: { page: "shop.example" } } }, /live\.page/],
  ["a misspelt live check", { shop: { live: { pages: page } } }, /pages/],
  ["no account left", { shop: { never: ["codex", "claudeAgent"] } }, /account/],
]) {
  test(`settings with ${name} stop the run before anything starts`, async () => {
    const run = await play(world({ shop: change.shop }), { payload: change.payload ?? JOB });
    assert.match(run.stopped, reason);
    assert.deepEqual(run.said, []);
  });
}

const note = { project: "shop", run: "run1", title: JOB.title, text: "Waiting for a yes.", question: "", outcome: "" };
const manager = (more = {}) => ({ "manager-chat": { settled: true, ...more } });

test("a message is held while the manager has an open question, then sent once", async () => {
  const state = world({ chats: manager({ waits: [1, 1, 0] }) });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: note });
  assert.equal(state.sent.length, 1);
  assert.equal(run.slept.length, 2);
  assert.equal(state.sent[0].to, "manager-chat");
  assert.match(state.sent[0].text, /Waiting for a yes/);
});

test("a message T3 took as an answer is followed by a correction", async () => {
  const state = world({ chats: manager(), deliveries: ["answered", "started"] });
  await play(state, { workflow: "goblins-ship-tell", payload: note });
  assert.equal(state.sent.length, 2);
  assert.match(state.sent[1].text, /not the owner's answer/);
});

test("a message is never sent to the inbox, even if the settings change later", async () => {
  const state = world({ shop: { manager: "inbox-chat" }, chats: { "inbox-chat": {} } });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: note, maxSleeps: 3 });
  assert.deepEqual(state.sent, []);
  assert.equal(run.slept.length, 4);
});

test("a request for a yes is dropped once the question is closed", async () => {
  const steps = [{ name: "yes-1-aaaaaaa", kind: "ask", status: "completed" }];
  const state = world({ chats: manager(), shown: { run1: { run: { endedAt: null }, steps } } });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, question: "yes-1-aaaaaaa" } });
  assert.deepEqual(state.sent, []);
});

test("a request for a yes says how to answer", async () => {
  const state = world({ chats: manager() });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, question: "yes-1-aaaaaaa" } });
  assert.match(state.sent[0].text, /workflow signal[\s\S]*--run run1 --wait yes-1-aaaaaaa/);
});

const ended = (status, result = null, steps = []) => ({ run1: { run: { runId: "run1", status, result, endedAt: "2030-01-01" }, steps } });

test("every ending reports to the manager, also a cancel in the middle of a wait", async () => {
  const done = await play(world(), { agents: { build: built, review: passed } });
  const stopped = await play(world(), { agents: { build: { ...built, blocked: "no" } } });
  const waiting = await play(world({ without: ["merge"] }), { agents: { build: built, review: passed } });
  await waiting.end("cancelled", "a newer ask");
  for (const [run, outcome] of [[done, "completed"], [stopped, "stopped"], [waiting, "cancelled"]]) {
    assert.deepEqual(told(run).filter((message) => message.outcome).map((message) => message.outcome), [outcome]);
  }
  assert.equal(told(waiting).at(-1).text, "a newer ask");
});

test("the last message carries the result line and the pictures", async () => {
  const state = world({ chats: manager(), shown: ended("completed", { line: "Live: Fix the cart total.", pictures: ["/home/look.png"] }) });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /Live: Fix the cart total\.[\s\S]*\/home\/look\.png/);
});

test("an ending read before T3 wrote it down is read again", async () => {
  const state = world({ chats: manager() });
  const [early, written] = [{ run: { endedAt: null, result: null }, steps: [] }, ended("completed", { line: "Live: Fix the cart total." }).run1];
  const reads = [early, early];
  Object.defineProperty(state.shown, "run1", { get: () => reads.shift() ?? written });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /Live: Fix the cart total/);
});

test("an ending without a reason still says where it ended", async () => {
  const state = world({ chats: manager(), shown: ended("cancelled", null, [{ name: "review-1", kind: "agent", status: "failed", threadId: null }]) });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "cancelled" } });
  assert.match(state.sent[0].text, /Cancelled[\s\S]*no reason[\s\S]*review-1/i);
});

test("an ending names unsaved work and the chats to settle, and reminds once", async () => {
  const steps = [
    { name: "build-chat", kind: "agent", status: "completed", attempts: 2, threadId: "chat-build" },
    { name: "build", kind: "agent", status: "completed", attempts: 1, threadId: "chat-build" },
    { name: "review-chat", kind: "agent", status: "completed", attempts: 1, threadId: "chat-review" },
  ];
  const lost = `workflow:${createHash("sha256").update("run1/build-chat/0").digest("hex")}`;
  const state = world({
    shown: ended("cancelled", null, steps),
    chats: { ...manager(), "chat-build": { worktreePath: "/copies/build" }, "chat-review": { worktreePath: "/copies/review", settled: true }, [lost]: {} },
    copies: { "/copies/build": { status: " M app/cart.js\n?? notes.txt", log: "abc work" }, "/copies/review": { status: "", log: "" } },
  });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "stopped by hand", outcome: "cancelled" } });
  const [first, second] = state.sent;
  assert.match(first.text, /\/copies\/build[^\n]*2 unsaved files[^\n]*1 commit/);
  assert.ok(!first.text.includes("/copies/review"));
  assert.match(first.text, new RegExp(`settle[\\s\\S]*chat-build[\\s\\S]*${lost}`, "i"));
  assert.ok(!first.text.includes("chat-review"));
  assert.match(second.text, /still[\s\S]*chat-build/i);
  assert.equal(state.sent.length, 2);
  assert.ok(!state.calls.some(({ program, args }) => program === "git" && !["status", "log"].includes(args[2])));
});

test("a work copy that cannot be read is named, never called clean", async () => {
  const steps = [{ name: "build-chat", kind: "agent", status: "completed", attempts: 1, threadId: "chat-build" }];
  const state = world({ shown: ended("stopped", null, steps), chats: { ...manager(), "chat-build": { worktreePath: "/copies/build", settled: true } }, copies: { "/copies/build": {} } });
  state.modules["node:child_process"].execFile = ((real) => (program, args, options, done) => (program === "git" ? done(new Error("locked"), "", "locked") : real(program, args, options, done)))(state.modules["node:child_process"].execFile);
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "why", outcome: "stopped" } });
  assert.match(state.sent[0].text, /\/copies\/build[^\n]*could not be checked/);
});

test("the file names no project, person, path or account", () => {
  assert.ok(!/\b[a-z]:\\|\/users\/|\/home\/|github\.com\/\w|@[a-z]+\.[a-z]/i.test(source));
});

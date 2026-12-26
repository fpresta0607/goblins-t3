// Run: node --test tests/shipping_flow.test.mjs
// Plays goblins-ship against scripted agents, programs and files. Nothing real starts.
import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { posix } from "node:path";
import { PassThrough } from "node:stream";
import { test } from "node:test";

const source = readFileSync(new URL("../goblins/workflows/goblins-ship.ts", import.meta.url), "utf8");
const code = stripTypeScriptTypes(source).replace(
  /^import (\{[^}]*\}) from "([^"]+)";$/gm,
  (_line, names, name) => `const ${names} = MODULES[${JSON.stringify(name)}];`,
);

const load = new Function("T3", "Effect", "Schema", "Option", "Schedule", "MODULES", "process", "fetch", code);

const STOP = Symbol("stop");
const UNANSWERED = Symbol("unanswered");
const INTERRUPTED = Symbol("interrupted");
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
    { instanceId: "claudeAgent_one", model: "large", small: "tiny" },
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

const OURS = { url: PULL_URL, isDraft: false, baseRefName: "main", isCrossRepository: false };
const BUCKETS = { failing: ["fail"], cancelled: ["cancel"], pending: ["pending"] };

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
  promise: effect,
  mapError: (work, change) =>
    effect(async () => {
      try {
        return await drive(work);
      } catch (error) {
        throw change(error);
      }
    }),
  tryPromise: ({ try: work, catch: wrap }) =>
    effect(async () => {
      try {
        return await work();
      } catch (error) {
        throw wrap(error);
      }
    }),
};
const TAKES_ANYTHING = () => ({});
const schemas = {
  String: { check: (filter) => ({ refusal: filter() }) },
  makeFilter: (filter) => filter,
  decodeUnknownEffect: ({ refusal }) => () => effect(async () => { throw { issue: refusal }; }),
  middlewareEncoding: (encoding) => () => ({ encoding }),
};
const Schema = new Proxy(schemas, { get: (known, name) => known[name] ?? TAKES_ANYTHING });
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

/** T3 keeps 8,000 characters of a step's result and gives a longer one back as cut text. */
const asShown = ({ steps, ...shown }) => ({
  ...shown,
  steps: steps.map((one) => {
    const text = JSON.stringify(one.result) ?? "";
    return text.length > 8000 ? { ...one, result: `${text.slice(0, 8000)}…` } : one;
  }),
});

const soon = () => new Promise(setImmediate);
/** Runs a stand-in the way Node runs a program. The output comes as a stream in two parts, cut inside a letter if one has two bytes, and the end comes after it. `state.ending` can hold that end back. */
const runProgram = (state) => (program, args, options, done) => {
  const stdout = new PassThrough().setEncoding("utf8");
  state.modules["node:child_process"].execFile(program, args, options, async (error, said, stderr) => {
    const bytes = Buffer.from(said);
    const letter = bytes.findIndex((byte) => byte > 127);
    const cut = letter === -1 ? bytes.length >> 1 : letter + 1;
    for (const part of [bytes.subarray(0, cut), bytes.subarray(cut)]) {
      stdout.write(part);
      await soon();
    }
    await state.ending?.({ program, args });
    done(error, said, stderr);
  });
  return { stdout };
};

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
  const pull = { state: "OPEN", headRefOid: "", mergeable: "MERGEABLE", mergeStateStatus: "CLEAN", mergeCommit: null, additions: 12, deletions: 3, ...script.pull };
  const state = { calls, files, settings, pull, branch: "", checks: "passing", open: script.open ?? [], sent: [], launched: [], stored: undefined, chats: script.chats ?? {}, shown: script.shown ?? {}, others: script.others ?? [] };

  const gh = (args) => {
    const [group, action] = args;
    if (group === "api" && args[1].includes(`compare/main...`)) {
      if (pull.headRefOid === "") throw new Error("gh: Not Found (HTTP 404)");
      return "1";
    }
    if (group === "api") return JSON.stringify(script.changed ?? ["app/cart.js"]);
    const value = (name) => args[args.indexOf(name) + 1];
    if (action === "list") {
      state.branch = value("--head");
      return JSON.stringify(state.open.filter(({ baseRefName }) => !args.includes("--base") || baseRefName === value("--base")));
    }
    if (action === "create") {
      state.branch = value("--head");
      return PULL_URL;
    }
    if (action === "checks") {
      if (state.checks === "none") throw new Error(`no checks reported on the '${state.branch}' branch`);
      return JSON.stringify(state.checks === "skipped" ? ["skipping", "skipping"] : ["pass", "skipping", ...(BUCKETS[state.checks] ?? [])]);
    }
    if (action === "view") {
      return JSON.stringify({ url: PULL_URL, headRefName: state.branch, baseRefName: "main", isCrossRepository: false, ...pull }, ["oid", ...args[args.indexOf("--json") + 1].split(",")]);
    }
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
    if (group === "workflow" && action === "start") {
      state.launched.push({ workflow: id, input: JSON.parse(args[args.indexOf("--input") + 1]) });
      return "{}";
    }
    if (group === "workflow") return JSON.stringify(asShown(state.shown[id] ?? { run: { runId: id, status: "waiting", endedAt: null }, steps: [] }));
    if (action === "show") {
      const chat = state.chats[id];
      if (chat === undefined) throw new Error(script.missing ?? "No such thread");
      const { waits, ...thread } = chat;
      if (waits?.length) thread.pendingRequestCount = waits.shift();
      return JSON.stringify({ thread: { settled: false, pendingRequestCount: 0, worktreePath: null, providerInstanceId: "claudeAgent_one", ...thread } });
    }
    if (action === "send") {
      state.sent.push({ to: id, text: args[3] });
      return JSON.stringify({ delivery: script.deliveries?.shift() ?? "started" });
    }
    if (action === "configure") {
      if (state.chats[id]) state.chats[id].providerInstanceId = args[args.indexOf("--provider") + 1];
      return "{}";
    }
    if (action === "list") {
      if (script.listing) throw new Error(script.listing);
      if (!["/work/example-shop", "project-shop", "apps/shop"].includes(args[3])) throw new Error(`No T3 Code project matches '${args[3]}'. Pass a project id or a path inside a project.`);
      return JSON.stringify(script.threads ?? [{ threadId: "manager-chat", projectId: "project-shop" }]);
    }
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
        assert.ok(!args.some((argument) => argument.includes("\0")), "an argument must be a string without null bytes");
        calls.push({ program, args, options });
        try {
          if (program === "/t3/program") {
            assert.equal(args[0], "/t3/bin.mjs");
            assert.equal(options.env.ELECTRON_RUN_AS_NODE, "1");
            done(null, t3(args.slice(1)), "");
          } else if (program === "python3") {
            // The skill's own reader of usage left.
            if (script.limits === undefined) throw new Error("The read timed out");
            done(null, JSON.stringify({ limits: script.limits, moves: {} }), "");
          } else done(null, (program === "git" ? git : gh)(args), "");
        } catch (error) {
          done(error, "", error.message);
        }
      },
    },
    "node:crypto": { createHash, randomUUID },
    "node:fs/promises": {
      appendFile: async (path, text) => {
        files[path] = (files[path] ?? "") + text;
      },
      mkdir: async () => undefined,
      access: async (path) => {
        if (script.copies?.[path] === undefined && !(script.readers ?? READERS).includes(path)) throw new Error("ENOENT");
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

const READERS = [".agents", ".claude"].map((folder) => `/home/${folder}/skills/goblins/fallback.py`);
const page = "https://shop.example/";
const JOB = { project: "shop", title: "Fix the cart total", brief: "The cart total is wrong.", files: ["app/cart.js"] };
const built = { summary: "The total is right.", tests: "12 passed", blocked: "" };
const passed = { commit: "", blocking: [], later: [] };
const blocker = (problem, file = "app/cart.js", failingCase = "two items show one price") => ({ file, problem, failingCase });

/** Most tests name a point by its words. This gives the numbers of the brief, and calls a point solved that a recheck no longer lists. */
const useNumbers = (value, brief) => {
  const listed = [...brief.matchAll(/^- (\d+) \([a-z ]+\): (.*)$/gm)].map(([, number, text]) => ({ number: Number(number), text }));
  if (value.rejected?.some((one) => typeof one === "string")) value.rejected = value.rejected.map((reason, index) => ({ number: listed[index].number, reason }));
  if (value.blocking === undefined || value.answers !== undefined) return;
  const isListed = (text) => value.blocking.some(({ problem }) => text.includes(problem));
  value.answers = listed.map(({ number, text }) => ({ number, verdict: isListed(text) ? "open" : "solved", reason: "" }));
  value.blocking = value.blocking.filter(({ problem }) => !listed.some(({ text }) => text.includes(problem)));
};

/** Plays one workflow of the file in that world until it ends or waits for an unscripted answer. */
async function play(state, { workflow: name = "goblins-ship", payload = JOB, agents = {}, answers = {}, checks = ["passing"], heads = [FIRST], runId = "run1", standing = [], steps = {}, maxSleeps = 400, asleep = () => undefined, journal = new Map(), stopAfter = Infinity } = {}) {
  const names = [];
  const slept = [];
  const started = [];
  const asked = {};
  const said = [];
  const recorded = [];
  const titles = [];
  const pushes = journal.size > 0 ? state.pushes : (state.pushes = [...heads]);
  const definitions = [];
  const once = (step) => {
    assert.ok(!names.includes(step), `two steps are named ${step}`);
    names.push(step);
  };
  /** Like T3, gives back the stored result of a step that is over. The server can stop between any two steps. */
  const journaled = (step, work) =>
    effect(async () => {
      once(step);
      if (journal.has(step)) return JSON.parse(journal.get(step));
      if (journal.size >= stopAfter) throw { [INTERRUPTED]: step };
      const result = await work();
      journal.set(step, JSON.stringify(result) ?? "null");
      return result;
    });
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
    title: (text) => effect(async () => void titles.push(text)),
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
      journaled(step, async () => {
        slept.push([step, length]);
        if (slept.length > maxSleeps) throw { [STOP]: "slept too often" };
        asleep(step);
      }),
    ask: (step, question) =>
      journaled(step, async () => {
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
        journaled(step, async () => {
          checkOptions("wait", options);
          const now = standing.shift();
          if (now === "timeout") return none;
          if (options.until === "closed") return some({ state: "merged", checks: "passing" });
          state.checks = checks.length > 1 ? checks.shift() : checks[0];
          return some(now ?? { state: "open", checks: state.checks });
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
    runs: ({ keyPrefix, status }) =>
      effect(async () => state.others.filter((run) => (status === undefined || run.status === status) && (keyPrefix === undefined || run.key?.startsWith(keyPrefix)))),
    store: {
      entry: () => ({
        get: effect(async () => (state.stored === undefined ? none : some(state.stored))),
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
      journaled(step, async () => {
        checkOptions("step", options);
        if (steps[step] !== undefined) return steps[step];
        const result = await attempt(options, body);
        recorded.push({ name: step, kind: "step", status: "completed", result });
        return result;
      }),
  });
  T3.agent = Object.assign(() => assert.fail("a plain agent pauses the run in silence"), {
    try: (step, options) =>
      journaled(step, async () => {
        checkOptions("agent", options);
        said.push({ step, ...options });
        assert.ok(options.timeout, `${step} has no time limit`);
        const isNew = options.thread === undefined;
        const thread = options.thread ?? { threadId: `chat-${step}` };
        state.calls.push({ agent: step, chat: thread.threadId });
        state.chats[thread.threadId] ??= { providerInstanceId: options.model.instanceId };
        if (!isNew) for (const key of ["project", "model", "title", "workspace", "runtimeMode"]) assert.equal(options[key], undefined);
        const kind = step.replace(/-again-\d+$/, "").replace(/-\d+(?=-|$)/g, "");
        const list = agents[step] ?? agents[kind];
        let reply = Array.isArray(list) ? list.shift() : list;
        if (reply === undefined && isNew) reply = "ready";
        if (reply === undefined && kind === "proof") reply = { commit: "", results: [] };
        if (reply === undefined) throw new Error(`no script for the agent step ${step}`);
        if (reply.failed) {
          reply.saves?.(options.brief);
          return { outcome: "failed", reason: reply.failed, thread };
        }
        if (/^(build|fix)/.test(kind) && !isNew && reply.pushes !== false && pushes.length) state.pull.headRefOid = pushes.shift();
        if (reply.saves) Object.assign(state.files, reply.saves(options.brief));
        const { pushes: _pushes, saves: _saves, ...value } = typeof reply === "string" ? { reply } : reply;
        if (value.commit === "") value.commit = state.pull.headRefOid;
        useNumbers(value, options.brief);
        return { outcome: "done", value: typeof reply === "string" ? reply : value, thread };
      }),
  });
  T3.workflow = (own, options, body) => {
    const definition = { name: own, options, body };
    definitions.push(definition);
    return definition;
  };
  const process = { execPath: "/t3/program", argv: ["/t3/program", "/t3/bin.mjs"], env: { KEEP: "yes" } };
  const modules = { ...state.modules, "node:child_process": { execFile: runProgram(state) } };
  load(T3, Effect, Schema, Option, Schedule, modules, process, state.fetch);
  const definition = definitions.find((one) => one.name === name);
  const outcome = { names, titles, slept, started, asked, said, recorded, definitions };
  const end = async (how, reason) => {
    if (definition.options.onEnd) await drive(definition.options.onEnd(payload, { id: runId, outcome: how, ...(reason === undefined ? {} : { reason }) }));
  };
  try {
    const result = await drive(definition.body(payload, { id: runId }));
    await end("completed");
    return { ...outcome, result };
  } catch (error) {
    if (error?.[INTERRUPTED]) return { ...outcome, isInterrupted: true };
    if (error?.[UNANSWERED]) return { ...outcome, waiting: error[UNANSWERED], end };
    if (error?.[STOP] === undefined) throw error;
    await end("stopped", error[STOP]);
    return { ...outcome, stopped: error[STOP] };
  }
}

/** Plays an ending and then the messages it started, which are runs of their own. */
async function playEnding(state, options) {
  const run = await play(state, { workflow: "goblins-ship-tell", ...options });
  for (const { payload } of run.started) await play(state, { workflow: "goblins-ship-tell", payload });
  return run;
}

const merges = (state) => state.calls.filter(({ program, args }) => program === "gh" && args[1] === "merge");
const briefOf = (run, step) => run.said.find((call) => call.step === step).brief;
const told = (run) => run.started.filter(({ workflow }) => workflow === "goblins-ship-tell").map(({ payload }) => payload);

test("a change that passes the first time is merged at the reviewed commit and proven live", async () => {
  const state = world();
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged and live: Fix the cart total/);
  assert.deepEqual(merges(state).map(({ args }) => args), [
    ["pr", "merge", PULL_URL, "--merge", "--match-head-commit", FIRST],
  ]);
});

test("the flow opens the pull request itself from the pushed branch", async () => {
  const state = world();
  await play(state, { agents: { build: built, review: passed } });
  const { args } = state.calls.find(({ args: used }) => used?.[1] === "create");
  assert.equal(args[args.indexOf("--title") + 1], JOB.title);
  assert.equal(args[args.indexOf("--body") + 1], built.summary);
  assert.ok(!args.join(" ").includes(JOB.brief));
  assert.equal(args[args.indexOf("--head") + 1], "work/fix-the-cart-total-run1");
});

const opened = (state) => {
  const { args } = state.calls.find(({ args: used }) => used?.[1] === "create");
  return Object.fromEntries(["--title", "--body", "--head"].map((name) => [name.slice(2), args[args.indexOf(name) + 1]]));
};

for (const path of [
  "C:\\Users\\someone\\client-shop\\python.exe",
  "D:/clients/acme/run.sh",
  "\\\\server\\clients\\acme",
  "/home/someone/acme/run.sh",
  "cwd:/data/clients/acme",
  "/c/clients/acme/run.sh",
  "~/acme/run.sh",
  "~someone/acme/run.sh",
  "file:///srv/clients/acme/cart.test.mjs",
  "file://nas/clients",
  "//nas/clients/acme/app.js",
  "-I/opt/acme/include",
  "`-I/opt/acme/include`",
  "(-I/opt/acme/include)",
  "CFLAGS=-I/opt/acme/include",
  "-IC:\\clients\\acme\\include",
  "-LD:/acme",
  "/root",
  "/opt",
]) {
  test(`the path "${path}" never becomes public`, async () => {
    const state = world();
    await play(state, { payload: { ...JOB, title: `Cart: ${path}` }, agents: { build: { ...built, summary: `It is in ${path} now.` }, review: passed } });
    assert.deepEqual(opened(state), { title: "Update", body: "", head: "work/update-run1" });
  });
}

test("web addresses, paths inside the project and harmless words stay in the public text", async () => {
  const state = world();
  const title = "Fix the password field on the private /cart page";
  const summary = "See https://shop.example/cart/items, http://localhost:3000/cart/, app/cart.js, ./app/menu.js, @/components/cart and <b>bold</b>. A read-only or built-in a/b check passes. Anyone can bypass and/or skip it.";
  await play(state, { payload: { ...JOB, title }, agents: { build: { ...built, summary }, review: passed } });
  assert.deepEqual(opened(state), { title, body: summary, head: "work/fix-the-password-field-on-the-private-ca-run1" });
});

test("nothing an agent says after the pull request opened becomes public", async () => {
  const state = world({ without: ["merge"] });
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: {
      build: { ...built, tests: "node --test in the secret shop: 12 passed" },
      review: [{ ...passed, blocking: [blocker("tax is lost")], later: ["The admin page opens without signing in"] }, { ...passed, later: ["a small note"] }],
      fix: { summary: "A second summary.", rejected: [] },
    },
    answers: { yes: [{ choice: "Merge" }] },
  });
  assert.match(run.result.line, /^Merged and live/);
  const written = state.calls.filter(({ program, args }) => program === "gh" && ["create", "comment", "edit", "review", "merge"].includes(args[1]));
  assert.deepEqual(written.map(({ args }) => args[1]), ["create", "merge"]);
  assert.doesNotMatch(JSON.stringify(written), /12 passed|admin page|small note|second summary/i);
  const texts = told(run).map(({ text }) => text).join("\n");
  for (const text of [/The admin page opens without signing in/, /a small note/, /12 passed/]) assert.match(texts, text);
  assert.match(briefOf(run, "build"), /title above and your summary become public[^.]*no names, paths or open security points/);
});

test("the ending names the tests the builder ran", async () => {
  const done = await play(world(), { agents: { build: built, review: passed } });
  const state = world({ chats: manager(), shown: ended("completed", done.result) });
  await playEnding(state, { payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /^\[[^\n]*\]\nMerged and live[\s\S]*12 passed/);
});

test("an open pull request of the branch is used instead of a second one", async () => {
  const state = world({ open: [OURS] });
  await play(state, { agents: { build: built, review: passed } });
  assert.ok(!state.calls.some(({ args }) => args?.[1] === "create"));
});

test("an existing branch goes on with an amended brief", async () => {
  const state = world({ pull: { headRefOid: FIRST } });
  const run = await play(state, { payload: { ...JOB, branch: "ship/cart" }, agents: { build: { ...built, pushes: false }, review: passed } });
  assert.match(run.result.line, /^Merged and live/);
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

const doubts = ["Any visitor may be able to read an order.", "The export may be empty."].map((problem) => ({ file: "app/login.js", problem, failingCase: " " }));

for (const merge of ["allowed", "ask"]) {
  test(`a blocking point without a failing case waits for the manager when merge is "${merge}"`, async () => {
    const state = world({ shop: { merge } });
    const run = await play(state, { agents: { build: built, review: { ...passed, blocking: doubts } } });
    assert.equal(run.waiting, "ruling-1");
    const [message] = told(run);
    assert.equal(message.question, "ruling-1");
    assert.match(message.text, /without a failing case[\s\S]*Any visitor may be able to read an order/);
    assert.doesNotMatch(message.text, /export may be empty|stops nothing/);
    assert.deepEqual(merges(state), []);
  });
}

test("each point without a failing case is accepted on its own before the merge", async () => {
  const agents = () => ({ build: built, review: { ...passed, blocking: doubts } });
  const half = world();
  const waiting = await play(half, { agents: agents(), answers: { ruling: [{ choice: "Accept" }] } });
  assert.equal(waiting.waiting, "ruling-1-2");
  assert.deepEqual(merges(half), []);
  const state = world();
  const run = await play(state, { agents: agents(), answers: { ruling: [{ choice: "Accept" }, { choice: "Accept" }] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(merges(state).length, 1);
});

test("the owner's question names an accepted point without a failing case", async () => {
  const run = await play(world({ without: ["merge"] }), { agents: { build: built, review: { ...passed, blocking: doubts } }, answers: { ruling: [{ choice: "Accept" }, { choice: "Accept" }] } });
  assert.equal(run.waiting, "yes-1-aaaaaaa");
  const { text } = told(run).at(-1);
  assert.match(text, /Any visitor may be able to read an order[\s\S]*The export may be empty/);
  assert.doesNotMatch(text, /The review passed/);
});

test("a point without a failing case that stands goes to the builder and is checked again", async () => {
  const state = world();
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: doubts }, passed], fix: { summary: "fixed", rejected: [] } },
    answers: { ruling: [{ choice: "Accept" }, { choice: "Fix", reason: "Never send an empty file." }] },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "fix-1"), /export may be empty[\s\S]*Never send an empty file/);
  assert.doesNotMatch(briefOf(run, "fix-1"), /Any visitor/);
  assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [SECOND]);
});

test("a point without a failing case is still asked about when the builder rejects another point", async () => {
  const review = { ...passed, blocking: [blocker("tax is lost"), doubts[0]] };
  const agents = () => ({ build: built, review, fix: { summary: "No.", rejected: ["tax is added at checkout"], pushes: false } });
  const state = world();
  const waiting = await play(state, { agents: agents(), answers: { ruling: [{ choice: "Accept" }] } });
  assert.equal(waiting.waiting, "ruling-2-2");
  assert.doesNotMatch(briefOf(waiting, "fix-1"), /Any visitor/);
  assert.match(told(waiting)[1].text, /without a failing case[\s\S]*Any visitor/);
  assert.deepEqual(merges(state), []);
  const run = await play(world(), { agents: agents(), answers: { ruling: [{ choice: "Accept" }, { choice: "Accept" }] } });
  assert.match(run.result.line, /^Merged and live/);
});

test("a merge elsewhere with an open point without a failing case is not called reviewed", async () => {
  const state = world();
  const merged = { pull: { state: "MERGED", mergeCommit: { oid: MERGED } } };
  const run = await play(state, { agents: { build: built, review: { ...passed, blocking: doubts } }, answers: { ruling: [merged] } });
  assert.match(run.result.line, /^Merged, not reviewed/);
});

test("a note of the reviewer goes to the manager and stops nothing", async () => {
  const run = await play(world(), { agents: { build: built, review: { ...passed, later: ["add a test for zero"] } } });
  assert.match(run.result.line, /^Merged and live/);
  const [{ text, question }] = told(run);
  assert.match(text, /stops nothing[\s\S]*add a test for zero/);
  assert.equal(question, "");
});

test("a point accepted for one commit is asked again for the next", async () => {
  const state = world();
  const again = { ...passed, blocking: [doubts[0]] };
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: doubts }, again], fix: { summary: "fixed", rejected: [] } },
    answers: { ruling: [{ choice: "Accept" }, { choice: "Fix" }] },
  });
  assert.equal(run.waiting, "ruling-2");
  assert.deepEqual(merges(state), []);
  assert.match(told(run).at(-1).text, /changed since[\s\S]*Any visitor may be able to read an order/);
  const brief = briefOf(run, "review-2");
  assert.match(brief, /accepted these for the earlier commit[^\n]*again[\s\S]*Any visitor/);
  assert.doesNotMatch(brief, /leave them out/);
});

test("a point accepted before a conflict fix is asked again after it", async () => {
  const state = world({ refusals: [{ pull: { mergeable: "CONFLICTING" } }] });
  const merged = { summary: "merged main", rejected: [], saves: () => { state.pull.mergeable = "MERGEABLE"; return {}; } };
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: { ...passed, blocking: [doubts[0]] }, fix: merged },
    answers: { ruling: [{ choice: "Accept" }] },
  });
  assert.match(run.waiting, /^ruling-/);
  assert.equal(state.pull.state, "OPEN");
});

test("a proven point the manager accepted goes back to the manager, not to the builder", async () => {
  const state = world();
  const both = { ...passed, blocking: [blocker("tax is lost"), doubts[0]] };
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [both, both, { ...passed, blocking: [blocker("tax is lost")] }], fix: [{ summary: "No.", rejected: ["tax is added at checkout"], pushes: false }, { summary: "fixed", rejected: [] }] },
    answers: { ruling: [{ choice: "Accept" }, { choice: "Fix" }] },
  });
  assert.equal(run.waiting, "ruling-3");
  assert.match(told(run).at(-1).text, /tax is lost/);
});

test("the owner's question names only what was accepted for that commit", async () => {
  const run = await play(world({ without: ["merge"] }), {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: doubts }, passed], fix: { summary: "fixed", rejected: [] } },
    answers: { ruling: [{ choice: "Accept" }, { choice: "Fix" }] },
  });
  assert.equal(run.waiting, "yes-2-bbbbbbb");
  assert.match(told(run).at(-1).text, /The review passed/);
});

test("a doubt that vanished in the recheck is named in the ending", async () => {
  const run = await play(world(), {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost"), doubts[0]] }, passed], fix: { summary: "fixed", rejected: [] } },
  });
  assert.match(run.result.line, /^Merged and live/);
  const state = world({ chats: manager(), shown: ended("completed", run.result) });
  await playEnding(state, { payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /raised[^\n]*earlier[^\n]*no longer lists[^\n]*\n- app\/login\.js: Any visitor/i);
  assert.doesNotMatch(state.sent[0].text, /tax is lost/);
});

test("a doubt the manager decided on is not named again in the ending", async () => {
  const run = await play(world(), {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: [doubts[0]] }, passed], fix: { summary: "fixed", rejected: [] } },
    answers: { ruling: [{ choice: "Fix" }] },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.doesNotMatch(JSON.stringify(run.result), /Any visitor/);
});

const doubted = { ...passed, blocking: [blocker("tax is lost"), doubts[0]] };
const fixed = { summary: "fixed", rejected: [] };
const DROPPED = /raised[^\n]*earlier[^\n]*no longer lists[^\n]*\n- app\/login\.js: Any visitor/i;
/** The text the manager gets for the ending of a played run, read from the steps it recorded. */
const readEnding = async (run) => {
  const payload = told(run).at(-1);
  const state = world({ chats: manager(), shown: ended(payload.outcome, run.result, run.recorded) });
  await playEnding(state, { payload });
  return state.sent.at(-1).text;
};

test("the owner's question names a doubt that vanished in the recheck", async () => {
  const run = await play(world({ without: ["merge"] }), { heads: [FIRST, SECOND], agents: { build: built, review: [doubted, passed], fix: fixed } });
  assert.equal(run.waiting, "yes-2-bbbbbbb");
  for (const text of [told(run).at(-1).text, run.asked[run.waiting].data.review]) {
    assert.match(text, /The review passed/);
    assert.match(text, DROPPED);
    assert.doesNotMatch(text, /tax is lost/);
  }
});

for (const [name, reviews, answers, reason] of [
  ["a hold", [passed], { yes: [{ choice: "Hold" }] }, /^Stopped: [\s\S]*On hold/],
  ["a stop", [{ ...passed, blocking: [doubts[1]] }], { ruling: [{ choice: "Stop" }] }, /^Stopped: [\s\S]*Stopped at the open points/],
  ["a cancel", [passed], {}, /^Cancelled: [\s\S]*a newer ask/],
  ["a stop after three fix rounds", Array(3).fill({ ...passed, blocking: [blocker("tax is lost")] }), {}, /^Stopped: [\s\S]*three fix rounds/],
]) {
  test(`${name} names a doubt that vanished in the recheck`, async () => {
    const run = await play(world({ without: ["merge"] }), { heads: [FIRST, SECOND, THIRD, FOURTH], agents: { build: built, review: [doubted, ...reviews], fix: fixed }, answers });
    if (run.waiting) await run.end("cancelled", "a newer ask");
    const text = await readEnding(run);
    assert.match(text.split("\n").slice(1).join("\n"), reason);
    assert.match(text, DROPPED);
  });
}

test("a cancel at a decision names only the doubts nobody was asked about", async () => {
  const run = await play(world(), { agents: { build: built, review: { ...passed, blocking: doubts } } });
  assert.equal(run.waiting, "ruling-1");
  await run.end("cancelled", "a newer ask");
  const text = await readEnding(run);
  assert.match(text, /The export may be empty/);
  assert.doesNotMatch(text, /Any visitor/);
});

test("a held message about a wait is dropped once its run has ended", async () => {
  const waiting = await play(world(), { agents: { build: [{ failed: LIMIT }, built], review: passed } });
  const payload = told(waiting).find(({ text }) => /^Waiting for usage/.test(text));
  const state = world({ chats: manager({ waits: [1] }) });
  const run = { run: { endedAt: null }, steps: [] };
  Object.defineProperty(state.shown, "run1", { get: () => { const now = structuredClone(run); run.run.endedAt = "2030-01-01"; return now; } });
  await play(state, { workflow: "goblins-ship-tell", payload });
  assert.deepEqual(state.sent, []);
  const going = world({ chats: manager({ waits: [1] }) });
  await play(going, { workflow: "goblins-ship-tell", payload });
  assert.equal(going.sent.length, 1);
  assert.doesNotMatch(going.sent[0].text, /Answer with/);
});

test("the screen reviewer and every recheck do the two screen reviews of a changed screen", async () => {
  const run = await play(world(), {
    heads: [FIRST, SECOND],
    agents: { build: { ...built, isScreen: true }, screen: passed, review: [{ ...passed, blocking: [blocker("the total is cut off")] }, passed], fix: { summary: "fixed", rejected: [] } },
  });
  assert.doesNotMatch(briefOf(run, "review-1"), /turtleneck/);
  for (const name of ["screen-1", "review-2"]) {
    const brief = briefOf(run, name);
    assert.match(brief, /390 and 1280 pixels wide[\s\S]*`turtleneck`[\s\S]*`turtleneck-ui`/);
    assert.match(brief, /whole[^.]*page[^.]*real data lengths[^.]*empty and failure states/);
    assert.match(brief, /missing[^.]*by hand/);
    assert.match(brief, /Blocker or Major goes into blocking[^.]*what a person does and sees[^.]*Minor[^.]*later/);
    assert.match(brief, /removes something[^.]*not asked for[^.]*blocking/);
  }
  assert.match(briefOf(run, "review-2"), /only the changed parts of the screen/);
});

test("a fix is rechecked in the same review chat against the earlier blockers and changed lines only", async () => {
  const state = world();
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: { summary: "fixed", rejected: [] } },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(merges(state)[0].args.at(-1), SECOND);
  assert.match(briefOf(run, "review-2"), /tax is lost/);
  assert.match(briefOf(run, "review-2"), new RegExp(`${FIRST}\\.\\.\\.${SECOND}`));
  assert.equal(run.said.filter(({ step }) => step.startsWith("review-chat")).length, 1);
});

for (const [checks, said] of [["passing", /The GitHub checks passed on this commit/], ["none", /No GitHub check ran on this commit, so run the tests yourself/]]) {
  test(`a recheck hears that the GitHub checks of its commit are ${checks}`, async () => {
    const run = await play(world(), { checks: ["passing", checks], heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: fixed } });
    assert.match(briefOf(run, "review-2"), said);
  });
}

for (const file of ["app/menu.js:12", "app\\menu.js", "app/checkout.js", ""]) {
  test(`a new blocker on a recheck goes back to the builder, with its file given as "${file}"`, async () => {
    const state = world();
    const run = await play(state, {
      heads: [FIRST, SECOND, THIRD],
      agents: { build: built, fix: { summary: "fixed", rejected: [] }, review: [{ ...passed, blocking: [blocker("tax is lost")] }, { ...passed, blocking: [blocker("the menu is gone", file)] }, passed] },
    });
    assert.match(briefOf(run, "fix-2"), /the menu is gone/);
    assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [THIRD]);
  });
}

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
  assert.match(run.result.line, /^Merged and live/);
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
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(merges(state).length, 1);
});

test("a ruling to fix sends the builder back with it", async () => {
  const agents = dispute();
  agents.fix = [agents.fix, { summary: "fixed", rejected: [] }];
  agents.review.push(passed);
  const run = await play(world(), { heads: [FIRST, SECOND], agents, answers: { ruling: [{ choice: "Fix" }] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "fix-2"), /manager decided/);
});

const says = (number, verdict, reason = "") => ({ number, verdict, reason });
const two = { ...passed, blocking: [blocker("tax is lost"), blocker("the menu is gone", "app/menu.js")] };
const partly = { summary: "One of them.", rejected: [{ number: 2, reason: "the menu moved to the side" }] };

test("each point has a number and a role in every brief", async () => {
  const run = await play(world(), { heads: [FIRST, SECOND], agents: { build: built, review: [two, passed], fix: fixed } });
  for (const step of ["fix-1", "review-2"]) assert.match(briefOf(run, step), /- 1 \(reviewer\): app\/cart\.js: tax is lost[^\n]*\n- 2 \(reviewer\): app\/menu\.js: the menu is gone/);
  assert.match(briefOf(run, "review-2"), /A number you do not mention stays open/);
});

test("a point the builder rejects and the reviewer keeps is the only one the manager is asked about", async () => {
  const agents = () => ({ build: built, review: [two, { ...passed, answers: [says(1, "solved"), says(2, "open")] }], fix: partly });
  const run = await play(world(), { heads: [FIRST, SECOND], agents: agents() });
  assert.equal(run.waiting, "ruling-2");
  assert.match(briefOf(run, "review-2"), /2: the menu moved to the side/);
  assert.match(told(run).at(-1).text, /Builder and reviewer disagree[\s\S]*the menu is gone[\s\S]*the menu moved to the side/);
  assert.doesNotMatch(told(run).at(-1).text, /tax is lost/);
  const state = world();
  const accepted = await play(state, { heads: [FIRST, SECOND], agents: agents(), answers: { ruling: [{ choice: "Accept" }] } });
  assert.match(accepted.result.line, /^Merged and live/);
  assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [SECOND]);
});

test("a point the reviewer does not mention stays open and goes back to the builder", async () => {
  const state = world();
  const run = await play(state, { heads: [FIRST, SECOND, THIRD], agents: { build: built, review: [two, { ...passed, answers: [says(1, "solved")] }, passed], fix: fixed } });
  assert.match(briefOf(run, "fix-2"), /- 2 \(reviewer\): app\/menu\.js/);
  assert.doesNotMatch(briefOf(run, "fix-2"), /tax is lost/);
  assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [THIRD]);
});

test("two answers to one number leave it open", async () => {
  const run = await play(world(), { heads: [FIRST, SECOND, THIRD], agents: { build: built, review: [two, { ...passed, answers: [says(1, "solved"), says(2, "solved"), says(2, "open")] }, passed], fix: fixed } });
  assert.match(briefOf(run, "fix-2"), /the menu is gone/);
});

for (const verdict of ["solved", "wrong"]) {
  test(`the reviewer can call its own rejected point ${verdict}`, async () => {
    const run = await play(world(), { heads: [FIRST, SECOND], agents: { build: built, review: [two, { ...passed, answers: [says(1, "solved"), says(2, verdict)] }], fix: partly } });
    assert.match(run.result.line, /^Merged and live/);
  });
}

test("a rejected point is decided before a new one is fixed, and both are fixed together", async () => {
  const second = { ...passed, blocking: [blocker("the footer is gone")], answers: [says(1, "solved"), says(2, "open")] };
  const run = await play(world(), {
    heads: [FIRST, SECOND, THIRD],
    agents: { build: built, review: [two, second, passed], fix: [partly, fixed] },
    answers: { ruling: [{ choice: "Fix", reason: "Keep the menu." }] },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "fix-2"), /- 3 \(reviewer\)[^\n]*the footer is gone[^\n]*\n- 2 \(reviewer\)[\s\S]*manager decided[\s\S]*Keep the menu/);
});

test("a rejection with a number nobody gave still reaches the manager with its reason", async () => {
  const run = await play(world(), { agents: { build: built, review: [two, { ...passed, answers: [says(1, "open"), says(2, "open")] }], fix: { summary: "No.", rejected: [{ number: 99, reason: "tax is added at checkout" }], pushes: false } } });
  assert.equal(run.waiting, "ruling-2");
  assert.match(told(run).at(-1).text, /tax is lost[\s\S]*the menu is gone[\s\S]*tax is added at checkout/);
});

test("a rejection keeps its reason while the builder repairs the checks", async () => {
  const run = await play(world(), {
    checks: ["passing", "failing", "passing"],
    heads: [FIRST, SECOND, THIRD],
    agents: { build: built, review: [two, { ...passed, answers: [says(1, "solved"), says(2, "open")] }], fix: [partly, fixed] },
  });
  assert.equal(run.waiting, "ruling-3");
  assert.match(briefOf(run, "review-3"), /2: the menu moved to the side/);
  assert.match(told(run).at(-1).text, /The builder says:\n- 2: the menu moved to the side/);
});

test("a rejection keeps its reason when the builder only answers for the failed check", async () => {
  const flaky = { summary: "Nothing to do.", rejected: [{ number: 3, reason: "the check is flaky" }], pushes: false };
  const run = await play(world(), {
    checks: ["passing", "failing", "passing"],
    heads: [FIRST, SECOND],
    agents: { build: built, review: [two, { ...passed, answers: [says(1, "solved"), says(2, "open")] }], fix: [partly, flaky] },
  });
  assert.equal(run.waiting, "ruling-3");
  assert.match(told(run).at(-1).text, /The builder says:\n- 2: the menu moved to the side/);
});

const risky = { ...JOB, size: "risky" };
const NO_CASES = { cases: [], choices: [] };
const works = (run) => run.said.map(({ step }) => step).filter((step) => !step.endsWith("-chat"));
const accountOf = (run, step) => run.said.find((call) => call.step === `${step}-chat`).model.instanceId;
const hole = blocker("two orders at once lose one", "app/order.js", "send two orders in the same second");
const slip = blocker("an empty cart crashes", "app/cart.js", "open the cart without an item");

test("a risky run has its plan checked twice before the build and its commit by a breaker", async () => {
  const state = free(ALL_LEFT);
  const agents = { plan: [{ cases: ["A cart in another currency"], choices: [] }, { cases: ["A cart with a voucher"], choices: [] }], build: built, review: passed, break: passed };
  const run = await play(state, { payload: risky, agents });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(works(run), ["plan-1", "plan-2", "build", "review-1", "break-1"]);
  assert.deepEqual(["plan-1", "plan-2", "build", "review", "break"].map((step) => accountOf(run, step)), ["codex", "claudeAgent_two", "claudeAgent_two", "codex", "claudeAgent_two"]);
  assert.equal(new Set(run.said.map(({ thread, step }) => thread?.threadId ?? `chat-${step}`)).size, 5);
  assert.match(briefOf(run, "plan-1"), /The cart total is wrong[\s\S]*app\/cart\.js[\s\S]*Change nothing/);
  assert.match(briefOf(run, "build"), /A cart in another currency[\s\S]*A cart with a voucher/);
  assert.match(briefOf(run, "break-1"), /attacks, failed calls, retries, two at once, and empty and huge input/);
  for (const step of ["plan-2", "review-1", "break-1"]) assert.doesNotMatch(briefOf(run, step), /currency|voucher/);
});

for (const size of ["small", "normal", undefined]) {
  test(`a run of the size ${size} has only a builder and a reviewer`, async () => {
    const run = await play(world(), { payload: { ...JOB, size }, agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(works(run), ["build", "review-1"]);
  });
}

const open = () => ({ plan: [{ cases: [], choices: ["Round up or down?"] }, NO_CASES], build: built, review: passed, break: passed });

test("an open choice waits for the manager before any code, and the answer reaches builder and reviewers", async () => {
  const waiting = await play(world(), { payload: risky, agents: open() });
  assert.equal(waiting.waiting, "choice");
  assert.deepEqual(works(waiting), ["plan-1", "plan-2"]);
  const [message] = told(waiting);
  assert.equal(message.question, "choice");
  assert.match(message.text, /Round up or down\?[\s\S]*Go on[\s\S]*Stop/);
  assert.equal(waiting.asked.choice.choices.find(({ value }) => value === "Go on").requireReason, true);
  const state = world({ chats: manager() });
  await play(state, { workflow: "goblins-ship-tell", payload: message });
  assert.match(state.sent[0].text, /workflow signal[\s\S]*"reason"[\s\S]*--wait choice/);
  const run = await play(world(), { payload: risky, agents: open(), answers: { choice: [{ choice: "Go on", reason: "Always round up." }] } });
  assert.match(run.result.line, /^Merged and live/);
  for (const step of ["build", "review-1", "break-1"]) assert.match(briefOf(run, step), /Round up or down\?[\s\S]*Always round up/);
});

test("a stop at an open choice ends the run before any code", async () => {
  const run = await play(world(), { payload: risky, agents: open(), answers: { choice: [{ choice: "Stop" }] } });
  assert.match(run.stopped, /Round up or down/);
  assert.deepEqual(works(run), ["plan-1", "plan-2"]);
});

for (const step of ["plan-1-chat", "plan-2"]) {
  test(`a plan checker that fails at ${step} ends the run as not reviewed, before any code`, async () => {
    const run = await play(world(), { payload: risky, agents: { plan: [NO_CASES], [step]: { failed: "no worktree" }, build: built } });
    assert.match(run.stopped, /^Not reviewed: the plan checker[\s\S]*no worktree/);
    assert.ok(!run.names.some((name) => name.startsWith("build")));
  });
}

for (const [name, agents, reason] of [
  ["cannot start", { "break-chat": { failed: "no worktree" } }, /no worktree/],
  ["breaks off", { break: { failed: "the turn died" } }, /the turn died/],
  ["looks at another commit twice", { break: { ...passed, commit: SECOND }, "break-commit": { ...passed, commit: SECOND } }, /did not check aaaaaaa/],
]) {
  test(`a breaker that ${name} is not reviewed, and the points so far are named`, async () => {
    const state = world();
    const run = await play(state, { payload: risky, agents: { plan: NO_CASES, build: built, review: { ...passed, blocking: [slip] }, ...agents } });
    assert.match(run.stopped, /^Not reviewed: the breaker/);
    assert.match(run.stopped, reason);
    assert.match(run.stopped, /1 \(reviewer\)[^\n]*an empty cart crashes/);
    assert.deepEqual(merges(state), []);
  });
}

test("nobody sees another's points before the first fix", async () => {
  const run = await play(world(), { payload: risky, heads: [FIRST, SECOND], agents: { plan: NO_CASES, build: { ...built, isScreen: true }, review: [{ ...passed, blocking: [slip] }, passed], break: { ...passed, blocking: [hole] }, screen: passed, fix: fixed } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(works(run), ["plan-1", "plan-2", "build", "review-1", "break-1", "screen-1", "fix-1", "review-2"]);
  for (const step of ["break-1", "screen-1"]) assert.doesNotMatch(briefOf(run, step), /empty cart crashes|two orders at once/);
  for (const step of ["fix-1", "review-2"]) assert.match(briefOf(run, step), /1 \(reviewer\)[^\n]*empty cart[^\n]*\n- 2 \(breaker\)[^\n]*two orders/);
});

for (const [verdict, rejected] of [["solved", [{ number: 2, reason: "nobody orders twice" }]], ["wrong", [{ number: 2, reason: "nobody orders twice" }]], ["wrong", []]]) {
  test(`a breaker's point the reviewer calls ${verdict} goes to the manager when the builder ${rejected.length ? "rejected" : "fixed"} it`, async () => {
    const agents = () => ({
      plan: NO_CASES, build: built, break: { ...passed, blocking: [hole] }, fix: { summary: "One.", rejected },
      review: [{ ...passed, blocking: [slip] }, { ...passed, answers: [says(1, "solved"), says(2, verdict, "the queue is safe")] }],
      proof: { commit: "", results: [{ number: 2, isRepeated: true, seen: "One order is missing." }] },
    });
    const state = world();
    const run = await play(state, { payload: risky, heads: [FIRST, SECOND], agents: agents() });
    assert.equal(run.waiting, "ruling-2");
    assert.deepEqual(merges(state), []);
    const { text } = told(run).at(-1);
    assert.match(text, /does not share[\s\S]*2 \(breaker\)[^\n]*two orders at once[\s\S]*the queue is safe[\s\S]*repeated it[\s\S]*One order is missing/);
    assert.equal(/nobody orders twice/.test(text), rejected.length > 0);
    assert.doesNotMatch(text, /empty cart/);
    const decided = await play(world({ without: ["merge"] }), { payload: risky, heads: [FIRST, SECOND], agents: agents(), answers: { ruling: [{ choice: "Accept" }] } });
    assert.match(decided.waiting, /^yes-/);
    assert.match(told(decided).at(-1).text, /overruled[\s\S]*2 \(breaker\)[^\n]*two orders at once/);
  });
}

test("a breaker's point that the manager lets stand is fixed and rechecked", async () => {
  const state = world();
  const run = await play(state, {
    payload: risky,
    heads: [FIRST, SECOND, THIRD],
    agents: { plan: NO_CASES, build: built, break: { ...passed, blocking: [hole] }, fix: fixed, review: [passed, { ...passed, answers: [says(1, "wrong")] }, { ...passed, answers: [says(1, "solved")] }] },
    answers: { ruling: [{ choice: "Fix" }] },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "fix-2"), /1 \(breaker\)[^\n]*two orders/);
  assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [THIRD]);
});

test("a breaker's point the reviewer does not mention stays open", async () => {
  const run = await play(world(), { payload: risky, heads: [FIRST, SECOND, THIRD], agents: { plan: NO_CASES, build: built, break: { ...passed, blocking: [hole] }, fix: fixed, review: [passed, { ...passed, answers: [] }, passed] } });
  assert.match(briefOf(run, "fix-2"), /1 \(breaker\)[^\n]*two orders/);
});

test("a fix that passes 1,000 lines brings in a breaker, but no plan checker", async () => {
  const state = world();
  const grown = { ...fixed, saves: () => { state.pull.additions = 1001; return {}; } };
  const run = await play(state, { heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [slip] }, passed], fix: grown, break: passed } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(works(run), ["build", "review-1", "fix-1", "review-2", "break-2"]);
  assert.doesNotMatch(briefOf(run, "break-2"), /empty cart/);
});

const screens = () => ({ build: built, review: [{ ...passed, blocking: [slip] }, passed], fix: fixed, screen: passed });
for (const [name, agents, step] of [
  ["the builder", { build: { ...built, isScreen: true } }, "screen-1"],
  ["the reviewer", { review: [{ ...passed, isScreen: true, blocking: [slip] }, passed] }, "screen-1"],
  ["a fix", { fix: { ...fixed, isScreen: true } }, "screen-2"],
  ["a recheck", { review: [{ ...passed, blocking: [slip] }, { ...passed, isScreen: true }] }, "screen-2"],
]) {
  test(`a yes from ${name} brings in one screen reviewer on the reviewer's account`, async () => {
    const run = await play(free(ALL_LEFT), { heads: [FIRST, SECOND], agents: { ...screens(), ...agents } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(works(run).filter((one) => one.startsWith("screen")), [step]);
    assert.equal(accountOf(run, "screen"), accountOf(run, "review"));
  });
}

test("a changed ask is looked at again by every role the run needs", async () => {
  const agents = { plan: NO_CASES, build: { ...built, isScreen: true }, review: passed, break: passed, screen: passed, fix: fixed };
  const run = await play(world({ without: ["merge"] }), { payload: risky, heads: [FIRST, SECOND], agents, answers: { yes: [{ choice: "Change", reason: "Show the tax too" }] } });
  assert.equal(run.waiting, "yes-2-bbbbbbb");
  assert.deepEqual(works(run).slice(-3), ["review-2", "break-2", "screen-2"]);
  for (const step of ["review-2", "break-2", "screen-2"]) assert.match(briefOf(run, step), /(Read the whole difference|every screen)[\s\S]*Show the tax too/);
  assert.equal(run.said.filter(({ step }) => step === "break-chat").length, 1);
});

test("a risky run that is stopped after each of its steps goes on to the same end and starts no chat twice", async () => {
  const begin = () => {
    const script = { limits: { ...ALL_LEFT }, files: approve(undefined, FREE), without: ["merge"], shop: { deploy: "Run it." }, answers: ["1.4.0", "1.5.0"] };
    const options = {
      payload: risky,
      heads: [FIRST, SECOND, THIRD],
      agents: {
        plan: [{ cases: ["An empty cart"], choices: ["Round up or down?"] }, NO_CASES],
        build: { ...built, isScreen: true },
        review: [{ ...passed, blocking: [slip] }, { ...passed, answers: [says(1, "solved"), says(2, "wrong")] }, { ...passed, answers: [says(2, "solved")] }],
        break: { ...passed, blocking: [hole] },
        screen: passed,
        fix: fixed,
        deploy: { isDone: true, version: "1.5.0", problem: "" },
      },
      answers: { choice: [{ choice: "Go on", reason: "Up." }], ruling: [{ choice: "Fix" }], yes: [{ choice: "Merge" }] },
    };
    return { script, options, state: world(script) };
  };
  const whole = begin();
  const expected = await play(whole.state, whole.options);
  assert.match(expected.result.line, /^Merged and live/);

  const { script, options, state } = begin();
  const journal = new Map();
  const said = [];
  let run;
  let stops = 0;
  for (let stopAfter = 1; run === undefined || run.isInterrupted; stopAfter++) {
    run = await play(state, { ...options, journal, stopAfter });
    said.push(...run.said);
    if (run.isInterrupted) stops++;
    // Another account has the most room after each stop, so a choice made again would be another one.
    const isOdd = stopAfter % 2 === 1;
    script.limits.claudeAgent_one = left(isOdd ? 95 : 0, SOON);
    script.limits.claudeAgent_two = left(isOdd ? 0 : 95, SOON);
  }
  assert.ok(stops > 40);
  assert.equal(run.result.line, expected.result.line);
  assert.deepEqual(run.names, expected.names);
  assert.deepEqual(said.map(({ step }) => step), expected.said.map(({ step }) => step));
  assert.equal(merges(state).length, 1);
  assert.equal(accountOf({ said }, "break"), accountOf({ said }, "build"));
  assert.equal(accountOf({ said }, "screen"), accountOf({ said }, "review"));
});

test("a role whose account became forbidden never starts", async () => {
  const state = free(ALL_LEFT);
  const review = { ...passed, saves: () => approve({ claude: ["project-shop"] }, FREE) };
  const run = await play(state, { payload: risky, agents: { plan: NO_CASES, build: built, review, break: passed } });
  assert.match(run.stopped, /^Not reviewed: the breaker[\s\S]*claudeAgent_two/);
  assert.ok(!run.said.some(({ step }) => step.startsWith("break")));
});

test("the owner's question names each role with its provider", async () => {
  const state = free(ALL_LEFT, { without: ["merge"] });
  const run = await play(state, { payload: risky, agents: { plan: NO_CASES, build: built, review: passed, break: passed } });
  assert.match(told(run).at(-1).text, /Plan checker: codex\. Plan checker: claude\. Builder: claude\. Reviewer: codex\. Breaker: claude\./);
});

test("a disputed point with a failing case is repeated by a fresh chat before the manager decides", async () => {
  const proof = { commit: "", results: [{ number: 1, isRepeated: false, seen: "The tax is there." }] };
  const run = await play(free(ALL_LEFT), { agents: { ...dispute(), proof } });
  assert.equal(run.waiting, "ruling-2");
  assert.deepEqual(works(run).slice(-1), ["proof-2"]);
  assert.equal(accountOf(run, "proof"), accountOf(run, "build"));
  assert.notEqual(run.said.at(-1).thread.threadId, run.said.find(({ step }) => step === "build").thread.threadId);
  assert.match(briefOf(run, "proof-2"), /1 \(reviewer\)[^\n]*tax is lost/);
  assert.match(told(run).at(-1).text, /could not repeat it[\s\S]*The tax is there/);
});

test("every builder and checker clears only the caches its own tools made in its own work copy", async () => {
  const agents = { ...dispute(), plan: NO_CASES, build: { ...built, isScreen: true }, break: passed, screen: passed };
  const run = await play(world(), { payload: risky, heads: [FIRST, SECOND], agents });
  const steps = works(run);
  for (const role of ["plan-1", "plan-2", "build", "review-1", "break-1", "screen-1", "fix-1", "review-2", "proof-2"]) assert.ok(steps.includes(role), role);
  for (const step of steps) {
    const brief = briefOf(run, step);
    assert.match(brief, /delete the folders \.pytest_cache, \.ruff_cache and \.mypy_cache that your own tools made in your own work copy during this task\. One that was there before, or where you are not sure, stays: name it in your result\./, step);
    if (!/^(build|fix)/.test(step)) assert.match(brief, /Change nothing, push nothing and comment nowhere, with one exception: /, step);
  }
});

test("the manager still decides when nobody could repeat the steps, and hears that", async () => {
  const run = await play(world(), { agents: { ...dispute(), "proof-chat": { failed: "no worktree" } } });
  assert.equal(run.waiting, "ruling-2");
  assert.match(told(run).at(-1).text, /Nobody repeated it[\s\S]*no worktree/);
});

test("a proof checker that failed first is named once it gave a result", async () => {
  const no = (number) => ({ ...fixed, pushes: false, rejected: [{ number, reason: "no" }] });
  const run = await play(world({ without: ["merge"] }), {
    heads: [FIRST, SECOND],
    agents: {
      build: built,
      review: [{ ...passed, blocking: [slip] }, { ...passed, answers: [says(1, "open")] }, { ...passed, blocking: [hole], answers: [says(1, "solved")] }, { ...passed, answers: [says(2, "open")] }],
      proof: [{ failed: "the turn died" }, { commit: "", results: [{ number: 2, isRepeated: true, seen: "One is lost." }] }],
      fix: [no(1), fixed, no(2)],
    },
    answers: { ruling: [{ choice: "Fix" }, { choice: "Accept" }] },
  });
  assert.match(run.asked[run.waiting].data.review, /Proof checker: claude\./);
});

test("no proof checker comes for a doubt or a conflict", async () => {
  const doubt = await play(world(), { agents: { build: built, review: { ...passed, blocking: doubts } } });
  const conflict = await play(world({ pull: { mergeable: "CONFLICTING" } }), { agents: { build: built, fix: { summary: "No.", rejected: ["there is no conflict"], pushes: false } } });
  for (const run of [doubt, conflict]) {
    assert.match(run.waiting, /^ruling-/);
    assert.ok(!run.names.some((step) => step.startsWith("proof")));
  }
});

const RECORD = "/home/.goblins-reviews.jsonl";
/** Plays the ending of a run in a world whose private record holds `before`, and returns that record. */
const recordOf = async (run, { before, times = 1, steps = run.recorded } = {}) => {
  const payload = told(run).at(-1);
  const shown = ended(payload.outcome, run.result, steps);
  Object.assign(shown.run1.run, { startedAt: "2030-01-01T00:00:00.000Z", endedAt: "2030-01-01T01:29:40.000Z" });
  const state = world({ chats: manager(), shown, files: before === undefined ? {} : { [RECORD]: before } });
  for (let count = 0; count < times; count++) await playEnding(state, { payload });
  return { text: state.files[RECORD], sent: state.sent };
};
const linesOf = ({ text }) => text.trimEnd().split("\n").map((line) => JSON.parse(line));
const counts = (role, provider, found = 0, proven = 0, rejected = 0) => ({ role, provider, found, proven, rejected });

test("a finished run writes one line with what each role found", async () => {
  const agents = {
    plan: [{ cases: ["An empty cart"], choices: [] }, NO_CASES], build: built, fix: [{ summary: "Two.", rejected: [{ number: 2, reason: "tax is there" }] }, fixed],
    review: [{ ...passed, blocking: [slip, blocker("tax is lost")] }, { ...passed, answers: [says(1, "solved"), says(2, "wrong"), says(3, "wrong"), says(4, "solved")] }, passed],
    break: { ...passed, blocking: [hole, blocker("a retry pays twice")] },
    proof: { commit: "", results: [{ number: 3, isRepeated: true, seen: "It is." }] },
  };
  const run = await play(free(ALL_LEFT), { payload: risky, heads: [FIRST, SECOND, THIRD], agents, answers: { ruling: [{ choice: "Accept" }] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(linesOf(await recordOf(run, { times: 2 })), [{
    run: "run1", date: "2030-01-01", change: PULL_URL, size: "risky", builder: "claude",
    reviews: [counts("plan checker", "codex", 1), counts("plan checker", "claude"), counts("reviewer", "codex", 2, 1, 1), counts("breaker", "claude", 2, 2), counts("proof checker", "claude")],
    rounds: 1, minutes: 90, result: "Merged and live",
  }]);
});

test("a point the manager accepts and nobody repeated counts as rejected", async () => {
  const run = await play(world({ without: ["merge"] }), { agents: { ...dispute(), proof: { commit: "", results: [] } }, answers: { ruling: [{ choice: "Accept" }] } });
  await run.end("cancelled", "a newer ask");
  const [line] = linesOf(await recordOf(run));
  assert.deepEqual(line.reviews[0], counts("reviewer", "claude", 1, 0, 1));
  assert.deepEqual([line.size, line.rounds, line.result], ["normal", 1, "cancelled"]);
});

test("a rejection the manager accepted still counts as one after a later commit", async () => {
  const run = await play(world(), {
    heads: [FIRST, SECOND, THIRD],
    agents: { build: built, review: [two, { ...passed, answers: [says(1, "open"), says(2, "open")] }, { ...passed, answers: [says(1, "solved"), says(2, "solved")] }], fix: [partly, fixed] },
    answers: { ruling: [{ choice: "Accept" }] },
  });
  const [line] = linesOf(await recordOf(run));
  assert.deepEqual(line.reviews[0], counts("reviewer", "claude", 2, 1, 1));
});

test("a rejection counts as proven once the manager lets it be fixed after all", async () => {
  const run = await play(world(), {
    heads: [FIRST, SECOND, THIRD, FOURTH],
    agents: { build: built, review: [two, { ...passed, answers: [says(1, "open"), says(2, "open")] }, { ...passed, answers: [says(1, "solved"), says(2, "open")] }, passed], fix: [partly, fixed, fixed] },
    answers: { ruling: [{ choice: "Accept" }, { choice: "Fix" }] },
  });
  const [line] = linesOf(await recordOf(run));
  assert.deepEqual(line.reviews[0], counts("reviewer", "claude", 2, 2));
});

for (const [name, agents, reviews, builder, change] of [
  ["whose builder could not finish", { build: { ...built, blocked: "no" } }, [], "claude", ""],
  ["whose breaker could not start", { build: built, review: { ...passed, blocking: [slip] }, "break-chat": { failed: "no worktree" } }, [counts("reviewer", "claude", 1)], "claude", PULL_URL],
]) {
  test(`a stopped run ${name} has its line and its counts`, async () => {
    const run = await play(world(), { payload: risky, agents: { plan: NO_CASES, ...agents } });
    assert.ok(run.stopped);
    const [line, ...more] = linesOf(await recordOf(run));
    assert.deepEqual(more, []);
    assert.deepEqual(line, { run: "run1", date: "2030-01-01", change, size: "risky", builder, reviews: [counts("plan checker", "claude"), counts("plan checker", "claude"), ...reviews], rounds: 0, minutes: 90, result: "stopped" });
  });
}

test("a run cancelled while a checker works keeps the counts so far", async () => {
  const agents = { plan: NO_CASES, build: built, review: { ...passed, blocking: [slip] }, "break-chat": { failed: "no worktree" } };
  const { names } = await play(world(), { payload: risky, agents });
  const run = await play(world(), { payload: risky, agents, stopAfter: names.indexOf("break-chat") });
  assert.ok(run.isInterrupted);
  const started = [{ workflow: "goblins-ship-tell", payload: { ...note, text: "a newer ask", outcome: "cancelled" } }];
  const [line] = linesOf(await recordOf({ started, recorded: run.recorded }));
  assert.deepEqual(line.reviews.at(-1), counts("reviewer", "claude", 1));
});

test("a run cancelled while it saves its counts keeps the ones before", async () => {
  const run = await play(world(), { heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [slip] }, passed], fix: fixed } });
  const recorded = [...run.recorded.slice(0, run.recorded.findIndex(({ name }) => name === "saved-fix-1")), { name: "saved-fix-1", kind: "step", status: "cancelled" }];
  const started = [{ workflow: "goblins-ship-tell", payload: { ...note, outcome: "cancelled" } }];
  const [line] = linesOf(await recordOf({ started, recorded }));
  assert.deepEqual([line.size, line.builder, line.reviews], ["normal", "claude", [counts("reviewer", "claude", 1)]]);
});

test("a stopped run with many long doubts keeps its counts and names each doubt", async () => {
  const many = Array.from({ length: 10 }, (_, index) => ({ file: "app/cart.js", problem: `doubt ${index} ${'"'.repeat(900)}`, failingCase: "" }));
  const run = await play(world(), { payload: risky, agents: { plan: NO_CASES, build: built, review: { ...passed, blocking: many }, break: passed }, answers: { ruling: [{ choice: "Fix" }] }, stopAfter: 1000 });
  const started = [{ workflow: "goblins-ship-tell", payload: { ...note, outcome: "cancelled" } }];
  const recorded = run.recorded.slice(0, run.recorded.findIndex(({ name }) => name === "saved-break-1") + 1);
  const { text, sent } = await recordOf({ started, recorded });
  const [line] = linesOf({ text });
  assert.deepEqual([line.size, line.builder, line.reviews.find(({ role }) => role === "reviewer").found], ["risky", "claude", 10]);
  for (const { problem } of many) assert.ok(sent[0].text.includes(problem.slice(0, 40)));
});

for (const [name, count, text] of [["control characters", 1, "\u001b[m".repeat(1000)], ["thousands of doubts", 2000, "x".repeat(100)]]) {
  test(`a stopped run with ${name} keeps its counts`, async () => {
    const many = Array.from({ length: count }, (_, index) => ({ file: "", problem: `doubt ${index} ${text}`, failingCase: "" }));
    const run = await play(world(), { payload: risky, agents: { plan: NO_CASES, build: built, review: { ...passed, blocking: many }, "break-chat": { failed: "no worktree" } } });
    const [line] = linesOf(await recordOf(run));
    assert.deepEqual(line.reviews.at(-1), counts("reviewer", "claude", count));
  });
}

test("a run that ended before its first step still has a line", async () => {
  const started = [{ workflow: "goblins-ship-tell", payload: { ...note, outcome: "cancelled" } }];
  const [line] = linesOf(await recordOf({ started, recorded: [] }));
  assert.deepEqual(line, { run: "run1", date: "2030-01-01", change: "", size: "", builder: "", reviews: [], rounds: 0, minutes: 90, result: "cancelled" });
});

test("a line is added after lines that are there, also after one without an end", async () => {
  const run = await play(world(), { agents: { build: built, review: passed } });
  const { text } = await recordOf(run, { before: '{"run":"https://github.com/owner/other/pull/1"}' });
  assert.equal(text.split("\n").length, 3);
  assert.equal(linesOf({ text })[1].run, "run1");
});

test("a run gets no second line, however the first one is written", async () => {
  const run = await play(world(), { agents: { build: built, review: passed } });
  for (const before of ['{ "run": "run1", "result": "stopped" }\n', '{"run":"\\u0072un1"}\n']) {
    assert.equal((await recordOf(run, { before })).text, before);
  }
});

test("a line of another run, or one nobody can read, never keeps a run from its own", async () => {
  const run = await play(world(), { agents: { build: built, review: passed } });
  const before = '{"run":"run2","builder":"run1"}\n{"run":"run1","date":\n';
  const { text } = await recordOf(run, { before });
  assert.ok(text.startsWith(before));
  assert.equal(linesOf({ text: text.slice(before.length) })[0].run, "run1");
});

test("the manager hears when the line could not be written, and which provider each role was on", async () => {
  const run = await play(free(ALL_LEFT), { agents: { build: built, review: passed } });
  const payload = told(run).at(-1);
  const state = world({ chats: manager(), shown: ended("completed", run.result, run.recorded) });
  state.modules["node:fs/promises"].appendFile = async () => { throw new Error("EACCES"); };
  await playEnding(state, { payload });
  assert.match(state.sent[0].text, /^\[[^\n]*\]\nMerged and live[\s\S]*Builder: claude\. Reviewer: codex\.[\s\S]*goblins-reviews\.jsonl[^\n]*EACCES/);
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
  assert.deepEqual(message.pull, { project: "/work/example-shop", url: PULL_URL });
  const answered = await play(world({ without: ["merge"] }), { agents, answers: { yes: [{ choice: "Merge" }] } });
  assert.match(answered.result.line, /^Merged and live/);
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
  assert.match(run.stopped, /hold[\s\S]*work\/fix-the-cart-total-run1/i);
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

test("a merge elsewhere before the changed ask was built is not called live", async () => {
  const state = world({ without: ["merge"] });
  const fix = { ...fixed, pushes: false, saves: () => { Object.assign(state.pull, { state: "MERGED", mergeCommit: { oid: MERGED } }); return {}; } };
  const run = await play(state, { agents: { build: built, review: passed, fix }, answers: { yes: [{ choice: "Change", reason: "Show the tax too" }] } });
  assert.match(run.result.line, /^Merged, not reviewed: .*had not passed/);
  assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
});

test("a pull request merged elsewhere at the reviewed commit goes on to the live check", async () => {
  const state = world({ without: ["merge"] });
  const run = await play(state, { agents: { build: built, review: passed }, answers: { yes: [{ pull: { state: "MERGED", mergeCommit: { oid: MERGED } } }] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(merges(state), []);
});

for (const timing of ["during review", "after a refused merge"]) {
  test(`a merge elsewhere ${timing} never starts a manual deploy`, async () => {
    const pull = { state: "MERGED", mergeCommit: { oid: MERGED } };
    const duringReview = timing === "during review";
    const state = world({ shop: { deploy: "Run it." }, refusals: duringReview ? [] : [{ pull }] });
    const review = duringReview ? { ...passed, saves: () => { Object.assign(state.pull, pull); return {}; } } : passed;
    const run = await play(state, { agents: { build: built, review, deploy: { isDone: true, version: "", problem: "" } } });
    assert.equal(merges(state).length, duringReview ? 0 : 1);
    assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
    assert.match(run.result.line, /^Merged, not proven live.*merged elsewhere/);
  });
}

for (const [name, error, stderr] of [
  ["a successful gh exit with an already merged warning", null, `! Pull request ${REPOSITORY}#7 was already merged\n`],
  ["a failed gh exit with blank stderr", new Error("merge failed"), " \r\n"],
  ["a failed gh exit with no message", new Error(), ""],
]) {
  test(`${name} cannot authorize a deploy`, async () => {
    const state = world({ shop: { deploy: "Run it." } });
    const real = state.modules["node:child_process"].execFile;
    state.modules["node:child_process"].execFile = (program, args, options, done) => {
      if (args[1] !== "merge") return real(program, args, options, done);
      Object.assign(state.pull, { state: "MERGED", mergeCommit: { oid: MERGED } });
      done(error, "", stderr);
    };
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "", problem: "" } } });
    assert.match(run.result.line, /^Merged, not proven live.*merged elsewhere/);
    assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
  });
}

for (const [name, change] of [
  ["another base", { baseRefName: "release" }],
  ["another branch", { headRefName: "other" }],
  ["a fork", { isCrossRepository: true }],
  ["another repository", { url: "https://github.com/owner/other/pull/7" }],
  ["another pull request", { url: PULL_URL + "1" }],
  ["no merge commit", { mergeCommit: null }],
  ["a partial merge commit", { mergeCommit: { oid: MERGED.slice(0, 7) } }],
]) {
  test(`an external merge with ${name} cannot reach live verification`, async () => {
    const pull = { state: "MERGED", mergeCommit: { oid: MERGED }, ...change };
    const run = await play(world({ without: ["merge"] }), { agents: { build: built, review: passed }, answers: { yes: [{ pull }] } });
    assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
    assert.match(run.result.line, /^Merged, not proven live/);
  });
}

for (const change of [{ baseRefName: "release" }, { headRefOid: SECOND }]) {
  test(`merge confirmation checks ${Object.keys(change)[0]} before deploying`, async () => {
    const state = world({ shop: { deploy: "Run it." } });
    const real = state.modules["node:child_process"].execFile;
    state.modules["node:child_process"].execFile = (program, args, options, done) => {
      if (args[1] === "view" && state.pull.state === "MERGED") Object.assign(state.pull, change);
      real(program, args, options, done);
    };
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "", problem: "" } } });
    assert.equal(merges(state).length, 1);
    assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
    assert.match(run.result.line, /^Merged, not/);
  });
}

for (const [name, pull, reason] of [
  ["merged elsewhere at another commit", { state: "MERGED", headRefOid: SECOND, mergeCommit: { oid: MERGED } }, /^Merged, not reviewed: Fix the cart total\. .*elsewhere at bbbbbbb/],
  ["closed elsewhere", { state: "CLOSED" }, /closed/],
]) {
  test(`a pull request ${name} ends the run instead of waiting on`, async () => {
    const run = await play(world({ without: ["merge"] }), { agents: { build: built, review: passed }, answers: { yes: [{ pull }] } });
    assert.match(run.stopped ?? run.result.line, reason);
    assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
  });
}

const question = { project: "shop", run: "run1", title: JOB.title, text: "Merge?", question: "yes-1-aaaaaaa", outcome: "", pull: { project: "/work/example-shop", url: PULL_URL } };

test("the question is closed once the pull request is merged or closed elsewhere", async () => {
  const state = world({ chats: { "manager-chat": {} } });
  await play(state, { workflow: "goblins-ship-tell", payload: question });
  assert.equal(state.sent.length, 1);
  assert.deepEqual(state.calls.find(({ withdrawn }) => withdrawn).withdrawn, { run: "run1", name: "yes-1-aaaaaaa", reason: "The pull request was merged or closed elsewhere." });
});

test("nothing watches the pull request any more when the question was answered", async () => {
  const state = world({ chats: { "manager-chat": {} } });
  const answered = { run: { endedAt: null }, steps: [{ name: "yes-1-aaaaaaa", status: "completed" }] };
  const reads = [{ run: { endedAt: null }, steps: [] }];
  Object.defineProperty(state.shown, "run1", { get: () => reads.shift() ?? answered });
  const run = await play(state, { workflow: "goblins-ship-tell", standing: ["timeout"], payload: question });
  assert.equal(run.stopped, undefined);
  assert.equal(state.sent.length, 1);
  assert.ok(!state.calls.some(({ withdrawn }) => withdrawn));
});

/** GitHub does not answer while `isDown` says so. */
const breakGitHub = (state, isDown) => {
  const real = state.modules["node:child_process"].execFile;
  state.modules["node:child_process"].execFile = (program, args, options, done) => (program === "gh" && isDown(args) ? done(new Error("HTTP 502"), "", "HTTP 502") : real(program, args, options, done));
};

const withdrawals = (state) => state.calls.filter(({ withdrawn }) => withdrawn).map(({ withdrawn }) => withdrawn.name);
const pulled = { project: "/work/example-shop", url: PULL_URL };

test("both questions name the pull request whose merge or close ends them", async () => {
  const run = await play(world({ without: ["merge"] }), { agents: { build: built, review: { ...passed, blocking: doubts.slice(0, 1) } }, answers: { ruling: [{ choice: "Accept" }] } });
  assert.deepEqual(told(run).filter(({ question }) => question).map(({ question, pull }) => [question, pull]), [["ruling-1", pulled], ["yes-1-aaaaaaa", pulled]]);
});

for (const name of ["ruling-1", "yes-1-aaaaaaa"]) {
  const payload = { ...question, question: name };

  test(`a merge withdraws ${name} while its message is held, and nothing is sent any more`, async () => {
    const state = world({ chats: { "manager-chat": { waits: [1, 1, 0] } } });
    await play(state, { workflow: "goblins-ship-tell", standing: ["timeout"], payload, maxSleeps: 0 });
    assert.deepEqual(state.sent, []);
    assert.deepEqual(withdrawals(state), [name]);
  });

  for (const over of ["MERGED", "CLOSED"]) {
    test(`${name} is withdrawn without a message when its pull request is ${over} already`, async () => {
      const state = world({ pull: { state: over }, chats: { "manager-chat": {} } });
      await play(state, { workflow: "goblins-ship-tell", payload, maxSleeps: 0 });
      assert.deepEqual(state.sent, []);
      assert.deepEqual(withdrawals(state), [name]);
    });
  }

  for (const [pullState, sent] of [["MERGED", 0], ["OPEN", 1]]) {
    test(`${name} waits for GitHub's answer before its message goes out, here ${pullState}`, async () => {
      const state = world({ pull: { state: pullState }, chats: { "manager-chat": {} } });
      let looks = 0;
      breakGitHub(state, () => ++looks <= 600);
      await play(state, { workflow: "goblins-ship-tell", payload, standing: Array(600).fill("timeout"), maxSleeps: 0 });
      assert.equal(looks, 601);
      assert.equal(state.sent.length, sent);
      assert.deepEqual(withdrawals(state), [name]);
    });
  }

  test(`${name} is withdrawn without a message when its pull request is merged already and the checks cannot be read`, async () => {
    const state = world({ pull: { state: "MERGED" }, chats: { "manager-chat": {} } });
    breakGitHub(state, (args) => args[1] === "checks");
    await play(state, { workflow: "goblins-ship-tell", payload, maxSleeps: 0 });
    assert.deepEqual(state.sent, []);
    assert.deepEqual(withdrawals(state), [name]);
  });

  test(`a withdrawal of ${name} before it is open is repeated until it is closed`, async () => {
    const state = world({ chats: { "manager-chat": {} } });
    const at = (status) => ({ run: { endedAt: null }, steps: status ? [{ name, status }] : [] });
    // Read before the message, before the watch and after each withdrawal.
    const reads = [at(), at(), at(), at(), at("running")];
    Object.defineProperty(state.shown, "run1", { get: () => reads.shift() ?? at("completed") });
    const run = await play(state, { workflow: "goblins-ship-tell", payload });
    assert.equal(run.stopped, undefined);
    assert.deepEqual(withdrawals(state), Array(4).fill(name));
    assert.equal(state.sent.length, 1);
  });
}

for (const odd of [undefined, null, "merged", "DRAFT"]) {
  test(`no question goes out while GitHub calls its pull request ${odd}`, async () => {
    const state = world({ pull: { state: odd }, chats: { "manager-chat": {} } });
    const sent = [];
    await play(state, { workflow: "goblins-ship-tell", payload: question, standing: ["timeout", "timeout", "timeout"], steps: { get "send-3"() { sent.push(state.sent.length); state.pull.state = "OPEN"; return undefined; } }, maxSleeps: 0 });
    assert.deepEqual([...new Set(sent)], [0]);
    assert.equal(state.sent.length, 1);
  });
}

test("a message without a pull request gives up after two weeks with a busy manager", async () => {
  const state = world({ chats: { "manager-chat": { pendingRequestCount: 1 } } });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: { ...question, question: "files", pull: undefined }, maxSleeps: 600 });
  assert.match(run.stopped, /could not be reached for over two weeks/);
  assert.deepEqual(state.sent, []);
});

test("a message ends with its question although the settings are broken by then", async () => {
  const state = world({ chats: { "manager-chat": {} }, files: { "/home/.goblins-ship.json": "{" }, shown: { run1: { run: { endedAt: null }, steps: [{ name: question.question, status: "completed" }] } } });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: question, standing: ["timeout"], maxSleeps: 0 });
  assert.ok(!run.names.includes("send-2"));
  assert.deepEqual(state.sent, []);
});

test("a withdrawal stops once the run has ended", async () => {
  const state = world({ chats: { "manager-chat": {} } });
  const reads = Array(2).fill({ run: { endedAt: null }, steps: [] });
  Object.defineProperty(state.shown, "run1", { get: () => reads.shift() ?? { run: { endedAt: "2030-01-01" }, steps: [] } });
  await play(state, { workflow: "goblins-ship-tell", payload: question });
  assert.deepEqual(withdrawals(state), ["yes-1-aaaaaaa"]);
});

test("a break at GitHub or T3 changes nothing, and the next round looks again", async () => {
  const state = world({ chats: { "manager-chat": {} } });
  const steps = { "send-1": { outcome: "failed", reason: "HTTP 502" }, "answered-1": { outcome: "failed", reason: "HTTP 502" }, "answered-2": { outcome: "failed", reason: "HTTP 502" }, "withdraw-1": { outcome: "failed", reason: "HTTP 502" } };
  Object.defineProperty(state.shown, "run1", { get: () => ({ run: { endedAt: null }, steps: withdrawals(state).length > 0 ? [{ name: question.question, status: "completed" }] : [] }) });
  const run = await play(state, { workflow: "goblins-ship-tell", standing: ["timeout", "timeout", "timeout"], steps, payload: question });
  assert.equal(run.stopped, undefined);
  assert.deepEqual(withdrawals(state), ["yes-1-aaaaaaa"]);
  assert.equal(state.sent.length, 1);
});

test("a branch that conflicts at the merge goes back to the builder", async () => {
  const state = world({ refusals: [{ pull: { mergeable: "CONFLICTING" } }] });
  const run = await play(state, {
    heads: [FIRST, SECOND],
    agents: { build: built, review: passed, fix: { summary: "merged main", rejected: [], saves: () => { state.pull.mergeable = "MERGEABLE"; return {}; } } },
  });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "fix-1"), /Merge main into the branch/);
  assert.equal(merges(state).at(-1).args.at(-1), SECOND);
});

test("a merge GitHub refuses ends with GitHub's reason", async () => {
  const run = await play(world({ refusals: Array(9).fill({ reason: "a review from the owner is required" }) }), { agents: { build: built, review: passed } });
  assert.match(run.stopped, /a review from the owner is required/);
});

test("a merge failure with no diagnostic still stops with a reason", async () => {
  const state = world({ refusals: Array(9).fill({ reason: "" }) });
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.stopped, /not confirmed.*gh failed/);
  assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
});

test("a merge is called a merge when GitHub is down right after it", async () => {
  const state = world({ shop: { deploy: "Run it." } });
  breakGitHub(state, () => state.pull.state === "MERGED");
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged, not proven live[\s\S]*HTTP 502[\s\S]*no deploy and no live check/);
  assert.ok(!run.names.some((step) => /^(deploy|live)/.test(step)));
});

test("a short break at GitHub after the merge does not end the run", async () => {
  const state = world();
  let breaks = 2;
  breakGitHub(state, () => state.pull.state === "MERGED" && breaks-- > 0);
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged and live[\s\S]*merged as eeeeeee/);
  assert.equal(merges(state).length, 1);
});

test("a merge whose answer got lost is never called not merged", async () => {
  const state = world();
  const real = state.modules["node:child_process"].execFile;
  state.modules["node:child_process"].execFile = (program, args, options, done) => real(program, args, options, args[1] === "merge" ? () => done(new Error("HTTP 502"), "", "HTTP 502") : done);
  breakGitHub(state, () => state.pull.state === "MERGED");
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.stopped, /not confirmed[\s\S]*HTTP 502[\s\S]*no deploy and no live check/);
  assert.doesNotMatch(run.stopped, /did not merge/);
});

test("a merge GitHub took but has not made is not called a merge", async () => {
  const state = world();
  const real = state.modules["node:child_process"].execFile;
  state.modules["node:child_process"].execFile = (program, args, options, done) => (args[1] === "merge" ? done(null, "", "") : real(program, args, options, done));
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.stopped, /did not merge[\s\S]*not merged yet/);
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
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(run.result.pictures, ["/home/.goblins-ship/run1/look-1-phone.png", "/home/.goblins-ship/run1/look-1-desktop.png"]);
});

for (const [name, live] of [
  ["negative check with no pictures", { ...look(() => ({}), false), seen: "" }],
  ["negative check with pictures", { ...look(bothPictures, false), seen: "" }],
  ["positive check with no observation", { ...look(bothPictures), seen: "  " }],
]) {
  test(`a ${name} cannot prove a page is live`, async () => {
    const run = await play(world({ shop: { live: { page } } }), { agents: { build: built, review: passed, live } });
    assert.match(run.result.line, /^Merged, not proven live/);
    assert.deepEqual(run.result.pictures, []);
  });
}

for (const version of ["1.5.0-rc.1", "1.5.0+build", "11.5.0", "1.5.01", "1.5.0.1"]) {
  test(`${version} is not proof of deployment of 1.5.0`, async () => {
    const state = world({ shop: { deploy: "Run it." }, answers: ["1.4.0", JSON.stringify({ version })] });
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
    assert.match(run.result.line, /^Merged, not proven live/);
  });
}

test("a different commit with the same first seven characters is not live proof", async () => {
  const state = world({ answers: ["{}", MERGED.slice(0, 7) + "0".repeat(33)] });
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged, not proven live/);
});

test("a release can replace a prerelease at the same version endpoint", async () => {
  const state = world({ shop: { deploy: "Run it." }, answers: ["1.5.0-rc.1", '{"version":"1.5.0"}'] });
  const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Merged and live/);
});

for (const [name, answer] of [
  ["a pending version", { version: "1.4.0", pendingVersion: "1.5.0" }],
  ["a pending commit", { commit: FIRST, pendingCommit: MERGED }],
  ["an old build in history", { history: [{ version: "1.5.0", commit: MERGED }] }],
  ["a list of versions", { version: ["1.5.0"] }],
  ["a version in the commit field", { commit: "1.5.0" }],
  ["a commit in the version field", { version: MERGED }],
  ["a conflicting commit", { version: "1.5.0", commit: FIRST }],
  ["a conflicting version", { version: "1.4.0", commit: MERGED }],
  ["an unfinished response", '{"version":"1.5.0"'],
  ["a status message", "1.5.0 is still pending"],
]) {
  test(`${name} cannot prove deployment`, async () => {
    const answers = ['{"version":"1.4.0"}', typeof answer === "string" ? answer : JSON.stringify(answer)];
    const state = world({ shop: { deploy: "Run it." }, answers });
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
    assert.match(run.result.line, /^Merged, not proven live/);
  });
}

test("a pending version counts only once it becomes the current version", async () => {
  const answers = [
    '{"version":"1.4.0","pendingVersion":"1.5.0"}',
    '{"version":"1.4.0","pendingVersion":"1.5.0"}',
    '{"version":"1.5.0","pendingVersion":"1.6.0"}',
  ];
  const state = world({ shop: { deploy: "Run it." }, answers });
  const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(state.calls.filter(({ fetched }) => fetched === COMMIT_ADDRESS).length, 3);
});

test("a pending commit can become the current commit", async () => {
  const state = world({ answers: [JSON.stringify({ commit: FIRST, pendingCommit: MERGED }), JSON.stringify({ commit: MERGED })] });
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged and live/);
});

for (const [name, after] of [
  ["a bare short commit", MERGED.slice(0, 7)],
  ["a JSON commit string", JSON.stringify(MERGED)],
  ["a JSON version string", '"1.5.0"'],
]) {
  test(`${name} can identify the current build on its own`, async () => {
    const state = world({ shop: { deploy: "Run it." }, answers: ["1.4.0", after] });
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
    assert.match(run.result.line, /^Merged and live/);
  });
}

test("a partial response at the size limit cannot prove the current build", async () => {
  const state = world({ answers: ["{}", JSON.stringify({ commit: MERGED, padding: "x".repeat(20_000) })] });
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.result.line, /^Merged, not proven live.*20,000/);
});

for (const previous of ["{}", '{"version":null}', '{"pendingVersion":"1.4.0"}', "temporarily out of service"]) {
  test(`a version cannot prove a change from an unknown version in ${previous}`, async () => {
    const state = world({ shop: { deploy: "Run it." }, answers: [previous, '{"version":"1.5.0"}'] });
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
    assert.match(run.result.line, /^Merged, not proven live/);
  });
}

test("matching commit and version fields prove the live release together", async () => {
  const answers = [JSON.stringify({ commit: FIRST, version: "1.4.0" }), JSON.stringify({ commit: MERGED, version: "1.5.0" })];
  const state = world({ shop: { deploy: "Run it." }, answers });
  const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Merged and live/);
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

test("the merge lock is free before the deploy starts, and deploys of a repository take turns", async () => {
  const state = world({ shop: { deploy: "Run the deploy script." }, answers: ["1.4.0", "1.5.0"] });
  const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Merged and live/);
  assert.match(briefOf(run, "deploy"), new RegExp(`${MERGED}[\\s\\S]*Run the deploy script`));
  const order = state.calls.flatMap(({ entered, left, agent }) => (entered ? [`in ${entered}`] : left ? [`out ${left}`] : agent === "deploy" ? [agent] : []));
  assert.deepEqual(order, [
    `in goblins-ship ${REPOSITORY}`,
    `out goblins-ship ${REPOSITORY}`,
    `in goblins-ship deploy ${REPOSITORY}`,
    "deploy",
    `out goblins-ship deploy ${REPOSITORY}`,
  ]);
});

test("a deploy that failed is reported as merged, not proven live", async () => {
  const run = await play(world({ shop: { deploy: "Run the deploy script." } }), { agents: { build: built, review: passed, deploy: { isDone: false, version: "", problem: "The host is down." } } });
  assert.match(run.result.line, /^Merged, not proven live[\s\S]*The host is down/);
});

test("a spent account waits and goes on in the same chat, once", async () => {
  const run = await play(world(), { agents: { build: [{ failed: LIMIT }, { failed: LIMIT }, built], review: passed } });
  assert.match(run.result.line, /^Merged and live/);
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
  assert.match(run.result.line, /^Merged and live/);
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
  const others = [{ key: "other/end", endedAt: null }, { key: "gone/end", endedAt: "2030-01-01" }];
  const state = world({ others });
  state.stored = { other: { repository: REPOSITORY, files: ["app"] }, gone: { repository: REPOSITORY, files: [] } };
  const run = await play(state, { agents: { build: built, review: passed }, maxSleeps: 1 });
  assert.equal(run.stopped, "slept too often");
  assert.deepEqual(run.said, []);
  assert.match(told(run)[0].text, /other[\s\S]*same files/);
  assert.deepEqual(Object.keys(state.stored), ["other"]);
  others[0].endedAt = "2030-01-02";
  const free = await play(state, { runId: "run2", agents: { build: built, review: passed } });
  assert.match(free.result.line, /^Merged and live/);
  assert.deepEqual(Object.keys(state.stored), ["run2"]);
});

for (const [name, held, isShared] of [
  ["another folder", ["docs"], false],
  ["a longer name", ["app/cart.json"], false],
  ["a pattern over the folder", ["app/*.js"], true],
  ["no list, which means everything", [], true],
  ["the whole folder", ["."], true],
  ["a list in braces", ["app/{cart,menu}.js"], true],
  ["a way around", ["docs/../app/cart.js"], true],
  ["a full path", ["C:/work/example-shop/app/cart.js"], true],
  ["everything but one file", ["!docs/a.md"], true],
  ["a folder written from here", ["./docs/"], false],
]) {
  test(`${name} ${isShared ? "counts" : "does not count"} as shared files`, async () => {
    const state = world();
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
  ["a misspelt provider under never", { shop: { never: ["claud"] } }, /never use "claud"/],
  ["never as a single name", { shop: { never: "codex" } }, /never as a list/],
]) {
  test(`settings with ${name} stop the run before anything starts`, async () => {
    const run = await play(world({ shop: change.shop }), { payload: change.payload ?? JOB });
    assert.match(run.stopped, reason);
    assert.deepEqual(run.said, []);
  });
}

const APPROVED = [
  { instance: "claudeAgent_one", model: "large", driver: "claude" },
  { instance: "work", model: "other", driver: "codex" },
  { instance: "claudeAgent_two", model: "large", driver: "claude" },
];
const approve = (never_move_to, entries = APPROVED) => ({ "/home/.goblins-fallback.json": JSON.stringify({ approvedOn: "2030-01-01", move: "urgent", entries, never_move_to }) });
const keptOff = (script = {}) => {
  const settings = structuredClone(SETTINGS);
  settings.accounts = [{ instanceId: "work", model: "other" }, ...settings.accounts.filter(({ instanceId }) => instanceId !== "codex")];
  return { settings, files: approve({ codex: ["project-shop"] }), ...script };
};
const usedAccounts = (run) => [...new Set(run.said.filter(({ model }) => model).map(({ model }) => model.instanceId))];

test("a project the owner keeps off a provider never builds, reviews or goes live on it", async () => {
  const run = await play(world(keptOff({ shop: { live: { page }, deploy: "Run it." } })), { agents: { build: built, review: passed, deploy: { isDone: true, version: "", problem: "" }, live: look(bothPictures) } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(usedAccounts(run), ["claudeAgent_one"]);
});

for (const [name, script, accounts] of [
  ["given by its ID", { shop: { folder: "project-shop" } }, ["claudeAgent_one"]],
  ["that nothing keeps off a provider", { files: approve({ codex: ["project-other"] }) }, ["work", "claudeAgent_one"]],
  ["without an approved list", { files: {} }, ["work"]],
  ["without a rule in a list that names no driver", { files: approve(undefined, [{ instance: "work", model: "other" }]) }, ["work"]],
  ["kept off a provider the list writes in two ways", { files: approve({ cursor: ["project-shop"] }, [["cursor_one", "Cursor"], ["codex", "codex"], ["cursor_two", "cursor"]].map(([instance, driver]) => ({ instance, driver, model: "any" }))), settings: { ...SETTINGS, accounts: ["cursor_one", "codex", "cursor_two"].map((instanceId) => ({ instanceId, model: "any" })) } }, ["codex"]],
  ["on an account that is not in the list", { files: approve({ claude: ["project-shop"] }, [{ instance: "claudeAgent_one", driver: "claude", model: "large" }, { instance: "spare", driver: "codex", model: "other" }]), settings: { ...SETTINGS, accounts: [{ instanceId: "unlisted", model: "x" }, { instanceId: "spare", model: "other" }] } }, ["spare"]],
  ["with its own never as well", { shop: { never: ["claudeAgent_one"] } }, ["claudeAgent_two"]],
]) {
  test(`a project ${name} uses only ${accounts}`, async () => {
    const run = await play(world(keptOff(script)), { agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(usedAccounts(run), accounts);
  });
}

for (const role of ["builder", "reviewer"]) {
  test(`a ${role} on a provider the owner keeps the project off stops the run`, async () => {
    const run = await play(world(keptOff({ shop: { [role]: { instanceId: "work", model: "other" } } })));
    assert.match(run.stopped, new RegExp(`${role}[\\s\\S]*never use`));
    assert.deepEqual(run.said, []);
  });
}

test("chats are never settled on a provider the owner keeps the project off", async () => {
  const state = world(keptOff({ shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } }));
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": [{ failed: LIMIT }, settles(state)] } });
  assert.deepEqual(usedAccounts(run), ["claudeAgent_one", "claudeAgent_two"]);
});

test("chats are not settled on an account the owner takes away while another one tries", async () => {
  const state = world(keptOff({ files: approve(undefined), shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } }));
  const spent = { get failed() { Object.assign(state.files, approve({ claude: ["project-shop"] })); return LIMIT; } };
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": spent, settle: settles(state) } });
  assert.deepEqual(usedAccounts(run), ["work"]);
  assert.ok(state.chats["chat-review"].settled);
});

const moves = (state) => state.calls.filter(({ args }) => args?.[2] === "configure").map(({ args }) => args[args.indexOf("--provider") + 1]);

test("an urgent run never moves to a provider the owner keeps the project off", async () => {
  const state = world(keptOff());
  const run = await play(state, { payload: { ...JOB, urgent: true }, agents: { build: [{ failed: LIMIT }, built], review: passed } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["claudeAgent_two"]);
});

test("an urgent run waits and says why when the approved list breaks on the way", async () => {
  const state = world(keptOff());
  const spent = { get failed() { state.files["/home/.goblins-fallback.json"] = "{"; return LIMIT; } };
  const repair = () => Object.assign(state.files, keptOff().files);
  const run = await play(state, { payload: { ...JOB, urgent: true }, agents: { build: [spent, built], review: passed }, asleep: repair });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), []);
  assert.ok(run.slept.some(([step]) => step.startsWith("build-usage")));
  assert.match(told(run)[0].text, /no other account[\s\S]*goblins-fallback\.json/);
});

const LIST = "/home/.goblins-fallback.json";
const withShop = (change) => {
  const { settings } = keptOff();
  change(settings);
  return { "/home/.goblins-ship.json": JSON.stringify(settings) };
};
for (const [name, files, reason, isReadable = true] of [
  ["the approved list keeps the project off its provider", approve({ claude: ["project-shop"] }), /claudeAgent_one/],
  ["the project's own never names its provider", withShop(({ projects }) => { projects.shop.never = ["claude"]; }), /claudeAgent_one/],
  ["nobody approves its account any more", withShop((settings) => { settings.accounts.length = 1; }), /claudeAgent_one/],
  ["the approved list cannot be read", { [LIST]: "{" }, /goblins-fallback\.json/, false],
]) {
  test(`a review ${isReadable ? "takes an allowed account" : "does not start"} once ${name}`, async () => {
    const state = world(keptOff({ files: approve(undefined) }));
    const run = await play(state, { agents: { build: { ...built, saves: () => files }, review: passed } });
    if (!isReadable) assert.match(run.stopped, reason);
    assert.deepEqual(usedAccounts(run), ["work"]);
    assert.equal(state.pull.state, isReadable ? "MERGED" : "OPEN");
  });

  test(`a chat hears nothing more once ${name}`, async () => {
    const state = world(keptOff({ files: approve(undefined) }));
    const run = await play(state, { agents: { build: built, review: [{ failed: LIMIT }, passed] }, asleep: () => Object.assign(state.files, files) });
    assert.match(run.stopped, reason);
    assert.deepEqual(run.said.map(({ step }) => step), ["build-chat", "build", "review-chat", "review-1"]);
    assert.equal(state.pull.state, "OPEN");
  });
}

for (const [role, rule, steps] of [
  ["reviewer", "claude", ["build-chat", "build"]],
  ["builder", "codex", ["build-chat", "build", "review-chat", "review-1"]],
]) {
  test(`a named ${role} gets nothing more once the owner keeps the project off its provider`, async () => {
    const shop = { builder: { instanceId: "work", model: "other" }, reviewer: { instanceId: "claudeAgent_one", model: "large" } };
    const state = world(keptOff({ files: approve(undefined), shop }));
    const saves = () => approve({ [rule]: ["project-shop"] });
    const agents = { build: { ...built, ...(role === "reviewer" && { saves }) }, review: { ...passed, blocking: [blocker("The tax is missing.")], saves } };
    const run = await play(state, { agents });
    assert.match(run.stopped, new RegExp(`${role}[\\s\\S]*never use`));
    assert.deepEqual(run.said.map(({ step }) => step), steps);
  });
}

test("chats wait for a broken approved list, and the ending says why", async () => {
  const state = world(keptOff({ files: { "/home/.goblins-fallback.json": "{" }, shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } }));
  const run = await play(state, { ...cancelled, maxSleeps: 2 });
  assert.deepEqual(run.said, []);
  assert.match(told(run)[0].text, /not settled yet[\s\S]*goblins-fallback\.json/);
});

const FREE = [...APPROVED.filter(({ instance }) => instance !== "work"), { instance: "codex", model: "other", driver: "codex" }, { instance: "spare", model: "other", driver: "codex", last_resort: true }];
const free = (limits, script = {}) => {
  const settings = structuredClone(SETTINGS);
  settings.accounts.push({ instanceId: "spare", model: "other" });
  return world({ settings, limits, files: approve(undefined, FREE), ...script });
};
const left = (percent, resets_at = null) => ({ status: percent === 0 ? "out" : percent <= 10 ? "low" : "available", left_percent: percent, resets_at });
const SOON = "2030-01-01T05:00:00+00:00";
const LATER = "2030-01-02T05:00:00+00:00";
const roles = (run) => ["build-chat", "review-chat"].map((step) => run.said.find((call) => call.step === step).model.instanceId);

const UNREAD = { status: "unknown", reason: "The limit read failed" };
const named = (instanceId) => ({ instanceId, model: "any" });
const ALL_LEFT = { claudeAgent_one: left(40), codex: left(70), claudeAgent_two: left(90), spare: left(100) };
const reads = (state) => state.calls.filter(({ program }) => program === "python3");

for (const [name, limits, expected, isWaiting = false] of [
  ["all have room", ALL_LEFT, ["claudeAgent_two", "codex"]],
  ["only one provider has room", { claudeAgent_one: left(0, LATER), codex: left(60), claudeAgent_two: left(0, SOON), spare: left(100) }, ["codex", "codex"]],
  ["the best one is unknown", { claudeAgent_one: left(30), codex: left(50), claudeAgent_two: UNREAD, spare: left(100) }, ["codex", "claudeAgent_one"]],
  ["only the last resort has room", { claudeAgent_one: left(0, LATER), codex: left(0, SOON), claudeAgent_two: left(0, SOON), spare: left(80) }, ["spare", "spare"]],
  ["the last resort cannot be read and the rest is out", { claudeAgent_one: left(0, LATER), codex: left(0, LATER), claudeAgent_two: left(0, SOON), spare: UNREAD }, ["claudeAgent_two", "codex"], true],
  ["one regular account cannot be read and the rest is out", { claudeAgent_one: left(0, LATER), codex: UNREAD, claudeAgent_two: left(0, SOON), spare: left(80) }, ["codex", "claudeAgent_two"], true],
  ["a used-up account still shows some left", { claudeAgent_one: { ...left(0, LATER), left_percent: 80 }, codex: left(60), claudeAgent_two: left(0, SOON), spare: left(100) }, ["codex", "codex"]],
  ["another provider has less room than the builder's", { claudeAgent_one: left(90), codex: left(11), claudeAgent_two: left(80), spare: left(100) }, ["claudeAgent_one", "codex"]],
  ["another provider is almost out", { claudeAgent_one: left(90), codex: left(5), claudeAgent_two: left(80), spare: left(100) }, ["claudeAgent_one", "claudeAgent_one"]],
  ["every account is almost out", { claudeAgent_one: left(9), codex: left(5), claudeAgent_two: left(8), spare: left(9) }, ["claudeAgent_one", "codex"]],
  ["nothing can be read", undefined, ["claudeAgent_one", "codex"]],
]) {
  test(`when ${name}, the run builds on ${expected[0]} and has ${expected[1]} check it`, async () => {
    const run = await play(free(limits), { agents: { build: built, "review-chat": [...(isWaiting ? [{ failed: LIMIT }] : []), "ready"], review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(roles(run), expected);
    assert.equal(run.slept.some(([step]) => step.startsWith("review-chat-usage")), isWaiting);
  });
}

test("the reviewer is chosen by the usage left when the review opens", async () => {
  for (const [now, expected] of [
    [{ claudeAgent_one: left(10), codex: left(0, SOON), claudeAgent_two: left(60) }, "claudeAgent_two"],
    [{ claudeAgent_one: left(10), codex: left(30), claudeAgent_two: left(60) }, "codex"],
    [{ claudeAgent_one: left(0, SOON), codex: left(0, LATER), claudeAgent_two: left(0, SOON) }, "codex"],
  ]) {
    const script = { limits: { claudeAgent_one: left(90), codex: left(70), claudeAgent_two: left(20) }, files: approve(undefined, FREE) };
    const state = world(script);
    const run = await play(state, { agents: { build: { ...built, saves: () => { script.limits = now; return {}; } }, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(roles(run), ["claudeAgent_one", expected]);
  }
});

test("the reviewer avoids each provider the builder worked on", async () => {
  for (const most of ["a", "b"]) {
    const files = approve(undefined, [entry("a", "claude"), entry("b", "codex"), entry("c", "other")]);
    const script = { settings: { ...SETTINGS, accounts: ["a", "b", "c"].map(named) }, shop: { builder: named("a") }, limits: { b: left(20), c: left(30) }, files };
    const state = world(script);
    const run = await play(state, { payload: urgent, agents: { build: [{ failed: LIMIT }, { ...built, saves: () => { script.limits = { [most]: left(90), c: left(30) }; return {}; } }], review: passed } });
    assert.deepEqual(moves(state), ["b"]);
    assert.deepEqual(roles(run), ["a", "c"]);
  }
});

const entry = (instance, driver, more = {}) => ({ instance, model: "any", driver, ...more });
for (const [name, accounts, entries, limits, expected] of [
  ["one account", ["a"], [entry("a", "claude")], { a: left(50) }, ["a", "a"]],
  ["two accounts of one provider", ["a", "b"], [entry("a", "claude"), entry("b", "claude")], { a: left(20), b: left(50) }, ["b", "b"]],
  ["one provider the list writes in two ways", ["a", "b", "c"], [entry("a", "Cursor"), entry("b", "cursor"), entry("c", "codex")], { a: left(90), b: left(80), c: left(20) }, ["a", "c"]],
  ["another provider only as a last resort", ["a", "b"], [entry("a", "claude"), entry("b", "codex", { last_resort: true })], { a: left(20), b: left(100) }, ["a", "a"]],
  ["nothing but last resorts", ["a", "b"], [entry("c", "claude"), entry("a", "claude", { last_resort: true }), entry("b", "codex", { last_resort: true })], { a: UNREAD, b: UNREAD, c: left(50) }, ["a", "b"]],
  ["an account the list does not name", ["x", "a", "b"], [entry("a", "claude"), entry("b", "codex")], undefined, ["a", "b"]],
  ["an account the list names without a driver", ["x", "a", "b"], [entry("x", undefined), entry("a", "claude"), entry("b", "codex")], undefined, ["a", "b"]],
  ["no account the list names", ["x", "y"], [entry("a", "claude")], { a: left(50) }, ["x", "x"]],
]) {
  test(`a project with ${name} builds on ${expected[0]} and has ${expected[1]} check it in a new chat`, async () => {
    const settings = { ...SETTINGS, accounts: accounts.map(named) };
    const run = await play(world({ settings, limits, files: approve(undefined, entries) }), { agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(roles(run), expected);
    assert.notEqual(run.said.find(({ step }) => step === "build").thread.threadId, run.said.find(({ step }) => step === "review-1").thread.threadId);
  });
}

test("the ending settles its chats when only one provider is left", async () => {
  const settings = { ...SETTINGS, accounts: [named("a"), named("b")] };
  const state = world({ settings, files: approve(undefined, [entry("a", "claude"), entry("b", "claude")]), shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } });
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": settles(state) } });
  assert.deepEqual(usedAccounts(run), ["a"]);
});

test("named accounts start as given, and a free role goes to another provider", async () => {
  const limits = { claudeAgent_one: left(20), codex: left(30), claudeAgent_two: left(90), spare: left(100) };
  for (const [shop, expected] of [
    [{ builder: named("codex"), reviewer: named("claudeAgent_one") }, ["codex", "claudeAgent_one"]],
    [{ builder: named("claudeAgent_one"), reviewer: named("claudeAgent_two") }, ["claudeAgent_one", "claudeAgent_two"]],
    [{ builder: named("codex") }, ["codex", "claudeAgent_two"]],
    [{ reviewer: named("claudeAgent_two") }, ["codex", "claudeAgent_two"]],
  ]) {
    const run = await play(free(limits, { shop }), { agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(roles(run), expected);
  }
});

for (const [name, codex, expected] of [
  ["is out", left(0, SOON), "claudeAgent_one"],
  ["cannot be read", UNREAD, "codex"],
]) {
  test(`with a named reviewer and another provider that ${name}, the builder is ${expected}`, async () => {
    const state = free({ claudeAgent_one: left(50), codex, claudeAgent_two: left(20), spare: left(100) }, { shop: { reviewer: named("claudeAgent_two") } });
    const run = await play(state, { agents: { build: built, review: passed } });
    assert.deepEqual(roles(run), [expected, "claudeAgent_two"]);
  });
}

for (const [name, account, expected] of [
  ["only its ID says the provider of", "claudeAgent_one", "codex"],
  ["nothing says the provider of", "home", "claudeAgent_two"],
]) {
  test(`with a named builder the list does not know and ${name}, ${expected} reviews`, async () => {
    const files = approve(undefined, [entry("claudeAgent_two", "claude"), entry("codex", "codex")]);
    const limits = { claudeAgent_two: left(90), codex: left(50) };
    const state = world({ settings: { ...SETTINGS, accounts: ["claudeAgent_two", "codex"].map(named) }, files, limits, shop: { builder: named(account) } });
    const run = await play(state, { agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(roles(run), [account, expected]);
  });
}

const urgent = { ...JOB, urgent: true };
const three = (names) => world({
  settings: { ...SETTINGS, accounts: names.map(named) },
  files: approve(undefined, [entry("a", "claude"), entry("b", "codex"), entry("c", "other"), entry("a2", "claude"), entry("b2", "codex"), entry("c-late", "claude")]),
});

test("an urgent check never moves to the builder's provider", async () => {
  const state = free(ALL_LEFT);
  const run = await play(state, { payload: urgent, agents: { build: built, review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["spare"]);
});

test("an urgent check never moves to the builder's provider without an approved list either", async () => {
  const accounts = ["claudeAgent_one", "codex", "claudeAgent_two", "codex_two"].map(named);
  const state = world({ settings: { ...SETTINGS, accounts }, shop: { builder: named("claudeAgent_one"), reviewer: named("codex") } });
  const run = await play(state, { payload: urgent, agents: { build: built, review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["codex_two"]);
});

test("an urgent builder and reviewer never move to the same provider", async () => {
  const state = three(["a", "b", "c"]);
  const run = await play(state, { payload: urgent, agents: { build: [{ failed: LIMIT }, built], review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["c"]);
  assert.ok(run.slept.some(([step]) => step.startsWith("review-1-usage")));
});

test("an urgent builder never moves to a provider the reviewer has left", async () => {
  const state = three(["a", "b", "c", "b2", "a2"]);
  const run = await play(state, { payload: urgent, heads: [FIRST, SECOND], agents: { build: built, review: [{ failed: LIMIT }, { ...passed, blocking: [blocker("tax is lost")] }, passed], fix: [{ failed: LIMIT }, { summary: "fixed", rejected: [] }] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["c", "a2"]);
});

test("an urgent move never takes an account whose provider the list does not name", async () => {
  const state = three(["a", "b", "x"]);
  const run = await play(state, { payload: urgent, agents: { build: built, review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), []);
});

test("an urgent run tries regular accounts before a last resort saved first", async () => {
  const settings = { ...SETTINGS, accounts: ["spare", "a", "b"].map(named) };
  const state = world({ settings, files: approve(undefined, [entry("a", "claude"), entry("b", "claude"), entry("spare", "claude", { last_resort: true })]) });
  const run = await play(state, { payload: urgent, agents: { build: [{ failed: LIMIT }, { failed: LIMIT }, built], review: passed } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["b", "spare"]);
});

test("a named account can still move in an urgent run", async () => {
  const state = free(ALL_LEFT, { shop: { builder: named("codex"), reviewer: named("claudeAgent_one") } });
  const run = await play(state, { payload: urgent, agents: { build: built, review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["claudeAgent_two"]);
});

for (const [name, script, readers] of [
  ["from the first reader there is", {}, [READERS[0], READERS[0]]],
  ["from the second folder when the first has none", { readers: READERS.slice(1) }, [READERS[1], READERS[1]]],
  ["not again after a failed reading", { limits: undefined }, [READERS[0], READERS[0]]],
  ["and only for the builder when the reviewer is named", { shop: { reviewer: named("claudeAgent_one") } }, [READERS[0]]],
  ["never without a reader", { readers: [] }, []],
  ["never with both roles named", { shop: { builder: named("codex"), reviewer: named("claudeAgent_one") } }, []],
  ["never without an approved list", { files: {} }, []],
]) {
  test(`usage is read once for each free role, ${name}`, async () => {
    const state = free(ALL_LEFT, script);
    const run = await play(state, { payload: urgent, agents: { build: [{ failed: LIMIT }, built], review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(reads(state).map(({ args }) => args[1]), readers);
    assert.ok(reads(state).every(({ options }) => options.timeout <= 60_000));
  });
}

test("never covers every account the list gives that driver, whatever its name", async () => {
  const settings = { ...SETTINGS, accounts: [named("b"), named("a")] };
  const files = approve(undefined, [entry("a", "claude"), entry("b", "codex")]);
  const run = await play(world({ settings, files, shop: { never: ["codex"] } }), { agents: { build: built, review: passed } });
  assert.deepEqual(roles(run), ["a", "a"]);
  assert.match((await play(world({ settings, files, shop: { never: ["codex"], reviewer: named("b") } }))).stopped, /reviewer[\s\S]*never use/);
});

for (const [name, never, script, account] of [
  ["a provider that no list names", ["claude"], {}, "codex"],
  ["a provider in capitals", ["Claude"], {}, "codex"],
  ["an account in capitals", ["CLAUDEAGENT_ONE "], {}, "codex"],
  ["a provider by the name T3 uses", ["claudeAgent"], { accounts: ["work", "codex"], files: approve(undefined, [entry("work", "claude"), entry("codex", "codex")]) }, "codex"],
  ["a provider the list writes in capitals", ["cursor"], { accounts: ["work", "codex"], files: approve(undefined, [entry("work", "Cursor"), entry("codex", "codex")]) }, "codex"],
  ["a provider that none of its accounts use", ["codex"], { accounts: ["claudeAgent", "cursor"] }, "claudeAgent"],
  ["an account it does not list any more", ["codex_old"], {}, "claudeAgent_one"],
  ["a name that an account continues", ["work"], { accounts: ["work_mail", "codex"] }, "codex"],
]) {
  test(`never works with ${name}`, async () => {
    const settings = { ...SETTINGS, accounts: script.accounts?.map(named) ?? SETTINGS.accounts };
    const run = await play(world({ settings, files: script.files ?? {}, shop: { never } }), { agents: { build: built, review: passed } });
    assert.deepEqual(roles(run), [account, account]);
  });
}

test("never stops the run when nothing says which provider an account is on", async () => {
  const unnamed = [{ instance: "work", model: "other" }];
  for (const [accounts, shop] of [[["work", "claudeAgent_one"], {}], [["claudeAgent_one"], { reviewer: named("work") }]]) {
    for (const files of [{}, approve(undefined, unnamed)]) {
      const run = await play(world({ settings: { ...SETTINGS, accounts: accounts.map(named) }, files, shop: { never: ["codex"], ...shop } }));
      assert.match(run.stopped, /never use codex[\s\S]*provider work/);
      assert.deepEqual(run.said, []);
    }
  }
});

test("never keeps a named reviewer off its provider without a list", async () => {
  const run = await play(world({ shop: { never: ["claude"], reviewer: named("claudeAgent_one") } }));
  assert.match(run.stopped, /reviewer claudeAgent_one[\s\S]*never use/);
});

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

for (const [name, providerInstanceId, list, repair] of [
  ["the manager's chat is on a provider the owner keeps the project off", "work", undefined, (state) => Object.assign(state.chats["manager-chat"], { providerInstanceId: "claudeAgent_two" })],
  ["nothing says which provider the manager's chat is on", "home", undefined, (state) => Object.assign(state.files, approve(undefined))],
  ["the approved list cannot be read", "claudeAgent_one", "{", (state) => Object.assign(state.files, approve({ codex: ["project-shop"] }))],
]) {
  test(`a message waits while ${name}`, async () => {
    // The rule comes while the manager has an open question.
    const state = world(keptOff({ files: approve(undefined), chats: manager({ waits: [1], providerInstanceId }) }));
    const rule = list === undefined ? approve({ codex: ["project-shop"] }) : { "/home/.goblins-fallback.json": list };
    const events = [() => Object.assign(state.files, rule), () => assert.deepEqual(state.sent, []), () => repair(state)];
    const run = await play(state, { workflow: "goblins-ship-tell", payload: note, asleep: () => events.shift()() });
    assert.equal(run.slept.length, 3);
    assert.equal(state.sent.length, 1);
  });
}

for (const [name, providerInstanceId, script] of [
  ["another provider", "claudeAgent_two", {}],
  ["an account only its ID says the provider of", "claudeAgent", {}],
  ["an account of an unknown provider without a rule", "home", { files: approve(undefined) }],
  ["an account that only the flow must never use", "work", { files: approve(undefined), shop: { never: ["work"] } }],
]) {
  test(`a message reaches a manager on ${name}`, async () => {
    const state = world(keptOff({ chats: manager({ providerInstanceId }), ...script }));
    const run = await play(state, { workflow: "goblins-ship-tell", payload: note });
    assert.deepEqual(run.slept, []);
    assert.equal(state.sent.length, 1);
  });
}

test("a message T3 took as an answer is followed by a correction", async () => {
  const state = world({ chats: manager(), deliveries: ["answered", "started"] });
  await play(state, { workflow: "goblins-ship-tell", payload: note });
  assert.equal(state.sent.length, 2);
  assert.match(state.sent[1].text, /not the owner's answer/);
});

test("a message too long for one command is shortened in the middle", async () => {
  const state = world({ chats: manager() });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: `Needs a decision: tax. ${"w".repeat(40_000)} Choices: Fix or Stop.` } });
  const [{ text }] = state.sent;
  assert.ok(text.length < 21_000);
  assert.match(text, /Needs a decision: tax\.[^]*\[Shortened here[^]* Choices: Fix or Stop\./);
});

test("a message of nothing but quotes fits into one command of Windows", async () => {
  const state = world({ chats: manager() });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: '"'.repeat(40_000) } });
  // Windows writes a quote as two characters and takes 32,767 in all.
  assert.ok(state.sent[0].text.replaceAll('"', '\\"').length < 32_000);
});

test("a message with a null character arrives and shows it", async () => {
  const state = world({ chats: manager() });
  await play(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "A name with \0 in it is lost." }, maxSleeps: 3 });
  assert.match(state.sent[0].text, /A name with \\0 in it is lost\./);
});

test("a message is never sent to the inbox, even if the settings change later", async () => {
  const state = world({ shop: { manager: "inbox-chat" }, chats: { "inbox-chat": {} } });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: note, maxSleeps: 3 });
  assert.deepEqual(state.sent, []);
  assert.equal(run.slept.length, 4);
});

const NOT_STARTED = { ...note, run: "not started", text: "It did not start: Fix the cart total. shop needs folder" };
for (const [name, folder, files, threads] of [
  ["folder whose project has no chat", "/work/example-shop", approve({ codex: ["project-shop"] }), []],
  ["mistyped folder", "/work/exmaple-shop", approve({ codex: ["project-shop"] })],
  ["missing folder", undefined, approve({ codex: ["project-shop"] })],
  ["mistyped folder and no approved list", "/work/exmaple-shop", {}],
  ["missing folder and no approved list", undefined, {}],
]) {
  test(`a start refused with a ${name} still reaches the manager, without the title or the reason`, async () => {
    const state = world(keptOff({ files, threads, chats: manager({ providerInstanceId: "work" }), shop: { folder, never: ["codex"] }, deliveries: ["answered", "started"] }));
    const run = await play(state, { workflow: "goblins-ship-tell", payload: NOT_STARTED });
    assert.deepEqual(run.slept, []);
    assert.equal(state.sent.length, 2);
    for (const { text } of state.sent) {
      assert.match(text, /no project with a chat for the `folder` of the entry `shop` in ~\/\.goblins-ship\.json/);
      assert.doesNotMatch(text, /cart total|needs folder/i);
    }
    assert.match(state.sent[1].text, /not the owner's answer/);
  });
}

test("a message of a running run waits while its folder is no T3 project", async () => {
  const state = world(keptOff({ chats: manager(), shop: { folder: "/work/exmaple-shop" } }));
  const run = await play(state, { workflow: "goblins-ship-tell", payload: note, maxSleeps: 3 });
  assert.equal(run.slept.length, 4);
  assert.deepEqual(state.sent, []);
});

test("a refused start waits while T3 cannot say whether the folder is a project", async () => {
  const state = world(keptOff({ chats: manager(), listing: "The T3 Code server cannot be reached" }));
  const run = await play(state, { workflow: "goblins-ship-tell", payload: NOT_STARTED, maxSleeps: 3 });
  assert.equal(run.slept.length, 4);
  assert.deepEqual(state.sent, []);
});

test("a refused start is told in full while T3 knows the folder", async () => {
  const state = world(keptOff({ chats: manager() }));
  await play(state, { workflow: "goblins-ship-tell", payload: NOT_STARTED });
  assert.match(state.sent[0].text, /did not start: Fix the cart total/);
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
  await playEnding(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /Live: Fix the cart total\.[\s\S]*\/home\/look\.png/);
});

test("an ending read before T3 wrote it down is read again", async () => {
  const state = world({ chats: manager() });
  const [early, written] = [{ run: { endedAt: null, result: null }, steps: [] }, ended("completed", { line: "Live: Fix the cart total." }).run1];
  const reads = [early, early];
  Object.defineProperty(state.shown, "run1", { get: () => reads.shift() ?? written });
  await playEnding(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /Live: Fix the cart total/);
});

test("an ending without a reason still says where it ended", async () => {
  const state = world({ chats: manager(), shown: ended("cancelled", null, [{ name: "review-1", kind: "agent", status: "failed", threadId: null }]) });
  await playEnding(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "", outcome: "cancelled" } });
  assert.match(state.sent[0].text, /Cancelled[\s\S]*no reason[\s\S]*review-1/i);
});

const chatSteps = [
  { name: "build-chat", kind: "agent", status: "completed", attempts: 2, threadId: "chat-build" },
  { name: "build", kind: "agent", status: "completed", attempts: 1, threadId: "chat-build" },
  { name: "review-chat", kind: "agent", status: "completed", attempts: 1, threadId: "chat-review" },
];
const lost = `workflow:${createHash("sha256").update("run1/build-chat/0").digest("hex")}`;
const cancelled = { workflow: "goblins-ship-tell", runId: "end1", payload: { ...note, text: "stopped by hand", outcome: "cancelled" } };
const settles = (state) => ({ reply: "done", saves: (brief) => {
  for (const [id, chat] of Object.entries(state.chats)) if (brief.includes(id)) chat.settled = true;
  return {};
} });

test("an ending settles the chats of the run on its own account and names unsaved work", async () => {
  const state = world({
    shown: ended("cancelled", null, chatSteps),
    chats: { ...manager(), "chat-build": { worktreePath: "/copies/build" }, "chat-review": { worktreePath: "/copies/review" }, [lost]: {} },
    copies: { "/copies/build": { status: " M app/cart.js\n?? notes.txt", log: "abc work" }, "/copies/review": { status: "", log: "" } },
  });
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": settles(state) } });
  const [settle] = run.said;
  assert.deepEqual(settle.model, { instanceId: "claudeAgent_one", model: "tiny" });
  assert.match(settle.brief, new RegExp(`t3_thread_organize[\\s\\S]*chat-build[\\s\\S]*${lost}[\\s\\S]*chat-review`));
  assert.equal(state.sent.length, 1);
  assert.match(state.sent[0].text, /\/copies\/build[^\n]*2 unsaved files[^\n]*1 commit/);
  assert.doesNotMatch(state.sent[0].text, /\/copies\/review|not settled/);
  assert.ok(!state.calls.some(({ program, args }) => program === "git" && !["status", "log"].includes(args[2])));
});

test("an ending without open chats starts no agent", async () => {
  const state = world({ shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": { settled: true } } });
  const run = await playEnding(state, cancelled);
  assert.deepEqual(run.said, []);
  assert.equal(state.sent.length, 1);
});

test("settling waits for the reset of a spent account and the message says so once", async () => {
  const state = world({ shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } });
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": { failed: LIMIT }, settle: [...Array(3).fill({ failed: LIMIT }), settles(state)] } });
  assert.equal(run.said.length, 7);
  assert.equal(run.said[6].thread.threadId, "chat-settle-1-1-chat");
  assert.equal(state.sent.length, 1);
  assert.match(state.sent[0].text, /not settled yet[\s\S]*chat-review[\s\S]*workflow cancel end1/);
  assert.deepEqual(run.slept.map(([, length]) => length), ["2 minutes", "1 hour", "1 hour"]);
  assert.equal(run.stopped, undefined);
});

test("a manager with an open question holds up the message, never the settling", async () => {
  const state = world({ shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager({ waits: Array(60).fill(1) }), "chat-review": {} } });
  const run = await play(state, { ...cancelled, agents: { "settle-chat": settles(state) } });
  assert.equal(run.stopped, undefined);
  assert.deepEqual(run.slept, [["settle-wait-1", "2 minutes"]]);
  assert.deepEqual(state.sent, []);
  const [{ payload, key }] = run.started;
  assert.ok(!key.startsWith("run1/end"));
  await play(state, { workflow: "goblins-ship-tell", payload });
  assert.equal(state.sent.length, 1);
  assert.match(state.sent[0].text, /^\[goblins-ship run run1, project shop\]\nCancelled: Fix the cart total\. stopped by hand/);
});

for (const [name, never, accounts] of [
  ["the next account", [], ["claudeAgent_one", "codex"]],
  ["an account the project may use", ["codex"], ["claudeAgent_one", "claudeAgent_two"]],
]) {
  test(`settling takes ${name} when the builder's has no room`, async () => {
    const state = world({ shop: { never }, shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } });
    const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": [{ failed: LIMIT }, settles(state)] } });
    assert.deepEqual(run.said.map(({ model }) => model.instanceId), accounts);
    assert.doesNotMatch(state.sent[0].text, /not settled/);
  });
}

test("the settling chat itself is settled before the ending is over", async () => {
  const own = [{ name: "settle-1-1-chat", kind: "agent", status: "completed", attempts: 1, threadId: "chat-settle-chat" }];
  const state = world({
    shown: { ...ended("cancelled", null, chatSteps.slice(2)), end1: { run: { endedAt: null }, steps: own } },
    chats: { ...manager(), "chat-review": {}, "chat-settle-chat": {} },
  });
  const run = await playEnding(state, { ...cancelled, agents: { "settle-chat": { reply: "done", saves: () => { state.chats["chat-review"].settled = true; return {}; } }, settle: settles(state) } });
  assert.match(briefOf(run, "settle-2-1"), /chat-settle-chat/);
  assert.doesNotMatch(state.sent[0].text, /chat-settle-chat/);
});

for (const [name, problem, isHeld] of [["cannot be read now", "timed out", true], ["was deleted", "Thread chat-review is no longer available.", false]]) {
  test(`a chat that ${name} is named and ${isHeld ? "keeps" : "does not keep"} the files reserved`, async () => {
    const state = world({ shown: ended("cancelled", null, chatSteps.slice(2)), chats: manager() });
    const real = state.modules["node:child_process"].execFile;
    state.modules["node:child_process"].execFile = (program, args, options, done) => (args.includes("chat-review") ? done(new Error(problem), "", problem) : real(program, args, options, done));
    const run = await playEnding(state, { ...cancelled, maxSleeps: 2 });
    assert.match(state.sent[0].text, /could not be read[\s\S]*chat-review/);
    assert.equal(run.stopped === "slept too often", isHeld);
    assert.deepEqual(run.said, []);
  });
}

const EFFORT = [{ id: "fast", value: true }, { id: "reasoningEffort", value: "high" }];
const withEffort = (more = {}) => world({ settings: { ...SETTINGS, accounts: SETTINGS.accounts.map((account) => (account.instanceId === "codex" ? account : { ...account, options: EFFORT })) }, ...more });
const optionsOf = (run, step) => run.said.find((call) => call.step === step).model.options;
const LOW = [EFFORT[0], { id: "reasoningEffort", value: "low" }];

for (const [size, expected] of [["small", LOW], ["normal", EFFORT], [undefined, EFFORT]]) {
  test(`in a run of the size ${size} only the reviewer's effort is ${expected[1].value}`, async () => {
    const run = await play(withEffort(), { payload: { ...JOB, size }, agents: { build: built, review: passed } });
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(optionsOf(run, "build-chat"), EFFORT);
    assert.deepEqual(optionsOf(run, "review-chat"), expected);
  });
}

test("a small run leaves an account without an effort as it is", async () => {
  const run = await play(world(), { payload: { ...JOB, size: "small" }, agents: { build: built, review: passed } });
  assert.equal(optionsOf(run, "review-chat"), undefined);
});

test("a small run keeps the low effort when its review moves to another account", async () => {
  const state = withEffort({ shop: { never: ["codex"] } });
  await play(state, { payload: { ...JOB, size: "small", urgent: true }, agents: { build: built, review: [{ failed: LIMIT }, passed] } });
  const [{ args }] = state.calls.filter(({ args: used }) => used?.includes("configure"));
  assert.ok(args.includes("reasoningEffort=low"));
});

for (const [additions, deletions, expected] of [[600, 400, LOW], [600, 401, EFFORT]]) {
  test(`a small change of ${additions + deletions} lines is reviewed with ${expected[1].value} effort`, async () => {
    const run = await play(withEffort({ pull: { additions, deletions } }), { payload: { ...JOB, size: "small" }, agents: { build: built, review: passed, break: passed } });
    assert.deepEqual(optionsOf(run, "review-chat"), expected);
  });
}

test("a small change that a fix makes big is rechecked with the usual effort", async () => {
  const state = withEffort();
  const grown = { ...fixed, saves: () => { state.pull.additions = 1001; return {}; } };
  await play(state, { payload: { ...JOB, size: "small" }, heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: grown, break: passed } });
  const [{ args }] = state.calls.filter(({ args: used }) => used?.includes("configure"));
  assert.deepEqual(args.slice(3, 4), ["chat-review-chat"]);
  assert.ok(args.includes("reasoningEffort=high"));
});

for (const step of ["effort-2-account", "effort-2"]) {
  test(`a small change that grows is not reviewed with low effort when T3 fails at ${step}`, async () => {
    const state = withEffort();
    const grown = { ...fixed, saves: () => { state.pull.additions = 1001; return {}; } };
    const run = await play(state, { steps: { [step]: { outcome: "failed", reason: "T3 did not answer" } }, payload: { ...JOB, size: "small" }, heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: grown, break: passed } });
    assert.match(run.stopped, /^Not reviewed: the reviewer could not work: T3 did not answer/);
  });
}

test("a small change that grows never moves its reviewer back from a forbidden account", async () => {
  const state = withEffort({ shop: { never: ["codex"] } });
  const grown = { ...fixed, saves: () => { state.pull.additions = 1001; state.chats["chat-review-chat"].providerInstanceId = "codex"; return {}; } };
  const run = await play(state, { payload: { ...JOB, size: "small" }, heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: grown, break: passed } });
  assert.match(run.stopped, /^Not reviewed: the reviewer[^\n]*the chat was moved from \S+ to codex during the run/);
  assert.deepEqual(moves(state), []);
});

test("a small change that grows never moves its reviewer back when a person moves it between two tries", async () => {
  const state = withEffort({ shop: { never: ["codex"] } });
  const child = state.modules["node:child_process"];
  const { execFile } = child;
  let isMovedYet = false;
  child.execFile = (program, args, options, done) => {
    if (args[2] !== "configure" || isMovedYet) return execFile(program, args, options, done);
    isMovedYet = true;
    state.chats["chat-review-chat"].providerInstanceId = "codex";
    done(new Error("HTTP 502"), "", "HTTP 502");
  };
  const grown = { ...fixed, saves: () => { state.pull.additions = 1001; return {}; } };
  const run = await play(state, { payload: { ...JOB, size: "small" }, heads: [FIRST, SECOND], agents: { build: built, review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: grown, break: passed } });
  assert.match(run.stopped, /^Not reviewed: the reviewer could not work: the chat was moved from \S+ to codex during the run/);
  assert.deepEqual(moves(state), []);
});

const movedTo = (state, chat, ...accounts) => () => { if (accounts.length > 0) state.chats[chat].providerInstanceId = accounts.shift(); };
const spent = (...then) => [{ failed: LIMIT }, { failed: LIMIT }, ...then];

for (const [role, agents] of [
  ["build", () => ({ build: spent(built), review: passed })],
  ["review", () => ({ build: built, review: spent(passed) })],
]) {
  for (const [kind, account] of [["a forbidden", "codex"], ["an allowed", "claudeAgent_two"]]) {
    test(`a ${role} chat moved by hand to ${kind} account hears nothing there`, async () => {
      const state = world({ shop: { never: ["codex"] } });
      const run = await play(state, { agents: agents(), asleep: movedTo(state, `chat-${role}-chat`, account) });
      assert.match(run.stopped, new RegExp(`the chat was moved from \\S+ to ${account} during the run`));
      assert.equal(run.said.filter(({ step }) => !step.endsWith("-chat")).at(-1).step, `${role}${role === "review" ? "-1" : ""}`);
      assert.equal(state.pull.state, "OPEN");
    });
  }
}

for (const [account, isSame] of [["claudeAgent_two", true], ["codex", false]]) {
  test(`the owner's question ${isSame ? "says" : "does not say"} that both roles worked on one provider when ${account} reviewed`, async () => {
    const state = world({ without: ["merge"], shop: { builder: named("claudeAgent_one"), reviewer: named(account) } });
    const run = await play(state, { agents: { build: built, review: passed } });
    assert.match(run.waiting, /^yes-/);
    for (const text of [told(run).at(-1).text, run.asked[run.waiting].data.review]) {
      assert.match(text, /Builder: claude\. Reviewer: (claude|codex)\./);
      assert.equal(/same provider/.test(text), isSame);
    }
  });
}

test("a chat moved by hand after its last turn stops nothing", async () => {
  const state = world({ without: ["merge"], shop: { builder: named("claudeAgent_one"), reviewer: named("codex") } });
  const run = await play(state, { checks: ["pending", "passing"], agents: { build: built, review: passed }, asleep: movedTo(state, "chat-build-chat", "codex") });
  const { review } = run.asked[run.waiting].data;
  assert.match(review, /Builder: claude\. Reviewer: codex\./);
  assert.doesNotMatch(review, /same provider/);
});

for (const [role, step, agents, reason] of [
  ["builder", "build", (moved) => ({ build: { ...built, ...moved } }), /^build ended early: the chat was moved from \S+ to claudeAgent_two during the run/],
  ["reviewer", "review", (moved) => ({ build: built, review: { ...passed, ...moved } }), /^Not reviewed: the reviewer could not work: the chat was moved from \S+ to claudeAgent_two during the run/],
]) {
  test(`a ${role} moved to a forbidden account while it worked ends the run, also after its last turn`, async () => {
    const state = world({ shop: { builder: named("claudeAgent_one"), reviewer: named("codex"), never: ["claudeAgent_two"] } });
    const moved = { saves: () => { state.chats[`chat-${step}-chat`].providerInstanceId = "claudeAgent_two"; return {}; } };
    const run = await play(state, { agents: agents(moved) });
    assert.match(run.stopped, reason);
    assert.equal(merges(state).length, 0);
  });
}

/** Moves a chat while it works, and back as soon as T3 was asked once where it is. */
const movedAndBack = (state, chat, there) => {
  const real = state.modules["node:child_process"].execFile;
  let back;
  state.modules["node:child_process"].execFile = (program, args, options, done) => {
    real(program, args, options, done);
    if (back === undefined || !args.includes(chat)) return;
    state.chats[chat].providerInstanceId = back;
    back = undefined;
  };
  return { saves: () => { back = state.chats[chat].providerInstanceId; state.chats[chat].providerInstanceId = there; return {}; } };
};
const forbidden = { builder: named("claudeAgent_one"), reviewer: named("codex"), never: ["claudeAgent_two"] };

test("a chat that finished on a forbidden account ends the run although it is moved back at once", async () => {
  const state = world({ shop: forbidden });
  const run = await play(state, { agents: { build: built, review: { ...passed, ...movedAndBack(state, "chat-review-chat", "claudeAgent_two") } } });
  assert.match(run.stopped, /^Not reviewed: the reviewer could not work: the chat was moved from \S+ to claudeAgent_two during the run/);
  assert.equal(merges(state).length, 0);
});

const isMoved = /the chat was moved from \S+ to claudeAgent_two during the run/;
const silent = { outcome: "failed", reason: "T3 did not answer" };

for (const [when, step, steps, reason] of [
  ["moved to a forbidden account while it repeats the points", "proof", {}, isMoved],
  ["moved to a forbidden account before it has a task", "proof-chat", {}, isMoved],
  ["that T3 does not find any more", "proof", { "proof-2-done-account": silent }, /T3 did not answer/],
]) {
  test(`a proof checker ${when} ends the run and asks nobody`, async () => {
    const state = world({ shop: forbidden });
    const run = await play(state, { steps, agents: { ...dispute(), [step]: { commit: "", results: [], ...movedAndBack(state, "chat-proof-chat", "claudeAgent_two") } }, answers: { ruling: [{ choice: "Accept" }] } });
    assert.match(run.stopped, /^Not reviewed: the proof checker could not work: /);
    assert.match(run.stopped, reason);
    assert.deepEqual(Object.keys(run.asked), []);
    assert.equal(merges(state).length, 0);
  });
}

test("a live checker moved to a forbidden account ends the looks although it is moved back at once", async () => {
  const state = world({ shop: { ...forbidden, live: { page } } });
  const { saves } = movedAndBack(state, "chat-live-chat", "claudeAgent_two");
  const run = await play(state, { agents: { build: built, review: passed, live: look((brief) => ({ ...saves(), ...bothPictures(brief) })) } });
  assert.match(run.result.line, /^Merged, not proven live: .*The live check could not work: the chat was moved from \S+ to claudeAgent_two during the run/);
  assert.equal(run.said.filter(({ step }) => /^live-\d/.test(step)).length, 1);
});

/** Every kind of chat with one turn that `more` changes. After the merge the ending is a result, before it a stop. */
const TURNS = {
  build: (more) => [{}, { agents: { build: { ...built, ...more }, review: passed } }],
  review: (more) => [{}, { agents: { build: built, review: { ...passed, ...more } } }],
  proof: (more) => [{}, { agents: { ...dispute(), proof: { commit: "", results: [], ...more } }, answers: { ruling: [{ choice: "Accept" }] } }],
  deploy: (more) => [{ shop: { deploy: "Run it." }, answers: ["1.4.0", "1.5.0"] }, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "", ...more } } }],
  live: ({ saves, ...more }) => [{ shop: { live: { page } } }, { agents: { build: built, review: passed, live: { ...look((brief) => ({ ...saves(), ...bothPictures(brief) })), ...more } } }],
};
const playMoved = async (role, more, change = () => undefined, never = forbidden.never) => {
  let move;
  const [script, options] = TURNS[role]({ ...more, saves: () => move.saves() });
  const state = world({ ...script, shop: { ...forbidden, ...script.shop, never }, files: approve({ codex: ["project-other"] }) });
  move = movedAndBack(state, `chat-${role}-chat`, "claudeAgent_two");
  change(state);
  return { state, run: await play(state, options) };
};
const checkMoved = (role, { state, run }) => {
  assert.match(run.stopped ?? run.result.line, isMoved);
  assert.deepEqual(Object.keys(run.asked), []);
  assert.equal(merges(state).length, ["deploy", "live"].includes(role) ? 1 : 0);
};

for (const [role, what] of [...Object.keys(TURNS).map((role) => [role, "list"]), ["review", ".goblins-ship.json"], ["review", ".goblins-fallback.json"]]) {
  test(`a ${role} chat that T3 named on a forbidden account ends the run also when ${what === "list" ? "T3" : what} fails right after it`, async () => {
    checkMoved(role, await playMoved(role, {}, (state) => {
      const [child, disk] = ["node:child_process", "node:fs/promises"].map((name) => state.modules[name]);
      const [execFile, readFile] = [child.execFile, disk.readFile];
      let isDown = false;
      const fail = () => {
        isDown = false;
        return new Error("no answer");
      };
      child.execFile = (program, args, options, done) => {
        if (isDown && args[2] === what) return done(fail(), "", "no answer");
        const isAway = args[2] === "show" && args[3] === `chat-${role}-chat` && state.chats[args[3]].providerInstanceId === "claudeAgent_two";
        execFile(program, args, options, done);
        isDown ||= isAway;
      };
      disk.readFile = async (path) => {
        if (isDown && path.endsWith(what)) throw fail();
        return readFile(path);
      };
    }));
  });
}

for (const role of Object.keys(TURNS)) {
  test(`a ${role} chat that worked on another account ends the run also when the project may use it`, async () => {
    checkMoved(role, await playMoved(role, {}, undefined, []));
  });
}

for (const role of Object.keys(TURNS)) {
  for (const failures of [0, 1, 5]) {
    test(`a ${role} chat moved while the rules are read hears nothing there, with ${failures} failed tries before`, async () => {
      const heard = [];
      const [script, options] = TURNS[role]({ saves: () => { heard.push(role); return {}; } });
      const state = world({ ...script, shop: { ...forbidden, ...script.shop }, files: approve({ codex: ["project-other"] }) });
      const child = state.modules["node:child_process"];
      const { execFile } = child;
      let count = 0;
      child.execFile = (program, args, options, done) => {
        const chat = state.chats[`chat-${role}-chat`];
        if (args[2] === "list" && chat !== undefined) {
          chat.providerInstanceId = "claudeAgent_two";
          if (count++ < failures) return done(new Error("no answer"), "", "no answer");
        }
        return execFile(program, args, options, done);
      };
      checkMoved(role, { state, run: await play(state, options) });
      assert.ok(count > failures);
      assert.deepEqual(heard, []);
    });
  }
}

for (const role of Object.keys(TURNS)) {
  test(`a ${role} turn that broke off on a forbidden account ends the run and says both`, async () => {
    const played = await playMoved(role, { failed: "the turn was cut short" });
    checkMoved(role, played);
    assert.match(played.run.stopped ?? played.run.result.line, /the turn was cut short\. Also, the chat was moved from \S+ to claudeAgent_two/);
    assert.match(played.run.said.at(-1).step, new RegExp(`^${role}(-\\d)?$`));
  });
}

for (const role of ["build", "review"]) {
  test(`a ${role} chat that ran out of usage on a forbidden account ends the run before it waits`, async () => {
    const played = await playMoved(role, { failed: LIMIT });
    checkMoved(role, played);
    assert.deepEqual(played.run.slept, []);
  });
}

test("a move that T3 named once is not lost when the server stops at any step after it", async () => {
  let move;
  const [, options] = TURNS.review({ saves: () => move.saves() });
  let count = 0;
  for (let stopAfter = 1; ; stopAfter++) {
    const state = world({ shop: forbidden });
    move = movedAndBack(state, "chat-review-chat", "claudeAgent_two");
    const journal = new Map();
    if (!(await play(state, { ...options, journal, stopAfter })).isInterrupted) break;
    checkMoved("review", { state, run: await play(state, { ...options, journal }) });
    count++;
  }
  assert.ok(count > 10);
});

for (const [name, agents, says] of [
  ["whose chat broke off", { deploy: { failed: "the turn was cut short" } }, /The deploy gave no result: the turn was cut short/],
  ["whose chat never started", { "deploy-chat": { failed: "no worktree" } }, /The deploy gave no result: The deploy chat could not start: no worktree/],
]) {
  test(`a deploy ${name} is not called unfinished, because nobody knows`, async () => {
    const run = await play(world({ shop: { deploy: "Run it." } }), { agents: { build: built, review: passed, ...agents } });
    assert.match(run.result.line, /^Merged, not proven live: /);
    assert.match(run.result.line, says);
  });
}

for (const [name, steps, reason] of [["its chat was moved to a forbidden account", {}, isMoved], ["T3 does not answer after it", { "deploy-done-account": silent }, /T3 did not answer/]]) {
  for (const [isDone, problem, says] of [[true, "", /The deploy says it is done as 1\.5\.0, but this run ended before the live check: /], [false, "The host is down.", /The deploy did not finish: The host is down\. Then /]]) {
    test(`a deploy that ${isDone ? "is done" : "failed"} keeps its result when ${name}`, async () => {
      const state = world({ shop: { ...forbidden, deploy: "Run it." }, answers: ["1.4.0", "1.5.0"] });
      const run = await play(state, { steps, agents: { build: built, review: passed, deploy: { isDone, version: isDone ? "1.5.0" : "", problem, ...movedAndBack(state, "chat-deploy-chat", "claudeAgent_two") } } });
      assert.match(run.result.line, /^Merged, not proven live: /);
      assert.match(run.result.line, says);
      assert.match(run.result.line, reason);
    });
  }
}

test("a settling chat moved by hand to a forbidden account hears nothing more", async () => {
  const state = world({ shop: { never: ["codex"] }, shown: ended("cancelled", null, chatSteps.slice(2)), chats: { ...manager(), "chat-review": {} } });
  const run = await playEnding(state, { ...cancelled, maxSleeps: 3, asleep: () => { state.chats["chat-settle-1-1-chat"].providerInstanceId = "codex"; }, agents: { "settle-chat": { failed: LIMIT }, settle: { failed: LIMIT } } });
  assert.deepEqual(run.said.filter(({ thread }) => thread?.threadId === "chat-settle-1-1-chat"), []);
});

for (const [name, isDown, text] of [
  ["says merged first", false, /\]\nMerged as eeeeeee, then cancelled: Fix the cart total[\s\S]*live-wait-1/],
  ["says so when GitHub cannot be asked", true, /\]\nCancelled: Fix the cart total[\s\S]*could not be asked whether \S+\/pull\/7 is merged/],
]) {
  test(`a run cancelled after its merge ${name}`, async () => {
    const opened = { name: "pull-request", kind: "step", status: "completed", attempts: 1, threadId: null, result: { outcome: "done", value: PULL_URL } };
    const state = world({ chats: manager(), pull: { state: "MERGED", headRefOid: FIRST, mergeCommit: { oid: MERGED } }, shown: ended("cancelled", null, [opened, { name: "live-wait-1", kind: "sleep", status: "running", threadId: null }]) });
    const real = state.modules["node:child_process"].execFile;
    if (isDown) state.modules["node:child_process"].execFile = (program, args, options, done) => (program === "gh" ? done(new Error("offline"), "", "offline") : real(program, args, options, done));
    await playEnding(state, { ...cancelled, payload: { ...cancelled.payload, text: "" } });
    assert.match(state.sent[0].text, text);
  });
}

test("a work copy that cannot be read is named, never called clean", async () => {
  const steps = [{ name: "build-chat", kind: "agent", status: "completed", attempts: 1, threadId: "chat-build" }];
  const state = world({ shown: ended("stopped", null, steps), chats: { ...manager(), "chat-build": { worktreePath: "/copies/build", settled: true } }, copies: { "/copies/build": {} } });
  state.modules["node:child_process"].execFile = ((real) => (program, args, options, done) => (program === "git" ? done(new Error("locked"), "", "locked") : real(program, args, options, done)))(state.modules["node:child_process"].execFile);
  await playEnding(state, { workflow: "goblins-ship-tell", payload: { ...note, text: "why", outcome: "stopped" } });
  assert.match(state.sent[0].text, /\/copies\/build[^\n]*could not be checked/);
});

const redDuring = (state, checks) => ({ ...passed, saves: () => { state.checks = checks; return {}; } });

for (const [name, now] of [["fail", "failing"], ["are cancelled", "cancelled"]]) {
  test(`checks that ${name} while the review runs keep the commit from merging`, async () => {
    const state = world();
    const run = await play(state, {
      heads: [FIRST, SECOND],
      checks: ["passing", "failing", "passing"],
      agents: { build: built, review: [redDuring(state, now), passed], fix: { summary: "fixed", rejected: [] } },
    });
    assert.match(briefOf(run, "fix-2"), /checks fail on aaaaaaa/);
    assert.deepEqual(merges(state).map(({ args }) => args.at(-1)), [SECOND]);
  });
}

test("checks that start again while the review runs are waited for", async () => {
  const state = world();
  const run = await play(state, { checks: ["passing", "pending", "passing"], agents: { build: built, review: redDuring(state, "pending") } });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(merges(state).length, 1);
  assert.equal(run.said.filter(({ step }) => /^review-\d/.test(step)).length, 1);
  assert.equal(run.names.filter((step) => /^checks-\d/.test(step)).length, 3);
});

test("checks GitHub never finishes end the run, even when T3 says they are done", async () => {
  const run = await play(world(), { checks: ["pending"], agents: { build: built } });
  assert.match(run.stopped, /checks did not finish/);
});

for (const checks of ["none", "skipped"]) test(`${checks} as the state of all checks is a question for the owner, never a green light`, async () => {
  const state = world();
  const agents = { build: built, review: passed };
  const run = await play(state, { checks: [checks], agents });
  assert.equal(run.waiting, "yes-1-aaaaaaa");
  assert.match(told(run)[0].text, /no GitHub checks/);
  assert.deepEqual(merges(state), []);
  const answered = await play(world(), { checks: [checks], agents, answers: { yes: [{ choice: "Merge" }] } });
  assert.match(answered.result.line, /^Merged and live/);
});

test("checks that vanish before the merge turn into the owner's question", async () => {
  const state = world();
  const run = await play(state, { checks: ["passing", "none"], agents: { build: built, review: redDuring(state, "none") } });
  assert.equal(run.waiting, "yes-2-aaaaaaa");
  assert.deepEqual(merges(state), []);
});

test("accepting a conflict is not a review", async () => {
  const state = world({ pull: { mergeable: "CONFLICTING" } });
  const cleared = { get choice() { state.pull.mergeable = "MERGEABLE"; return "Accept"; } };
  const run = await play(state, { agents: { build: built, fix: { summary: "No.", rejected: ["there is no conflict"], pushes: false }, review: passed }, answers: { ruling: [cleared] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(run.said.filter(({ step }) => /^review-\d/.test(step)).length, 1);
});

test("accepting failed checks does not merge them", async () => {
  const state = world();
  const fix = { summary: "No.", rejected: ["the check is flaky"], pushes: false };
  const run = await play(state, { checks: ["failing"], agents: { build: built, fix, review: passed }, answers: { ruling: Array(4).fill({ choice: "Accept" }) } });
  assert.match(run.stopped, /three fix rounds[\s\S]*checks fail/);
  assert.deepEqual(merges(state), []);
});

test("an open pull request from a fork or to another base is not taken for this branch", async () => {
  const other = `https://github.com/${REPOSITORY}/pull/3`;
  const state = world({ open: [{ ...OURS, url: other, baseRefName: "old" }, { ...OURS, url: other, isCrossRepository: true }] });
  await play(state, { agents: { build: built, review: passed } });
  assert.ok(state.calls.some(({ args }) => args?.[1] === "create"));
  assert.equal(merges(state)[0].args[2], PULL_URL);
});

for (const [name, pull] of [
  ["from a fork", { isCrossRepository: true }],
  ["to another base", { baseRefName: "old" }],
  ["of another branch", { headRefName: "other" }],
  ["of another repository", { url: "https://github.com/owner/other/pull/7" }],
]) {
  test(`the gate refuses a pull request ${name}`, async () => {
    const state = world({ pull });
    const run = await play(state, { agents: { build: built, review: passed } });
    assert.match(run.stopped, /did not merge[\s\S]*not this run's own/);
    assert.deepEqual(merges(state), []);
  });
}

test("merge permission taken back after the review is seen at the gate", async () => {
  const state = world();
  const real = state.fetch;
  state.fetch = async (address) => {
    delete state.settings.projects.shop.merge;
    state.files["/home/.goblins-ship.json"] = JSON.stringify(state.settings);
    return real(address);
  };
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.equal(run.waiting, "yes-2-aaaaaaa");
  assert.deepEqual(merges(state), []);
});

test("changing the settings and retargeting the pull request cannot move a review to another base", async () => {
  const state = world();
  state.fetch = async () => {
    state.settings.projects.shop.base = "release";
    state.files["/home/.goblins-ship.json"] = JSON.stringify(state.settings);
    state.pull.baseRefName = "release";
    return { ok: true, text: async () => "{}" };
  };
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.deepEqual(merges(state), []);
  assert.match(run.stopped, /did not merge/);
});

test("the owner's question names what the manager overruled", async () => {
  const run = await play(world({ without: ["merge"] }), { agents: dispute(), answers: { ruling: [{ choice: "Accept" }] } });
  const { text } = told(run).at(-1);
  assert.match(text, /manager overruled the reviewer[\s\S]*tax is lost/);
  assert.doesNotMatch(text, /The review passed/);
  assert.match(JSON.stringify(run.asked[run.waiting].data), /tax is lost/);
});

for (const [name, shop, step] of [
  ["deploy", { deploy: "Run the deploy script." }, "deploy-chat"],
  ["live check", { live: { page } }, "live-chat"],
]) {
  test(`a ${name} chat that cannot start after the merge does not hide the merge`, async () => {
    const run = await play(world({ shop }), { agents: { build: built, review: passed, [step]: { failed: "no worktree" } } });
    assert.match(run.result.line, /^Merged, not proven live[\s\S]*no worktree/);
  });
}

test("a merge made elsewhere says that the deploy did not run", async () => {
  const state = world({ shop: { deploy: "Run the deploy script." }, without: ["merge"] });
  const run = await play(state, { agents: { build: built, review: passed }, answers: { yes: [{ pull: { state: "MERGED", mergeCommit: { oid: MERGED } } }] } });
  assert.match(run.result.line, /^Merged, not proven live[\s\S]*merged elsewhere[\s\S]*deploy instructions were not carried out/);
  assert.ok(!run.names.some((step) => step.startsWith("deploy")));
});

for (const [name, version, line] of [
  ["a version", "1.5.0", /^Merged, not proven live[\s\S]*could not be read before the merge/],
  ["the merged commit", MERGED, /^Merged and live/],
]) {
  test(`an address that could not be read before the merge and then names ${name}`, async () => {
    const state = world({ shop: { deploy: "Run it." } });
    let reads = 0;
    state.fetch = async () => (++reads === 1 ? Promise.reject(new Error("timeout")) : { ok: true, text: async () => version });
    const run = await play(state, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
    assert.match(run.result.line, line);
  });
}

test("every brief but the opening word ends the turn when the run is over", async () => {
  const run = await play(world({ shop: { live: { page }, deploy: "Run it." } }), {
    heads: [FIRST, SECOND],
    agents: { build: [{ failed: LIMIT }, built], review: [{ ...passed, blocking: [blocker("tax is lost")] }, passed], fix: { summary: "fixed", rejected: [] }, deploy: { isDone: true, version: "", problem: "" }, live: look(bothPictures) },
  });
  const briefs = run.said.filter(({ step }) => !step.endsWith("-chat"));
  assert.equal(briefs.length, 7);
  for (const { step, brief } of briefs) assert.match(brief, /^First, and again whenever this chat goes on, run `workflow show run1 --json`[\s\S]*T3CODE_CLI_PATH[\s\S]*endedAt/, step);
});

test("a second wait for usage in one step is reported once more", async () => {
  const at = (minute) => `2030-01-01T00:${minute}:00.000Z`;
  const steps = [
    { name: "build", startedAt: at("00"), endedAt: at("30") },
    { name: "build-again-2", startedAt: at("30"), endedAt: at("30") },
    { name: "build-again-3", startedAt: at("30"), endedAt: at("55") },
    { name: "build-again-4", startedAt: at("55"), endedAt: at("55") },
  ];
  const state = world({ shown: { run1: { run: { endedAt: null }, steps } } });
  const run = await play(state, { agents: { build: [...Array(4).fill({ failed: LIMIT }), built], review: passed } });
  assert.match(run.result.line, /^Merged and live/);
  assert.equal(told(run).filter(({ text }) => /usage/.test(text)).length, 2);
});

test("each queue of a repository has a helper that reports a wait", async () => {
  const run = await play(world({ shop: { deploy: "Run it." } }), { agents: { build: built, review: passed, deploy: { isDone: true, version: "", problem: "" } } });
  const waits = told(run).filter(({ question }) => question.startsWith("@pool:")).map(({ question }) => question);
  assert.deepEqual(waits, [`@pool:goblins-ship ${REPOSITORY}`, `@pool:goblins-ship deploy ${REPOSITORY}`]);
});

for (const [status, count] of [["running", 1], ["completed", 0]]) {
  test(`a place in a queue that is ${status} after two minutes sends ${count} messages`, async () => {
    const question = `@pool:goblins-ship ${REPOSITORY}`;
    const state = world({ chats: { "manager-chat": {} }, shown: { run1: { run: { endedAt: null }, steps: [{ name: question, kind: "queue", status }] } } });
    const run = await play(state, { workflow: "goblins-ship-tell", payload: { project: "shop", run: "run1", title: JOB.title, text: "Waiting for its turn.", question, outcome: "" } });
    assert.deepEqual(run.slept, [["queue", "2 minutes"]]);
    assert.equal(state.sent.length, count);
    if (count === 1) assert.doesNotMatch(state.sent[0].text, /Answer with/);
  });
}

const begin = async (state, payload = JOB) => {
  const { definitions } = await play(state, { workflow: "goblins-ship-tell", payload: note, maxSleeps: 0 });
  const { encoding } = definitions.find(({ name }) => name === "goblins-ship").options.payload;
  return drive(encoding(effect(async () => some(payload)))).then(({ value }) => value, (issue) => issue);
};

test("a start with good settings begins with the given input", async () => {
  const state = world();
  assert.deepEqual(await begin(state), JOB);
  assert.deepEqual(state.launched, []);
});

test("a start with broken settings fails for whoever started it, and the manager hears it", async () => {
  const state = world({ shop: { nevr: ["codex"] } });
  assert.match(await begin(state), /unknown setting: nevr/);
  const [{ workflow, input }] = state.launched;
  assert.equal(workflow, "goblins-ship-tell");
  assert.match(input.text, /did not start[\s\S]*Fix the cart total[\s\S]*nevr/);
});

for (const size of ["big", "Risky", "", 3, null, ["risky"]]) {
  test(`the size ${JSON.stringify(size)} refuses the start, and the manager hears it`, async () => {
    const state = world();
    assert.match(String(await begin(state, { ...JOB, size })), /size is "small", "normal" or "risky"/);
    assert.match(state.launched[0].input.text, /did not start[\s\S]*size is/);
  });
}

for (const size of ["small", "normal", "risky", undefined]) {
  test(`the size ${size} starts`, async () => {
    const state = world();
    assert.deepEqual(await begin(state, { ...JOB, size }), { ...JOB, size });
    assert.deepEqual(state.launched, []);
  });
}

for (const [name, list, reason] of [
  ["broken JSON", "{", /cannot be read/],
  ["no object", "null", /JSON object/],
  ["no accounts", '{"entries":[]}', /entries/],
  ["an account without a name", '{"entries":[{"driver":"codex"}]}', /instance/],
  ["a misspelt rule", JSON.stringify({ entries: APPROVED, never_move: { codex: ["project-shop"] } }), /unknown setting: never_move/],
  ["a rule that is no object", JSON.stringify({ entries: APPROVED, never_move_to: ["codex"] }), /never_move_to/],
  ["projects that are no list", JSON.stringify({ entries: APPROVED, never_move_to: { codex: "project-shop" } }), /never_move_to/],
  ["a provider no account uses", JSON.stringify({ entries: APPROVED, never_move_to: { Codex: ["project-shop"] } }), /Codex/],
  ["an account without a driver beside a rule", JSON.stringify({ entries: [...APPROVED, { instance: "spare" }], never_move_to: { codex: ["project-shop"] } }), /driver/],
  ["a driver in capitals beside the right one", JSON.stringify({ entries: [{ instance: "work", driver: "Codex" }, { instance: "spare", driver: "codex" }], never_move_to: { codex: ["project-shop"] } }), /driver/],
  ["a rule in capitals and an account without a driver", JSON.stringify({ entries: [{ instance: "work", driver: "codex" }, { instance: "spare" }], never_move_to: { Codex: ["project-shop"] } }), /driver/],
  ["an account listed twice", JSON.stringify({ entries: [{ instance: "work", driver: "codex" }, { instance: "work", driver: "claude" }], never_move_to: { codex: ["project-shop"] } }), /once/],
  ["a driver in T3's own spelling", JSON.stringify({ entries: [{ instance: "one", driver: "claudeAgent" }], never_move_to: {} }), /claude/],
  ["a driver in T3's own spelling and no rule", JSON.stringify({ entries: [{ instance: "one", driver: "claudeAgent" }] }), /claude/],
  ["a driver in capitals and no rule", JSON.stringify({ entries: [{ instance: "work", driver: "Codex" }] }), /codex/],
  ["an account listed twice and no rule", JSON.stringify({ entries: [{ instance: "work" }, { instance: "work" }] }), /once/],
]) {
  test(`an approved list with ${name} refuses the start`, async () => {
    const state = world({ files: { "/home/.goblins-fallback.json": list } });
    const said = await begin(state);
    assert.match(String(said), /goblins-fallback\.json/);
    assert.match(String(said), reason);
    assert.match(state.launched[0].input.text, /did not start[\s\S]*goblins-fallback/);
  });
}

test("a project T3 does not know refuses the start when the list keeps projects off a provider", async () => {
  assert.match(String(await begin(world({ files: approve({ codex: ["project-shop"] }), threads: [] }))), /T3 project/);
});

for (const folder of ["project-unknown", "apps/shop"]) {
  test(`the folder "${folder}" refuses the start when the list keeps projects off a provider`, async () => {
    assert.match(String(await begin(world({ files: approve({ codex: ["project-shop"] }), shop: { folder } }))), /T3 project/);
    assert.deepEqual(await begin(world({ files: approve(undefined), shop: { folder } })), JOB);
  });
}

test("a run that is going on merges although the approved list broke", async () => {
  const state = world(keptOff());
  const review = { ...passed, saves: () => ({ "/home/.goblins-fallback.json": "{" }) };
  const run = await play(state, { agents: { build: built, review } });
  assert.match(run.result.line, /^Merged and live/);
});

for (const [name, settings] of [["no readable manager", '{"projects":{"shop":{}}}'], ["broken JSON", "{"], ["the inbox as manager", '{"projects":{"shop":{"manager":"inbox-chat"}}}']]) {
  test(`a start with ${name} fails without a message`, async () => {
    const state = world({ files: { "/home/.goblins-ship.json": settings } });
    assert.match(await begin(state), /\S/);
    assert.deepEqual(state.launched, []);
  });
}

test("a message still reaches the manager when another setting is broken", async () => {
  const state = world({ shop: { nevr: ["codex"] }, chats: { "manager-chat": {} } });
  await play(state, { workflow: "goblins-ship-tell", payload: { project: "shop", run: "run1", title: JOB.title, text: "why", question: "", outcome: "" } });
  assert.equal(state.sent.length, 1);
});

const TIME_LIMIT = () => Object.assign(new Error("Command failed"), { killed: true, code: null, signal: "SIGTERM" });
/** Lets `change` rewrite what a program says. It gets the arguments and the answer, and returns the answer to give. */
const rewrite = (state, change) => {
  const child = state.modules["node:child_process"];
  const { execFile } = child;
  child.execFile = (program, args, options, done) => execFile(program, args, options, (...answer) => done(...(change({ program, args }, answer) ?? answer)));
};
const isT3 = ({ program }) => program === "/t3/program";

test("a run goes on with T3's answer before the program ends, and an error after it changes nothing", async () => {
  const state = world({ shop: { deploy: "Run it." }, answers: ["1.4.0", "1.5.0"] });
  let [running, most] = [0, 0];
  state.ending = async (call) => {
    if (!isT3(call)) return;
    most = Math.max(most, ++running);
    for (let turn = 0; turn < 50; turn++) await soon();
    running--;
  };
  rewrite(state, (call, [, said]) => (isT3(call) ? [new Error("the server went away"), said, "the server went away"] : undefined));
  const run = await play(state, { payload: { ...JOB, urgent: true }, agents: { build: [{ failed: LIMIT }, built], review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" } } });
  assert.match(run.result.line, /^Merged and live/);
  assert.ok(most > 1);
  assert.equal(moves(state).length, 1);
});

test("a message that T3 confirmed is sent once although its program is stopped at the time limit", async () => {
  const state = world({ chats: manager() });
  rewrite(state, ({ args }, [, said]) => (args[2] === "send" ? [TIME_LIMIT(), said, ""] : undefined));
  await play(state, { workflow: "goblins-ship-tell", payload: note });
  assert.equal(state.sent.length, 1);
});

for (const [name, said] of [["half an answer", '{"thread":{"settled":true}'], ["no answer", ""], ["a note that is no object or list", '"started"']]) {
  test(`${name} from T3 before the time limit counts as none`, async () => {
    const state = world({ chats: manager() });
    let looks = 0;
    rewrite(state, ({ args }) => (args[2] === "show" && ++looks === 1 ? [TIME_LIMIT(), said, ""] : undefined));
    const run = await play(state, { workflow: "goblins-ship-tell", payload: note });
    assert.deepEqual(run.slept, [["send-wait-1", "1 minute"]]);
    assert.equal(state.sent.length, 1);
  });
}

test("an answer of some megabytes arrives whole, also with a letter that is cut in two", async () => {
  const steps = Array.from({ length: 400 }, (_, index) => ({ name: `step-${index}`, kind: "step", status: "completed", result: { value: "ü".repeat(3500) } }));
  const state = world({ chats: manager(), shown: ended("completed", { line: "Merged and live: Tür für Käufer." }, steps) });
  rewrite(state, (call, [, said]) => (isT3(call) ? [new Error("the server went away"), said, ""] : undefined));
  await playEnding(state, { payload: { ...note, text: "", outcome: "completed" } });
  assert.match(state.sent[0].text, /Merged and live: Tür für Käufer\./);
});

test("GitHub's answer counts only once its program ended", async () => {
  const state = world();
  rewrite(state, ({ args }, [, said]) => (args[1] === "view" ? [new Error("HTTP 502"), said, "HTTP 502"] : undefined));
  const run = await play(state, { agents: { build: built, review: passed } });
  assert.match(run.stopped, /head-1 failed: HTTP 502/);
});

const FLOODED = () => Object.assign(new Error("stdout maxBuffer length exceeded"), { killed: true, code: "ERR_CHILD_PROCESS_STDIO_MAXBUFFER" });
const FAILED = { "an error": () => new Error("HTTP 502"), "the time limit": TIME_LIMIT };
/** An urgent run whose builder on a runs out of usage and may take c, then a2. `failures` say how the moves fail, one after the other, and where the chat stands then. */
const moving = (failures = [], accounts = ["a", "b", "c", "a2"]) => {
  const state = three(accounts);
  const child = state.modules["node:child_process"];
  const { execFile } = child;
  const outcome = failures.values();
  child.execFile = (program, args, options, done) => {
    const { value: failure } = args[2] === "configure" ? outcome.next() : {};
    if (failure === undefined) return execFile(program, args, options, done);
    const [chat, before] = [state.chats[args[3]], state.chats[args[3]].providerInstanceId];
    execFile(program, args, options, () => {
      chat.providerInstanceId = failure.place ?? before;
      done(failure.error, "", failure.says ?? "");
    });
  };
  return state;
};
const goOn = () => ({ payload: urgent, agents: { build: [{ failed: LIMIT }, built], review: passed } });
/** Moves the builder's chat by hand right when this step begins. */
const byHand = (state, step, place) => ({ get [step]() { state.chats["chat-build-chat"].providerInstanceId = place; return undefined; } });

for (const place of ["c", "a2", "b"]) {
  test(`an urgent run never moves a chat that a person just moved to ${place}`, async () => {
    const state = moving();
    const run = await play(state, { ...goOn(), steps: byHand(state, "build-accounts", place) });
    assert.match(run.stopped, new RegExp(`the chat was moved from a to ${place} during the run`));
    assert.deepEqual(moves(state), []);
  });

  for (const [how, error] of Object.entries(FAILED)) {
    const isOwn = place === "c" && how === "the time limit";
    test(`a chat that stands on ${place} after a move to c that ended with ${how} ${isOwn ? "goes on there" : "ends the run"}`, async () => {
      const state = moving([{ error: error(), place }]);
      const run = await play(state, goOn());
      if (isOwn) assert.match(run.result.line, /^Merged and live/);
      else assert.match(run.stopped, new RegExp(`the chat was moved from a to ${place} during the run`));
      assert.deepEqual(moves(state), ["c"]);
      assert.equal(merges(state).length, isOwn ? 1 : 0);
    });
  }
}

for (const [how, error] of Object.entries(FAILED)) {
  test(`after a move that ended with ${how} and moved nothing the next account is tried`, async () => {
    const state = moving([{ error: error() }]);
    const run = await play(state, goOn());
    assert.match(run.result.line, /^Merged and live/);
    assert.deepEqual(moves(state), ["c", "a2"]);
    assert.deepEqual(run.slept.filter(([step]) => step.startsWith("build")), []);
  });
}

test("after a move that ended with the time limit an account named like the look at it is tried", async () => {
  const state = moving([{ error: TIME_LIMIT() }], ["a", "b", "c", "c-late"]);
  const run = await play(state, goOn());
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["c", "c-late"]);
});

test("an urgent run knows its own move that T3 did not confirm in time, also without another account left", async () => {
  const state = moving([{ error: TIME_LIMIT(), place: "c" }], ["a", "b", "c"]);
  const run = await play(state, goOn());
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["c"]);
  assert.deepEqual(run.slept.filter(([step]) => step.startsWith("build")), []);
});

test("an urgent run remembers the provider of a move that T3 did not confirm in time", async () => {
  const state = moving([{ error: TIME_LIMIT(), place: "c" }], ["a", "b", "c", "c2"]);
  state.files["/home/.goblins-fallback.json"] = approve(undefined, [entry("a", "claude"), entry("b", "codex"), entry("c", "other"), entry("c2", "other")])["/home/.goblins-fallback.json"];
  const run = await play(state, { payload: urgent, agents: { build: [{ failed: LIMIT }, built], review: [{ failed: LIMIT }, passed] } });
  assert.match(run.result.line, /^Merged and live/);
  assert.deepEqual(moves(state), ["c"]);
});

for (const [name, failure] of [["too much output", { error: FLOODED() }], ["an error that speaks of a time limit", { error: new Error("timed out"), says: "The server timed out" }]]) {
  test(`a move that ended with ${name} is not taken for the run's own`, async () => {
    const state = moving([{ ...failure, place: "c" }]);
    const run = await play(state, goOn());
    assert.match(run.stopped, /the chat was moved from a to c during the run/);
    assert.deepEqual(moves(state), ["c"]);
  });
}

test("a move that lands only after the look ends the run", async () => {
  const state = moving([{ error: TIME_LIMIT() }]);
  const run = await play(state, { ...goOn(), steps: byHand(state, "build-move-1-a2", "c") });
  assert.match(run.stopped, /the chat was moved from a to c during the run/);
  assert.deepEqual(moves(state), ["c"]);
});

for (const [name, isLost] of [["once", false], ["for good", true]]) {
  for (const [when, failures] of [["before a move", []], ["after the time limit of a move", [{ error: TIME_LIMIT(), place: "c" }]]]) {
    test(`a look ${when} that fails ${name} ${isLost ? "ends the run" : "is tried again"}`, async () => {
      const state = moving(failures);
      let isNear = false;
      let looks = 0;
      const steps = { get [failures.length === 0 ? "build-move-1-c" : "build-late-1-c"]() { isNear = true; return undefined; } };
      rewrite(state, ({ args }) => (isNear && args[2] === "show" && (isLost || looks++ === 0) ? [new Error("no answer"), "", "T3 did not answer"] : undefined));
      const run = await play(state, { ...goOn(), steps });
      if (isLost) assert.match(run.stopped, /^build ended early: T3 did not answer/);
      else assert.match(run.result.line, /^Merged and live/);
      assert.deepEqual(moves(state), failures.length === 0 && isLost ? [] : ["c"]);
    });
  }
}

test("an urgent run that starts again looks again before it moves a chat", async () => {
  let count = 0;
  for (let stopAfter = 1; ; stopAfter++) {
    const state = moving();
    const journal = new Map();
    const options = goOn();
    if (!(await play(state, { ...options, journal, stopAfter })).isInterrupted) break;
    const before = moves(state).length;
    if (state.chats["chat-build-chat"] === undefined || before > 0) continue;
    state.chats["chat-build-chat"].providerInstanceId = "b";
    const run = await play(state, { ...options, journal });
    assert.match(run.stopped, /the chat was moved from a to b during the run/);
    assert.deepEqual(moves(state), []);
    count++;
  }
  assert.ok(count > 5);
});

for (const [name, agents, step, reason] of [
  ["reviewer", (commit) => ({ build: built, review: { ...passed, commit }, "review-commit": passed }), "review-1", /did not check aaaaaaa/],
  ["breaker", (commit) => ({ plan: NO_CASES, build: built, review: passed, break: { ...passed, commit }, "break-commit": passed }), "break-1", /did not check aaaaaaa/],
  ["screen reviewer", (commit) => ({ build: { ...built, isScreen: true }, review: passed, screen: { ...passed, commit }, "screen-commit": passed }), "screen-1", /did not check aaaaaaa/],
]) {
  const payload = name === "breaker" ? risky : JOB;
  for (const commit of [FIRST.slice(0, 7), FIRST.slice(0, 39), `${FIRST}a`]) {
    test(`a ${name} that names ${commit.length} characters of the commit is asked once more for all 40`, async () => {
      const run = await play(world(), { payload, agents: agents(commit) });
      assert.match(run.result.line, /^Merged and live/);
      const brief = briefOf(run, `${step}-commit`);
      assert.match(brief, new RegExp(`"${commit}"[\\s\\S]*${FIRST}[\\s\\S]*all 40 characters`));
      const state = world();
      const again = await play(state, { payload, agents: { ...agents(commit), [`${step.replace("-1", "")}-commit`]: { ...passed, commit } } });
      assert.match(again.stopped, new RegExp(`^Not reviewed: the ${name} did not check aaaaaaa`));
      assert.deepEqual(merges(state), []);
    });
  }

  test(`a ${name} may name the whole commit in capital letters`, async () => {
    const run = await play(world(), { payload, agents: agents(FIRST.toUpperCase()) });
    assert.match(run.result.line, /^Merged and live/);
    assert.ok(!run.names.includes(`${step}-commit`));
  });
}

test("a proof checker that names a short commit twice leaves the point unproven, and the manager decides", async () => {
  const proof = { commit: FIRST.slice(0, 7), results: [{ number: 1, isRepeated: true, seen: "One is lost." }] };
  const run = await play(world(), { agents: { ...dispute(), proof, "proof-commit": proof } });
  assert.equal(run.waiting, "ruling-2");
  assert.match(briefOf(run, "proof-2-commit"), /all 40 characters/);
  assert.match(told(run).at(-1).text, /Nobody repeated it[\s\S]*did not check aaaaaaa/);
  assert.doesNotMatch(told(run).at(-1).text, /One is lost/);
});

for (const [step, agents] of [
  ["build", { build: { failed: "the turn died" } }],
  ["build", { "build-chat": { failed: "no worktree" } }],
  ["build-nudge", { build: { ...built, pushes: false }, "build-nudge": { failed: "the turn died" } }],
  ["fix-1", { build: built, review: { ...passed, blocking: [blocker("tax is lost")] }, fix: { failed: "the turn died" } }],
]) {
  test(`a builder that ended early at ${agents["build-chat"] ? "its start" : step} says where its work would be`, async () => {
    const run = await play(world(), { agents });
    assert.match(run.stopped, new RegExp(`^${step} ended early: [\\s\\S]*(the turn died|no worktree)\\nAnything it pushed is on work/fix-the-cart-total-run1\\.$`));
  });
}

const warned = { isDone: true, version: "1.5.0", problem: "The cache was not cleared." };
for (const [name, script, more, state] of [
  ["that is live", { answers: ["1.4.0", "1.5.0"] }, {}, "Merged and live"],
  ["that is live on its page", { shop: { live: { page } } }, { live: look(bothPictures) }, "Merged and live"],
  ["without a live check", { without: ["live"] }, {}, "Merged, not proven live"],
  ["that the live check does not see", { answers: ["1.4.0"] }, {}, "Merged, not proven live"],
  ["whose live check cannot start", { shop: { live: { page } } }, { "live-chat": { failed: "no worktree" } }, "Merged, not proven live"],
]) {
  test(`a deploy ${name} still names its problem, once`, async () => {
    const { line } = (await play(world({ ...script, shop: { deploy: "Run it.", ...script.shop } }), { agents: { build: built, review: passed, deploy: warned, ...more } })).result;
    assert.ok(line.startsWith(`${state}: `));
    assert.equal(line.split("The cache was not cleared.").length, 2);
  });
}

for (const [name, live] of [["with", { commit: COMMIT_ADDRESS }], ["without", {}]]) {
  test(`a done deploy whose chat was moved names its problem and speaks of the live check only ${name === "with" ? "with" : "if there is"} one`, async () => {
    const state = world({ shop: { ...forbidden, deploy: "Run it.", live } });
    const { line } = (await play(state, { agents: { build: built, review: passed, deploy: { ...warned, ...movedAndBack(state, "chat-deploy-chat", "claudeAgent_two") } } })).result;
    assert.match(line, /^Merged, not proven live: [\s\S]*The deploy says it is done as 1\.5\.0/);
    assert.match(line, isMoved);
    assert.equal(line.split("The cache was not cleared.").length, 2);
    assert.equal(/before the live check/.test(line), name === "with");
  });
}

test("a deploy that did not finish names its problem once", async () => {
  const { line } = (await play(world({ shop: { deploy: "Run it." } }), { agents: { build: built, review: passed, deploy: { ...warned, isDone: false } } })).result;
  assert.match(line, /did not finish/);
  assert.equal(line.split("The cache was not cleared.").length, 2);
});

/** As T3 records a turn: its answer itself, and nothing for one that failed. */
const deploying = (name, answer = null) => ({ name, kind: "agent", status: answer ? "completed" : "failed", attempts: 1, threadId: null, result: answer });
const wordy = { ...warned, problem: `${warned.problem} "Later", it said. ${"x".repeat(8_000)}` };
const waitingForLive = { name: "live-wait-2", kind: "sleep", status: "cancelled", attempts: 1, threadId: null };
for (const [name, outcome, text, deploys, line] of [
  ["a cancelled run", "cancelled", "", [deploying("deploy", warned)]],
  ["a failed run", "failed", "T3 lost it", [deploying("deploy", warned)]],
  ["a run out of time", "timed out", "", [deploying("deploy", warned)]],
  ["a cancelled run whose deploy had to go on after a limit", "cancelled", "", [deploying("deploy"), deploying("deploy-again-2", warned)]],
  ["a cancelled run whose reason names it", "cancelled", `Stop: ${warned.problem}`, [deploying("deploy", warned)]],
  ["a completed run whose line names it", "completed", "", [deploying("deploy", warned)], `Merged and live: Fix the cart total. The deploy named a problem: ${warned.problem}`],
  ["a cancelled run whose deploy said more than T3 gives back", "cancelled", "", [deploying("deploy", wordy)]],
  ["a completed run whose deploy said more than T3 gives back", "completed", "", [deploying("deploy", wordy)], `Merged and live: Fix the cart total. The deploy named a problem: ${wordy.problem}`],
]) {
  test(`${name} tells the problem its deploy named, once`, async () => {
    const state = world({ chats: manager(), shown: ended(outcome, line ? { line } : null, [deploying("deploy-chat", "ready"), ...deploys, waitingForLive]) });
    await playEnding(state, { payload: { ...note, text, outcome } });
    assert.equal(state.sent[0].text.split(warned.problem).length, 2);
    assert.equal(state.sent[0].text.split("The deploy named a problem").length, text.includes(warned.problem) ? 1 : 2);
  });
}

test("an ending is made from one read of its run, so no later read can lose the deploy's problem", async () => {
  const state = world({ chats: manager(), shown: ended("cancelled", null, [deploying("deploy", warned), waitingForLive]) });
  let looks = 0;
  const steps = { get ending() { looks = 1; return undefined; } };
  rewrite(state, ({ args }) => (args.includes("workflow") && args.includes("show") && args.includes("run1") && looks > 0 && looks++ > 1 ? [new Error("no answer"), "", "T3 did not answer"] : undefined));
  await playEnding(state, { ...cancelled, steps });
  assert.equal(looks, 2);
  assert.equal(state.sent[0].text.split(warned.problem).length, 2);
});

for (const [name, steps] of [["did not deploy", []], ["deployed without a problem", [deploying("deploy", { ...warned, problem: " " })]]]) {
  test(`a cancelled run that ${name} speaks of no problem`, async () => {
    const state = world({ chats: manager(), shown: ended("cancelled", null, [...steps, waitingForLive]) });
    await playEnding(state, { payload: { ...note, text: "", outcome: "cancelled" } });
    assert.doesNotMatch(state.sent[0].text, /problem/);
  });
}

test("a deploy without a problem names none", async () => {
  const { line } = (await play(world({ shop: { deploy: "Run it." }, answers: ["1.4.0", "1.5.0"] }), { agents: { build: built, review: passed, deploy: { ...warned, problem: " " } } })).result;
  assert.doesNotMatch(line, /problem/);
});

const TELLS = `Tell the manager: ${JOB.title}`;
const waitsAs = (reason) => new RegExp(`^Not delivered yet: ${JOB.title}\\. ${reason}`);
/** Plays a message whose manager stands as `chat` says until the wait after try number `until`, where `repair` changes the world. */
const playHeld = (script, until, repair, options = {}) => {
  const state = world(script);
  const asleep = (step) => (step === `send-wait-${until}` ? repair(state) : undefined);
  return play(state, { workflow: "goblins-ship-tell", payload: note, asleep, maxSleeps: 600, ...options }).then((run) => ({ state, run }));
};
const isFree = (state) => { state.chats["manager-chat"] = { providerInstanceId: "claudeAgent_one" }; };

for (const [until, shown] of [[19, 0], [20, 1]]) {
  test(`a message whose try number ${until + 1} arrives was ${shown === 0 ? "never" : "once"} called not delivered`, async () => {
    const { state, run } = await playHeld({ chats: manager({ pendingRequestCount: 1 }) }, until, isFree);
    assert.equal(state.sent.length, 1);
    assert.equal(run.slept.length, until);
    assert.equal(run.titles.filter((text) => /^Not delivered/.test(text)).length, shown);
    assert.equal(run.titles.at(-1), TELLS);
  });
}

const LONG_NAME = "p".repeat(95);
const HELD = [
  ["the manager's chat has an open question", { chats: manager({ pendingRequestCount: 1 }) }, /The manager's chat has an open question\. Answer it there\.$/],
  ["the manager's chat is on a kept-off provider", keptOff({ chats: manager({ providerInstanceId: "work" }) }), /The manager's chat is on codex, which the project is kept off\. Move it to another provider\.$/],
  ["the manager's chat is on a kept-off provider with a very long name", { ...keptOff({ chats: manager({ providerInstanceId: "work" }) }), files: approve({ [LONG_NAME]: ["project-shop"] }, APPROVED.map((one) => (one.instance === "work" ? { ...one, driver: LONG_NAME } : one))) }, /The manager's chat is on p{40}, which the project is kept off\. Move it to another provider\.$/],
  ["nobody knows the provider of the manager's chat", keptOff({ chats: manager({ providerInstanceId: "home" }) }), /Nothing says which provider the manager's chat is on\. Move it to an account named in ~\/\.goblins-fallback\.json\.$/],
  ["the manager's chat is gone", { chats: {}, missing: "Thread manager-chat is no longer available." }, /The manager's chat is gone\. Name another one as manager in ~\/\.goblins-ship\.json\.$/],
  ["the settings are broken", { files: { "/home/.goblins-ship.json": "{" }, chats: manager() }, /The last try failed\. `t3 workflow show run1` says why\.$/],
];
for (const [name, script, reason] of HELD) {
  test(`the title says after twenty tries that ${name}`, async () => {
    const { state, run } = await playHeld(script, 25, () => { throw { [STOP]: "enough" }; });
    assert.deepEqual(state.sent, []);
    assert.equal(run.titles.length, 2);
    assert.match(run.titles[1], waitsAs(""));
    assert.match(run.titles[1], reason);
    assert.doesNotMatch(run.titles[1], /Waiting for a yes/);
  });
}

for (const [name, script, reason] of HELD) {
  test(`a very long title leaves room to say that ${name}`, async () => {
    const { run } = await playHeld(script, 25, () => { throw { [STOP]: "enough" }; }, { payload: { ...note, title: "Fix the cart total ".repeat(30) } });
    assert.equal(run.titles[1].length, 200);
    assert.match(run.titles[1], /^Not delivered yet: Fix the cart total [^\n]*…\. /);
    assert.match(run.titles[1], reason);
  });
}

for (const [length, isWhole] of [[69, true], [70, false]]) {
  test(`with the longest reason a title of ${length} characters is ${isWhole ? "shown whole" : "shortened"}`, async () => {
    const [, script] = HELD.find(([name]) => name === "nobody knows the provider of the manager's chat");
    const { run } = await playHeld(script, 25, () => { throw { [STOP]: "enough" }; }, { payload: { ...note, title: "x".repeat(length) } });
    assert.equal(run.titles[1].length, 200);
    assert.equal(run.titles[1].includes("x".repeat(length)), isWhole);
    assert.equal(run.titles[1].includes("…"), !isWhole);
  });
}

test("the title says that GitHub did not answer, and goes as soon as the message went out", async () => {
  const state = world({ chats: manager() });
  let looks = 0;
  breakGitHub(state, () => ++looks <= 24);
  const run = await play(state, { workflow: "goblins-ship-tell", payload: question, standing: Array(24).fill("timeout"), stopAfter: 49 });
  assert.ok(run.isInterrupted);
  assert.equal(state.sent.length, 1);
  assert.deepEqual(run.titles, [TELLS, `Not delivered yet: ${JOB.title}. GitHub did not say whether the pull request is open. Check that \`gh\` is signed in.`, TELLS]);
});

test("the title changes only with the reason", async () => {
  const script = keptOff({ chats: manager({ pendingRequestCount: 1 }) });
  const { run } = await playHeld(script, 25, (state) => { state.chats["manager-chat"] = { providerInstanceId: "work" }; }, { maxSleeps: 40 });
  assert.deepEqual(run.titles.map((text) => text.replace(/^.*?\. /, "").slice(0, 32)), [TELLS.slice(0, 32), "The manager's chat has an open q", "The manager's chat is on codex, "]);
});

for (const [name, standing, pull] of [["while the message waits", Array(24).fill("timeout"), {}], ["before a try", Array(30).fill("timeout"), { state: "CLOSED" }]]) {
  test(`a pull request closed ${name} takes the title back`, async () => {
    const state = world({ chats: manager({ pendingRequestCount: 1 }) });
    const steps = { get "send-25"() { Object.assign(state.pull, pull); return undefined; } };
    const run = await play(state, { workflow: "goblins-ship-tell", payload: question, standing, steps, maxSleeps: 0 });
    assert.deepEqual(state.sent, []);
    assert.equal(run.titles.length, 3);
    assert.equal(run.titles.at(-1), TELLS);
    assert.deepEqual(withdrawals(state), [question.question]);
  });
}

test("a question answered while its message waits takes the title back", async () => {
  const { state, run } = await playHeld({ chats: manager({ pendingRequestCount: 1 }) }, 22, (now) => { now.shown.run1 = { run: { endedAt: "2030-01-01" }, steps: [] }; }, { payload: { ...note, question: "files" } });
  assert.deepEqual(state.sent, []);
  assert.deepEqual([run.titles.length, run.titles.at(-1)], [3, TELLS]);
});

test("a report that never arrived is tried 500 times, and its ending says so instead of the title", async () => {
  const { state, run } = await playHeld({ chats: manager({ pendingRequestCount: 1 }) }, 0);
  assert.equal(run.names.filter((step) => /^send-\d/.test(step)).length, 500);
  assert.match(run.stopped, /could not be reached for over two weeks/);
  assert.deepEqual([run.titles.length, run.titles.at(-1)], [3, TELLS]);
  const late = await playHeld({ chats: manager({ pendingRequestCount: 1 }) }, 499, isFree);
  assert.equal(late.run.stopped, undefined);
  assert.deepEqual([late.state.sent.length, late.run.titles.at(-1)], [1, TELLS]);
  assert.deepEqual(state.sent, []);
});

test("a message T3 took as an answer is never called not delivered, also while its correction waits", async () => {
  const script = { chats: manager({ waits: [...Array(22).fill(1), 0, ...Array(5).fill(1), 0] }), deliveries: ["answered", "started"] };
  const { state, run } = await playHeld(script, 0);
  assert.equal(state.sent.length, 2);
  assert.deepEqual(run.titles.map((text) => /^Not delivered/.test(text)), [false, true, false]);
});

test("a message is not sent to a manager who moves to a kept-off provider while the project is looked up", async () => {
  const state = world(keptOff({ chats: manager() }));
  rewrite(state, ({ args }) => { if (args[2] === "list") state.chats["manager-chat"].providerInstanceId = "work"; });
  const run = await play(state, { workflow: "goblins-ship-tell", payload: note, maxSleeps: 3 });
  assert.deepEqual(state.sent, []);
  assert.equal(run.slept.length, 4);
});

test("nothing comes between the look at the manager's chat and the message", async () => {
  const state = world(keptOff({ chats: manager() }));
  await play(state, { workflow: "goblins-ship-tell", payload: question });
  const names = state.calls.flatMap((call) => (isT3(call) ? [call.args[2]] : call.program ?? []));
  assert.deepEqual(names.slice(0, 5), ["show", "gh", "list", "show", "send"]);
});

// The attack: before and after every single call of a run, one of its chats is moved by hand or its account is forbidden.
const SHOP_SETTINGS = "/home/.goblins-ship.json";
const FOUND = { ...passed, blocking: [blocker("tax is lost")] };
const spentOnce = (then) => [{ failed: LIMIT }, then];
/** The script, the options and the attacked chats of each run. */
const SCENARIOS = {
  plain: () => [{}, { agents: { build: built, review: passed } }, ["build", "review"]],
  fix: () => [{}, { heads: [FIRST, SECOND], agents: { build: built, review: [FOUND, passed], fix: fixed } }, ["build", "review"]],
  risky: () => [{}, { payload: risky, agents: { plan: NO_CASES, build: built, review: passed, break: passed } }, ["plan-1", "plan-2", "build", "review", "break"]],
  proof: () => [{}, { agents: dispute(), answers: { ruling: [{ choice: "Accept" }] } }, ["build", "review", "proof"]],
  release: () => [{ shop: { deploy: "Run it.", live: { page } }, answers: ["1.4.0", "1.5.0"] }, { agents: { build: built, review: passed, deploy: { isDone: true, version: "1.5.0", problem: "" }, live: look(bothPictures) } }, ["deploy", "live"]],
  waits: () => [{}, { agents: { build: spentOnce(built), review: spentOnce(passed) } }, ["build", "review"]],
  urgent: () => [{}, { payload: urgent, agents: { build: spentOnce(built), review: spentOnce(passed) } }, ["build", "review"]],
  grows: () => [{ settings: { ...SETTINGS, accounts: SETTINGS.accounts.map((account) => ({ ...account, options: EFFORT })) } }, { payload: { ...JOB, size: "small" }, heads: [FIRST, SECOND], agents: { build: built, review: [FOUND, passed], fix: { ...fixed, saves: () => ({}) }, break: passed } }, ["review", "break"]],
};
/** What a person does to a chat: moves it to the first of these accounts that it is not on, or without one forbids its own. An allowed account changes something only for a run that moves chats itself. */
const DISTURBANCES = [
  ["moved to a forbidden account", { never: ["claudeAgent_two"], places: ["claudeAgent_two"] }, Object.keys(SCENARIOS)],
  ["kept off its account", { never: [], places: [] }, Object.keys(SCENARIOS)],
  ["moved to an allowed account", { never: [], places: ["codex", "claudeAgent_two"] }, ["urgent"]],
];

/** Plays a scenario and disturbs `target` once, right before or after call number `at`. Returns the rules the flow broke. */
const attack = async (scenario, { never, places }, target, at, isAfter) => {
  const [script, options] = SCENARIOS[scenario]();
  const state = world({ ...script, shop: { builder: named("claudeAgent_one"), reviewer: named("codex"), never, ...script.shop }, files: approve({ codex: ["project-other"] }) });
  if (scenario === "grows") options.agents.fix.saves = () => { state.pull.additions = 1001; return {}; };
  const [child, disk] = ["node:child_process", "node:fs/promises"].map((name) => state.modules[name]);
  const [{ execFile }, { readFile }] = [child, disk];
  const broken = new Set();
  let [count, account, isAway, isNamed] = [0, "", false, false];
  /** The calls that were answered since the disturbance, and since the last turn of any chat. */
  let [since, sinceTurn] = [[], []];
  const disturb = () => {
    const chat = state.chats[target];
    if (chat === undefined) return;
    account = chat.providerInstanceId;
    if (places.length === 0) {
      const all = JSON.parse(state.files[SHOP_SETTINGS]);
      all.projects.shop.never.push(account);
      state.files[SHOP_SETTINGS] = JSON.stringify(all);
    } else {
      chat.providerInstanceId = places.find((place) => place !== account);
      isAway = true;
    }
    since = [];
  };
  const during = (name, answer) => {
    const isHere = ++count === at;
    if (isHere && !isAfter) disturb();
    since.push(name);
    sinceTurn.push(name);
    if (isAway && name === `show ${target}`) isNamed = true;
    if (isAway && name === `configure ${target}`) {
      if (since.length > 1) broken.add(`moved ${target} on after a person had moved it, since then: ${since}`);
      isAway = false;
    }
    if (isNamed && name === "gh merge") broken.add("merged after T3 had named the other account");
    const said = answer();
    if (isHere && isAfter) disturb();
    return said;
  };
  child.execFile = (program, args, more, done) => {
    const name = isT3({ program }) ? `${args[2]} ${args[3]}` : `${program} ${args[1]}`;
    let said;
    during(name, () => execFile(program, args, more, (...answer) => { said = answer; }));
    done(...said);
  };
  disk.readFile = (path, ...more) => during(`read ${path}`, () => readFile(path, ...more));
  const { push } = state.calls;
  state.calls.push = function (call) {
    if (call.agent !== undefined && isNamed) broken.add(`message ${call.agent} after T3 had named the other account`);
    if (call.chat === target && (isAway || (places.length === 0 && state.chats[target]?.providerInstanceId === account))) {
      // Nothing can stand between the look before a message and the message. That look reads the settings first and the place of the chat last.
      const start = sinceTurn.lastIndexOf(`read ${SHOP_SETTINGS}`);
      const isLook = start !== -1 && sinceTurn.slice(start).every((name) => /^(show|list|read) /.test(name));
      if (!isLook || since.length >= (isAway ? 1 : sinceTurn.length - start)) broken.add(`message ${call.agent} to a chat that was disturbed before: ${since}`);
    }
    if (call.agent !== undefined) sinceTurn = [];
    return push.call(this, call);
  };
  const run = await play(state, options);
  const line = run.stopped ?? run.result?.line ?? "";
  if (isNamed && !/the chat was moved from \S+ to \S+ during the run/.test(line)) broken.add(`ended without a word about the moved chat: ${line}`);
  return { broken: [...broken], count, isDisturbed: account !== "", line };
};

for (const [what, disturbance, scenarios] of DISTURBANCES) {
  for (const scenario of scenarios) {
    test(`no call of the run "${scenario}" lets it go on in a chat that was just ${what}`, async () => {
      const targets = SCENARIOS[scenario]()[2].map((role) => `chat-${role}-chat`);
      const calm = await attack(scenario, disturbance, targets[0], Infinity, false);
      assert.match(calm.line, /^Merged and live/);
      for (const target of targets) {
        let disturbed = 0;
        for (let at = 1; at <= calm.count; at++) {
          for (const isAfter of [false, true]) {
            const { broken, isDisturbed } = await attack(scenario, disturbance, target, at, isAfter);
            assert.deepEqual(broken, [], `${target}, ${isAfter ? "after" : "before"} call ${at}`);
            if (isDisturbed) disturbed++;
          }
        }
        assert.ok(disturbed > 0, `${target} was never disturbed`);
      }
    });
  }
}

test("the file names no project, person, path or account", () => {
  assert.ok(!/\b[a-z]:\\|\/users\/|\/home\/|github\.com\/\w|@[a-z]+\.[a-z]/i.test(source));
});

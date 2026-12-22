// One shipping flow for every project. Project facts live in ~/.goblins-ship.json, never here.
// Raise a workflow's version when its body changes. See shipping.md.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { access, mkdir, readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

const { workflow, within, agent, ask, stop, title, tags, subject, step, sleep, pullRequests, start, runs, store, withdraw } = T3;

const SHIP = "goblins-ship";
const MAX_FIX_ROUNDS = 3;
const MAX_USAGE_WAITS = 70;
// GitHub lists no more changed files than this in one comparison.
const MAX_LISTED_FILES = 300;
const LIVE_LOOKS = ["2 minutes", "5 minutes", "15 minutes", "30 minutes"];
const PHONE_WIDTH = 390;
const DESKTOP_WIDTH = 1280;
const RETRY = { times: 5, schedule: Schedule.exponential("10 seconds") };
const SETTING_NAMES = ["folder", "repository", "manager", "base", "builder", "reviewer", "never", "merge", "deploy", "live"];
const OUT_OF_USAGE = /(usage|rate|weekly|session|daily|monthly|hourly|opus|sonnet)[ _-]?limit|hit your .{0,40}limit|current quota|out of (extra )?usage/i;
const UNPAID = /past due|billing|payment/i;

type Account = { instanceId: string; model: string; options?: { id: string; value: string | boolean }[] };
type Settings = {
  folder: string;
  repository: string;
  manager: string;
  base: string;
  builder: Account;
  reviewer: Account;
  accounts: Account[];
  mayMerge: boolean;
  deploy: string;
  live: { page?: string; commit?: string };
};
type Blocker = { file: string; problem: string; failingCase: string };
type Chat = { account: Account; tried: string[]; fresh: object; thread?: { threadId: string } };
type Note = { project: string; run: string; title: string; text: string; question: string; outcome: string };
type Pull = {
  state: "OPEN" | "MERGED" | "CLOSED";
  headRefOid: string;
  mergeable: string;
  mergeStateStatus: string;
  mergeCommit: { oid: string } | null;
};

const Job = Schema.Struct({
  project: Schema.String,
  title: Schema.String,
  brief: Schema.String,
  files: Schema.Array(Schema.String),
  branch: Schema.optional(Schema.String),
  urgent: Schema.optional(Schema.Boolean),
});
const Built = Schema.Struct({ summary: Schema.String, tests: Schema.String, blocked: Schema.String });
const Fixed = Schema.Struct({ summary: Schema.String, rejected: Schema.Array(Schema.String) });
const Review = Schema.Struct({
  commit: Schema.String,
  blocking: Schema.Array(Schema.Struct({ file: Schema.String, problem: Schema.String, failingCase: Schema.String })),
  later: Schema.Array(Schema.String),
});
const Deployed = Schema.Struct({ isDone: Schema.Boolean, version: Schema.String, problem: Schema.String });
const Look = Schema.Struct({ isLive: Schema.Boolean, address: Schema.String, seen: Schema.String });
const NoteFields = Schema.Struct({
  project: Schema.String,
  run: Schema.String,
  title: Schema.String,
  text: Schema.String,
  question: Schema.String,
  outcome: Schema.String,
});

const lines = (items: readonly string[]) => items.map((item) => `- ${item}`).join("\n");
const short = (commit: string) => commit.slice(0, 7);

const execute = (program: string, args: string[], env = process.env) =>
  new Promise<string>((resolve, reject) => {
    const options = { env, windowsHide: true, timeout: 120_000, maxBuffer: 32 * 1024 * 1024 };
    execFile(program, args, options, (error, stdout, stderr) => {
      if (error) reject(new Error((stderr || error.message).trim().slice(0, 800)));
      else resolve(stdout.trim());
    });
  });
const gh = (...args: string[]) => execute("gh", args);
// The running server's own program: `t3` is often missing from PATH, and a batch file on Windows.
const t3 = async (...args: string[]) =>
  JSON.parse(await execute(process.execPath, [process.argv[1], ...args, "--json"], { ...process.env, ELECTRON_RUN_AS_NODE: "1" }));

/** Runs code as a step whose failure comes back as data, so it never pauses the run. */
const code = (name: string, work: () => Promise<unknown>, retry: object = RETRY) =>
  step.try(
    name,
    { returns: Schema.Json, retry },
    Effect.tryPromise({
      try: async () => JSON.parse(JSON.stringify((await work()) ?? null)),
      catch: (error: unknown) => (error instanceof Error ? error : new Error(String(error))),
    }),
  );
const ONCE = { times: 0 };

const readJson = async (name: string) =>
  JSON.parse((await readFile(join(homedir(), name), "utf8")).replace(/^\uFEFF/, ""));

const readSettings = async (project: string): Promise<Settings> => {
  const refuse = (problem: string) => new Error(`~/.goblins-ship.json: ${problem}`);
  const all = await readJson(".goblins-ship.json");
  const own = all.projects?.[project];
  if (own === undefined) throw refuse(`it has no project named ${project}`);
  const unknown = Object.keys(own).filter((key) => !SETTING_NAMES.includes(key));
  if (unknown.length > 0) throw refuse(`${project} has an unknown setting: ${unknown.join(", ")}`);
  for (const key of ["folder", "repository", "manager"]) {
    if (typeof own[key] !== "string" || own[key] === "") throw refuse(`${project} needs ${key}`);
  }
  if (!/^[\w.-]+\/[\w.-]+$/.test(own.repository)) throw refuse("repository is written as owner/name");
  if (!["allowed", "ask", undefined].includes(own.merge)) throw refuse('merge is "allowed" or "ask"');
  const live = own.live ?? {};
  for (const [key, address] of Object.entries(live)) {
    if (!["page", "commit"].includes(key)) throw refuse(`live has an unknown setting: ${key}`);
    if (!/^https?:/.test(String(address)) || !URL.canParse(String(address))) throw refuse(`live.${key} is not a web address`);
  }
  const isNever = ({ instanceId }: Account) =>
    (own.never ?? []).some((name: string) => instanceId === name || instanceId.startsWith(`${name}_`));
  const accounts = (all.accounts ?? []).filter((account: Account) => !isNever(account));
  const pick = (role: string): Account => {
    const account = own[role] ?? accounts[0];
    if (!account?.instanceId || !account.model) throw refuse(`${project} has no account left for the ${role}`);
    if (isNever(account)) throw refuse(`the ${role} is on a provider ${project} must never use`);
    return account;
  };
  const inbox = await readJson(".goblins-inbox.json").catch((error) => {
    if (error.code === "ENOENT") return {};
    throw error;
  });
  if (inbox.threadId === own.manager) throw refuse("the manager is the private inbox, which runs never message");
  return {
    folder: own.folder,
    repository: own.repository.toLowerCase(),
    manager: own.manager,
    base: own.base ?? "main",
    builder: pick("builder"),
    reviewer: pick("reviewer"),
    accounts,
    mayMerge: own.merge === "allowed",
    deploy: own.deploy ?? "automatic",
    live,
  };
};

const hasCommits = async (repository: string, base: string, branch: string) => {
  try {
    return Number(await gh("api", `repos/${repository}/compare/${base}...${branch}`, "--jq", ".ahead_by")) > 0;
  } catch (error) {
    if (/404|Not Found/.test(String(error))) return false;
    throw error;
  }
};
const changedFiles = async (repository: string, from: string, to: string): Promise<string[]> =>
  JSON.parse(await gh("api", `repos/${repository}/compare/${from}...${to}`, "--jq", "[.files[].filename]"));

const openPullRequest = async ({ repository, base }: Settings, branch: string, name: string, body: string) => {
  const [open] = JSON.parse(await gh("pr", "list", "--repo", repository, "--head", branch, "--state", "open", "--json", "url,isDraft"));
  if (open?.isDraft) await gh("pr", "ready", open.url);
  if (open) return open.url;
  const said = await gh("pr", "create", "--repo", repository, "--base", base, "--head", branch, "--title", name, "--body", body);
  return said.split(/\s+/).pop();
};
const readPull = async (url: string): Promise<Pull> =>
  JSON.parse(await gh("pr", "view", url, "--json", "state,headRefOid,mergeable,mergeStateStatus,mergeCommit"));

/** Merges exactly `commit`, or says why it did not. Safe to repeat. */
const mergeCommit = async (url: string, commit: string) => {
  let refusal = "";
  const before = await readPull(url);
  if (before.state === "OPEN" && before.headRefOid === commit) {
    await gh("pr", "merge", url, "--merge", "--match-head-commit", commit).catch((error) => {
      refusal = error.message;
    });
  }
  const pull = await readPull(url);
  if (pull.state === "MERGED" && pull.headRefOid === commit && pull.mergeCommit) return { state: "merged", commit: pull.mergeCommit.oid };
  if (pull.state === "CLOSED" || pull.headRefOid !== commit) return { state: "changed" };
  if (pull.mergeable === "CONFLICTING" || pull.mergeStateStatus === "BEHIND") return { state: "behind" };
  // GitHub needs a moment to work out a new merge, so a refusal is tried again before it counts.
  throw new Error(refusal || "it is not merged yet");
};

const readAddress = async (address: string) => {
  const answer = await fetch(address, { cache: "no-store", signal: AbortSignal.timeout(30_000) });
  if (!answer.ok) throw new Error(`${address} answered ${answer.status}`);
  return (await answer.text()).slice(0, 20_000);
};
const readPictures = async (pictures: { path: string; width: number }[]) => {
  for (const { path, width } of pictures) {
    const bytes = await readFile(path).catch(() => Buffer.alloc(0));
    const isPicture = bytes.length > 32 && bytes.toString("latin1", 1, 4) === "PNG" && bytes.toString("latin1", 12, 16) === "IHDR";
    if (!isPicture || bytes.readUInt32BE(16) < width) throw new Error(`${path} is not a picture ${width} wide`);
  }
};

const folderOf = (file: string) =>
  file.replaceAll("\\", "/").replace(/[^/]*\*.*$/, "").replace(/^\.\//, "").replace(/\/+$/, "").toLowerCase();
const isShared = (some: readonly string[], others: readonly string[]) => {
  const [left, right] = [some, others].map((files) => (files.length === 0 ? [""] : files.map(folderOf)));
  return left.some((a) => right.some((b) => a === b || a === "" || b === "" || a.startsWith(`${b}/`) || b.startsWith(`${a}/`)));
};
const claims = store.entry(`${SHIP}/files`, Schema.Record(Schema.String, Schema.Struct({ repository: Schema.String, files: Schema.Array(Schema.String) })));
/** Takes these files for the run, or returns the run that already works on them. */
const claimFiles = (run: string, repository: string, files: readonly string[]) =>
  Effect.gen(function* () {
    const unfinished = new Set([run]);
    for (const status of ["running", "waiting", "paused"]) {
      for (const { id } of yield* runs({ workflow: SHIP, status })) unfinished.add(id);
    }
    let holder = "";
    yield* claims.update((current: object) => {
      const held: Record<string, { repository: string; files: string[] }> = Option.getOrElse(current, () => ({}));
      const kept = Object.fromEntries(Object.entries(held).filter(([id]) => unfinished.has(id)));
      holder = Object.keys(kept).find((id) => id !== run && kept[id].repository === repository && isShared(kept[id].files, files)) ?? "";
      return holder === "" ? { ...kept, [run]: { repository, files: [...files] } } : kept;
    });
    return holder;
  });

const readRun = (run: string) => t3("workflow", "show", run);
const readThread = async (thread: string) => (await t3("thread", "show", thread, "--messages", "0")).thread;
/** A question that is not listed yet has not been asked yet, so only an ended one counts as closed. */
const isQuestionClosed = async (run: string, question: string) => {
  const { run: shown, steps } = await readRun(run);
  const asked = steps.find(({ name }: { name: string }) => name === question);
  return Boolean(shown.endedAt) || (asked !== undefined && asked.status !== "running");
};

/** Sends to the manager unless it has an open question, because T3 would take the text as its answer. */
const deliver = async (note: Note, text: string) => {
  const { manager } = await readSettings(note.project);
  if (note.question !== "" && (await isQuestionClosed(note.run, note.question))) return "closed";
  if ((await readThread(manager)).pendingRequestCount > 0) return "held";
  const { delivery } = await t3("thread", "send", manager, text);
  return delivery === "answered" ? "answered" : "sent";
};

const readWorkCopy = async (path: string) => {
  if (!(await access(path).then(() => true, () => false))) return "";
  try {
    const count = (text: string) => text.split("\n").filter(Boolean).length;
    const unsaved = count(await execute("git", ["-C", path, "status", "--porcelain"]));
    const unpushed = count(await execute("git", ["-C", path, "log", "--format=%h", "HEAD", "--not", "--remotes"]));
    if (unsaved + unpushed === 0) return "";
    return `${path} (${unsaved} unsaved files, ${unpushed} commit${unpushed === 1 ? "" : "s"} not pushed)`;
  } catch {
    return `${path} (could not be checked)`;
  }
};
const readChats = async (run: string) => {
  const { run: shown, steps } = await readRun(run);
  const ids = new Set<string>();
  for (const { kind, name, threadId, attempts } of steps) {
    if (kind !== "agent" || !threadId) continue;
    ids.add(threadId);
    // T3 lists only the second chat of a step whose first one died.
    if (attempts > 1 && name.endsWith("-chat")) ids.add(`workflow:${createHash("sha256").update(`${run}/${name}/0`).digest("hex")}`);
  }
  const unsettled: string[] = [];
  const copies = new Set<string>();
  for (const id of ids) {
    const chat = await readThread(id).catch(() => undefined);
    if (chat === undefined) continue;
    if (!chat.settled && !chat.archived) unsettled.push(id);
    if (chat.worktreePath) copies.add(chat.worktreePath);
  }
  const unsaved: string[] = [];
  for (const path of copies) unsaved.push(await readWorkCopy(path));
  return { shown, last: steps.filter(({ name }: { name: string }) => name !== "onEnd").pop()?.name ?? "the start", unsettled, unsaved: unsaved.filter(Boolean) };
};
const settleText = (chats: string[]) =>
  `Settle these chats with \`t3_thread_organize\`, so none starts again when an account resets:\n${lines(chats)}`;
const describeEnding = async (note: Note) => {
  const { shown, last, unsettled, unsaved } = await readChats(note.run);
  if (!shown.endedAt) throw new Error("T3 has not recorded the ending yet");
  const reason = note.text || shown.result?.line || `It gave no reason. Its last step was ${last}.`;
  const outcome = note.outcome === "completed" ? "" : `${note.outcome[0].toUpperCase()}${note.outcome.slice(1)}: ${note.title}. `;
  const parts = [`${outcome}${reason}`];
  if (shown.result?.pictures?.length) parts.push(`Pictures:\n${lines(shown.result.pictures)}`);
  if (unsaved.length) parts.push(`Keep this work, it exists nowhere else:\n${lines(unsaved)}`);
  if (unsettled.length) parts.push(settleText(unsettled));
  return { text: parts.join("\n\n"), unsettled };
};

const tell = workflow(
  `${SHIP}-tell`,
  { version: 1, payload: NoteFields },
  Effect.fn(function* (note: Note) {
    yield* title(`Tell the manager: ${note.title}`);
    const send = function* (name: string, words: string) {
      let text = `[${SHIP} run ${note.run}, project ${note.project}]\n${words}`;
      for (let turn = 1; turn <= 500; turn++) {
        const sent = yield* code(`${name}-${turn}`, () => deliver(note, text), ONCE);
        if (sent.value === "sent" || sent.value === "closed") return;
        if (sent.value === "answered") {
          text = `The message before this one was automatic, not the owner's answer. If it closed your question, ask it again.\n\n${text}`;
        } else yield* sleep(`${name}-wait-${turn}`, turn <= 15 ? "1 minute" : turn <= 100 ? "10 minutes" : "1 hour");
      }
      return yield* stop(`The manager could not be reached for over two weeks. ${words}`);
    };
    if (note.question !== "") {
      yield* send("send", `${note.text}\n\nAnswer with: t3 workflow signal '{"choice":"<choice>","reason":"<why>"}' --run ${note.run} --wait ${note.question}`);
      return;
    }
    if (note.outcome === "") {
      yield* send("send", note.text);
      return;
    }
    const ending = yield* code("ending", () => describeEnding(note));
    const failed = `${note.outcome}: ${note.title}. ${note.text}\n\nIts chats and work copies could not be checked: ${ending.reason}`;
    yield* send("send", ending.outcome === "done" ? ending.value.text : failed);
    if (ending.outcome === "done" && ending.value.unsettled.length === 0) return;
    yield* sleep("settling", "1 hour");
    const left = yield* code("still", async () => (await readChats(note.run)).unsettled);
    if (left.outcome === "done" && left.value.length > 0) yield* send("remind", `Still open. ${settleText(left.value)}`);
  }),
);

const watch = workflow(
  `${SHIP}-watch`,
  { version: 1, payload: Schema.Struct({ run: Schema.String, question: Schema.String, folder: Schema.String, url: Schema.String }) },
  Effect.fn(function* ({ run, question, folder, url }: { run: string; question: string; folder: string; url: string }) {
    for (let turn = 1; ; turn++) {
      const closed = yield* pullRequests.wait(`closed-${turn}`, { project: folder, url }, { until: "closed", timeout: "6 hours" });
      if (Option.isSome(closed)) break;
      const answered = yield* code(`answered-${turn}`, () => isQuestionClosed(run, question));
      if (answered.value === true) return;
    }
    yield* step.try("withdraw", { returns: Schema.Json, retry: RETRY }, withdraw({ run, name: question, reason: "The pull request was merged or closed elsewhere." }));
  }),
);

const WORK_RULES = `Rules:
- Work only in your own work copy. Read the repository's own instructions first. They win where they are stricter.
- Never print, read or commit a key, password or customer detail. A missing setting is a reason you return, not something to work around.
- Everything you push or return can become public: no private names, paths or accounts.
- Commit subjects are "type(scope): subject" with no AI author or attribution. Never force-push, open a pull request, merge or deploy.
- Run long checks in the foreground in parts of 10 minutes or less. Return your result only when nothing you started still runs.`;

const pushRule = (branch: string) =>
  `Commit after each finished part and push it at once with \`git push origin HEAD:refs/heads/${branch}\`.`;

const buildBrief = (job: typeof Job.Type, branch: string) => `${job.title}

${job.brief}

Files you may change:
${job.files.length === 0 ? "- any" : lines(job.files)}
Another file you need goes into your summary instead.
${job.branch === undefined ? "" : "\nThis branch already holds earlier work. Read it first, keep what still fits and change only what the task above asks now.\n"}
Write the failing test first and never weaken a test. ${pushRule(branch)}

${WORK_RULES}

Return summary (two plain sentences on what changed), tests (the commands you ran and their results) and blocked (empty, or why the task cannot be finished, for example that you could not reproduce it).`;

const describe = ({ file, problem, failingCase }: Blocker) =>
  `${file ? `${file}: ` : ""}${problem}${failingCase ? ` Failing case: ${failingCase}` : ""}`;

const fixBrief = (blockers: Blocker[], ruling: string, branch: string) => `Fix these points and nothing else:
${lines(blockers.map(describe))}
${ruling}
Add a test for each that fails without the fix. ${pushRule(branch)} If a point is wrong, leave the code as it is and say why in rejected, one entry per point.

${WORK_RULES}

Return summary and rejected (an empty list when you fixed everything).`;

const reviewBrief = (job: { title: string; brief: string; files: readonly string[] }, url: string, commit: string, base: string) => `Review ${url} at commit ${commit}. You did not build it. Fetch that commit, check it out detached in this work copy, read the whole difference to ${base} and run the checks that matter.

What was asked:
${job.title}
${job.brief}

Files it may change:
${job.files.length === 0 ? "- any" : lines(job.files)}

${REVIEW_RULES}`;

const REVIEW_RULES = `A finding goes into blocking only when you can give its failing case: the exact input or steps and the wrong result, such as a broken function, lost or exposed data, or a missing part of what was asked. Anything else, matters of taste included, goes into later as one line each, in words that can be public.
Change nothing, push nothing and comment nowhere. Never print a key, password or customer detail.
Return commit (the full commit you checked, from \`git rev-parse HEAD\`), blocking (file, empty when a part is missing, problem and failingCase) and later.`;

const recheckBrief = (job: { brief: string }, from: string, commit: string, known: Blocker[], rejected: readonly string[]) => `Check commit ${commit} now. Fetch it and check it out detached.

Look only at two things: whether your earlier points are solved, and whether the lines changed in \`git diff ${from}...${commit}\` broke something. This is not a new full review.

Your earlier points:
${known.length === 0 ? "- none" : lines(known.map(describe))}
${rejected.length === 0 ? "" : `\nThe builder rejected some of them. Drop a point when the builder is right:\n${lines(rejected)}\n`}
What was asked, as it stands now:
${job.brief}

${REVIEW_RULES}`;

const deployBrief = (instructions: string, commit: string) => `Deploy commit ${commit}. Carry out exactly these instructions and nothing more:

${instructions}

If a step fails, stop there and say so. Never print a key or password. Return isDone, version (the version you published, or empty) and problem (empty when all went well).`;

const lookBrief = (address: string, job: { title: string; brief: string }, phone: string, desktop: string) => `Check on the real public site that this change is live. Change nothing there and send no form.

${job.title}
${job.brief}

Open the page under ${address} where the change shows, in a real browser. Save one PNG at ${PHONE_WIDTH} pixels wide as ${phone} and one at ${DESKTOP_WIDTH} pixels wide as ${desktop}. Then look at both pictures.
Return isLive (true only when you saw the change itself in both), address (the page you opened) and seen (one sentence on what you saw).`;

const isAt = (address: string, site: string) => URL.canParse(address) && new URL(address).origin === new URL(site).origin;
const isSameCommit = (said: string, commit: string) => said.length >= 7 && commit.startsWith(said.toLowerCase());

workflow(
  SHIP,
  {
    version: 1,
    payload: Job,
    onEnd: (job: typeof Job.Type, end: { id: string; outcome: string; reason?: string }) =>
      start(
        tell,
        { project: job.project, run: end.id, title: job.title, text: end.reason ?? "", question: "", outcome: end.outcome },
        { key: `${end.id}/end` },
      ),
  },
  Effect.fn(function* (given: typeof Job.Type, run: { id: string }) {
    let job = given;
    yield* title(`${job.project}: ${job.title}`);
    yield* tags([SHIP, job.project]);
    const must = function* (name: string, work: () => Promise<unknown>, retry?: object) {
      const made = yield* code(name, work, retry);
      if (made.outcome === "failed") return yield* stop(`${name} failed: ${made.reason}`);
      return made.value;
    };
    const settings: Settings = yield* must("settings", () => readSettings(job.project), ONCE);
    yield* subject({ threadId: settings.manager });
    const { repository, base } = settings;
    const words = job.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40).replace(/^-|-$/g, "");
    const branch = job.branch ?? `ship/${words}-${run.id.slice(0, 6)}`;
    if (!/^\w[\w./-]*$/.test(branch) || branch === base) return yield* stop(`${branch} is not a branch this run may build on.`);

    const inform = (name: string, text: string, question = "") =>
      step.try(
        `tell-${name}`,
        { returns: Schema.Json, retry: RETRY },
        start(tell, { project: job.project, run: run.id, title: job.title, text, question, outcome: "" }, { key: `${run.id}/${name}` }),
      );

    /** One request in a chat. It outlasts a spent account and never starts the work a second time. */
    const talk = function* (chat: Chat, name: string, brief: string, returns?: object) {
      let words = brief;
      let waits = 0;
      for (let turn = 1; ; turn++) {
        const reply = yield* agent.try(turn === 1 ? name : `${name}-again-${turn}`, {
          ...(chat.thread === undefined ? { ...chat.fresh, model: chat.account } : { thread: chat.thread }),
          ...(returns === undefined ? {} : { returns, quiet: "20 minutes" }),
          timeout: "4 hours",
          brief: words,
        });
        if (reply.thread?.threadId) chat.thread = reply.thread;
        if (reply.outcome === "done" || !OUT_OF_USAGE.test(reply.reason) || UNPAID.test(reply.reason)) return reply;
        words = `The account ran out of usage and work can go on now. Continue where you left off and do nothing twice. If the task is already finished, only return its result.\n\nThe task, for reference:\n${brief}`;
        if (job.urgent && chat.thread !== undefined) {
          const { threadId } = chat.thread;
          let isMoved = false;
          for (const next of settings.accounts.filter(({ instanceId }) => !chat.tried.includes(instanceId))) {
            chat.tried.push(next.instanceId);
            const options = (next.options ?? []).flatMap(({ id, value }) => ["--option", `${id}=${value}`]);
            const moved = yield* code(`${name}-move-${turn}-${next.instanceId}`, () => t3("thread", "configure", threadId, "--provider", next.instanceId, "--model", next.model, ...options), ONCE);
            isMoved = moved.outcome === "done";
            if (isMoved) {
              chat.account = next;
              break;
            }
          }
          if (isMoved) continue;
        }
        if (++waits > MAX_USAGE_WAITS) return reply;
        if (waits === 1) {
          yield* inform(`${name}-usage`, `Waiting for usage: ${job.title}. The account ${chat.account.instanceId} has none left. This run goes on by itself after the reset, so start nothing in its place.`);
        }
        yield* sleep(`${name}-usage-${turn}`, waits <= 6 ? "1 hour" : "3 hours");
        chat.tried = [chat.account.instanceId];
      }
    };
    // T3 starts a second chat when the first turn of a new one dies. Real work therefore begins
    // only in a chat that already answered, so its retry and T3's own resume stay in that chat.
    const open = function* (name: string, account: Account, from: string) {
      const workspace = { type: "worktree", baseRef: `origin/${from}`, startFromOrigin: true };
      const chat: Chat = {
        account,
        tried: [account.instanceId],
        fresh: { project: settings.folder, workspace, runtimeMode: "full-access", title: `${job.title}: ${name}` },
      };
      const ready = yield* talk(chat, `${name}-chat`, "Reply with the word ready and do nothing else. Your task comes in the next message.");
      if (ready.outcome === "failed") return yield* stop(`The ${name} chat could not start: ${ready.reason}`);
      return chat;
    };
    const request = function* (chat: Chat, name: string, brief: string, returns: object) {
      const reply = yield* talk(chat, name, brief, returns);
      if (reply.outcome === "failed") return yield* stop(`${name} ended early: ${reply.reason}`);
      return reply.value;
    };

    for (let turn = 1; ; turn++) {
      const holder = yield* step.try(`files-${turn}`, { returns: Schema.Json, retry: RETRY }, claimFiles(run.id, repository, job.files));
      if (holder.outcome === "failed") return yield* stop(`The files could not be reserved: ${holder.reason}`);
      if (holder.value === "") break;
      if (turn === 1) yield* inform("files", `Waiting: ${job.title}. Run ${holder.value} works on the same files. This run starts by itself when that one ends.`);
      yield* sleep(`files-wait-${turn}`, "5 minutes");
    }

    const builder: Chat = yield* open("build", settings.builder, job.branch ?? base);
    let built = yield* request(builder, "build", buildBrief(job, branch), Built);
    let hasWork = yield* must("pushed", () => hasCommits(repository, base, branch));
    if (!hasWork && built.blocked === "") {
      built = yield* request(builder, "build-nudge", `Nothing is on the branch yet. ${pushRule(branch)} If there is nothing to push, say why in blocked. Return the same result as before.`, Built);
      hasWork = yield* must("pushed-again", () => hasCommits(repository, base, branch));
    }
    if (built.blocked !== "") return yield* stop(`The builder could not finish: ${built.blocked}${hasWork ? ` Its work is on ${branch}.` : ""}`);
    if (!hasWork) return yield* stop(`The builder pushed nothing and gave no reason. It said: ${built.summary}`);
    const url: string = yield* must("pull-request", () => openPullRequest(settings, branch, job.title, `${built.summary}\n\nTests: ${built.tests}`));

    let reviewer: Chat | undefined;
    let known: Blocker[] = [];
    let sentBack: Blocker[] = [];
    let rejected: readonly string[] = [];
    let summary = "";
    let rounds = 0;
    let notes = 0;
    let fixedFrom = "";
    let reviewed = "";
    let passed = "";
    let approved = "";
    let acceptedChecks = "";
    let addressBefore = "";
    let merged = "";
    let deployed = { isDone: true, version: "", problem: "" };

    for (let turn = 1; merged === ""; turn++) {
      const checked = yield* pullRequests.wait(`checks-${turn}`, { project: settings.folder, url }, { until: "checks", timeout: "3 hours" });
      const pull: Pull = yield* must(`head-${turn}`, () => readPull(url));
      const commit = pull.headRefOid;
      if (pull.state === "MERGED" && commit === passed && pull.mergeCommit) {
        merged = pull.mergeCommit.oid;
        break;
      }
      if (pull.state === "MERGED") return yield* stop(`${url} was merged another way at ${short(commit)}, which this run had not passed.`);
      if (pull.state === "CLOSED") return yield* stop(`${url} was closed without a merge.`);
      if (Option.isNone(checked)) return yield* stop(`The GitHub checks did not finish within 3 hours on ${url}.`);
      if (commit === fixedFrom && rejected.length === 0) {
        return yield* stop(`The builder changed nothing and gave no reason. It said: ${summary}\nStill open on ${url}:\n${lines(sentBack.map(describe))}`);
      }

      const isDisputed = commit === fixedFrom;
      const hasFailedChecks = checked.value.checks === "failing" && acceptedChecks !== commit;
      let blockers: Blocker[] = [];
      let ruling = "";
      if (pull.mergeable === "CONFLICTING") {
        blockers = [{ file: "", problem: `The branch conflicts with ${base}. Merge ${base} into the branch and solve the conflicts.`, failingCase: "" }];
      } else if (hasFailedChecks) {
        blockers = [{ file: "", problem: `The GitHub checks fail on ${short(commit)}. Read them with \`gh pr checks ${url}\`.`, failingCase: "" }];
      } else if (passed !== commit) {
        reviewer ??= yield* open("review", settings.reviewer, branch);
        const isRecheck = reviewed !== "";
        const brief = isRecheck ? recheckBrief(job, reviewed, commit, known, rejected) : reviewBrief(job, url, commit, base);
        let found = yield* request(reviewer, `review-${turn}`, brief, Review);
        if (!isSameCommit(found.commit, commit)) {
          found = yield* request(reviewer, `review-${turn}-commit`, `You checked ${found.commit}, but the commit to check is ${commit}. Check that one and return your result for it.`, Review);
        }
        if (!isSameCommit(found.commit, commit)) return yield* stop(`The reviewer did not check ${short(commit)}, the newest commit of ${url}.`);
        const changed: string[] = isRecheck && reviewed !== commit ? yield* must(`changed-${turn}`, () => changedFiles(repository, reviewed, commit)) : [];
        const mayBlock = ({ file, failingCase }: Blocker) =>
          failingCase.trim() !== "" && (!isRecheck || changed.length >= MAX_LISTED_FILES || changed.includes(file) || known.some((earlier) => earlier.file === file));
        blockers = found.blocking.filter(mayBlock);
        const later = [...found.blocking.filter((point: Blocker) => !mayBlock(point)).map(describe), ...found.later];
        if (later.length > 0) {
          notes += later.length;
          yield* code(`later-${turn}`, () => gh("pr", "comment", url, "--body", `For a later version:\n${lines(later)}`), ONCE);
        }
        reviewed = commit;
        known = blockers;
      }

      if (blockers.length > 0 && isDisputed) {
        const points = `Open points:\n${lines(blockers.map(describe))}\n\nThe builder says:\n${lines(rejected)}`;
        yield* inform(`ruling-${turn}`, `Needs a decision: ${job.title}. Builder and reviewer disagree on ${url}.\n\n${points}\n\nChoices: Fix, Accept or Stop.`, `ruling-${turn}`);
        const answer = yield* ask(`ruling-${turn}`, {
          title: `Builder and reviewer disagree: ${job.title}`,
          choices: [
            { value: "Fix", description: "The points stand. The builder fixes them." },
            { value: "Accept", description: "The code is right as it is." },
            { value: "Stop", description: "End this run and keep its branch." },
          ],
          data: { points },
          links: [{ label: "Pull request", url }],
        });
        if (Option.isNone(answer)) continue;
        if (answer.value.choice === "Stop") return yield* stop(`Stopped at the disagreement. The work is on ${branch}.\n${points}`);
        if (answer.value.choice === "Accept") {
          if (hasFailedChecks) {
            acceptedChecks = commit;
            fixedFrom = "";
            continue;
          }
          blockers = [];
        } else ruling = `\nThe manager decided that these points stand. ${answer.value.reason ?? ""}\n`;
      }

      if (blockers.length === 0) {
        passed = commit;
        const { mayMerge }: Settings = yield* must(`permission-${turn}`, () => readSettings(job.project));
        if (!mayMerge && approved !== commit) {
          const question = `yes-${turn}-${short(commit)}`;
          const checks = checked.value.checks === "none" ? "The repository has no GitHub checks." : `GitHub checks: ${checked.value.checks}.`;
          yield* step.try(`watch-${turn}`, { returns: Schema.Json, retry: RETRY }, start(watch, { run: run.id, question, folder: settings.folder, url }, { key: `${run.id}/watch-${question}` }));
          yield* inform(question, `Needs the owner's yes: merge ${job.title}?\n${url} at ${short(commit)}\n${built.summary}\nThe review passed. ${checks} ${notes} notes for a later version are on the pull request.\n\nChoices: Merge, Hold (ends the run, keeps the branch) or Change (with a reason, the new ask).`, question);
          const answer = yield* ask(question, {
            title: `Merge ${job.title}? ${short(commit)}`,
            choices: [
              { value: "Merge", description: `Merge exactly ${short(commit)}.` },
              { value: "Hold", description: "End this run and keep its branch." },
              { value: "Change", description: "Send a changed ask back to the builder.", requireReason: true },
            ],
            links: [{ label: "Pull request", url }],
          });
          if (Option.isNone(answer)) continue;
          if (answer.value.choice === "Hold") return yield* stop(`On hold at the owner's word. Start a new run with branch ${branch} to go on. ${url}`);
          if (answer.value.choice === "Change") {
            job = { ...job, brief: `${job.brief}\n\nChanged later, and this wins: ${answer.value.reason}` };
            blockers = [{ file: "", problem: `The ask changed: ${answer.value.reason}`, failingCase: "" }];
            known = blockers;
            rounds = 0;
          } else approved = commit;
        }
      }

      if (blockers.length === 0) {
        if (settings.live.commit) {
          const before = yield* code(`address-${turn}`, () => readAddress(settings.live.commit!), ONCE);
          addressBefore = before.outcome === "done" ? before.value : "";
        }
        const landed = yield* within(
          `${SHIP} ${repository}`,
          { limit: 1 },
          Effect.gen(function* () {
            const tried = yield* code(`merge-${turn}`, () => mergeCommit(url, commit));
            if (tried.outcome === "failed" || tried.value.state !== "merged") return tried;
            merged = tried.value.commit;
            if (!["automatic", "release"].includes(settings.deploy)) {
              const chat: Chat = yield* open("deploy", settings.builder, base);
              const reply = yield* talk(chat, "deploy", deployBrief(settings.deploy, merged), Deployed);
              deployed = reply.outcome === "done" ? reply.value : { isDone: false, version: "", problem: reply.reason };
            }
            return tried;
          }),
        );
        if (merged !== "") break;
        if (landed.outcome === "failed") return yield* stop(`GitHub did not merge ${url}: ${landed.reason}`);
        if (landed.value.state !== "behind") continue;
        blockers = [{ file: "", problem: `${base} moved on. Merge ${base} into the branch and solve any conflict.`, failingCase: "" }];
      }

      if (rounds === MAX_FIX_ROUNDS) return yield* stop(`Not passed after three fix rounds. Still open on ${url}:\n${lines(blockers.map(describe))}`);
      rounds++;
      fixedFrom = commit;
      sentBack = blockers;
      const fixed = yield* request(builder, `fix-${turn}`, fixBrief(blockers, ruling, branch), Fixed);
      ({ rejected, summary } = fixed);
    }

    const finish = (state: string, detail: string, pictures: string[] = []) => ({
      line: `${state}: ${job.title}. ${detail} ${url} merged as ${short(merged)}.${notes > 0 ? ` ${notes} notes for a later version are on it.` : ""}`,
      pictures,
    });
    const { live } = settings;
    if (settings.deploy === "release") return finish("Merged, waiting for release", "It is not public until the next release.");
    if (!deployed.isDone) return finish("Merged, not proven live", `The deploy did not finish: ${deployed.problem}`);
    if (!live.commit && !live.page) return finish("Merged, not proven live", "The settings name no live check.");
    const expected = deployed.version || short(merged);
    if (live.commit && addressBefore.includes(expected)) return finish("Merged, not proven live", `${live.commit} already named ${expected} before the merge.`);

    const folder = join(homedir(), `.${SHIP}`, run.id);
    let problem = "";
    let visitor: Chat | undefined;
    for (const [index, pause] of LIVE_LOOKS.entries()) {
      const count = index + 1;
      yield* sleep(`live-wait-${count}`, pause);
      if (live.commit) {
        const answer = yield* code(`live-address-${count}`, () => readAddress(live.commit!), ONCE);
        problem = answer.outcome === "failed" ? answer.reason : answer.value.includes(expected) ? "" : `${live.commit} does not name ${expected} yet.`;
        if (problem !== "") continue;
        if (!live.page) return finish("Live", `${live.commit} names ${expected}.`);
      }
      yield* code(`pictures-folder-${count}`, () => mkdir(folder, { recursive: true }));
      const [phone, desktop] = ["phone", "desktop"].map((width) => join(folder, `look-${count}-${width}.png`));
      visitor ??= yield* open("live", settings.reviewer, base);
      const look = yield* talk(visitor, `live-${count}`, lookBrief(live.page!, job, phone, desktop), Look);
      if (look.outcome === "failed") {
        problem = look.reason;
        continue;
      }
      const pictures = yield* code(`pictures-${count}`, () => readPictures([{ path: phone, width: PHONE_WIDTH }, { path: desktop, width: DESKTOP_WIDTH }]), ONCE);
      problem = !look.value.isLive ? look.value.seen : !isAt(look.value.address, live.page!) ? `${look.value.address} is not the public site.` : pictures.outcome === "failed" ? pictures.reason : "";
      if (problem === "") return finish("Live", `${look.value.seen} ${look.value.address}`, [phone, desktop]);
    }
    return finish("Merged, not proven live", problem);
  }),
);

// One shipping flow for every project. Project facts live in ~/.goblins-ship.json, never here.
// Raise a workflow's version when its body changes. See shipping.md.
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, appendFile, mkdir, readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

const { workflow, within, agent, ask, stop, title, subject, step, sleep, pullRequests, start, runs, store, withdraw } = T3;

const SHIP = "goblins-ship";
const SIZES = ["small", "normal", "risky"];
const MAX_LINES = 1000;
const MAX_FIX_ROUNDS = 3;
const MAX_USAGE_WAITS = 70;
const MAX_LATE_CHECKS = 90;
const MAX_SETTLE_TURNS = 400;
/** About an hour of tries. A run that starts again has no stable clock. */
const QUIET_TRIES = 20;
/** T3 cuts a longer title of a run. */
const MAX_TITLE = 200;
const WORKED_MS = 5 * 60_000;
const LIVE_LOOKS = ["2 minutes", "5 minutes", "15 minutes", "30 minutes"];
const PHONE_WIDTH = 390;
const DESKTOP_WIDTH = 1280;
const RETRY = { times: 5, schedule: Schedule.exponential("10 seconds") };
const SETTING_NAMES = ["folder", "repository", "manager", "base", "builder", "reviewer", "never", "merge", "deploy", "live"];
const LIST_NAMES = ["approvedOn", "move", "never_move_to", "entries", "checker"];
// T3 starts the ID of an account with one of these.
const PROVIDERS = ["acpRegistry", "antigravity", "claude", "claudeAgent", "codex", "cursor", "fx", "grok", "kiro", "muse", "opencode", "pi"];
const OUT_OF_USAGE = /(usage|rate|weekly|session|daily|monthly|hourly|opus|sonnet)[ _-]?limit|hit your .{0,40}limit|current quota|out of (extra )?usage/i;
const UNPAID = /past due|billing|payment/i;
// Drives, servers, home folders, absolute paths, one right after an option, root folders and variables. Web addresses pass.
const PRIVATE_PATH = /(?<![a-z])[a-z]:[\\/]|\\\\\w|file:\/|(?<!https?:|\w)\/\/[\w.~-]+\/|~[\w.-]*[\\/]|[\\/](users|home)[\\/]|(?<![\w./@])\/[\w.~-]+\/|(?<!\w)-[\w-]*(\/\w|[a-z]:[\\/])|(?<![\w./@])\/(root|home|users|opt|srv|mnt|tmp|var|usr|etc|volumes)(?![\w-])|%\w+%|\$(env:|\{?home)/i;
const NOT_MERGED = "it is not merged yet";
const NOT_STARTED = "not started";
/** Windows takes at most 32,767 characters in one command and writes a quote as two. */
const MAX_TEXT = 15_000;
/** Who looks at a commit, in this order and never at the same time, and the name of its steps. */
const CHECKS = [["reviewer", "review"], ["breaker", "break"], ["screen reviewer", "screen"]];
const DROPPED = "A reviewer raised this earlier without a failing case and no longer lists it";

type Account = { instanceId: string; model: string; options?: { id: string; value: string | boolean }[] };
type Listed = Account & { small?: string };
type Settings = Awaited<ReturnType<typeof readSettings>> & Awaited<ReturnType<typeof readAccounts>>;
type Chat = { account: Account; tried: string[]; fresh: object; thread?: { threadId: string }; problem?: { outcome: string; reason: string; isRefused?: boolean }; worked: Worked; isLow: boolean };
/** The drivers this role has worked on, and those of the other role when the two must stay apart. */
type Worked = { own: string[]; other?: string[] };
type Reading = { status?: string; left_percent?: number; resets_at?: string | null };
type Pull = Record<"additions" | "deletions", number> & Record<"url" | "state" | "checks" | "headRefOid" | "headRefName" | "baseRefName" | "mergeable" | "mergeStateStatus", string> & {
  isCrossRepository: boolean;
  mergeCommit: { oid: string } | null;
};

/** What a run knows so far, kept in a step after each review, decision and fix, because only a step outlives a stop or a cancel. */
type Saved = { doubts: string[]; size: string; builder: string; reviews: { role: string; provider: string; found: number; proven: number; rejected: number }[]; rounds: number };

const Text = Schema.String;
const Job = Schema.Struct({ project: Text, title: Text, brief: Text, files: Schema.Array(Text), branch: Schema.optional(Text), urgent: Schema.optional(Schema.Boolean), size: Schema.optional(Schema.Json) });
const Plan = Schema.Struct({ cases: Schema.Array(Text), choices: Schema.Array(Text) });
const Built = Schema.Struct({ summary: Text, tests: Text, blocked: Text, isScreen: Schema.Boolean });
const Rejection = Schema.Struct({ number: Schema.Number, reason: Text });
const Fixed = Schema.Struct({ summary: Text, rejected: Schema.Array(Rejection), isScreen: Schema.Boolean });
const Blocker = Schema.Struct({ file: Text, problem: Text, failingCase: Text });
const Answer = Schema.Struct({ number: Schema.Number, verdict: Schema.Literals(["solved", "open", "wrong"]), reason: Text });
const Finding = { commit: Text, blocking: Schema.Array(Blocker), later: Schema.Array(Text) };
const Check = Schema.Struct(Finding);
const Review = Schema.Struct({ ...Finding, answers: Schema.Array(Answer), isScreen: Schema.Boolean });
const Proof = Schema.Struct({ commit: Text, results: Schema.Array(Schema.Struct({ number: Schema.Number, isRepeated: Schema.Boolean, seen: Text })) });
const Deployed = Schema.Struct({ isDone: Schema.Boolean, version: Text, problem: Text });
const Look = Schema.Struct({ isLive: Schema.Boolean, address: Text, seen: Text });
const Note = Schema.Struct({ project: Text, run: Text, title: Text, text: Text, question: Text, outcome: Text, pull: Schema.optional(Schema.Struct({ project: Text, url: Text })) });
type Blocker = typeof Blocker.Type;
type Rejection = typeof Rejection.Type;
type Answer = typeof Answer.Type;
/** One finding, or a problem GitHub shows, which has the role "run". What the manager accepted holds for one commit and is open again, as `isEarlier`, on the next. */
type Point = Blocker & { number: number; role: string; state: "open" | "accepted" | "closed"; isEarlier?: boolean; isDisputed?: boolean; isSent?: boolean; outcome?: "proven" | "rejected"; rejection?: string; answer?: string; proof?: string };
type Note = typeof Note.Type;

const lines = (items: readonly string[]) => items.map((item) => `- ${item}`).join("\n");
/** T3 cuts a step result over 8,000 characters into text nobody can read back, so what a step saves gets shorter until it fits. */
const shorten = (items: string[]) => {
  let kept = items;
  for (let share = 3_000; JSON.stringify(kept).length > 6_000; share = Math.floor(share / 2)) {
    kept = share === 0 ? [`${items.length} points, too many to save`] : items.map((item) => (item.length > share ? `${item.slice(0, share)}…` : item));
  }
  return kept;
};
const short = (commit: string) => commit.slice(0, 7);

/** A program was stopped at the time limit, so nobody knows what it still did. */
class TimeLimit extends Error {}
/** Half an answer is no JSON. Only a part that ends with a bracket is worth the look. */
const isWhole = (said: string, part: string) => {
  if (!/[}\]]\s*$/.test(part)) return false;
  try {
    JSON.parse(said);
    return true;
  } catch {
    return false;
  }
};
const execute = (program: string, args: string[], env = process.env, timeout = 120_000) =>
  new Promise<string>((resolve, reject) => {
    const running = execFile(program, args, { env, windowsHide: true, timeout, maxBuffer: 32 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (error) {
        // Node stops a program at the time limit and when it says too much, and only the second has a code of its own.
        const Kind = error.killed && error.code !== "ERR_CHILD_PROCESS_STDIO_MAXBUFFER" ? TimeLimit : Error;
        return reject(new Kind((stderr.trim() || error.message || `${program} failed`).slice(0, 800)));
      }
      // gh exits successfully when another merge wins the race. Read the pull again as for a refusal.
      if (program === "gh" && args[1] === "merge" && /\balready merged\b/i.test(stderr)) return reject(new Error("Already merged elsewhere"));
      resolve(stdout.trim());
    });
    if (program !== process.execPath) return;
    // T3's own program can run on for half a minute after its answer. This rests on a habit of T3: a command that fails
    // prints nothing on its normal output and the reason on the error output, where one that succeeds can leave a note too.
    let said = "";
    running.stdout.on("data", (part: string) => {
      said += part;
      if (isWhole(said, part)) resolve(said);
    });
  });
const gh = (...args: string[]) => execute("gh", args);
// The running server's own program: `t3` is often missing from PATH, and a batch file on Windows.
const t3 = async (...args: string[]) =>
  JSON.parse(await execute(process.execPath, [process.argv[1], ...args, "--json"], { ...process.env, ELECTRON_RUN_AS_NODE: "1" }));

/** Runs code as a step whose failure comes back as data, so it never pauses the run. */
const code = (name: string, work: () => Promise<unknown>, retry: object = RETRY) => {
  const run = async () => JSON.parse(JSON.stringify((await work()) ?? null));
  const wrap = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));
  return step.try(name, { returns: Schema.Json, retry }, Effect.tryPromise({ try: run, catch: wrap }));
};
const ONCE = { times: 0 };

const readJson = async (name: string) => JSON.parse((await readFile(join(homedir(), name), "utf8")).replace(/^\uFEFF/, ""));

const refuse = (problem: string) => new Error(`~/.goblins-ship.json: ${problem}`);
/** Needs nothing else from the settings, so the manager still hears about broken ones. */
const readManager = async (project: string): Promise<string> => {
  const manager = (await readJson(".goblins-ship.json")).projects?.[project]?.manager;
  if (typeof manager !== "string" || manager === "") throw refuse(`${project} needs manager`);
  const inbox = await readJson(".goblins-inbox.json").catch((error) => {
    if (error.code === "ENOENT") return {};
    throw error;
  });
  if (inbox.threadId === manager) throw refuse("the manager is the private inbox, which runs never message");
  return manager;
};
const readSettings = async (project: string) => {
  const all = await readJson(".goblins-ship.json");
  const own = all.projects?.[project];
  if (own === undefined) throw refuse(`it has no project named ${project}`);
  const unknown = Object.keys(own).filter((key) => !SETTING_NAMES.includes(key));
  if (unknown.length > 0) throw refuse(`${project} has an unknown setting: ${unknown.join(", ")}`);
  if (typeof own.folder !== "string" || own.folder === "") throw refuse(`${project} needs folder`);
  if (!/^[\w.-]+\/[\w.-]+$/.test(own.repository ?? "")) throw refuse(`${project} needs repository, written as owner/name`);
  if (!["allowed", "ask", undefined].includes(own.merge)) throw refuse('merge is "allowed" or "ask"');
  const live: { page?: string; commit?: string } = own.live ?? {};
  for (const [key, address] of Object.entries(live)) {
    if (!["page", "commit"].includes(key)) throw refuse(`live has an unknown setting: ${key}`);
    if (!/^https?:/.test(String(address)) || !URL.canParse(String(address))) throw refuse(`live.${key} is not a web address`);
  }
  return {
    folder: own.folder as string,
    repository: String(own.repository).toLowerCase(),
    manager: await readManager(project),
    base: String(own.base ?? "main"),
    mayMerge: own.merge === "allowed",
    deploy: String(own.deploy ?? "automatic"),
    live,
  };
};

const isText = (value: unknown) => typeof value === "string" && value.trim() !== "";
const plain = (name: string) => name.trim().toLowerCase();
/** One spelling per provider. T3 calls claude claudeAgent. */
const asProvider = (name: string) => plain(name).replace(/^claudeagent$/, "claude");
/** Whether an account ID is this name or continues it, as codex_work continues codex. */
const isUnder = (name: string, id: string) => `${plain(id)}_`.startsWith(`${plain(name)}_`);
/** The provider of an account: its driver in the approved list, else the start of its ID, or "" if neither tells. */
const findProvider = (drivers: Map<string, string>, id: string) => drivers.get(id) ?? asProvider(PROVIDERS.find((name) => isUnder(name, id)) ?? "");
/** Two providers, both known. */
const isApart = (one?: string, other?: string) => one !== undefined && other !== undefined && one !== other;
/** The T3 project with this ID or folder, if T3 knows it. */
const findProject = async (folder: string): Promise<string | undefined> => {
  if (!isText(folder)) return undefined;
  const chats = await t3("thread", "list", "--project", folder).catch((error) => {
    if (error.message.startsWith("No T3 Code project matches")) return [];
    throw error;
  });
  const id = chats[0]?.projectId;
  return id === folder || /^(\/|[a-z]:)/i.test(folder) ? id : undefined;
};
/** Reads the owner's approved list: the driver of each account and the drivers this project is kept off. */
const readKeptOff = async (folder: string) => {
  const wrong = (problem: string) => new Error(`~/.goblins-fallback.json ${problem}`);
  const list = await readJson(".goblins-fallback.json").catch((error) => {
    if (error.code === "ENOENT") return undefined;
    throw wrong(`cannot be read: ${error.message}`);
  });
  if (list === undefined) return { drivers: new Map<string, string>(), lastResorts: [], keptOff: [] };
  if (typeof list !== "object" || list === null) throw wrong("must be a JSON object");
  const unknown = Object.keys(list).filter((key) => !LIST_NAMES.includes(key));
  if (unknown.length > 0) throw wrong(`has an unknown setting: ${unknown.join(", ")}`);
  const { entries, never_move_to: rules } = list;
  if (!Array.isArray(entries) || entries.length === 0) throw wrong("needs at least one account in entries");
  if (!entries.every((entry) => isText(entry?.instance))) throw wrong("needs instance as text in every entry");
  if (new Set(entries.map(({ instance }) => instance)).size !== entries.length) throw wrong("must list every account once");
  const known = entries.filter(({ driver }) => isText(driver));
  const isExact = ({ driver }: { driver: string }) => ["claude", "codex"].every((name) => driver === name || !plain(driver).startsWith(name));
  if (!known.every(isExact)) throw wrong("needs every driver written exactly, such as claude or codex");
  const drivers = new Map<string, string>(known.map(({ instance, driver }) => [instance, asProvider(driver)]));
  const lastResorts: string[] = entries.filter((entry) => entry.last_resort === true).map(({ instance }) => instance);
  if (rules === undefined) return { drivers, lastResorts, keptOff: [] };
  if (typeof rules !== "object" || rules === null || Array.isArray(rules)) throw wrong("needs never_move_to as an object");
  if (drivers.size !== entries.length) throw wrong("needs the driver of every account to apply never_move_to");
  for (const [driver, projects] of Object.entries(rules)) {
    if (!Array.isArray(projects) || projects.length === 0 || !projects.every(isText)) throw wrong(`needs never_move_to.${driver} as a list of project IDs`);
    if (!known.some((entry) => entry.driver === driver)) throw wrong(`names ${driver} in never_move_to, which no account uses`);
  }
  const id = await findProject(folder);
  if (id === undefined) throw new Error(`${folder} is not a T3 project, so ~/.goblins-fallback.json cannot be applied. Write the project's ID as folder in ~/.goblins-ship.json`);
  return { drivers, lastResorts, keptOff: Object.keys(rules).filter((driver) => rules[driver].includes(id)).map(asProvider) };
};
/** Usage left per account, read once by the skill's own fallback.py. An account it cannot read is unknown. */
const readRoom = async (): Promise<Record<string, Reading>> => {
  const python = process.platform === "win32" ? "python" : "python3";
  for (const folder of [".agents", ".claude"]) {
    const reader = join(homedir(), folder, "skills", "goblins", "fallback.py");
    if (!(await access(reader).then(() => true, () => false))) continue;
    return execute(python, ["-B", reader, "limits", join(homedir(), ".goblins-fallback.json")], process.env, 60_000).then((said) => JSON.parse(said).limits ?? {}).catch(() => ({}));
  }
  return {};
};
/** Every account this project may use now. Nothing else picks one. Usage is read only to choose one: at the start of a run, and for the review once somebody built. */
const readAccounts = async (project: string, isChoice = false, builtOn?: string[]) => {
  const { accounts: listed = [], projects } = await readJson(".goblins-ship.json");
  const own = projects[project];
  const { drivers, lastResorts, keptOff } = await readKeptOff(own.folder);
  const never: string[] = own.never ?? [];
  if (!Array.isArray(never) || !never.every(isText)) throw refuse(`${project} needs never as a list of names`);
  const providerOf = (id: string) => findProvider(drivers, id);
  const isMeant = (name: string, id: string) => isUnder(name, id) || providerOf(id) === asProvider(name);
  const isNever = ({ instanceId }: Account) => {
    const driver = drivers.get(instanceId);
    const isKeptOff = keptOff.length > 0 && (driver === undefined || keptOff.includes(driver));
    return isKeptOff || never.some((name) => isMeant(name, instanceId));
  };
  // A name nobody can apply for certain stops the run.
  const all: Account[] = [...listed, own.builder, own.reviewer].filter((account) => isText(account?.instanceId));
  const unsure = all.find((account) => providerOf(account.instanceId) === "" && !isNever(account));
  const providers = [...PROVIDERS, ...drivers.values()].map(asProvider);
  for (const name of never) {
    if (providers.includes(asProvider(name))) {
      if (unsure) throw refuse(`${project} must never use ${name}, but nothing says which provider ${unsure.instanceId} is on. Give its driver in ~/.goblins-fallback.json`);
    } else if (providerOf(name) === "" && !all.some(({ instanceId }) => isMeant(name, instanceId))) {
      throw refuse(`${project} must never use "${name}", which is neither a provider, such as claude or codex, nor one of its accounts`);
    }
  }
  const isRegular = ({ instanceId }: Account) => !lastResorts.includes(instanceId);
  const accounts: Account[] = listed.filter((account: Account) => !isNever(account));
  const room = isChoice && drivers.size > 0 && !(own.reviewer && (own.builder || builtOn)) ? await readRoom() : {};
  const status = ({ instanceId }: Account) => room[instanceId]?.status ?? "unknown";
  const isOut = (account: Account) => status(account) === "out";

  // Who may take a free role: accounts with a known driver before any other, and a last resort with room once every regular one is out.
  const known = accounts.filter(({ instanceId }) => drivers.has(instanceId));
  const candidates = known.length > 0 ? known : accounts;
  const regular = candidates.filter(isRegular);
  const reserve = candidates.filter((account) => !isRegular(account) && (regular.length === 0 || !["out", "unknown"].includes(status(account))));
  const free = regular.every(isOut) ? [...regular, ...reserve] : regular;
  // Most room first, then unknown, then out by the first reset.
  const rank = (account: Account) => {
    const { left_percent: left = 0, resets_at: reset } = room[account.instanceId] ?? {};
    return [isOut(account) ? 2 : status(account) === "unknown" ? 1 : 0, isOut(account) ? 0 : -left, Date.parse(reset ?? "") || Infinity];
  };
  free.sort((a, b) => {
    const other = rank(b);
    return rank(a).map((value, index) => value - other[index]).find(Boolean) ?? 0;
  });

  const pick = (role: string, best?: Account): Account => {
    const { small: _, ...account } = own[role] ?? best ?? {};
    if (!account.instanceId || !account.model) throw refuse(`${project} has no account left for the ${role}`);
    if (isNever(account)) throw refuse(`the ${role} ${account.instanceId} is on a provider ${project} must never use, or on one ~/.goblins-fallback.json does not name`);
    return account;
  };
  const isOther = (providers: string[]) => (account: Account) => providers.every((theirs) => isApart(theirs || undefined, drivers.get(account.instanceId)));
  const named = own.reviewer && pick("reviewer");
  const builder = pick("builder", (named && free.filter(isOther([providerOf(named.instanceId)])).find((account) => !isOut(account))) ?? free[0]);
  // Another provider with room, then any with room. Only when none has any does the review wait for another provider.
  const withRoom = free.filter((account) => status(account) === "available");
  const isFresh = isOther(builtOn ?? [providerOf(builder.instanceId)]);
  const reviewer = named ?? pick("reviewer", withRoom.find(isFresh) ?? withRoom[0] ?? free.find(isFresh) ?? free[0]);
  const settlers = [own.builder ?? [], accounts].flat().map(({ small, ...account }) => (small === undefined ? account : { instanceId: account.instanceId, model: small }));
  // A move tries the regular accounts first.
  const ordered = [...accounts.filter(isRegular), ...accounts.filter((account) => !isRegular(account))].map(({ small: _, ...account }: Listed) => account);
  const worksOn = all.map(({ instanceId }) => [instanceId, providerOf(instanceId) || undefined]);
  return { builder, reviewer, accounts: ordered, drivers: Object.fromEntries(worksOn), settlers: settlers.filter(({ instanceId }, index) => settlers.findIndex((one) => one.instanceId === instanceId) === index) };
};

const describeMove = ({ instanceId }: Account, now: string) => (now === instanceId ? "" : `the chat was moved from ${instanceId} to ${now} during the run`);
/** Says that a chat is no longer where the run put it, because a person can move it by hand. The run never follows it. */
const findMove = async (account: Account, thread?: { threadId: string }) =>
  thread === undefined ? "" : describeMove(account, (await readThread(thread.threadId)).providerInstanceId);
/** Says why the next message to a chat may not go out. Its place is read last, so nothing slow comes between the two. */
const findRefusal = async (project: string, account: Account, thread?: { threadId: string }) => {
  const { accounts, builder, reviewer } = await readAccounts(project);
  if (![...accounts, builder, reviewer].some(({ instanceId }) => instanceId === account.instanceId)) return `${project} may no longer use ${account.instanceId}, because ~/.goblins-ship.json or ~/.goblins-fallback.json changed during the run`;
  return findMove(account, thread);
};

const hasCommits = (repository: string, base: string, branch: string) =>
  gh("api", `repos/${repository}/compare/${base}...${branch}`, "--jq", ".ahead_by").then(Number, (error) => {
    if (/404|Not Found/.test(error.message)) return 0;
    throw error;
  }).then((ahead) => ahead > 0);
const openPullRequest = async ({ repository, base }: Settings, branch: string, name: string, body: string) => {
  const listed = await gh("pr", "list", "--repo", repository, "--head", branch, "--base", base, "--state", "open", "--json", "url,isDraft,isCrossRepository");
  const open = JSON.parse(listed).find(({ isCrossRepository }: Pull) => !isCrossRepository);
  if (open?.isDraft) await gh("pr", "ready", open.url);
  if (open) return open.url;
  const said = await gh("pr", "create", "--repo", repository, "--base", base, "--head", branch, "--title", name, "--body", body);
  return said.split(/\s+/).pop();
};
const readChecks = async (url: string) => {
  const read = await gh("pr", "checks", url, "--json", "bucket", "--jq", "[.[].bucket]").catch((error) => {
    if (/no checks reported/.test(error.message)) return "[]";
    throw error;
  });
  const buckets: string[] = JSON.parse(read);
  if (buckets.some((bucket) => !["pass", "skipping", "pending"].includes(bucket))) return "failing";
  if (buckets.includes("pending")) return "pending";
  return buckets.includes("pass") ? "passing" : "none";
};
/** Reads the checks first, so a head that is still the same commit afterwards is the one they ran on. */
const readPull = async (url: string): Promise<Pull> => {
  const checks = await readChecks(url);
  const fields = "url,state,headRefOid,headRefName,baseRefName,isCrossRepository,mergeable,mergeStateStatus,mergeCommit,additions,deletions";
  return { ...JSON.parse(await gh("pr", "view", url, "--json", fields)), checks };
};
const isOwnPull = (pull: Pull, url: string, branch: string, { repository, base }: Settings) =>
  pull.url === url && new URL(url).pathname.toLowerCase().startsWith(`/${repository}/pull/`) &&
  pull.isCrossRepository === false && pull.headRefName === branch && pull.baseRefName === base;

/** The one gate. It reads everything again and merges exactly the reviewed commit, or says why not. Safe to repeat. */
const passGate = async (project: string, url: string, branch: string, settings: Settings, { commit, reviewed, open, approved }: { commit: string; reviewed: string; open: Blocker[]; approved: string }) => {
  const { repository, base, mayMerge } = await readSettings(project);
  const before = await readPull(url);
  if (before.state === "MERGED") return { state: "external", pull: before };
  if (repository !== settings.repository || base !== settings.base || !isOwnPull(before, url, branch, settings)) {
    return { state: "refused", reason: `it is not this run's own pull request from ${branch} to ${base} in ${repository}` };
  }
  if (reviewed !== commit || open.length > 0) return { state: "refused", reason: `${short(commit)} has no passed review` };
  let refusal: unknown;
  if (before.state === "OPEN" && before.headRefOid === commit) {
    if (before.mergeable === "CONFLICTING") return { state: "behind" };
    if (["failing", "pending"].includes(before.checks)) return { state: "changed" };
    if (approved !== commit && (!mayMerge || before.checks === "none")) return { state: "ask" };
    try {
      await gh("pr", "merge", url, "--merge", "--match-head-commit", commit);
      return { state: "taken" };
    } catch (error) {
      refusal = error;
    }
  }
  const pull = await readPull(url);
  if (pull.state === "MERGED") return { state: "external", pull };
  if (pull.state === "CLOSED" || pull.headRefOid !== commit) return { state: "changed" };
  if (pull.mergeable === "CONFLICTING" || pull.mergeStateStatus === "BEHIND") return { state: "behind" };
  // GitHub needs a moment to work out a new merge, so a refusal is tried again before it counts.
  throw refusal ?? new Error(NOT_MERGED);
};

type LiveBuild = { commit?: string; version?: string };
const readAddress = async (address: string): Promise<LiveBuild> => {
  const answer = await fetch(address, { cache: "no-store", signal: AbortSignal.timeout(30_000) });
  if (!answer.ok) throw new Error(`${address} answered ${answer.status}`);
  const body = (await answer.text()).trim();
  if (body.length > 20_000) throw new Error(`${address} returned more than 20,000 characters.`);
  let current: unknown = body;
  if (body.startsWith("{") || body.startsWith('"')) {
    try {
      current = JSON.parse(body);
    } catch (error) {
      if (error instanceof SyntaxError) throw new Error(`${address} returned invalid JSON.`);
      throw error;
    }
  }
  const commitPattern = /^[a-f0-9]{7,40}$/i;
  const versionPattern = /^[\w.+-]+$/;
  if (typeof current === "string") {
    if (commitPattern.test(current)) return { commit: current };
    return versionPattern.test(current) && !["null", "true", "false"].includes(current) ? { version: current } : {};
  }
  // Only the current fields count. Other fields can describe pending or previous builds.
  if (!current || typeof current !== "object") return {};
  const commit = "commit" in current ? current.commit : undefined;
  const version = "version" in current ? current.version : undefined;
  if (commit !== undefined && (typeof commit !== "string" || !commitPattern.test(commit))) return {};
  if (version !== undefined && (typeof version !== "string" || !versionPattern.test(version))) return {};
  return { commit, version };
};
const readPictures = async (pictures: { path: string; width: number }[]) => {
  for (const { path, width } of pictures) {
    const bytes = await readFile(path).catch(() => Buffer.alloc(0));
    const isPicture = bytes.length > 32 && bytes.toString("latin1", 1, 4) === "PNG" && bytes.toString("latin1", 12, 16) === "IHDR";
    if (!isPicture || bytes.readUInt32BE(16) < width) throw new Error(`${path} is not a picture ${width} wide`);
  }
};

/** The part of a path that is certain. Anything else in it counts as the whole folder above it. */
const folderOf = (file: string) => {
  const parts = file.replaceAll("\\", "/").replace(/^(\.\/)+/, "").toLowerCase().split("/");
  const unsure = parts.findIndex((part) => part === "." || !/^[\w@+ .-]+$/.test(part));
  return parts.includes("..") ? "" : parts.slice(0, unsure === -1 ? undefined : unsure).join("/");
};
const isShared = (some: readonly string[], others: readonly string[]) => {
  const [left, right] = [some, others].map((files) => (files.length === 0 ? [""] : files.map(folderOf)));
  return left.some((a) => right.some((b) => a === b || a === "" || b === "" || a.startsWith(`${b}/`) || b.startsWith(`${a}/`)));
};
const claims = store.entry(`${SHIP}/files`, Schema.Record(Text, Schema.Struct({ repository: Text, files: Schema.Array(Text) })));
/** Takes these files for the run, or returns the run that has them. A run keeps them until its ending is over. */
const claimFiles = (run: string, repository: string, files: readonly string[]) =>
  Effect.gen(function* () {
    const over = new Set<string>();
    for (const id of Object.keys(Option.getOrElse(yield* claims.get, () => ({})))) {
      const [ending] = yield* runs({ workflow: `${SHIP}-tell`, keyPrefix: `${id}/end` });
      if (ending?.endedAt) over.add(id);
    }
    let holder = "";
    yield* claims.update((current: object) => {
      const held: Record<string, { repository: string; files: string[] }> = Option.getOrElse(current, () => ({}));
      const kept = Object.fromEntries(Object.entries(held).filter(([id]) => !over.has(id)));
      holder = Object.keys(kept).find((id) => id !== run && kept[id].repository === repository && isShared(kept[id].files, files)) ?? "";
      return holder === "" ? { ...kept, [run]: { repository, files: [...files] } } : kept;
    });
    return holder;
  });

/** A small change is reviewed with low effort, if its account names an effort at all. */
const lower = (account: Account): Account => (account.options === undefined ? account : { ...account, options: account.options.map((option) => (/effort$/i.test(option.id) ? { ...option, value: "low" } : option)) });
const configure = (thread: string, { instanceId, model, options = [] }: Account) =>
  t3("thread", "configure", thread, "--provider", instanceId, "--model", model, ...options.flatMap(({ id, value }) => ["--option", `${id}=${value}`]));
const readRun = (run: string) => t3("workflow", "show", run);
const readThread = async (thread: string) => (await t3("thread", "show", thread, "--messages", "0")).thread;
/** Moves a chat that is still where the run left it: "moved", "refused" by T3, or "late" after the time limit. Any other answer says where a person moved it. */
const moveChat = async (thread: { threadId: string }, from: Account, to: Account) =>
  (await findMove(from, thread)) || configure(thread.threadId, to).then(() => "moved", (error) => (error instanceof TimeLimit ? "late" : "refused"));
/** Looks once what became of a late move. */
const findLateMove = async ({ threadId }: { threadId: string }, from: Account, to: Account) => {
  const now = (await readThread(threadId)).providerInstanceId;
  return now === to.instanceId ? "moved" : describeMove(from, now) || "refused";
};
const isGone = ({ message }: Error) => /no longer available/.test(message);
/** A question that is not listed yet, or is only the name of a wait, closes when the run ends. */
const isQuestionClosed = async (run: string, question: string) => {
  const { run: shown, steps } = await readRun(run);
  const asked = steps.find(({ name }: { name: string }) => name === question);
  return Boolean(shown.endedAt) || (asked !== undefined && asked.status !== "running");
};

/** A turn on a spent account ends at once, so a longer one did work before the account ran out again. */
const hasWorked = async (run: string, name: string) => {
  const { startedAt, endedAt } = (await readRun(run)).steps.find((one: { name: string }) => one.name === name);
  return Date.parse(endedAt) - Date.parse(startedAt) >= WORKED_MS;
};

/**
 * Sends to the manager unless it has an open question, because T3 would take the text as its answer, or may be on a provider the owner keeps the project off.
 * Says "sent", "answered", "closed" or "over", or in our own words why the message waits, because everybody can read them in the title.
 */
const deliver = async (note: Note, before: string, text: string) => {
  if (note.question !== "" && (await isQuestionClosed(note.run, note.question))) return "closed";
  // A review takes hours, so the pull request may be merged or closed before its question goes out. Any answer but open holds it back.
  const state = note.pull === undefined ? "OPEN" : await gh("pr", "view", note.pull.url, "--json", "state").then((said) => JSON.parse(said).state, () => "");
  if (["MERGED", "CLOSED"].includes(state)) return "over";
  if (state !== "OPEN") return "GitHub did not say whether the pull request is open. Check that `gh` is signed in.";
  const manager = await readManager(note.project);
  const { folder } = (await readJson(".goblins-ship.json")).projects[note.project];
  // Nobody knows for a project T3 does not know which providers it is kept off, so nothing about the request goes out.
  const isUnknown = note.run === NOT_STARTED && (await findProject(folder)) === undefined;
  const said = isUnknown ? `A run did not start: T3 finds no project with a chat for the \`folder\` of the entry \`${note.project}\` in ~/.goblins-ship.json.` : text;
  const { drivers, keptOff } = isUnknown ? { drivers: new Map(), keptOff: [] } : await readKeptOff(folder);
  // The chat is read last, so nothing slow comes between its place and the message.
  const chat = await readThread(manager).catch((error) => {
    if (isGone(error)) return undefined;
    throw error;
  });
  if (chat === undefined) return "The manager's chat is gone. Name another one as manager in ~/.goblins-ship.json.";
  if (chat.pendingRequestCount > 0) return "The manager's chat has an open question. Answer it there.";
  const provider = findProvider(drivers, chat.providerInstanceId);
  if (keptOff.length > 0 && provider === "") return "Nothing says which provider the manager's chat is on. Move it to an account named in ~/.goblins-fallback.json.";
  // The reason stands in a title of 200 characters, so a very long name must not push it out.
  if (keptOff.includes(provider)) return `The manager's chat is on ${provider.slice(0, 40)}, which the project is kept off. Move it to another provider.`;
  return (await t3("thread", "send", manager, `${before}[${SHIP} run ${note.run}, project ${note.project}]\n${said}`)).delivery === "answered" ? "answered" : "sent";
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
/** The chats of these runs that could still start again, and the work copies they used. */
const readChats = async (...runs: Awaited<ReturnType<typeof readRun>>[]) => {
  const ids = new Set<string>();
  for (const { run, steps } of runs) {
    for (const { kind, name, threadId, attempts } of steps) {
      if (kind !== "agent" || !threadId) continue;
      ids.add(threadId);
      // T3 lists only the second chat of a step whose first one died.
      if (attempts > 1 && name.endsWith("-chat")) ids.add(`workflow:${createHash("sha256").update(`${run.runId}/${name}/0`).digest("hex")}`);
    }
  }
  const chats = { open: [] as string[], unread: [] as string[], gone: [] as string[], copies: [] as string[] };
  for (const id of ids) {
    const chat = await readThread(id).catch((error) => ({ isGone: isGone(error), isUnread: true }));
    if (chat.isUnread) (chat.isGone ? chats.gone : chats.unread).push(id);
    else if (!chat.settled && !chat.archived) chats.open.push(id);
    if (chat.worktreePath && !chats.copies.includes(chat.worktreePath)) chats.copies.push(chat.worktreePath);
  }
  return chats;
};
/** The last save with a result, because a cancel can cut one off. */
const readSaved = (steps: { name: string; result?: { value?: Saved } }[]) => steps.flatMap(({ name, result }) => (name.startsWith("saved-") ? result?.value ?? [] : [])).pop();
const nameTeam = (builder: string, reviews: { role: string; provider: string }[]) =>
  [...reviews.filter(({ role }) => role === "plan checker"), { role: "builder", provider: builder }, ...reviews.filter(({ role }) => role !== "plan checker")]
    .filter(({ provider }) => provider !== "").map(({ role, provider }) => `${role[0].toUpperCase()}${role.slice(1)}: ${provider}.`).join(" ");
/** Adds the line of a run to the private record, unless it is there already. */
const writeRecord = async (note: Note) => {
  const { run: shown, steps } = await readRun(note.run);
  if (!shown.endedAt) throw new Error("T3 has not recorded the ending yet");
  const path = join(homedir(), ".goblins-reviews.jsonl");
  const before = await readFile(path, "utf8").catch((error) => {
    if (error.code === "ENOENT") return "";
    throw error;
  });
  const isOwn = (line: string) => {
    try {
      return JSON.parse(line).run === note.run;
    } catch {
      return false;
    }
  };
  if (before.split("\n").some(isOwn)) return;
  const { size = "", builder = "", reviews = [], rounds = 0 } = readSaved(steps) ?? {};
  const change = steps.find(({ name }: { name: string }) => name === "pull-request")?.result?.value ?? "";
  const minutes = Math.round((Date.parse(shown.endedAt) - Date.parse(shown.startedAt)) / 60_000);
  const line = { run: note.run, date: shown.endedAt.slice(0, 10), change, size, builder, reviews, rounds, minutes, result: shown.result?.state ?? note.outcome };
  await appendFile(path, `${before === "" || before.endsWith("\n") ? "" : "\n"}${JSON.stringify(line)}\n`);
};
const describeWarning = (problem: string) => (isText(problem) ? `The deploy named a problem: ${problem}` : "");
const describeEnding = async (note: Note, ending: string, problem: string) => {
  const ended = await readRun(note.run);
  const { run: shown, steps } = ended;
  if (!shown.endedAt) throw new Error("T3 has not recorded the ending yet");
  const { open, unread, gone, copies } = await readChats(ended);
  const last = steps.filter(({ name }: { name: string }) => name !== "onEnd").pop()?.name ?? "the start";
  const reason = note.text || shown.result?.line || `It gave no reason. Its last step was ${last}.`;
  const url = steps.find(({ name }: { name: string }) => name === "pull-request")?.result?.value;
  const saved = readSaved(steps);
  // A run that ended before its result line says nothing about the deploy. After a usage limit a later step holds the answer.
  const deployed = steps.filter(({ name }: { name: string }) => /^deploy(-again-\d+)?$/.test(name)).pop()?.result;
  // T3 cuts a very long answer into text, and the start of the problem is still in there.
  const named = typeof deployed === "string" ? deployed.split('"problem":"').pop()!.slice(0, 1_000) : deployed?.problem;
  const warning = describeWarning(named);
  const pull = url && (await readPull(url).catch(() => ({ state: "" })));
  const how = pull?.mergeCommit ? `Merged as ${short(pull.mergeCommit.oid)}, then ${note.outcome}` : `${note.outcome[0].toUpperCase()}${note.outcome.slice(1)}`;
  const lists: [string, string[]][] = [
    ["Pictures:", shown.result?.pictures ?? []],
    [`${DROPPED}, or the merge or the end of the run came first:`, shown.result?.doubts ?? saved?.doubts ?? []],
    ["Tests the builder ran:", shown.result?.tests ?? []],
    ["Keep this work, it exists nowhere else:", (await Promise.all(copies.map(readWorkCopy))).filter(Boolean)],
    ["These chats could not be read. Check them for unsaved work and settle them:", [...unread, ...gone]],
    [`These chats are not settled yet and could start again when an account resets (${problem}):`, open],
  ];
  const parts = lists.filter(([, items]) => items.length > 0).map(([heading, items]) => `${heading}\n${lines(items)}`);
  const team = saved === undefined ? "" : nameTeam(saved.builder, saved.reviews);
  if (team !== "") parts.unshift(team);
  if (warning !== "" && note.outcome !== "completed" && !reason.includes(named)) parts.unshift(warning);
  if (pull?.state === "") parts.unshift(`GitHub could not be asked whether ${url} is merged.`);
  if (open.length + unread.length > 0) parts.push(`Settling is tried again every hour, and the files of the run stay reserved until then. To free them now: t3 workflow cancel ${ending}`);
  return [note.outcome === "completed" ? reason : `${how}: ${note.title}. ${reason}`, ...parts].join("\n\n");
};
const settleBrief = (chats: string[]) => `Settle each of these T3 chats with the tool \`t3_thread_organize\`, action "settle" and its threadId:
${lines(chats)}

Load the tool first if it is not in your list. Then call it once more without a threadId to settle this chat too. Open, answer and change nothing else.`;

const pauseOf = (turn: number) => (turn <= 15 ? "1 minute" : turn <= 100 ? "10 minutes" : "1 hour");
const tell: ReturnType<typeof workflow> = workflow(
  `${SHIP}-tell`,
  { version: 4, payload: Note },
  Effect.fn(function* (note: Note, own: { id: string }) {
    const plainTitle = `Tell the manager: ${note.title}`;
    yield* title(plainTitle);
    if (note.outcome !== "") {
      // The message is a run of its own, so a busy manager never holds up the settling or the files.
      const report = (name: string, text: string) =>
        step.try(name, { returns: Schema.Json, retry: RETRY }, start(tell, { ...note, text, outcome: "" }, { key: `${note.run}/${name}` }));
      const written = yield* code("record", () => writeRecord(note));
      const unwritten = written.outcome === "failed" ? `\n\nIts line in ~/.goblins-reviews.jsonl could not be written: ${written.reason}` : "";
      const chats = new Map<string, { threadId: string }>();
      for (let turn = 1; turn <= MAX_SETTLE_TURNS; turn++) {
        const found = yield* code(`chats-${turn}`, async () => readChats(await readRun(note.run), await readRun(own.id)));
        const { open, unread } = found.value ?? { open: [], unread: [found.reason] };
        const settings = open.length > 0 ? yield* code(`account-${turn}`, async () => ({ ...(await readSettings(note.project)), ...(await readAccounts(note.project)) }), ONCE) : {};
        const { folder, settlers = [] } = settings.value ?? {};
        let problem = settings.reason ?? "";
        for (const [index, model] of settlers.entries()) {
          const thread = chats.get(model.instanceId);
          // The try before took up to 15 minutes, so the rules may have changed.
          if ((index > 0 || thread !== undefined) && (yield* code(`account-${turn}-${index + 1}`, () => findRefusal(note.project, model, thread), ONCE)).value !== "") continue;
          const where = thread === undefined ? { project: folder, model, runtimeMode: "full-access", title: `Settle: ${note.title}` } : { thread };
          const settled = yield* agent.try(`settle-${turn}-${index + 1}${thread === undefined ? "-chat" : ""}`, { ...where, timeout: "15 minutes", brief: settleBrief(open) });
          if (settled.thread?.threadId) chats.set(model.instanceId, settled.thread);
          problem = settled.outcome === "done" ? "the settling chat left them open" : `no allowed account could do it: ${settled.reason}`;
          if (settled.outcome === "done") break;
        }
        if (turn === 1) {
          const ending = yield* code("ending", () => describeEnding(note, own.id, problem));
          yield* report("report", `${ending.value ?? `${note.outcome}: ${note.title}. ${note.text}\n\nIts chats and work copies could not be checked: ${ending.reason}`}${unwritten}`);
        }
        if (open.length + unread.length === 0) return;
        // The settling chat is settled when its turn ends, so the second look comes soon.
        yield* sleep(`settle-wait-${turn}`, turn === 1 ? "2 minutes" : "1 hour");
      }
      yield* report("give-up", `Some chats of ${note.title} could not be settled for over two weeks. Its files are free again. See t3 workflow show ${note.run}`);
      return;
    }
    if (note.question.startsWith("@pool:")) yield* sleep("queue", "2 minutes");
    const isAsked = /^(choice$|yes-|ruling-)/.test(note.question);
    // No command takes a null character.
    const text = note.text.replaceAll("\0", "\\0");
    const said = text.length <= MAX_TEXT ? text : `${text.slice(0, 10_000)}\n\n[Shortened here, because it was too long to send.]\n\n${text.slice(-5_000)}`;
    const how = `\n\nAnswer with: t3 workflow signal '{"choice":"<choice>","reason":"<why>"}' --run ${note.run} --wait ${note.question}`;
    let shown = "";
    /** Says in the title why the message still waits, or takes that back. */
    const show = function* (why: string) {
      if (why === shown) return;
      shown = why;
      const describeWait = (name: string) => `Not delivered yet: ${name}. ${why}`;
      const room = MAX_TITLE - describeWait("").length;
      yield* title(why === "" ? plainTitle : describeWait(note.title.length > room ? `${note.title.slice(0, room - 1)}…` : note.title));
    };
    let before = "";
    let isOver = false;
    for (let turn = 1; !isOver; turn++) {
      if (turn > 500 && note.pull === undefined) {
        yield* show("");
        return yield* stop(`The manager could not be reached for over two weeks. ${note.text}`);
      }
      const sent = yield* code(`send-${turn}`, () => deliver(note, before, `${said}${isAsked ? how : ""}`), ONCE);
      isOver = sent.value === "over";
      if (isOver || sent.value === "sent" || sent.value === "closed") break;
      if (sent.value === "answered") {
        yield* show("");
        before = "The message before this one was automatic, not the owner's answer. If it closed your question, ask it again.\n\n";
        continue;
      }
      // Once T3 took the message, only its correction waits.
      if (turn >= QUIET_TRIES && before === "") yield* show(sent.value ?? `The last try failed. \`t3 workflow show ${own.id}\` says why.`);
      if (note.pull === undefined) yield* sleep(`send-wait-${turn}`, pauseOf(turn));
      else isOver = Option.isSome(yield* pullRequests.wait(`send-wait-${turn}`, note.pull, { until: "closed", timeout: pauseOf(turn) }));
    }
    // At once, because a run can watch its pull request for hours after the message went out.
    yield* show("");
    if (note.pull === undefined) return;
    for (let turn = 1; !isOver; turn++) {
      if ((yield* code(`answered-${turn}`, () => isQuestionClosed(note.run, note.question))).value === true) return;
      isOver = Option.isSome(yield* pullRequests.wait(`closed-${turn}`, note.pull, { until: "closed", timeout: "6 hours" }));
    }
    // A withdrawal before the question is open does nothing, so it is repeated until the question is closed.
    for (let turn = 1; ; turn++) {
      yield* step.try(`withdraw-${turn}`, { returns: Schema.Json, retry: RETRY }, withdraw({ run: note.run, name: note.question, reason: "The pull request was merged or closed elsewhere." }));
      if ((yield* code(`withdrawn-${turn}`, () => isQuestionClosed(note.run, note.question))).value === true) return;
      yield* sleep(`withdraw-wait-${turn}`, pauseOf(turn));
    }
  }),
);

const CACHE_RULE = `delete the folders .pytest_cache, .ruff_cache and .mypy_cache that your own tools made in your own work copy during this task. One that was there before, or where you are not sure, stays: name it in your result.`;
const CHECK_RULES = `Change nothing, push nothing and comment nowhere, with one exception: before you return your result, ${CACHE_RULE}
Never print a key, password or customer detail.`;
const WORK_RULES = `Rules:
- Work only in your own work copy. Read the repository's own instructions first. They win where they are stricter.
- Never print, read or commit a key, password or customer detail. A missing setting is a reason you return, not something to work around.
- Everything you push can become public: no private names, paths or accounts.
- Commit subjects are "type(scope): subject" with no AI author or attribution. Never force-push, open a pull request, merge or deploy.
- Run long checks in the foreground in parts of 10 minutes or less. Return your result only when nothing you started still runs.
- Before you return it, ${CACHE_RULE}`;

const openRule = (run: string) => `First, and again whenever this chat goes on, run \`workflow show ${run} --json\` with the program whose path is in the environment variable T3CODE_CLI_PATH. Go on only while \`run.endedAt\` there is null. Otherwise this work is over: end your turn and do nothing else.\n\n`;

const pushRule = (branch: string) => `Commit after each finished part and push it at once with \`git push origin HEAD:refs/heads/${branch}\`.`;

const describeAsk = (job: { title: string; brief: string; files: readonly string[] }) => `What was asked:
${job.title}
${job.brief}

Files it may change:
${job.files.length === 0 ? "- any" : lines(job.files)}`;

const planBrief = (job: typeof Job.Type) => `Check this request before the build. Read the code it touches and look for what it misses.

${describeAsk(job)}

${CHECK_RULES}
Return cases (concrete cases the request misses or gets wrong, one line each) and choices (only what nobody but the owner can decide, each as a question with its options). Leave a list empty when there is nothing.`;

const buildBrief = (job: typeof Job.Type, branch: string, cases: string[]) => `${job.title}

${job.brief}
${cases.length === 0 ? "" : `\nA check of this request found these cases. Cover each one that fits the request, and say in tests why another one does not:\n${lines(cases)}\n`}
Files you may change:
${job.files.length === 0 ? "- any" : lines(job.files)}
Another file you need goes into your summary instead.
${job.branch === undefined ? "" : "\nThis branch already holds earlier work. Read it first, keep what still fits and change only what the task above asks now.\n"}
Write the failing test first and never weaken a test. ${pushRule(branch)}

${WORK_RULES}

The title above and your summary become public with the pull request, so they hold no names, paths or open security points.
Return summary (two plain sentences on what changed), tests (the commands you ran and their results, for the project's manager only), isScreen (whether a person sees the change on a screen) and blocked (empty, or why the task cannot be finished, for example that you could not reproduce it).`;

const isProven = ({ failingCase }: Blocker) => failingCase.trim() !== "";
const describe = ({ file, problem, failingCase }: Blocker) => `${file ? `${file}: ` : ""}${problem}${failingCase.trim() ? ` Failing case: ${failingCase}` : ""}`;

const list = (points: Point[]) => lines(points.map((one) => `${one.number} (${one.role}): ${describe(one)}`));
const describeRejected = (points: Point[]) => points.flatMap(({ number, rejection }) => (rejection === undefined ? [] : `${number}: ${rejection}`));

const fixBrief = (blockers: Point[], ruling: string, branch: string) => `Fix these points and nothing else:
${list(blockers)}
${ruling}
Add a test for each that fails without the fix. ${pushRule(branch)} If a point is wrong, leave the code as it is and return its number and the reason in rejected, one entry per point.

${WORK_RULES}

Return summary, isScreen (whether a person sees the fix on a screen) and rejected (an empty list when you fixed everything).`;

const SCREEN_RULES = `open the rendered page ${PHONE_WIDTH} and ${DESKTOP_WIDTH} pixels wide, the whole page, with real data lengths and in its empty and failure states, and review it with the skill \`turtleneck\` for the task, then \`turtleneck-ui\` for spacing. If one is missing, say so in later and do the same walk by hand. A Blocker or Major goes into blocking, with what a person does and sees as its failingCase, and a Minor into later. A change that removes something the screen showed before, which was not asked for, also goes into blocking.`;
const duties: Record<string, (base: string) => string> = {
  reviewer: (base) => `Read the whole difference to ${base} and run the checks that matter. Do not walk through a changed screen, because another chat does that. Say in isScreen whether a person sees the change on a screen.`,
  breaker: (base) => `Read the whole difference to ${base} and try to break it with attacks, failed calls, retries, two at once, and empty and huge input. Use only this work copy and made-up data, never a live system or a real account.`,
  "screen reviewer": (base) => `Look at every screen that the difference to ${base} adds or alters: ${SCREEN_RULES}`,
};
const describeChecks = ({ checks }: Pull) => (checks === "none" ? "No GitHub check ran on this commit, so run the tests yourself." : "The GitHub checks passed on this commit.");
const reviewBrief = (role: string, job: typeof Job.Type, url: string, pull: Pull, base: string, known: string) => `You are the ${role} of ${url} at commit ${pull.headRefOid}. You did not build it. Fetch that commit and check it out detached in this work copy.
${duties[role](base)}
${describeChecks(pull)}

${describeAsk(job)}
${known}
${FINDING_RULES}
${role === "reviewer" ? REVIEW_RESULT : `Return ${FINDING_RESULT}.`}`;

const FINDING_RESULT = `commit (the full commit you checked, from \`git rev-parse HEAD\`), blocking (new findings only: file, empty when a part is missing, problem and failingCase) and later`;
const REVIEW_RESULT = `Return answers (one for each numbered point above, or an empty list without any), isScreen (whether a person sees the change on a screen), ${FINDING_RESULT}.`;
const FINDING_RULES = `A finding goes into blocking only when you can give its failing case: the exact input or steps and the wrong result, such as a broken function, lost or exposed data, or a missing part of what was asked. A security doubt goes into blocking too, with an empty failingCase if you have none, and the project's manager decides on it before the merge. Anything else, matters of taste included, goes into later as one line each.
${CHECK_RULES}`;

const answerRule = (known: Point[]) => {
  const rejected = describeRejected(known);
  const [before, now] = [known.filter(({ isEarlier }) => isEarlier), known.filter(({ isEarlier }) => !isEarlier)];
  return `Earlier points, by number:
${now.length === 0 ? "- none" : list(now)}
${rejected.length === 0 ? "" : `\nThe builder rejected some of them. Call a point wrong when the builder is right:\n${lines(rejected)}\n`}${before.length === 0 ? "" : `\nThe manager accepted these for the earlier commit. Say for each one again whether it still applies now:\n${list(before)}\n`}
Return in answers one entry for each number, with the verdict solved, open or wrong and the reason. A number you do not mention stays open.`;
};

const recheckBrief = (job: { brief: string }, from: string, pull: Pull, known: Point[]) => `Check commit ${pull.headRefOid} now. Fetch it and check it out detached.
${describeChecks(pull)}

Look only at two things: whether the earlier points are solved, and whether the lines changed in \`git diff ${from}...${pull.headRefOid}\` broke something. This is not a new full review, and only the changed parts of the screen are looked at again.

${answerRule(known)}

What was asked, as it stands now:
${job.brief}

If the changed lines alter a screen, also ${SCREEN_RULES}
${FINDING_RULES}
${REVIEW_RESULT}`;

const proofBrief = (url: string, commit: string, cases: Point[]) => `Repeat the steps of these points on commit ${commit} of ${url}. You neither built the change nor found them. Fetch that commit and check it out detached in this work copy.

${list(cases)}

Do exactly what each failing case says and look at what really happens. Use only this work copy and made-up data. Judge nothing else.
${CHECK_RULES}
Return commit (the full commit you checked, from \`git rev-parse HEAD\`) and results (for each number: isRepeated, true only when you saw the wrong result yourself, and seen, one sentence on what happened).`;

const deployBrief = (instructions: string, commit: string) => `Deploy commit ${commit}. Carry out exactly these instructions and nothing more:

${instructions}

If a step fails, stop there and say so. Never print a key or password. Return isDone, version (the version you published, or empty) and problem (empty when all went well).`;

const lookBrief = (address: string, job: { title: string; brief: string }, phone: string, desktop: string) => `Check on the real public site that this change is live. Change nothing there and send no form.

${job.title}
${job.brief}

Open the page under ${address} where the change shows, in a real browser. Save one PNG at ${PHONE_WIDTH} pixels wide as ${phone} and one at ${DESKTOP_WIDTH} pixels wide as ${desktop}. Then look at both pictures.
Return isLive (true only when you saw the change itself in both), address (the page you opened) and seen (one sentence on what you saw).`;

/** Tells the manager, if the broken settings still name one, and returns the problem. */
const findStartProblem = ({ project, title: name, size = "normal" }: typeof Job.Type) =>
  readSettings(project).then(() => readAccounts(project)).then(() => {
    if (!SIZES.some((known) => known === size)) throw new Error('size is "small", "normal" or "risky"');
    return "";
  }).catch(async ({ message }: Error) => {
    const note: Note = { project, run: NOT_STARTED, title: name, text: `It did not start: ${name}. ${message}`, question: "", outcome: "" };
    await readManager(project).then(() => t3("workflow", "start", tell.name, "--key", `refused/${randomUUID()}`, "--input", JSON.stringify(note))).catch(() => undefined);
    return message;
  });
/** T3 encodes the input when a run starts and only decodes it later, so this refuses a start and never a running run. */
const StartedJob = Schema.middlewareEncoding((encoding: Iterable<unknown>) =>
  Effect.gen(function* () {
    const job = yield* encoding;
    const problem = yield* Effect.promise(() => findStartProblem(job.value));
    if (problem !== "") yield* Effect.mapError(Schema.decodeUnknownEffect(Schema.String.check(Schema.makeFilter(() => problem)))(""), ({ issue }: { issue: unknown }) => issue);
    return job;
  }),
)(Job);

const choice = (value: string, description: string) => ({ value, description });
const isAt = (address: string, site: string) => URL.canParse(address) && new URL(address).origin === new URL(site).origin;
/** A public site may show a short commit. Someone who checks one names all of it. */
const isSameCommit = (said: string, commit: string) => said.length >= 7 && commit.startsWith(said.toLowerCase());

workflow(
  SHIP,
  {
    version: 7,
    payload: StartedJob,
    onEnd: (job: typeof Job.Type, { id, outcome, reason }: { id: string; outcome: string; reason?: string }) =>
      start(tell, { project: job.project, run: id, title: job.title, text: reason ?? "", question: "", outcome }, { key: `${id}/end` }),
  },
  Effect.fn(function* (given: typeof Job.Type, run: { id: string }) {
    let job = given;
    yield* title(`${job.project}: ${job.title}`);
    const must = function* (name: string, work: () => Promise<unknown>, retry?: object) {
      const made = yield* code(name, work, retry);
      if (made.outcome === "failed") return yield* stop(`${name} failed: ${made.reason}`);
      return made.value;
    };
    // The builder's account is chosen here. The reviewer's is chosen again when the review opens, and until then the builder stays off its provider.
    const settings: Settings = yield* must("settings", async () => ({ ...(await readSettings(job.project)), ...(await readAccounts(job.project, true)) }), ONCE);
    yield* subject({ threadId: settings.manager });
    const { repository, base, live } = settings;
    const toPublic = (text: string) => (PRIVATE_PATH.test(text) ? "" : text);
    const publicTitle = toPublic(job.title) || "Update";
    const words = publicTitle.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40).replace(/^-|-$/g, "");
    const branch = job.branch ?? `work/${words}-${run.id.slice(0, 6)}`;
    if (!/^\w[\w./-]*$/.test(branch) || branch === base) return yield* stop(`${branch} is not a branch this run may build on.`);

    const inform = (name: string, text: string, question = "", more: { pull?: { project: string; url: string } } = {}) => {
      const note = { project: job.project, run: run.id, title: job.title, text, question, outcome: "", ...more };
      return step.try(`tell-${name}`, { returns: Schema.Json, retry: RETRY }, start(tell, note, { key: `${run.id}/${name}` }));
    };
    const places = new Map<string, number>();
    /** Waits for the only place in a queue. A helper run reports a wait that lasts. */
    const inTurn = function* (pool: string, body: Iterable<unknown>) {
      const count = (places.get(pool) ?? 0) + 1;
      places.set(pool, count);
      const place = `@pool:${pool}${count === 1 ? "" : `#${count}`}`;
      yield* inform(place.slice(1), `Waiting for its turn: ${job.title}. Another run is at the same step in ${repository}. This run goes on by itself.`, place);
      return yield* within(pool, { limit: 1 }, body);
    };

    /** Looks whether a chat may go on. Without a clear yes the run ends, also where it would outlast another failure. */
    const recheck = function* (name: string, find: () => Promise<string>) {
      const { value, reason = value } = yield* code(`${name}-account`, find);
      return value === "" ? undefined : { outcome: "failed", reason, isRefused: true };
    };
    /** One request in a chat. It outlasts a spent account and never starts the work a second time. */
    const talk = function* (chat: Chat, name: string, brief: string, returns?: object) {
      if (chat.problem !== undefined) return chat.problem;
      let words = brief;
      let waits = 0;
      let told = "";
      for (let turn = 1; ; turn++) {
        const now = turn === 1 ? name : `${name}-again-${turn}`;
        const refused = yield* recheck(now, () => findRefusal(job.project, chat.account, chat.thread));
        if (refused !== undefined) return refused;
        const reply = yield* agent.try(now, {
          ...(chat.thread === undefined ? { ...chat.fresh, model: chat.isLow ? lower(chat.account) : chat.account } : { thread: chat.thread }),
          ...(returns === undefined ? {} : { returns, quiet: "20 minutes" }),
          timeout: "4 hours",
          brief: returns === undefined ? words : `${openRule(run.id)}${words}`,
        });
        if (reply.thread?.threadId) chat.thread = reply.thread;
        // T3 tries a turn that broke off again, and then on the account a person moved the chat to.
        const away = yield* recheck(`${now}-done`, () => findMove(chat.account, chat.thread));
        if (away !== undefined) return { ...away, value: reply.value, reason: reply.outcome === "done" ? away.reason : `${reply.reason}. Also, ${away.reason}` };
        if (reply.outcome === "done" || !OUT_OF_USAGE.test(reply.reason) || UNPAID.test(reply.reason)) return reply;
        words = `The account ran out of usage and work can go on now. Continue where you left off and do nothing twice. If the task is already finished, only return its result.\n\nThe task, for reference:\n${brief}`;
        let stuck = "";
        if (job.urgent && chat.thread !== undefined) {
          const allowed = yield* code(`${now}-accounts`, () => readAccounts(job.project), ONCE);
          if (allowed.outcome === "failed") stuck = ` It takes no other account: ${allowed.reason}.`;
          let isMoved = false;
          for (const next of allowed.value?.accounts ?? []) {
            const driver = allowed.value.drivers[next.instanceId];
            if (isMoved || chat.tried.includes(next.instanceId)) continue;
            if (chat.worked.other !== undefined && !chat.worked.other.every((theirs) => isApart(theirs, driver))) continue;
            chat.tried.push(next.instanceId);
            let { value, reason = value } = yield* code(`${name}-move-${turn}-${next.instanceId}`, () => moveChat(chat.thread!, chat.account, chat.isLow ? lower(next) : next));
            if (value === "late") ({ value, reason = value } = yield* code(`${name}-late-${turn}-${next.instanceId}`, () => findLateMove(chat.thread!, chat.account, next)));
            if (value === "refused") continue;
            if (value !== "moved") return { outcome: "failed", reason, isRefused: true };
            isMoved = true;
            chat.account = next;
            chat.worked.own.push(driver);
          }
          if (isMoved) continue;
        }
        if (++waits > MAX_USAGE_WAITS) return reply;
        if (waits === 1 || (stuck !== "" && stuck !== told) || (yield* code(`${now}-worked`, () => hasWorked(run.id, now), ONCE)).value === true) {
          yield* inform(`${now}-usage`, `Waiting for usage: ${job.title}. The account ${chat.account.instanceId} has none left.${stuck} This run goes on by itself after the reset, so start nothing in its place.`, "usage");
        }
        told = stuck;
        yield* sleep(`${name}-usage-${turn}`, waits <= 6 ? "1 hour" : "3 hours");
        chat.tried = [chat.account.instanceId];
      }
    };
    // T3 starts a second chat when the first turn of a new one dies. Real work therefore begins
    // only in a chat that already answered, so its retry and T3's own resume stay in that chat.
    const open = function* (name: string, account: Account, from: string, worked: Worked = { own: [] }, isLow = false) {
      const fresh = { project: settings.folder, workspace: { type: "worktree", baseRef: `origin/${from}`, startFromOrigin: true }, runtimeMode: "full-access", title: `${job.title}: ${name}` };
      const chat: Chat = { account, tried: [account.instanceId], fresh, worked, isLow };
      const ready = yield* talk(chat, `${name}-chat`, "Reply with the word ready and do nothing else. Your task comes in the next message.");
      if (ready.outcome === "failed") chat.problem = { outcome: "failed", reason: `The ${name} chat could not start: ${ready.reason}`, isRefused: ready.isRefused };
      return chat;
    };
    const request = function* (chat: Chat, name: string, brief: string, returns: object) {
      const reply = yield* talk(chat, name, brief, returns);
      if (reply.outcome === "failed") return yield* stop(`${name} ended early: ${reply.reason}\nAnything it pushed is on ${branch}.`);
      return reply.value;
    };

    for (let turn = 1; ; turn++) {
      const holder = yield* step.try(`files-${turn}`, { returns: Schema.Json, retry: RETRY }, claimFiles(run.id, repository, job.files));
      if (holder.outcome === "failed") return yield* stop(`The files could not be reserved: ${holder.reason}`);
      if (holder.value === "") break;
      if (turn === 1) yield* inform("files", `Waiting: ${job.title}. Run ${holder.value} works on the same files. This run starts by itself when that one ends.`);
      yield* sleep(`files-wait-${turn}`, "5 minutes");
    }

    const points: Point[] = [];
    let count = 0;
    const number = (role: string, found: Blocker): Point => ({ ...found, role, number: ++count, state: "open" });
    const problemOf = (problem: string) => number("run", { file: "", problem, failingCase: "" });
    const openPoints = () => points.filter(({ state }) => state === "open");
    /** The builder and the roles that gave a result, with the cases a plan checker named. One that could not work never gets here, so nothing counts it as a review. */
    const team: { role: string; chat: Chat; cases?: number }[] = [];
    let [doubts, fixes]: [string[], number] = [[], 0];
    const providerOf = (chat?: Chat) => (chat === undefined ? "" : chat.worked.own.at(-1) ?? "unknown provider");
    const countReviews = () =>
      team.filter(({ role }) => role !== "builder").map(({ role, chat, cases: found = 0 }) => {
        const own = points.filter((one) => one.role === role);
        const countOf = (outcome: string) => own.filter((one) => one.outcome === outcome).length;
        return { role, provider: providerOf(chat), found: found + own.length, proven: countOf("proven"), rejected: countOf("rejected") };
      });
    const save = (name: string) =>
      code(`saved-${name}`, async (): Promise<Saved> => ({ doubts: shorten([...new Set(doubts)]), size: isRisky ? "risky" : String(job.size ?? "normal"), builder: providerOf(team.find(({ role }) => role === "builder")?.chat), reviews: countReviews(), rounds: fixes }), ONCE);
    const hasAnswered = (role: string) => team.some((one) => one.role === role);
    const stopUnreviewed = (role: string, problem: string) =>
      stop(`Not reviewed: the ${role} ${problem}.${openPoints().length === 0 ? "" : `\nFound so far:\n${list(openPoints())}`}`);

    // Roles that start on different providers stay apart: neither moves to one the other has worked on in this run.
    const stayApart = (own: string[], other: string[]): Worked => ({ own, other: own.every((ours) => other.every((theirs) => isApart(ours, theirs))) ? other : undefined });
    const [builds, reviews] = [settings.builder, settings.reviewer].map(({ instanceId }) => [settings.drivers[instanceId]]);
    let isRisky = job.size === "risky";
    yield* save("start");
    const cases: string[] = [];
    if (isRisky) {
      const choices: string[] = [];
      for (const [name, account, worked] of [["plan-1", settings.reviewer, stayApart([...reviews], builds)], ["plan-2", settings.builder, stayApart([...builds], reviews)]] as const) {
        const chat: Chat = yield* open(name, account, job.branch ?? base, worked);
        const reply = yield* talk(chat, name, planBrief(job), Plan);
        if (reply.outcome === "failed") return yield* stopUnreviewed("plan checker", `could not work: ${reply.reason}`);
        cases.push(...reply.value.cases);
        choices.push(...reply.value.choices);
        team.push({ role: "plan checker", chat, cases: reply.value.cases.length + reply.value.choices.length });
        yield* save(name);
      }
      if (choices.length > 0) {
        yield* inform("choice", `Needs a decision: ${job.title}. The request leaves this open, and nothing is built before it is decided:\n${lines(choices)}\n\nChoices: Go on (with the answer to each as the reason) or Stop.`, "choice");
        const answer = yield* ask("choice", {
          title: `Open choices: ${job.title}`,
          choices: [{ ...choice("Go on", "Build with this answer."), requireReason: true }, choice("Stop", "End this run before any code.")],
          data: { choices },
        });
        if (Option.isNone(answer) || answer.value.choice === "Stop") return yield* stop(`Stopped before the build at these open choices:\n${lines(choices)}`);
        job = { ...job, brief: `${job.brief}\n\nThe request left this open:\n${lines(choices)}\nDecided before the build, and this wins: ${answer.value.reason}` };
      }
    }

    const builder: Chat = yield* open("build", settings.builder, job.branch ?? base, stayApart(builds, reviews));
    team.push({ role: "builder", chat: builder });
    yield* save("build");
    let built = yield* request(builder, "build", buildBrief(job, branch, cases), Built);
    let hasWork = yield* must("pushed", () => hasCommits(repository, base, branch));
    if (!hasWork && built.blocked === "") {
      built = yield* request(builder, "build-nudge", `Nothing is on the branch yet. ${pushRule(branch)} If there is nothing to push, say why in blocked. Return the same result as before.`, Built);
      hasWork = yield* must("pushed-again", () => hasCommits(repository, base, branch));
    }
    if (built.blocked !== "") return yield* stop(`The builder could not finish: ${built.blocked}${hasWork ? ` Its work is on ${branch}.` : ""}`);
    if (!hasWork) return yield* stop(`The builder pushed nothing and gave no reason. It said: ${built.summary}`);
    const url: string = yield* must("pull-request", () => openPullRequest(settings, branch, publicTitle, toPublic(built.summary)));

    const checkers = new Map<string, Chat>();
    let rejected: readonly Rejection[] = [];
    let [unchanged, fixedFrom, reviewed, approved, merged] = ["", "", "", "", ""];
    let [rounds, lateChecks] = [0, 0];
    let addressBefore: LiveBuild | undefined;
    let confirmed: Pull;
    let warning = "";
    let [isMergedByRun, isChanged, isScreen] = [false, false, built.isScreen];
    const finish = (state: string, detail: string, pictures: string[] = []) => ({
      state,
      line: `${state}: ${job.title}. ${detail}${warning && ` ${warning}`} ${url}${merged === "" ? "" : ` merged as ${short(merged)}`}.`,
      pictures,
      doubts: [...new Set(doubts)],
      tests: [built.tests],
    });

    const isForManager = (one: Point) => !isProven(one) || one.isEarlier === true || one.isDisputed === true;
    const isNeeded = (role: string) => role === "reviewer" || (role === "breaker" ? isRisky : isScreen);
    /** Closes what the reviewer calls solved or wrong. A number without a clear answer stays open, and another role's point is never closed against its finder or the builder. */
    const takeAnswers = (answers: readonly Answer[]) => {
      for (const one of openPoints().filter(({ isDisputed }) => !isDisputed)) {
        const said = answers.filter((answer) => answer.number === one.number);
        one.answer = said.map(({ verdict, reason }) => `${one.number}: ${verdict}. ${reason}`).join(" ");
        if (said.length === 0 || said.some(({ verdict }) => verdict === "open")) continue;
        const isDoubtful = one.rejection !== undefined || (!one.isEarlier && said.some(({ verdict }) => verdict === "wrong"));
        if (isDoubtful && one.role !== "reviewer") {
          one.isDisputed = true;
          continue;
        }
        one.state = "closed";
        if (isDoubtful) one.outcome ??= "rejected";
        else if (one.isSent) one.outcome = "proven";
      }
    };
    /** Opens the chat of a role when its work begins. */
    const bring = function* (role: string, step: string) {
      if (role !== "reviewer") {
        const { account, worked } = role === "screen reviewer" ? checkers.get("reviewer")! : builder;
        return yield* open(step, account, branch, { own: worked.own.slice(-1), other: worked.other });
      }
      const now: Settings = yield* must("reviewer", () => readAccounts(job.project, true, builds));
      const checks = [now.drivers[now.reviewer.instanceId]];
      builder.worked = stayApart(builds, checks);
      return yield* open(step, now.reviewer, branch, stayApart(checks, builds), job.size === "small" && !isRisky);
    };
    /** What one role says about a commit. It counts only for exactly that commit. */
    const examine = function* (chat: Chat, name: string, brief: string, returns: object, commit: string) {
      const isChecked = (said: string) => said.toLowerCase() === commit;
      let reply = yield* talk(chat, name, brief, returns);
      if (reply.outcome === "done" && !isChecked(reply.value.commit)) {
        reply = yield* talk(chat, `${name}-commit`, `Your result names the commit "${reply.value.commit}", but the commit to check is ${commit}. Check that one and return your result for it, with all 40 characters of its commit.`, returns);
      }
      if (reply.outcome === "failed") return { problem: `could not work: ${reply.reason}`, isRefused: reply.isRefused };
      return isChecked(reply.value.commit) ? { value: reply.value, problem: "" } : { problem: `did not check ${short(commit)}, the newest commit of ${url}` };
    };
    turns: for (let turn = 1; ; turn++) {
      const checked = yield* pullRequests.wait(`checks-${turn}`, { project: settings.folder, url }, { until: "checks", timeout: "3 hours" });
      const pull: Pull = yield* must(`head-${turn}`, () => readPull(url));
      const commit = pull.headRefOid;
      if (pull.state === "MERGED") {
        confirmed = pull;
        break;
      }
      if (pull.state === "CLOSED") return yield* stop(`${url} was closed without a merge.`);
      if (Option.isNone(checked) || lateChecks++ > MAX_LATE_CHECKS) return yield* stop(`The GitHub checks did not finish within 3 hours on ${url}.`);
      if (pull.checks === "pending") {
        yield* sleep(`checks-late-${turn}`, "2 minutes");
        continue;
      }
      if (commit === fixedFrom && rejected.length === 0) return yield* stop(unchanged);
      // Nobody can accept a conflict or a failed check away, and neither says anything about the review.
      const unclear =
        pull.mergeable === "CONFLICTING" ? `The branch conflicts with ${base}. Merge ${base} into the branch and solve the conflicts.`
        : pull.checks === "failing" ? `The GitHub checks fail on ${short(commit)}. Read them with \`gh pr checks ${url}\`.` : "";
      const isMissing = CHECKS.some(([role]) => isNeeded(role) && !hasAnswered(role));
      if (unclear === "" && (reviewed !== commit || isChanged || isMissing || openPoints().length > 0)) {
        // A size goes up, never down.
        if (pull.additions + pull.deletions > MAX_LINES) isRisky = true;
        const reviewer = checkers.get("reviewer");
        if (reviewer?.isLow && isRisky) {
          reviewer.isLow = false;
          const refused = yield* recheck(`effort-${turn}`, () => findRefusal(job.project, reviewer.account, reviewer.thread));
          const raise = async () => (await findMove(reviewer.account, reviewer.thread)) || (await configure(reviewer.thread!.threadId, reviewer.account), "");
          const { value, reason = value } = refused ?? (yield* code(`effort-${turn}`, raise));
          if (reason !== "") return yield* stopUnreviewed("reviewer", `could not work: ${reason}`);
        }
        if (reviewed !== commit) {
          for (const one of points.filter(({ state }) => state === "accepted")) Object.assign(one, { state: "open", isEarlier: true });
        }
        // The first review and one after a changed ask look at everything. Later the reviewer rechecks the points of all.
        const isFull = reviewed === "" || isChanged;
        for (const [role, step] of CHECKS) {
          if (!isNeeded(role) || (role !== "reviewer" && !isFull && hasAnswered(role))) continue;
          const chat: Chat = checkers.get(role) ?? (yield* bring(role, step));
          checkers.set(role, chat);
          const isReviewer = role === "reviewer";
          const known = isReviewer ? openPoints() : [];
          const brief = isReviewer && !isFull ? recheckBrief(job, reviewed, pull, known) : reviewBrief(role, job, url, pull, base, known.length === 0 ? "" : answerRule(known));
          const { value: found, problem } = yield* examine(chat, `${step}-${turn}`, brief, isReviewer ? Review : Check, commit);
          if (problem !== "") return yield* stopUnreviewed(role, problem);
          if (!hasAnswered(role)) team.push({ role, chat });
          if (isReviewer) takeAnswers(found.answers);
          if (isReviewer && found.isScreen) isScreen = true;
          points.push(...found.blocking.map((one: Blocker) => number(role, one)));
          doubts.push(...openPoints().filter((one) => !isProven(one)).map(describe));
          yield* save(`${step}-${turn}`);
          if (found.later.length > 0) yield* inform(`points-${step}-${turn}`, `The ${role} of ${job.title} also said this about ${url}. It stops nothing:\n${lines(found.later)}`);
        }
        [reviewed, isChanged] = [commit, false];
      }

      // The builder fixes what has a failing case. What it rejects, and each point without one, the manager decides.
      const isUnchanged = commit === fixedFrom;
      const undecided = unclear === "" ? openPoints() : [];
      const decisions = undecided.filter(isForManager).map((one) => [one]);
      const forBuilder = unclear === "" ? undecided.filter((one) => !isForManager(one)) : [problemOf(unclear)];
      const refused = forBuilder.filter(({ rejection }) => isUnchanged || rejection !== undefined);
      const blockers = forBuilder.filter((one) => !refused.includes(one));
      let ruling = "";
      const overruled = undecided.filter(({ isDisputed }) => isDisputed);
      const contested = refused.length > 0 ? [refused, ...decisions] : blockers.length === 0 || overruled.length > 0 ? decisions : [];
      const disputes = [...refused, ...decisions.flat().filter(({ isDisputed, rejection }) => isDisputed || rejection !== undefined)].filter(isProven);
      if (disputes.length > 0) {
        const chat: Chat = checkers.get("proof checker") ?? (yield* open("proof", builder.account, branch, { own: builder.worked.own.slice(-1), other: builder.worked.other }));
        checkers.set("proof checker", chat);
        const { value, problem, isRefused } = yield* examine(chat, `proof-${turn}`, proofBrief(url, commit, disputes), Proof, commit);
        if (isRefused) return yield* stopUnreviewed("proof checker", problem);
        for (const one of disputes) {
          const result = value?.results.find((said: { number: number }) => said.number === one.number);
          if (result?.isRepeated) one.outcome = "proven";
          one.proof = `${one.number}: ${result === undefined ? `Nobody repeated it. The proof checker ${problem || "gave no result"}.` : `A fresh chat ${result.isRepeated ? "repeated it" : "could not repeat it"}: ${result.seen}`}`;
        }
        if (value !== undefined && !hasAnswered("proof checker")) team.push({ role: "proof checker", chat });
        yield* save(`proof-${turn}`);
      }
      for (const [index, disputed] of contested.entries()) {
        const question = `ruling-${turn}${index === 0 ? "" : `-${index + 1}`}`;
        const why =
          disputed[0].isDisputed ? `The reviewer does not share a point of the ${disputed[0].role}`
          : disputed[0].isEarlier ? "The code changed since this point was accepted"
          : disputed.every(isProven) || unclear !== "" ? "Builder and reviewer disagree" : "The reviewer has a point without a failing case";
        doubts = doubts.filter((said) => !disputed.map(describe).includes(said));
        yield* save(question);
        // Without a new commit every word of the last fix counts too, also one with a number nobody gave.
        const lastWords = isUnchanged ? rejected.map(({ number: rejectedNumber, reason }) => `${rejectedNumber}: ${reason}`) : [];
        const sides: [string, string[]][] = [
          ["The builder says:", [...new Set([...describeRejected(disputed), ...lastWords])]],
          ["The reviewer says:", disputed.flatMap(({ answer }) => answer || [])],
          ["The steps were tried again:", disputed.flatMap(({ proof }) => proof ?? [])],
        ];
        const details = `Open points:\n${list(disputed)}${sides.filter(([, items]) => items.length > 0).map(([heading, items]) => `\n\n${heading}\n${lines(items)}`).join("")}`;
        yield* inform(question, `Needs a decision: ${job.title}. ${why} on ${url}. Nothing merges before it.\n\n${details}\n\nChoices: Fix, Accept or Stop.`, question, { pull: { project: settings.folder, url } });
        const answer = yield* ask(question, {
          title: `${why}: ${job.title}`,
          choices: [choice("Fix", "This stands. The builder fixes it."), choice("Accept", "The code is right as it is. A conflict or a failed check must still clear."), choice("Stop", "End this run and keep its branch.")],
          data: { points: details },
          links: [{ label: "Pull request", url }],
        });
        if (Option.isNone(answer)) continue turns;
        if (answer.value.choice === "Stop") return yield* stop(`Stopped at the open points. The work is on ${branch}.\n${details}`);
        if (answer.value.choice === "Accept") {
          fixedFrom = "";
          if (unclear !== "") continue turns;
          for (const one of disputed) Object.assign(one, { state: "accepted", isDisputed: false, isSent: false, rejection: undefined, outcome: one.outcome ?? "rejected" });
          yield* save(`${question}-accepted`);
        } else {
          for (const one of disputed) one.isDisputed = false;
          blockers.push(...disputed);
          ruling += `\nThe manager decided that this stands:\n${list(disputed)}\n${answer.value.reason ?? ""}\n`;
        }
      }

      if (blockers.length === 0) {
        const { mayMerge } = yield* must(`permission-${turn}`, () => readSettings(job.project));
        if ((!mayMerge || pull.checks === "none") && approved !== commit) {
          const question = `yes-${turn}-${short(commit)}`;
          const checks = pull.checks === "none" ? "There are no GitHub checks that ran." : `GitHub checks: ${pull.checks}.`;
          const accepted = points.filter(({ state }) => state === "accepted");
          const verdict = accepted.length === 0 ? "The review passed." : `The review did not pass on its own. The manager overruled the reviewer on:\n${list(accepted)}`;
          const review = `${doubts.length === 0 ? verdict : `${verdict}\n${DROPPED}:\n${lines([...new Set(doubts)])}`}\n${nameTeam(providerOf(builder), countReviews())}${builder.worked.own.includes(checkers.get("reviewer")!.worked.own.at(-1)!) ? " Builder and reviewer are on the same provider." : ""}`;
          const words = `Needs the owner's yes: merge ${job.title}?\n${url} at ${short(commit)}\n${built.summary}\nTests: ${built.tests}\n${review}\n${checks}\n\nChoices: Merge, Hold (ends the run, keeps the branch) or Change (with a reason, the new ask).`;
          yield* inform(question, words, question, { pull: { project: settings.folder, url } });
          const answer = yield* ask(question, {
            title: `Merge ${job.title}? ${short(commit)}`,
            choices: [choice("Merge", `Merge exactly ${short(commit)}.`), choice("Hold", "End this run and keep its branch."), { ...choice("Change", "Send a changed ask back to the builder."), requireReason: true }],
            data: { review, checks },
            links: [{ label: "Pull request", url }],
          });
          if (Option.isNone(answer)) continue;
          if (answer.value.choice === "Hold") return yield* stop(`On hold at the owner's word. Start a new run with branch ${branch} to go on. ${url}`);
          if (answer.value.choice === "Change") {
            job = { ...job, brief: `${job.brief}\n\nChanged later, and this wins: ${answer.value.reason}` };
            blockers.push(problemOf(`The ask changed: ${answer.value.reason}`));
            isChanged = true;
            rounds = 0;
          } else approved = commit;
        }
      }

      if (blockers.length === 0) {
        if (live.commit) addressBefore = (yield* code(`address-${turn}`, () => readAddress(live.commit!), ONCE)).value;
        const landed = yield* inTurn(`${SHIP} ${repository}`, code(`merge-${turn}`, () => passGate(job.project, url, branch, settings, { commit, reviewed, open: openPoints(), approved })));
        const { state, reason } = landed.value ?? { state: "", ...landed };
        const undone = "This run did no deploy and no live check.";
        if (state === "refused") return yield* stop(`This run did not merge ${url}: ${reason}`);
        if (state === "") return yield* stop(`The merge of ${url} is not confirmed: ${reason}. ${undone}`);
        if (state === "external") {
          confirmed = landed.value.pull;
          break;
        }
        if (state === "taken") {
          const read = yield* code(`merged-${turn}`, async () => {
            const result = await readPull(url);
            if (result.state !== "MERGED") throw new Error(NOT_MERGED);
            return result;
          });
          if (read.reason === NOT_MERGED) return yield* stop(`This run did not merge ${url}: ${NOT_MERGED}`);
          if (read.outcome === "failed") return finish("Merged, not proven live", `GitHub took the merge of ${short(commit)} and could not be read since: ${read.reason}. ${undone}`);
          confirmed = read.value;
          isMergedByRun = true;
          break;
        }
        if (state !== "behind") continue;
        blockers.push(problemOf(`${base} moved on. Merge ${base} into the branch and solve any conflict.`));
      }

      if (rounds === MAX_FIX_ROUNDS) return yield* stop(`Not passed after three fix rounds. Still open on ${url}:\n${list(blockers)}`);
      rounds++;
      fixedFrom = commit;
      const fixed = yield* request(builder, `fix-${turn}`, fixBrief(blockers, ruling, branch), Fixed);
      rejected = fixed.rejected;
      if (fixed.isScreen) isScreen = true;
      for (const one of blockers) Object.assign(one, { isSent: true, rejection: rejected.find((said) => said.number === one.number)?.reason });
      fixes++;
      yield* save(`fix-${turn}`);
      unchanged = `The builder changed nothing and gave no reason. It said: ${fixed.summary}\nStill open on ${url}:\n${list(blockers)}`;
    }

    const mergeCommit = confirmed.mergeCommit?.oid ?? "";
    if (!isOwnPull(confirmed, url, branch, settings) || !/^[a-f0-9]{40}$/.test(mergeCommit)) {
      return finish("Merged, not proven live", `Could not confirm the merge commit from ${branch} to ${base} in ${repository}. This run did no deploy and no live check.`);
    }
    merged = mergeCommit;
    if (isChanged || reviewed !== confirmed.headRefOid || openPoints().length > 0) {
      const where = isMergedByRun ? "GitHub reported a merge" : "Someone merged it elsewhere";
      return finish("Merged, not reviewed", `${where} at ${short(confirmed.headRefOid)}, which this run had not passed. It did not deploy it or look at it.`);
    }
    if (settings.deploy === "release") return finish("Merged, waiting for release", "It is not public until the next release.");
    let version = "";
    if (settings.deploy !== "automatic") {
      if (!isMergedByRun) return finish("Merged, not proven live", "It was merged elsewhere, so the deploy instructions were not carried out.");
      const chat: Chat = yield* open("deploy", builder.account, base);
      const { value: deployed, reason = "" } = yield* inTurn(`${SHIP} deploy ${repository}`, Effect.gen(() => talk(chat, "deploy", deployBrief(settings.deploy, merged), Deployed)));
      // Someone may deploy again after these words, so they never say more than the chat did.
      if (deployed === undefined) return finish("Merged, not proven live", `The deploy gave no result: ${reason}`);
      if (!deployed.isDone) return finish("Merged, not proven live", `The deploy did not finish: ${[deployed.problem, reason].filter(Boolean).join(" Then ")}`);
      warning = describeWarning(deployed.problem);
      const when = live.commit || live.page ? "before the live check" : "right after it";
      if (reason !== "") return finish("Merged, not proven live", `The deploy says it is done${deployed.version && ` as ${deployed.version}`}, but this run ended ${when}: ${reason}.`);
      version = deployed.version;
    }
    if (!live.commit && !live.page) return finish("Merged, not proven live", "The settings name no live check.");
    // The merged commit is new by itself. A version proves something only when the address did not name it before.
    const provesDeployment = (current: LiveBuild) => {
      if (current.version && version && current.version !== version) return false;
      if (current.commit) return isSameCommit(current.commit, merged) && !isSameCommit(addressBefore?.commit ?? "", merged);
      return !!addressBefore?.version && addressBefore.version !== version && current.version === version;
    };
    const folder = join(homedir(), `.${SHIP}`, run.id);
    let problem = "";
    let visitor: Chat | undefined;
    for (const [index, pause] of LIVE_LOOKS.entries()) {
      const count = index + 1;
      yield* sleep(`live-wait-${count}`, pause);
      if (live.commit) {
        const answer = yield* code(`live-address-${count}`, () => readAddress(live.commit!), ONCE);
        if (answer.outcome === "failed") {
          problem = answer.reason;
          continue;
        }
        if (!provesDeployment(answer.value)) {
          problem = `${live.commit} shows nothing new since the merge.${addressBefore === undefined ? " It could not be read before the merge." : ""}`;
          continue;
        }
        if (!live.page) return finish("Merged and live", `${live.commit} names it.`);
      }
      yield* code(`pictures-folder-${count}`, () => mkdir(folder, { recursive: true }));
      const [phone, desktop] = ["phone", "desktop"].map((width) => join(folder, `look-${count}-${width}.png`));
      visitor ??= yield* open("live", checkers.get("reviewer")!.account, base);
      const look = yield* talk(visitor, `live-${count}`, lookBrief(live.page!, job, phone, desktop), Look);
      if (look.outcome === "failed") {
        problem = `The live check could not work: ${look.reason}`;
        if (look.isRefused) break;
        continue;
      }
      const { isLive, address, seen } = look.value;
      if (!isLive || !isText(seen)) {
        problem = isText(seen) ? seen : "The page check gave no observation.";
        continue;
      }
      if (!isAt(address, live.page!)) {
        problem = `${address} is not the public site.`;
        continue;
      }
      const pictures = yield* code(`pictures-${count}`, () => readPictures([{ path: phone, width: PHONE_WIDTH }, { path: desktop, width: DESKTOP_WIDTH }]), ONCE);
      if (pictures.outcome === "done") return finish("Merged and live", `${seen} ${address}`, [phone, desktop]);
      problem = pictures.reason;
    }
    return finish("Merged, not proven live", problem);
  }),
);

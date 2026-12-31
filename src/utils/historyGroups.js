// Groups the workspace history. Every card is a folder: an output folder chosen
// in the workspace, or one AI 导演 conversation whose plan runs are collected
// with each shot's failed retries folded under its latest attempt. Plan runs
// are recognised by their idempotency key, written by
// backend/studio_actions.py (_idempotency_key).

const PLAN_KEY = /^studio-plan:([A-Za-z0-9_-]+):(\d+)(?::r(\d+))?$/;
const ACTIVE_STATUSES = new Set(['queued', 'generating', 'reconciling']);
const DAY_MS = 24 * 60 * 60 * 1000;
const FALLBACK_PLAN_TITLE = 'AI 导演方案';

export const HISTORY_CATEGORIES = [
  { key: 'all', label: '全部' },
  { key: 'single', label: '我的文件夹' },
  { key: 'director', label: 'AI 导演' },
  { key: 'failed', label: '有失败' },
];

/** The folder for runs submitted without choosing one. */
export const UNFILED_FOLDER_KEY = 'folder:unfiled';

/** An output folder as the history shows it, built from a /agent/history/group page. */
export function buildFolderItem(key, data, previous = null) {
  const runs = [...(previous?.runs || []), ...(data.runs || [])];
  // A retry can finish between consecutive page requests.
  const byVideo = new Map();
  for (const run of runs) {
    const root = run.autoRetryRootId || run.id;
    const current = byVideo.get(root);
    if (!current
      || (run.status === 'completed' && current.status !== 'completed')
      || ((run.status === 'completed') === (current.status === 'completed') && createdAt(run) >= createdAt(current))) {
      byVideo.set(root, run);
    }
  }
  const unique = [...byVideo.values()];
  return {
    kind: 'folder',
    id: key,
    title: data.title || previous?.title || '未命名文件夹',
    system: Boolean(data.system),
    runs: unique,
    total: Number(data.total ?? unique.length),
    shotCount: Number(data.total ?? unique.length),
    counts: data.counts ?? {
      completed: unique.filter((run) => run.status === 'completed').length,
      active: unique.filter((run) => run.retryPending || ACTIVE_STATUSES.has(run.status)).length,
      failed: unique.filter((run) => run.status === 'failed' && !run.retryPending).length,
    },
    time: data.time ?? (unique.length ? Math.max(...unique.map(createdAt)) : 0),
  };
}

/** `{ actionId, index, attempt }` for a run an AI 导演 plan submitted, else null. */
export function parsePlanKey(idempotencyKey) {
  const match = PLAN_KEY.exec(String(idempotencyKey || ''));
  if (!match) return null;
  return {
    actionId: match[1],
    index: Number(match[2]),
    attempt: match[3] ? Number(match[3]) : 0,
  };
}

function createdAt(run) {
  return Number(run?.createdAt || 0);
}

function newGroup(id, conversationId) {
  return { kind: 'director', id, conversationId, title: '', plans: new Map() };
}

function finishShot(shot) {
  const attempts = [...shot.attempts].sort(
    (left, right) => left.attempt - right.attempt || createdAt(left.run) - createdAt(right.run),
  );
  const latest = attempts.at(-1);
  return {
    index: shot.index,
    title: shot.title,
    attempt: latest.attempt + 1,
    run: latest.run,
    // Newest first; usually the failed tries before the one shown.
    olderRuns: attempts.slice(0, -1).reverse().map((item) => item.run),
  };
}

function finishGroup(group) {
  const plans = [...group.plans.values()]
    .map((plan) => ({
      actionId: plan.actionId,
      title: plan.title,
      createdAt: plan.createdAt,
      selections: plan.selections,
      shots: [...plan.shots.values()].sort((left, right) => left.index - right.index).map(finishShot),
    }))
    .sort((left, right) => left.createdAt - right.createdAt);
  const shots = plans.flatMap((plan) => plan.shots);
  const runs = shots.flatMap((shot) => [shot.run, ...shot.olderRuns]);
  const latest = shots.map((shot) => shot.run);
  return {
    kind: 'director',
    id: group.id,
    conversationId: group.conversationId,
    title: group.title || plans[0]?.title || FALLBACK_PLAN_TITLE,
    plans,
    shotCount: shots.length,
    runs,
    counts: {
      completed: latest.filter((run) => run.status === 'completed').length,
      active: latest.filter((run) => ACTIVE_STATUSES.has(run.status)).length,
      failed: latest.filter((run) => run.status === 'failed').length,
    },
    time: Math.max(...runs.map(createdAt)),
  };
}

/**
 * History items, newest first: `{ kind: 'run', run }` for runs made directly in
 * the workspace and `{ kind: 'director', ... }` for each AI 导演 conversation.
 * `plans` is the /studio-agent/history index; runs of plans missing from it
 * still group by plan, under a generic title.
 */
export function buildHistoryItems(runs, plans = []) {
  const planById = new Map((plans || []).map((plan) => [plan.actionId, plan]));
  const items = [];
  const groups = new Map();
  for (const run of runs || []) {
    const key = parsePlanKey(run.idempotencyKey);
    if (!key) {
      items.push({ kind: 'run', id: run.id, run, time: createdAt(run) });
      continue;
    }
    const plan = planById.get(key.actionId);
    const groupId = plan?.conversationId ? `conversation:${plan.conversationId}` : `plan:${key.actionId}`;
    if (!groups.has(groupId)) groups.set(groupId, newGroup(groupId, plan?.conversationId || null));
    const group = groups.get(groupId);
    if (!group.title && plan?.conversationTitle) group.title = plan.conversationTitle;
    if (!group.plans.has(key.actionId)) {
      group.plans.set(key.actionId, {
        actionId: key.actionId,
        title: plan?.title || FALLBACK_PLAN_TITLE,
        createdAt: Number(plan?.createdAt || createdAt(run)),
        selections: plan?.shots || [],
        shots: new Map(),
      });
    }
    const planEntry = group.plans.get(key.actionId);
    if (!plan) planEntry.createdAt = Math.min(planEntry.createdAt, createdAt(run));
    if (!planEntry.shots.has(key.index)) {
      const title = plan?.shots?.find((item) => item.index === key.index)?.title;
      planEntry.shots.set(key.index, { index: key.index, title: title || `镜头 ${key.index + 1}`, attempts: [] });
    }
    planEntry.shots.get(key.index).attempts.push({ attempt: key.attempt, run });
  }
  for (const group of groups.values()) items.push(finishGroup(group));
  return items.sort((left, right) => right.time - left.time);
}

/** Plan ids that runs refer to but the index does not know yet. */
export function unknownPlanIds(runs, plans = []) {
  const known = new Set((plans || []).map((plan) => plan.actionId));
  const missing = new Set();
  for (const run of runs || []) {
    const key = parsePlanKey(run.idempotencyKey);
    if (key && !known.has(key.actionId)) missing.add(key.actionId);
  }
  return [...missing];
}

function itemIsFailed(item) {
  return item.kind === 'run' ? item.run.status === 'failed' : item.counts.failed > 0;
}

function itemText(item) {
  if (item.kind === 'run') return item.run.idea || '';
  if (item.kind === 'folder') return [item.title, ...(item.runs || []).map((run) => run.idea || '')].join('\n');
  return [
    item.title,
    ...item.plans.map((plan) => plan.title),
    ...item.plans.flatMap((plan) => plan.shots.flatMap((shot) => [shot.title, shot.run.idea || ''])),
  ].join('\n');
}

export function matchesCategory(item, category) {
  if (category === 'director') return item.kind === 'director';
  if (category === 'single') return item.kind === 'run' || item.kind === 'folder';
  if (category === 'failed') return itemIsFailed(item);
  return true;
}

export function filterHistoryItems(items, { category = 'all', query = '' } = {}) {
  const needle = query.trim().toLowerCase();
  return items.filter((item) => (
    matchesCategory(item, category)
    && (!needle || itemText(item).toLowerCase().includes(needle))
  ));
}

export function countByCategory(items) {
  return Object.fromEntries(
    HISTORY_CATEGORIES.map(({ key }) => [key, items.filter((item) => matchesCategory(item, key)).length]),
  );
}

/** Sections 今天 / 昨天 / 最近 7 天 / 更早 (local time), keeping item order. */
export function groupByDate(items, now = Date.now()) {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const startOfToday = today.getTime();
  const sections = [
    { key: 'today', label: '今天', from: startOfToday, items: [] },
    { key: 'yesterday', label: '昨天', from: startOfToday - DAY_MS, items: [] },
    { key: 'week', label: '最近 7 天', from: startOfToday - 6 * DAY_MS, items: [] },
    { key: 'earlier', label: '更早', from: -Infinity, items: [] },
  ];
  for (const item of items) {
    const time = item.time * 1000;
    sections.find((section) => time >= section.from).items.push(item);
  }
  return sections.filter((section) => section.items.length).map(({ key, label, items: sectionItems }) => ({
    key,
    label,
    items: sectionItems,
  }));
}

/** Up to `limit` shot runs for a folder's cover, finished ones with media first. */
export function coverRuns(group, limit = 4) {
  if (group.covers) return group.covers.slice(0, limit);
  if (group.kind === 'folder') {
    const filled = group.runs.filter((run) => run.finalVideoUrl || run.scenes?.[0]?.mediaUrls?.length);
    return [...filled, ...group.runs.filter((run) => !filled.includes(run))].slice(0, limit);
  }
  const latest = group.plans.flatMap((plan) => plan.shots.map((shot) => shot.run));
  const withMedia = latest.filter((run) => run.finalVideoUrl || run.scenes?.[0]?.mediaUrls?.length);
  return [...withMedia, ...latest.filter((run) => !withMedia.includes(run))].slice(0, limit);
}

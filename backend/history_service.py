"""User-scoped history pages.

Every card is a folder: an output folder the user picked in the workspace
(``folder:<id>``, or ``folder:unfiled`` for runs submitted without one) or an
AI 导演 conversation (``conversation:<id>`` / ``plan:<id>``). Folder names live
in ``history_folders``; a row for an AI 导演 group is only a display name.
"""
import base64
import hashlib
import json
import math
import secrets
import time
from contextlib import AsyncExitStack
from functools import wraps

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from .app_config import get_state_store
    from . import studio_actions, video_service
    from .auth import sign_output_thumb_url
    from .generation_errors import public_generation_error
    from .performance import observe, run_blocking
    from .state_store import HISTORY_FOLDER_KEY, PLAN_RUN_KEY, UNFILED_FOLDER_KEY
except ImportError:  # pragma: no cover
    from app_config import get_state_store
    from auth import sign_output_thumb_url
    from generation_errors import public_generation_error
    import studio_actions
    import video_service
    from performance import observe, run_blocking
    from state_store import HISTORY_FOLDER_KEY, PLAN_RUN_KEY, UNFILED_FOLDER_KEY

CATEGORIES = {'all', 'single', 'director', 'failed'}
SUMMARY_FIELDS = {'id', 'status', 'stage', 'progress', 'creationMode', 'taskType', 'idea', 'duration',
                  'ratio', 'jimengModel', 'resolution', 'generateNum', 'mediaType', 'createdAt',
                  'updatedAt', 'finalVideoUrl', 'idempotencyKey', 'folderKey', 'creditCost', 'creditRefund',
                  'creditRefundedAt', 'generationStartedAt', 'expectedGenerationSeconds', 'autoRetryRootId'}
UNFILED_NAME = '未归档'
UNNAMED_FOLDER = '未命名文件夹'
DIRECTOR_FALLBACK_TITLE = 'AI 导演方案'
MAX_FOLDERS_PER_USER = 200
MAX_FOLDER_NAME = 60
FOLDER_PAGE_SIZE = 48


def _preview_source(summary):
    """The output a history card shows; same choice as RunPreview in WorkspaceHistory.jsx."""
    scene = summary['scenes'][0] if summary['scenes'] else {}
    first_media = (scene.get('mediaUrls') or [None])[0]
    if summary.get('mediaType') == 'image':
        return first_media or summary.get('finalVideoUrl') or scene.get('videoUrl')
    return summary.get('finalVideoUrl') or scene.get('videoUrl') or first_media


def run_summary(run, *, retry_pending=False, auto_retry=None):
    data = jsonable_encoder(run)
    result = {key: value for key, value in data.items() if key in SUMMARY_FIELDS}
    if not result.get('taskType'):
        result['taskType'] = 'multimodal2video' if data.get('imageIds') else 'text2video'
    result['scenes'] = [{key: scene.get(key) for key in ('id', 'status', 'mediaType', 'videoUrl', 'mediaUrls')}
                        for scene in data.get('scenes', [])]
    if run.status == 'failed':
        reason = next((scene.get('error') for scene in data.get('scenes', []) if scene.get('error')), run.error)
        result['error'] = public_generation_error(reason)
    # A small cached cover instead of the original file (see media_thumbs).
    if preview_url := sign_output_thumb_url(_preview_source(result)):
        result['previewUrl'] = preview_url
    result['summaryOnly'] = True
    if retry_pending and run.status == 'failed':
        result['retryPending'] = True
    if auto_retry is not None:
        result['autoRetry'] = auto_retry
    return result


def _scope(user_id, category, query):
    return hashlib.sha256(json.dumps([user_id, category, query], ensure_ascii=False).encode()).hexdigest()


def _decode_cursor(cursor, scope):
    try:
        if len(cursor) > 2048:
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
        if data['v'] != 1 or data['scope'] != scope or not isinstance(data['key'], str):
            raise ValueError()
        if not all(isinstance(data[key], (int, float)) and math.isfinite(data[key]) for key in ('time', 'asOf')):
            raise ValueError()
        return data
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise HTTPException(status_code=400, detail='历史分页标识无效，请刷新历史记录') from exc


def _encode_cursor(data):
    return base64.urlsafe_b64encode(json.dumps(data, separators=(',', ':')).encode()).decode().rstrip('=')


def _timed(name):
    def decorate(function):
        @wraps(function)
        def call(*args, **kwargs):
            started = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                observe(name, time.perf_counter() - started)
        return call
    return decorate


def _is_folder_key(key):
    return bool(HISTORY_FOLDER_KEY.fullmatch(key or ''))


def _folder_title(key, name):
    if name:
        return name
    return UNFILED_NAME if key == UNFILED_FOLDER_KEY else UNNAMED_FOLDER


def _ranked_history(where, *, with_idea=False):
    # The window functions hold every selected row, so the prompt text is only
    # carried along when a search needs it.
    # A workspace retry chain follows its selected run's folder, even after a move.
    # Plan shots retain their existing latest-attempt order and download fallback.
    partition = """h.action_id, h.shot_index,
        CASE WHEN h.action_id IS NULL THEN COALESCE(h.retry_root_id, h.run_id) ELSE h.group_key END"""
    return f"""ranked AS (
        SELECT h.run_id, h.user_id, h.group_key, h.action_id, h.shot_index, h.attempt, h.created_at,
            h.status, h.media_type, h.retry_root_id,{' h.idea,' if with_idea else ''} ROW_NUMBER() OVER (
            PARTITION BY {partition}
            ORDER BY (h.action_id IS NULL AND h.status='completed') DESC, h.attempt DESC,
                h.created_at DESC, (h.retry_root_id IS NOT NULL) DESC, h.run_id DESC
        ) AS latest,
        MAX(h.status='completed' AND h.media_type='video') OVER (PARTITION BY {partition}) AS downloadable,
        (h.status='failed' AND COALESCE(retry.enabled,0)=1) AS retry_pending,
        COALESCE(retry.enabled,0) AS retry_enabled
        FROM agent_run_history h
        LEFT JOIN agent_run_auto_retries retry ON retry.run_id=h.run_id
        WHERE {where}
    )"""


HISTORY_COUNTS = """COUNT(*) AS shot_count, COUNT(*) FILTER (WHERE h.status='completed') AS completed,
    COUNT(*) FILTER (WHERE h.retry_pending OR h.status IN ('queued','generating','reconciling')) AS active,
    COUNT(*) FILTER (WHERE NOT h.retry_pending AND h.status='failed') AS failed"""


def _counts(row):
    return {name: row[name] for name in ('completed', 'active', 'failed')}


@_timed('history_page')
def list_history(user, *, limit=12, cursor=None, category='all', query=''):
    if category not in CATEGORIES:
        raise HTTPException(status_code=400, detail='历史分类无效')
    query = query.strip()
    if len(query) > 200:
        raise HTTPException(status_code=400, detail='搜索内容不能超过 200 字')
    limit = max(1, min(int(limit), 50))
    scope = _scope(user.id, category, query)
    position = _decode_cursor(cursor, scope) if cursor else None
    as_of = position['asOf'] if position else time.time()
    # Filter whole groups after ranking attempts: an old failed attempt must not
    # make a successfully retried shot appear in the failed category.
    # Folders without any run yet are listed too, so a new folder shows up.
    # An empty search matches everything without reading prompts or whole plans.
    matches = '''contains_fold(f.name,?) OR (
                contains_fold(h.idea,?) OR contains_fold(c.title,?) OR
                contains_fold(a.title,?) OR
                contains_fold((SELECT json_extract(p.payload,'$.shots[' || h.shot_index || '].title')
                    FROM studio_agent_actions p WHERE p.id=a.id),?)
            )''' if query else '1'
    folder_matches = 'contains_fold(e.name,?)' if query else '1'
    # Plan titles are read once per plan, not once per run of the plan.
    cte = f'''WITH {_ranked_history('h.user_id=? AND h.created_at<=?', with_idea=bool(query))}, plans AS MATERIALIZED (
        SELECT id, json_extract(payload,'$.title') AS title FROM studio_agent_actions WHERE user_id=?
    ), groups AS (
        SELECT h.group_key, MAX(h.created_at) AS time,
            MAX(CASE WHEN h.action_id IS NOT NULL THEN 1 ELSE 0 END) AS director,
            {HISTORY_COUNTS},
            SUM(h.downloadable=1) AS download_count,
            MAX(c.title) AS conversation_title, MAX(a.title) AS plan_title,
            MAX(f.name) AS custom_name,
            MAX(CASE WHEN {matches} THEN 1 ELSE 0 END) AS matches
        FROM ranked h
        LEFT JOIN plans a ON a.id=h.action_id
        LEFT JOIN studio_agent_conversations c ON h.group_key='conversation:' || c.id AND c.user_id=h.user_id
        LEFT JOIN history_folders f ON f.user_id=h.user_id AND f.group_key=h.group_key
        WHERE h.latest=1 GROUP BY h.group_key
        UNION ALL
        SELECT e.group_key, e.created_at AS time, 0 AS director, 0 AS shot_count, 0 AS completed,
            0 AS active, 0 AS failed, 0 AS download_count, NULL AS conversation_title, NULL AS plan_title,
            e.name AS custom_name, {folder_matches} AS matches
        FROM history_folders e
        WHERE e.user_id=? AND e.created_at<=? AND e.group_key LIKE 'folder:%'
            AND NOT EXISTS (SELECT 1 FROM ranked x WHERE x.latest=1 AND x.group_key=e.group_key)
    ) '''
    params = [user.id, as_of, user.id, *([query] * 6 if query else []), user.id, as_of]
    condition = {'all': '1=1', 'single': 'director=0', 'director': 'director=1', 'failed': 'failed>0'}[category]
    store = get_state_store()
    with store.transaction(immediate=False) as connection:
        # NULL text never matches a search.
        connection.create_function('contains_fold', 2, lambda value, needle: int(not needle or needle.casefold() in str(value or '').casefold()), deterministic=True)
        # Share the ranked attempts across counts, page selection and covers.
        # Keeping totals on the left also returns counts for an empty category
        # or a cursor beyond the final group.
        page_filter = 'matches=1 AND ' + condition
        if position:
            page_filter += ' AND (time < ? OR (time = ? AND group_key < ?))'
            params.extend([position['time'], position['time'], position['key']])
        page_sql = cte + f''', totals AS (
            SELECT COUNT(*) AS all_count, COALESCE(SUM(director=0),0) AS single_count,
                COALESCE(SUM(director=1),0) AS director_count, COALESCE(SUM(failed>0),0) AS failed_count
            FROM groups WHERE matches=1
        ), page AS MATERIALIZED (
            SELECT * FROM groups WHERE {page_filter} ORDER BY time DESC, group_key DESC LIMIT ?
        ), previews AS (
            SELECT group_key, run_id, retry_pending, ROW_NUMBER() OVER (
                PARTITION BY group_key ORDER BY (status='completed') DESC, created_at DESC, run_id DESC
            ) AS cover
            FROM ranked WHERE latest=1 AND group_key IN (SELECT group_key FROM page)
        )
        SELECT totals.*, page.*, previews.retry_pending, r.*
        FROM totals LEFT JOIN page ON 1
        LEFT JOIN previews ON previews.group_key=page.group_key AND previews.cover<=4
        LEFT JOIN agent_runs r ON r.id=previews.run_id AND r.user_id=?
        ORDER BY page.time DESC, page.group_key DESC, previews.cover'''
        results = connection.execute(page_sql, [*params, limit + 1, user.id]).fetchall()
        counts = {name: results[0][name + '_count'] for name in CATEGORIES}
        rows = []
        payloads = []
        covers = {}
        more = False
        for row in results:
            if row['group_key'] is None:
                break
            if not rows or row['group_key'] != rows[-1]['group_key']:
                if len(rows) == limit:
                    more = True
                    break
                rows.append(row)
            if row['id'] is not None:
                payloads.append(store._decode_agent_run(row))
                covers[row['id']] = (row['group_key'], row['retry_pending'])
    previews = {}
    for run in (video_service.run_for_viewer(item, user) for item in video_service.hydrate_runs(payloads)):
        group_key, retry_pending = covers[run.id]
        previews.setdefault(group_key, []).append(run_summary(run, retry_pending=retry_pending))
    items = []
    for row in rows:
        key = row['group_key']
        media = previews.get(key, [])
        item = {
            'id': key, 'time': row['time'], 'summaryOnly': True,
            'shotCount': row['shot_count'], 'counts': _counts(row),
            'covers': media, 'runs': media, 'plans': [], 'downloadCount': row['download_count'],
            'renamed': bool(row['custom_name']),
        }
        if row['director']:
            item.update({
                'kind': 'director',
                'title': row['custom_name'] or row['conversation_title'] or row['plan_title'] or DIRECTOR_FALLBACK_TITLE,
                'conversationId': key.removeprefix('conversation:') if key.startswith('conversation:') else None,
            })
        else:
            item.update({'kind': 'folder', 'title': _folder_title(key, row['custom_name']),
                         'system': key == UNFILED_FOLDER_KEY})
        items.append(item)
    next_cursor = _encode_cursor({'v': 1, 'scope': scope, 'asOf': as_of, 'time': rows[-1]['time'], 'key': rows[-1]['group_key']}) if more else None
    return {'items': items, 'nextCursor': next_cursor, 'counts': counts, 'total': counts[category]}


def _folder_failures(connection, user_id, rows):
    """Folder cards collapse a retry chain. Keep prior failures without returning whole runs."""
    roots = {row['retry_root_id'] or row['id']: row['id'] for row in rows}
    histories = {}
    if not roots:
        return histories
    # A retry may have moved folders. Scope by owner and retry root, not by
    # the current folder or the plan card's 50 most recent prompt snapshots.
    for row in connection.execute(f'''
        WITH attempts AS (
            SELECT h.run_id, COALESCE(h.retry_root_id,h.run_id) AS root, h.created_at, h.status,
                   CASE WHEN h.attempt>0 THEN h.attempt+1 ELSE ROW_NUMBER() OVER (
                       PARTITION BY COALESCE(h.retry_root_id,h.run_id)
                       ORDER BY h.created_at,h.run_id) END AS number
            FROM agent_run_history h
            WHERE h.user_id=? AND h.action_id IS NULL
            AND COALESCE(h.retry_root_id,h.run_id) IN ({','.join('?' for _ in roots)})
        )
        SELECT a.*, COALESCE(NULLIF(json_extract(r.payload,'$.scenes[0].error'),''),
                             json_extract(r.payload,'$.error')) AS reason
        FROM attempts a JOIN agent_runs r ON r.id=a.run_id AND r.user_id=?
        WHERE a.status='failed' ORDER BY a.number DESC
    ''', (user_id, *roots, user_id)):
        latest = roots[row['root']]
        if row['run_id'] != latest:
            histories.setdefault(latest, []).append({
                'attempt': row['number'], 'createdAt': row['created_at'],
                'error': public_generation_error(row['reason']),
            })
    return histories


def _selected_trial_rows(connection, user_id, actions):
    # A trial is filed separately. Resolve only adopted video trials in this
    # snapshot, without moving them or asking the client to fetch arbitrary IDs.
    selected = {}
    for action_id, action in actions.items():
        for shot in action['payload'].get('shots', []):
            run_id = shot.get('preferredRunId')
            if not run_id or shot.get('reselectTake'):
                continue
            for take in shot.get('takes', []):
                if take.get('kind') == 'video' and take.get('runId') == run_id and take.get('nonce'):
                    selected[run_id] = f"studio-take:{action_id}:{shot['index']}:{take['nonce']}"
    if not selected:
        return []
    # Keep the small list on the outside of SQLite's nested loop. Otherwise
    # it can scan the JSON once for every completed run owned by this user.
    return connection.execute('''SELECT r.* FROM json_each(?) t
        CROSS JOIN agent_runs r ON r.id=t.key AND r.idempotency_key=t.value
        WHERE r.user_id=? AND r.status='completed' ''', (json.dumps(selected), user_id)).fetchall()


def _history_shots(action, runs, trials):
    payload = action['payload']
    action_id = action['id']
    shots = payload.get('shots', [])
    order = payload.get('videoOrder')
    if order is None:
        order = range(payload.get('referenceCount', 0), len(shots))
    positions = {index: pos for pos, index in enumerate(order, 1)}
    for shot in shots:
        index = shot['index']
        item = {'index': index, 'title': shot.get('title')}
        if index in positions:
            item['videoPosition'] = positions[index]
        selected = shot.get('preferredRunId') or (shot.get('outcome') == 'succeeded' and shot.get('runId'))
        if shot.get('reselectTake'):
            item['reselectTake'] = True
        elif selected and index in positions:
            run = runs.get(selected)
            trial = trials.get(selected)
            key = PLAN_RUN_KEY.fullmatch(run.get('idempotencyKey') or '') if run else None
            if (key and key[1] == action_id and int(key[2]) == index
                    and run['status'] == 'completed' and run.get('mediaType') == 'video'):
                item['preferredRunId'] = selected
            elif (trial and trial['idempotencyKey'].startswith(f'studio-take:{action_id}:{index}:')
                  and trial.get('mediaType') == 'video'):
                item.update(preferredRunId=selected, preferredTake=trial)
            else:
                item['reselectTake'] = True
        yield item


@_timed('history_group')
def get_group(user, group_key, *, limit=None, offset=0):
    """Runs of one history group; output folders are paged, newest first."""
    store = get_state_store()
    is_folder = _is_folder_key(group_key)
    with store.transaction(immediate=False) as connection:
        name_row = connection.execute('SELECT name FROM history_folders WHERE user_id=? AND group_key=?',
                                      (user.id, group_key)).fetchone()
        params = (user.id, group_key)
        folder_stats = None
        if is_folder:
            ranked = _ranked_history('h.user_id=? AND h.action_id IS NULL')
            folder_stats = connection.execute(f'''WITH {ranked}
                SELECT {HISTORY_COUNTS}, MAX(h.created_at) AS time FROM ranked h
                WHERE h.latest=1 AND h.group_key=?''', params).fetchone()
            total = folder_stats['shot_count']
            rows = connection.execute(f'''WITH {ranked}
                SELECT r.*,h.retry_pending,h.retry_enabled,h.retry_root_id FROM ranked h JOIN agent_runs r ON r.id=h.run_id
                WHERE h.latest=1 AND h.group_key=? ORDER BY h.created_at DESC,h.run_id DESC LIMIT ? OFFSET ?''',
                (*params, max(1, min(int(limit or FOLDER_PAGE_SIZE), 200)), max(0, int(offset)))).fetchall()
        else:
            rows = connection.execute('''SELECT r.*,0 AS retry_pending,0 AS retry_enabled
                FROM agent_run_history h JOIN agent_runs r ON r.id=h.run_id AND r.user_id=h.user_id
                WHERE h.user_id=? AND h.group_key=? ORDER BY h.created_at DESC,h.run_id DESC''', params).fetchall()
            total = len(rows)
        if not total and not (is_folder and (name_row or group_key == UNFILED_FOLDER_KEY)):
            raise HTTPException(status_code=404, detail='历史记录不存在或已删除')
        prior_failures = _folder_failures(connection, user.id, rows) if is_folder else {}
        plans = []
        actions = {}
        if not is_folder:
            for row in connection.execute('''SELECT DISTINCT a.id,a.user_id,a.kind,a.status,a.conversation_id,a.created_at,
                a.payload,c.title AS conversation_title
                FROM agent_run_history h JOIN studio_agent_actions a ON a.id=h.action_id AND a.user_id=h.user_id
                LEFT JOIN studio_agent_conversations c ON c.id=a.conversation_id AND c.user_id=a.user_id
                WHERE h.user_id=? AND h.group_key=?''', (user.id, group_key)):
                payload = json.loads(row['payload'])
                actions[row['id']] = {'id': row['id'], 'userId': row['user_id'], 'kind': row['kind'],
                                      'status': row['status'], 'payload': payload}
                plans.append({'actionId': row['id'], 'conversationId': row['conversation_id'], 'conversationTitle': row['conversation_title'],
                              'title': payload.get('title'), 'createdAt': row['created_at']})
        trial_rows = _selected_trial_rows(connection, user.id, actions)
    custom_name = name_row['name'] if name_row else None
    retry_rows = {row['id']: row for row in rows}
    runs = []
    trials = {}
    hydrated = video_service.hydrate_runs([store._decode_agent_run(row) for row in rows + trial_rows])
    for run in (video_service.run_for_viewer(item, user) for item in hydrated if item.userId == user.id):
        if run.id not in retry_rows:
            if run.status == 'completed':
                trials[run.id] = run_summary(run)
            continue
        row = retry_rows[run.id]
        auto_retry = {'enabled': True} if row['retry_enabled'] and run.status not in {'completed', 'cancelled'} else None
        if key := PLAN_RUN_KEY.fullmatch(run.idempotencyKey or ''):
            action = store.get_studio_action(key[1]) if is_folder else actions.get(key[1])
            retry = studio_actions.plan_run_auto_retry(run, action)
            auto_retry = retry.model_dump() if retry is not None else None
        summary = run_summary(run, retry_pending=bool(row['retry_pending']), auto_retry=auto_retry)
        if run.id in prior_failures:
            summary['previousFailures'] = prior_failures[run.id]
        runs.append(summary)
    if plans:
        by_id = {run['id']: run for run in runs}
        for plan in plans:
            plan['shots'] = list(_history_shots(actions[plan['actionId']], by_id, trials))
    return {
        'kind': 'folder' if is_folder else 'director',
        'title': _folder_title(group_key, custom_name) if is_folder else custom_name,
        'system': group_key == UNFILED_FOLDER_KEY,
        'total': total,
        **({'counts': _counts(folder_stats), 'time': folder_stats['time']} if is_folder else {}),
        'runs': runs,
        'plans': plans,
    }


# ------------------------------------------------------------------
# Output folders
# ------------------------------------------------------------------

def _clean_name(name):
    cleaned = ' '.join(str(name or '').split())
    if not cleaned:
        raise HTTPException(status_code=400, detail='文件夹名称不能为空')
    if len(cleaned) > MAX_FOLDER_NAME:
        raise HTTPException(status_code=400, detail=f'文件夹名称不能超过 {MAX_FOLDER_NAME} 个字')
    return cleaned


def _assert_name_free(connection, user_id, name, *, except_key=''):
    rows = connection.execute(
        "SELECT group_key,name FROM history_folders WHERE user_id=? AND group_key LIKE 'folder:%'", (user_id,),
    ).fetchall()
    taken = {row['name'].casefold() for row in rows if row['group_key'] != except_key}
    # 未归档 keeps its default name until the user renames it.
    if except_key != UNFILED_FOLDER_KEY and all(row['group_key'] != UNFILED_FOLDER_KEY for row in rows):
        taken.add(UNFILED_NAME.casefold())
    if name.casefold() in taken:
        raise HTTPException(status_code=409, detail='已有同名文件夹，请换一个名称')


def _folder_payload(key, name, *, run_count=0, last_used=None, created_at=None):
    return {'key': key, 'name': _folder_title(key, name), 'runCount': run_count,
            'lastUsedAt': last_used or created_at, 'createdAt': created_at, 'system': key == UNFILED_FOLDER_KEY}


def list_folders(user):
    """Output folders for the workspace picker, most recently used first; 未归档 last."""
    store = get_state_store()
    with store.connection() as connection:
        ranked = _ranked_history('h.user_id=? AND h.action_id IS NULL')
        usage = {row['group_key']: row for row in connection.execute(
            f'''WITH {ranked}
               SELECT group_key, COUNT(*) AS run_count, MAX(created_at) AS last_used
               FROM ranked WHERE latest=1 GROUP BY group_key''', (user.id,))}
        rows = connection.execute(
            "SELECT group_key,name,created_at FROM history_folders WHERE user_id=? AND group_key LIKE 'folder:%'",
            (user.id,)).fetchall()
    names = {row['group_key']: row for row in rows}
    folders = []
    for key in {*names, *usage} - {UNFILED_FOLDER_KEY}:
        row, used = names.get(key), usage.get(key)
        folders.append(_folder_payload(
            key, row['name'] if row else None,
            run_count=used['run_count'] if used else 0,
            last_used=used['last_used'] if used else None,
            created_at=row['created_at'] if row else None,
        ))
    folders.sort(key=lambda folder: (folder['lastUsedAt'] or 0, folder['key']), reverse=True)
    unfiled_row, unfiled_used = names.get(UNFILED_FOLDER_KEY), usage.get(UNFILED_FOLDER_KEY)
    folders.append(_folder_payload(
        UNFILED_FOLDER_KEY, unfiled_row['name'] if unfiled_row else None,
        run_count=unfiled_used['run_count'] if unfiled_used else 0,
        last_used=unfiled_used['last_used'] if unfiled_used else None,
    ))
    return {'folders': folders, 'unfiledKey': UNFILED_FOLDER_KEY}


def create_folder(user, name):
    name = _clean_name(name)
    now = time.time()
    key = 'folder:' + secrets.token_hex(6)
    with get_state_store().transaction() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM history_folders WHERE user_id=? AND group_key LIKE 'folder:%'", (user.id,),
        ).fetchone()[0]
        if count >= MAX_FOLDERS_PER_USER:
            raise HTTPException(status_code=409, detail=f'文件夹数量已达上限（{MAX_FOLDERS_PER_USER} 个），请先删除不用的文件夹')
        _assert_name_free(connection, user.id, name)
        connection.execute('INSERT INTO history_folders(user_id,group_key,name,created_at,updated_at) VALUES(?,?,?,?,?)',
                           (user.id, key, name, now, now))
    return _folder_payload(key, name, created_at=now)


def rename_group(user, group_key, name):
    """Rename an output folder, or give an AI 导演 group a display name."""
    name = _clean_name(name)
    now = time.time()
    is_folder = _is_folder_key(group_key)
    if not is_folder and not group_key.startswith(('conversation:', 'plan:')):
        raise HTTPException(status_code=400, detail='历史分组标识无效')
    with get_state_store().transaction() as connection:
        exists = connection.execute('SELECT 1 FROM history_folders WHERE user_id=? AND group_key=?',
                                    (user.id, group_key)).fetchone() is not None
        if is_folder:
            if not exists and group_key != UNFILED_FOLDER_KEY:
                raise HTTPException(status_code=404, detail='文件夹不存在或已删除')
            _assert_name_free(connection, user.id, name, except_key=group_key)
        elif connection.execute('SELECT 1 FROM agent_run_history WHERE user_id=? AND group_key=? LIMIT 1',
                                (user.id, group_key)).fetchone() is None:
            raise HTTPException(status_code=404, detail='历史记录不存在或已删除')
        connection.execute('''INSERT INTO history_folders(user_id,group_key,name,created_at,updated_at) VALUES(?,?,?,?,?)
            ON CONFLICT(user_id,group_key) DO UPDATE SET name=excluded.name,updated_at=excluded.updated_at''',
                           (user.id, group_key, name, now, now))
    return {'key': group_key, 'name': name}


def _refile_live_runs(user_id, run_ids, folder_key):
    # Runs held in memory are written back in full by the scheduler, so the
    # live copy must carry the new folder too.
    for run_id in run_ids:
        run = video_service.agent_runs.get(run_id)
        if run is not None and run.userId == user_id:
            run.folderKey = folder_key


def _refile_stored_runs(connection, user_id, run_ids, target_key):
    stored_key = None if target_key == UNFILED_FOLDER_KEY else target_key
    for run_id in run_ids:
        if stored_key:
            connection.execute("UPDATE agent_runs SET payload=json_set(payload,'$.folderKey',?) WHERE id=? AND user_id=?",
                               (stored_key, run_id, user_id))
        else:
            connection.execute("UPDATE agent_runs SET payload=json_remove(payload,'$.folderKey') WHERE id=? AND user_id=?",
                               (run_id, user_id))
        connection.execute('UPDATE agent_run_history SET group_key=? WHERE run_id=? AND user_id=? AND action_id IS NULL',
                           (target_key, run_id, user_id))
    return stored_key


def move_runs(user, run_ids, target_key):
    """File directly submitted runs under another output folder."""
    run_ids = list(dict.fromkeys(str(run_id) for run_id in run_ids))
    store = get_state_store()
    if not store.history_folder_exists(user.id, target_key):
        raise HTTPException(status_code=404, detail='目标文件夹不存在或已删除')
    with store.transaction() as connection:
        marks = ','.join('?' for _ in run_ids)
        owned = {row['run_id']: row['action_id'] for row in connection.execute(
            f'SELECT run_id,action_id FROM agent_run_history WHERE user_id=? AND run_id IN ({marks})',
            (user.id, *run_ids))}
        if len(owned) != len(run_ids):
            raise HTTPException(status_code=404, detail='部分记录不存在或已删除，请刷新后重试')
        if any(owned.values()):
            raise HTTPException(status_code=400, detail='AI 导演生成的镜头属于它的方案，不能移动到其他文件夹')
        stored_key = _refile_stored_runs(connection, user.id, run_ids, target_key)
    _refile_live_runs(user.id, run_ids, stored_key)
    return {'moved': len(run_ids), 'folderKey': target_key}


def _selected_attempts(connection, user_id, group_key, run_ids):
    # Only representatives of cards in this folder may select a retry chain.
    # Rank workspace chains across folders so stale cards can't delete a chain
    # whose visible result has since been moved.
    scope = 'h.user_id=:user_id AND ' + (
        'h.action_id IS NULL' if _is_folder_key(group_key) else 'h.group_key=:group_key'
    )
    rows = connection.execute(f'''WITH {_ranked_history(scope)}, selected AS (
        SELECT * FROM ranked WHERE latest=1 AND group_key=:group_key
          AND run_id IN (SELECT value FROM json_each(:run_ids))
    )
    SELECT s.run_id AS selected_id, h.run_id, h.action_id, h.shot_index
    FROM selected s JOIN agent_run_history h ON h.user_id=s.user_id AND h.action_id IS s.action_id
        AND CASE WHEN s.action_id IS NULL
            THEN COALESCE(h.retry_root_id,h.run_id)=COALESCE(s.retry_root_id,s.run_id)
            ELSE h.group_key=s.group_key AND h.shot_index=s.shot_index END''',
        {'user_id': user_id, 'group_key': group_key, 'run_ids': json.dumps(run_ids)}).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail='选中的记录已不在这个文件夹，请刷新后重试')
    if {row['selected_id'] for row in rows} != set(run_ids):
        raise HTTPException(status_code=409, detail='部分选中的记录已变化，请刷新后重试')
    return rows


async def delete_group_runs(user, group_key, run_ids):
    """Delete the selected cards and their attempts, with no partial record deletion."""
    run_ids = list(dict.fromkeys(run_ids))
    store = get_state_store()

    def load_selection():
        with store.connection() as connection:
            return _selected_attempts(connection, user.id, group_key, run_ids)

    selected = await run_blocking('history_delete_selection', load_selection)
    attempt_ids = {row['run_id'] for row in selected}
    plan_shots = {}
    for row in selected:
        if row['action_id']:
            plan_shots.setdefault(row['action_id'], set()).add(row['shot_index'])

    def validate_selection(connection):
        current = _selected_attempts(connection, user.id, group_key, run_ids)
        if attempt_ids != {row['run_id'] for row in current}:
            raise HTTPException(status_code=409, detail='选中的任务有新的进展，请刷新后重试')
        for action_id, indexes in plan_shots.items():
            row = connection.execute(
                'SELECT status,payload FROM studio_agent_actions WHERE id=? AND user_id=?', (action_id, user.id),
            ).fetchone()
            if row and row['status'] == studio_actions.STATUS_RUNNING and any(
                shot['index'] in indexes and shot['status'] == 'waiting'
                for shot in json.loads(row['payload']).get('shots', [])
            ):
                raise HTTPException(status_code=409, detail='所选镜头正在等待提交，请停止自动重试后再删除')

    async with AsyncExitStack() as locks:
        for action_id in sorted(plan_shots):
            await locks.enter_async_context(studio_actions.plan_lock(action_id))
        await run_blocking('history_delete_cards', video_service.delete_history_runs,
                           sorted(attempt_ids), user, validate_selection)
    return {'deleted': len(run_ids), 'runIds': sorted(attempt_ids)}


def delete_folder(user, group_key, *, authorize=None):
    """Remove an output folder; its records are kept and move to 未归档."""
    if not _is_folder_key(group_key) or group_key == UNFILED_FOLDER_KEY:
        raise HTTPException(status_code=400, detail='该文件夹不能删除')
    store = get_state_store()
    with store.transaction() as connection:
        video_service.current_submission_user(store, user, connection)
        if authorize:
            authorize(connection)
        if connection.execute('SELECT 1 FROM history_folders WHERE user_id=? AND group_key=?',
                              (user.id, group_key)).fetchone() is None:
            raise HTTPException(status_code=404, detail='文件夹不存在或已删除')
        run_ids = [row['run_id'] for row in connection.execute(
            'SELECT run_id FROM agent_run_history WHERE user_id=? AND group_key=? AND action_id IS NULL',
            (user.id, group_key))]
        _refile_stored_runs(connection, user.id, run_ids, UNFILED_FOLDER_KEY)
        connection.execute('DELETE FROM history_folders WHERE user_id=? AND group_key=?', (user.id, group_key))
    _refile_live_runs(user.id, run_ids, None)
    return {'moved': len(run_ids)}

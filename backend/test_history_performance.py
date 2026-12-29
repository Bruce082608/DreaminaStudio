import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend import app_config, history_service, main, runtime_state, video_service
from backend.schemas import AgentRun, AgentRunScene, Shot, UserRecord
from backend.state_store import StateStore


class HistoryPerformanceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = StateStore(Path(self.temp.name) / 'state.sqlite3')
        for module in (app_config, history_service, video_service, video_service.agent_service):
            mock = patch.object(module, 'get_state_store', return_value=self.store)
            mock.start()
            self.addCleanup(mock.stop)
        cleanup = patch.object(app_config, 'OUTPUTS_DIR', Path(self.temp.name) / 'outputs')
        cleanup.start()
        self.addCleanup(cleanup.stop)
        self.user = UserRecord(id='history-user', email='history@example.com', name='History', passwordHash='unused', creditBalance=100, createdAt=1)
        self.store.upsert_user(self.user.model_dump())
        self.other = self.user.model_copy(update={'id': 'other', 'email': 'other@example.com'})
        self.store.upsert_user(self.other.model_dump())
        runtime_state.agent_runs.clear()
        runtime_state.shots_db.clear()
        self.addCleanup(runtime_state.agent_runs.clear)
        self.addCleanup(runtime_state.shots_db.clear)

    def run_record(self, index, *, key=None, status='completed', idea=None, created=None, user=None,
                   connection=None, folder=None, retry_root=None):
        user = user or self.user
        run_id = str(index)
        scene = AgentRunScene(id=f'{run_id}-shot', number='01', time='00:00', title='Scene', prompt='full prompt', duration=5,
                              status=status, mediaType='video', videoUrl=f'/api/outputs/{run_id}.mp4' if status == 'completed' else None)
        run = AgentRun(id=run_id, userId=user.id, userEmail=user.email, status=status, stage=status, idea=idea or f'prompt {index}',
                       duration=5, style='电影感', ratio='16:9', taskType='text2video', createdAt=created if created is not None else float(index),
                       updatedAt=time.time(), scenes=[scene], idempotencyKey=key, imageIds=['private-reference'], finalVideoUrl=scene.videoUrl,
                       folderKey=folder, autoRetryRootId=retry_root)
        self.store.upsert_agent_run(run.model_dump(), connection=connection)
        self.store.upsert_shot({'id': scene.id, 'runId': run_id, 'prompt': scene.prompt, 'status': status, 'videoUrl': scene.videoUrl}, connection=connection)
        return run

    def plan(self, action='action-a', conversation='conversation-a', title='Coffee Story'):
        self.store.create_studio_conversation(conversation_id=conversation, user_id=self.user.id, title=title)
        self.store.create_studio_action(action_id=action, user_id=self.user.id, conversation_id=conversation, kind='generation_plan', status='completed',
                                       payload={'title': 'Plan title', 'shots': [{'index': n, 'title': f'镜头{n}'} for n in range(10)]})

    def count_queries(self, function):
        queries = []
        connections = []
        original = self.store._connect
        def connect():
            connection = original()
            connections.append(connection)
            connection.set_trace_callback(queries.append)
            return connection
        with patch.object(self.store, '_connect', side_effect=connect):
            result = function()
        selects = [sql for sql in queries if sql.lstrip().upper().startswith(('SELECT', 'WITH'))]
        return result, len(connections), selects

    def test_cold_legacy_list_uses_two_selects_not_per_row_queries(self):
        with self.store.transaction() as connection:
            for index in range(50): self.run_record(index, connection=connection)
        runs, connections, queries = self.count_queries(lambda: video_service.list_runs(self.user, 50))
        self.assertEqual((len(runs), connections, len(queries)), (50, 2, 2))
        self.assertEqual(runtime_state.agent_runs, {})
        self.assertEqual(runtime_state.shots_db, {})
        self.assertIn('signature=', runs[0].finalVideoUrl)

    def test_page_counts_and_covers_share_one_ranking_of_history(self):
        with self.store.transaction() as connection:
            for index in range(120):
                self.run_record(index, connection=connection, folder=f'folder:f{index % 20}')
        result, _, selects = self.count_queries(lambda: history_service.list_history(self.user, limit=7))
        self.assertEqual((result['total'], len(result['items'])), (20, 7))
        self.assertEqual([len(item['covers']) for item in result['items']], [4] * 7)
        self.assertEqual(sum('FROM agent_run_history ' in sql for sql in selects), 1)
        self.assertLessEqual(len(selects), 2)
        empty = history_service.list_history(self.user, category='failed')
        self.assertEqual(empty['items'], [])
        self.assertEqual(empty['counts'], {'all': 20, 'single': 20, 'director': 0, 'failed': 0})

    def test_cursor_reads_beyond_500_without_duplicates_at_same_timestamp(self):
        with self.store.transaction() as connection:
            for index in range(507): self.run_record(index, created=100, connection=connection, folder=f'folder:f{index}')
        found = []
        cursor = None
        while True:
            page = history_service.list_history(self.user, limit=50, cursor=cursor)
            self.assertEqual(page['total'], 507)
            found.extend(item['id'] for item in page['items'])
            cursor = page['nextCursor']
            if not cursor: break
        self.assertEqual(len(found), 507)
        self.assertEqual(len(set(found)), 507)

    def test_group_is_not_split_by_pages_and_details_include_all_retries(self):
        self.plan()
        with self.store.transaction() as connection:
            for index in range(10):
                self.run_record(index, key=f'studio-plan:action-a:{index}', status='failed', connection=connection)
                self.run_record(index + 100, key=f'studio-plan:action-a:{index}:r1', connection=connection)
            self.run_record(999, connection=connection)
        first = history_service.list_history(self.user, limit=1)
        self.assertEqual((first['items'][0]['kind'], first['items'][0]['id']), ('folder', 'folder:unfiled'))
        second = history_service.list_history(self.user, limit=1, cursor=first['nextCursor'])
        folder = second['items'][0]
        self.assertEqual(folder['id'], 'conversation:conversation-a')
        self.assertEqual(folder['shotCount'], 10)
        self.assertEqual(folder['counts'], {'completed': 10, 'active': 0, 'failed': 0})
        self.assertLessEqual(len(folder['covers']), 4)
        self.assertEqual(history_service.list_history(self.user, category='failed')['total'], 0)
        detail = history_service.get_group(self.user, folder['id'])
        self.assertEqual(len(detail['runs']), 20)
        self.assertEqual(detail['plans'][0]['conversationTitle'], 'Coffee Story')
        self.assertNotIn('imageIds', detail['runs'][0])

    def test_search_filters_and_ownership_apply_across_history(self):
        self.plan(title='Coffee 你好')
        self.run_record(1, key='studio-plan:action-a:0', status='failed')
        self.run_record(2, idea='COFFEE 100%_literal')
        self.run_record(3, idea='COFFEE other', user=self.other)
        self.assertEqual(history_service.list_history(self.user, query='coffee')['counts'], {'all': 2, 'single': 1, 'director': 1, 'failed': 1})
        self.assertEqual(history_service.list_history(self.user, query='100%_')['total'], 1)
        self.assertEqual(history_service.list_history(self.user, query='你好')['total'], 1)
        self.assertEqual(history_service.list_history(self.user, category='single')['total'], 1)
        with self.assertRaises(HTTPException) as caught:
            history_service.get_group(self.other, 'conversation:conversation-a')
        self.assertEqual(caught.exception.status_code, 404)

    def test_folder_and_director_keep_each_rejection_after_success_and_over_50_attempts(self):
        self.plan()
        def record(index, key, *, root=None, user=None):
            run = self.run_record(index, key=key, status='failed', retry_root=root, user=user)
            run.error = ('视频生成失败：生成结果未通过即梦内容审核，请调整提示词或参考素材\n'
                         + '第' + str(index) + '张参考图涉及游戏IP，未通过本次版权审核。\n'
                         + '{"fail_reason":"生成结果未通过即梦内容审核，请调整提示词或参考素材","internal":"private"}')
            self.store.upsert_agent_run(run.model_dump())
        record(1, 'studio-plan:action-a:0')
        self.run_record(2, key='studio-plan:action-a:0:r1')
        group = history_service.get_group(self.user, 'conversation:conversation-a')
        self.assertEqual(group['runs'][1]['error'], '即梦反馈：第1张参考图涉及游戏IP，未通过本次版权审核。')
        for i in range(3, 56):
            record(i, 'studio-single:example:0' + (f':r{i - 3}' if i > 3 else ''))
        self.run_record(56, key='studio-single:example:0:r53')
        record(57, None, root='example', user=self.other)
        record(58, None)
        self.run_record(59, retry_root='58')
        latest, single = history_service.get_group(self.user, 'folder:unfiled')['runs']
        self.assertEqual(len(latest['previousFailures']), 1)
        previous = single['previousFailures']
        self.assertEqual([p['attempt'] for p in previous], list(range(53, 0, -1)))
        self.assertIn('第3张', previous[-1]['error'])
        self.assertIn('第55张', previous[0]['error'])
        self.assertNotIn('private', str(previous))

    def test_archive_selection_stays_bound_to_owner_shot_and_saved_order(self):
        self.plan()
        self.run_record(1, key='studio-plan:action-a:0')
        self.run_record(2, key='studio-plan:action-a:0:r1')
        self.run_record(3, key='studio-plan:action-a:1')
        self.run_record(4, key='studio-plan:action-a:2')
        self.run_record(5, key='studio-plan:action-a:3')
        self.run_record(6, key='studio-plan:action-a:4')
        payload = {'videoOrder': [1, 0, 2, 3, 4], 'shots': [
            {'index': 0, 'runId': '2', 'preferredRunId': '1', 'outcome': 'succeeded'},
            {'index': 1, 'runId': '3', 'outcome': 'succeeded'},
            {'index': 2, 'runId': '4', 'preferredRunId': '1', 'outcome': 'succeeded'},
            {'index': 3, 'runId': '5', 'preferredRunId': 'gone', 'reselectTake': True},
            {'index': 4, 'runId': '6', 'preferredRunId': 'other-account-id', 'outcome': 'succeeded'},
        ]}
        self.store.update_studio_action('action-a', payload=payload)
        group = history_service.get_group(self.user, 'conversation:conversation-a')
        self.assertEqual(len(group['runs']), 6)
        shots = group['plans'][0]['shots']
        self.assertEqual([s.get('videoPosition') for s in shots], [2, 1, 3, 4, 5])
        self.assertEqual([s.get('preferredRunId') for s in shots[:2]], ['1', '3'])
        for shot in shots[2:]:
            self.assertTrue(shot.get('reselectTake'))
            self.assertNotIn('preferredRunId', shot)
        self.assertNotIn('other-account-id', str(group))

    def test_adopted_trial_is_signed_only_for_that_users_matching_video_take(self):
        self.plan()
        shots = []
        for i in range(4):
            self.run_record(i, key=f'studio-plan:action-a:{i}')
            self.run_record(100 + i, key=f'studio-take:action-a:{i}:nonce-{i}', user=self.other if i == 1 else self.user)
            nonce = f'nonce-{i}' if i != 2 else 'stale'
            shots.append({'index': i, 'runId': str(i), 'preferredRunId': str(100 + i), 'outcome': 'succeeded',
                          'takes': [{'kind': 'video' if i != 3 else 'frame', 'nonce': nonce, 'runId': str(100 + i)}]})
        self.store.update_studio_action('action-a', payload={'shots': shots})
        group = history_service.get_group(self.user, 'conversation:conversation-a')
        self.assertEqual(len(group['runs']), 4, 'Trial files stay in their own folder')
        first, *missing = group['plans'][0]['shots']
        self.assertEqual(first.get('preferredRunId'), '100')
        self.assertEqual(first['preferredTake']['id'], '100')
        self.assertIn('100.mp4', first['preferredTake']['finalVideoUrl'])
        self.assertNotIn('imageIds', first['preferredTake'])
        for summary in missing:
            self.assertTrue(summary.get('reselectTake'))
            self.assertNotIn('preferredRunId', summary)
            self.assertNotIn('preferredTake', summary)

    def test_trial_lookup_cost_is_bounded_by_selections_not_the_entire_account(self):
        with self.store.transaction() as db:
            db.executemany("""INSERT INTO agent_runs(id,user_id,status,stage,created_at,updated_at,payload)
                VALUES (?,?,'completed','completed',0,0,'{}')""",
                [(f'unrelated-{n}', self.user.id) for n in range(1000)])
            self.run_record(1, key='studio-take:a:0:pick', connection=db)
            selected = {'index': 0, 'preferredRunId': '1', 'takes': [{'kind': 'video', 'runId': '1', 'nonce': 'pick'}]}
            # Count VM instructions, independent of CPU speed and OS timer resolution.
            steps = []
            db.set_progress_handler(lambda: steps.append(1), 100)
            try:
                rows = history_service._selected_trial_rows(db, self.user.id, {'a': {'payload': {'shots': [selected]}}})
            finally:
                db.set_progress_handler(None, 0)
        self.assertEqual([row['id'] for row in rows], ['1'])
        self.assertLess(len(steps), 20)

    def test_previous_success_remains_downloadable_after_later_failure(self):
        self.plan()
        self.run_record(1, key='studio-plan:action-a:0')
        self.run_record(2, key='studio-plan:action-a:0:r1', status='failed')
        folder = history_service.list_history(self.user)['items'][0]
        self.assertEqual(folder['counts']['failed'], 1)
        self.assertEqual(folder['downloadCount'], 1)

    def test_deleted_conversation_and_missing_plan_keep_history_accessible(self):
        self.plan()
        self.run_record(1, key='studio-plan:action-a:0')
        self.store.delete_studio_conversation(conversation_id='conversation-a', user_id=self.user.id)
        page = history_service.list_history(self.user)
        self.assertEqual(page['items'][0]['title'], 'Plan title')
        self.assertEqual(len(history_service.get_group(self.user, 'conversation:conversation-a')['runs']), 1)
        self.run_record(2, key='studio-plan:unknown-action:0')
        self.assertEqual(history_service.list_history(self.user)['items'][0]['id'], 'plan:unknown-action')

    def test_cursor_rejects_different_scope_invalid_numbers_and_bad_encoding(self):
        self.run_record(1, folder='folder:f1')
        self.run_record(2, folder='folder:f2')
        cursor = history_service.list_history(self.user, limit=1)['nextCursor']
        for args in ({'cursor': cursor, 'category': 'single'}, {'cursor': cursor, 'query': 'new'}, {'cursor': '%%%'}):
            with self.assertRaises(HTTPException): history_service.list_history(self.user, **args)
        with self.assertRaises(HTTPException): history_service.list_history(self.other, cursor=cursor)

    def test_deletion_and_new_insert_do_not_repeat_cursor_pages(self):
        for i in range(1, 5): self.run_record(i, folder=f'folder:f{i}')
        first = history_service.list_history(self.user, limit=2)
        self.store.delete_agent_run('3')
        self.run_record(5, created=time.time() + 100, folder='folder:f5')
        second = history_service.list_history(self.user, limit=2, cursor=first['nextCursor'])
        self.assertEqual([item['id'] for item in second['items']], ['folder:f2', 'folder:f1'])
        with self.store.connection() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM agent_run_history WHERE run_id='3'").fetchone())

    def test_history_migration_is_repeatable_and_backfills_existing_runs(self):
        self.run_record(1)
        with self.store.transaction() as conn:
            conn.execute('DROP TABLE agent_run_history')
            conn.execute("DELETE FROM schema_metadata WHERE key='history-index-v2'")
            conn.execute('PRAGMA user_version=10')
        restored = StateStore(self.store.database_path)
        restored = StateStore(restored.database_path)
        with restored.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM agent_run_history').fetchone()[0], 1)
        self.assertEqual(restored.database_info()['user_version'], 15)

    def test_live_snapshot_wins_and_read_does_not_write(self):
        run = self.run_record(1, status='queued')
        runtime_state.agent_runs[run.id] = run.model_copy(update={'status': 'generating'})
        runtime_state.shots_db[run.scenes[0].id] = Shot(id=run.scenes[0].id, prompt='live', status='generating', progress=30)
        page, _, queries = self.count_queries(lambda: history_service.list_history(self.user))
        self.assertEqual(page['items'][0]['covers'][0]['status'], 'generating')
        self.assertEqual(page['items'][0]['counts']['active'], 1)
        # One shared page query, then one batch for the cover shots.
        self.assertEqual(len(queries), 2)

    def test_list_conversations_does_not_select_message_blob(self):
        self.plan()
        result, _, queries = self.count_queries(lambda: self.store.list_studio_conversations(user_id=self.user.id))
        self.assertNotIn('messages', result[0])
        self.assertNotIn('SELECT *', queries[0])

    def test_endpoints_require_authentication_and_validate_pagination(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        self.assertEqual(client.get('/agent/history').status_code, 401)
        from backend import deps
        with patch.object(deps, 'get_state_store', return_value=self.store):
            headers = {'Authorization': 'Bearer ' + main.create_auth_token(self.user.email)}
            self.assertEqual(client.get('/agent/history?limit=51', headers=headers).status_code, 422)
            response = client.get('/agent/history', headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['items'], [])

    def test_direct_runs_group_by_output_folder_and_unfiled(self):
        folder = history_service.create_folder(self.user, '  产品  广告 ')
        self.assertEqual(folder['name'], '产品 广告')
        self.run_record(1, folder=folder['key'])
        self.run_record(2, folder=folder['key'], status='failed')
        self.run_record(3)
        self.run_record(4, folder=folder['key'], user=self.other)
        page = history_service.list_history(self.user)
        self.assertEqual(page['counts'], {'all': 2, 'single': 2, 'director': 0, 'failed': 1})
        by_id = {item['id']: item for item in page['items']}
        self.assertEqual(by_id[folder['key']]['title'], '产品 广告')
        self.assertEqual(by_id[folder['key']]['shotCount'], 2)
        self.assertEqual(by_id[folder['key']]['counts'], {'completed': 1, 'active': 0, 'failed': 1})
        self.assertEqual(by_id[folder['key']]['downloadCount'], 1)
        self.assertEqual(by_id['folder:unfiled']['title'], '未归档')
        self.assertTrue(by_id['folder:unfiled']['system'])
        self.assertEqual(history_service.list_history(self.user, query='广告')['total'], 1)
        detail = history_service.get_group(self.user, folder['key'])
        self.assertEqual((detail['kind'], detail['title'], detail['total']), ('folder', '产品 广告', 2))
        self.assertEqual([run['id'] for run in detail['runs']], ['2', '1'])
        self.assertEqual([run['id'] for run in history_service.get_group(self.user, folder['key'], limit=1, offset=1)['runs']], ['1'])

    def test_workspace_retries_collapse_before_pagination_and_track_latest_progress(self):
        key = 'folder:unfiled'
        idea = '相同的提示词'
        self.run_record(1, status='failed', idea=idea)
        self.run_record(2, idea=idea)
        with self.store.transaction() as connection:
            for attempt in range(3, 54):
                self.run_record(attempt, status='failed', idea=idea, retry_root='1', connection=connection)
            self.store.set_agent_run_retry('1', '53', True, None, connection=connection)

        detail = history_service.get_group(self.user, key, limit=1)
        self.assertEqual(detail['total'], 2)
        self.assertEqual(detail['counts'], {'completed': 1, 'active': 1, 'failed': 0})
        self.assertEqual([run['id'] for run in detail['runs']], ['53'])
        self.assertTrue(detail['runs'][0]['retryPending'])
        self.assertEqual([run['id'] for run in history_service.get_group(self.user, key, limit=1, offset=1)['runs']], ['2'])
        folder = history_service.list_history(self.user)['items'][0]
        self.assertEqual(folder['shotCount'], 2)
        self.assertEqual(folder['counts'], detail['counts'])
        self.assertEqual([run['id'] for run in folder['covers']], ['2', '53'])
        self.assertEqual(history_service.list_history(self.user, category='failed')['total'], 0)
        self.assertEqual(history_service.list_folders(self.user)['folders'][-1]['runCount'], 2)

        self.store.finish_agent_run_retry('53', '余额不足')
        self.assertEqual(history_service.get_group(self.user, key)['counts']['failed'], 1)
        self.run_record(54, status='generating', idea=idea, retry_root='1')
        self.assertEqual(history_service.get_group(self.user, key)['runs'][0]['id'], '54')
        self.run_record(54, status='completed', idea=idea, retry_root='1')
        self.run_record(55, status='failed', idea=idea, retry_root='1')
        success = history_service.get_group(self.user, key)
        self.assertEqual([(run['id'], run['status']) for run in success['runs']], [('54', 'completed'), ('2', 'completed')])
        self.assertEqual(history_service.list_history(self.user, category='failed')['total'], 0)

    def test_retry_group_backfill_preserves_membership_after_moving_visible_result(self):
        folder = history_service.create_folder(self.user, '成片')
        self.run_record(1, status='failed')
        self.run_record(2, retry_root='1')
        with self.store.transaction() as connection:
            connection.execute('ALTER TABLE agent_run_history DROP COLUMN retry_root_id')
        restored = StateStore(self.store.database_path)
        with restored.connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT retry_root_id FROM agent_run_history WHERE run_id='2'"
            ).fetchone()[0], '1')
        history_service.move_runs(self.user, ['2'], folder['key'])
        self.assertEqual(history_service.get_group(self.user, 'folder:unfiled')['runs'], [])
        self.assertEqual([run['id'] for run in history_service.get_group(self.user, folder['key'])['runs']], ['2'])
        self.assertEqual(self.store.get_agent_run('1')['status'], 'failed')

    def test_batch_delete_removes_retry_chains_and_rejects_busy_or_foreign_selection_atomically(self):
        self.run_record(1, status='failed')
        self.run_record(2, retry_root='1')
        self.run_record(3)
        self.run_record(4, status='generating')
        self.run_record(5, user=self.other)
        client = TestClient(main.app)
        self.addCleanup(client.close)
        path = '/agent/history/delete'
        body = {'runIds': ['2', '3'], 'groupKey': 'folder:unfiled'}
        self.assertEqual(client.post(path, json=body).status_code, 401)
        from backend import deps
        with patch.object(deps, 'get_state_store', return_value=self.store):
            headers = {'Authorization': 'Bearer ' + main.create_auth_token(self.user.email)}
            for blocked in ('4', '5'):
                response = client.post(path, json={**body, 'runIds': ['2', blocked]}, headers=headers)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self.store.get_agent_run('2')['status'], 'completed')
            response = client.post(path, json=body, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'deleted': 2, 'runIds': ['1', '2', '3']})
        self.assertEqual([run['id'] for run in history_service.get_group(self.user, 'folder:unfiled')['runs']], ['4'])
        self.assertEqual(self.store.get_agent_run('5')['userId'], self.other.id)

    def test_batch_delete_in_director_folder_preserves_unselected_shots(self):
        self.plan()
        self.run_record(1, key='studio-plan:action-a:0', status='failed')
        self.run_record(2, key='studio-plan:action-a:0:r1')
        self.run_record(3, key='studio-plan:action-a:1')
        client = TestClient(main.app)
        self.addCleanup(client.close)
        from backend import deps
        group = 'conversation:conversation-a'
        with patch.object(deps, 'get_state_store', return_value=self.store):
            headers = {'Authorization': 'Bearer ' + main.create_auth_token(self.user.email)}
            response = client.post('/agent/history/delete', json={'runIds': ['2'], 'groupKey': group}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'deleted': 1, 'runIds': ['1', '2']})
        self.assertEqual([run['id'] for run in history_service.get_group(self.user, group)['runs']], ['3'])

    def test_empty_folders_are_listed_and_selectable(self):
        folder = history_service.create_folder(self.user, '空文件夹')
        page = history_service.list_history(self.user)
        self.assertEqual([(item['id'], item['shotCount'], item['covers']) for item in page['items']], [(folder['key'], 0, [])])
        self.assertEqual(history_service.list_history(self.user, category='failed')['total'], 0)
        self.assertEqual(history_service.get_group(self.user, folder['key'])['runs'], [])
        self.assertEqual(history_service.get_group(self.user, 'folder:unfiled')['total'], 0)
        folders = history_service.list_folders(self.user)['folders']
        self.assertEqual([item['key'] for item in folders], [folder['key'], 'folder:unfiled'])
        self.assertEqual(history_service.list_folders(self.other)['folders'][0]['key'], 'folder:unfiled')
        with self.assertRaises(HTTPException) as caught:
            history_service.get_group(self.other, folder['key'])
        self.assertEqual(caught.exception.status_code, 404)

    def test_folder_names_are_validated_and_unique(self):
        history_service.create_folder(self.user, 'Shots')
        for name, status in (('shots', 409), ('未归档', 409), ('   ', 400), ('x' * 61, 400)):
            with self.assertRaises(HTTPException) as caught:
                history_service.create_folder(self.user, name)
            self.assertEqual(caught.exception.status_code, status)
        self.assertEqual(history_service.create_folder(self.other, 'Shots')['name'], 'Shots')

    def test_rename_covers_folders_unfiled_and_director_groups(self):
        folder = history_service.create_folder(self.user, '旧名')
        self.plan()
        self.run_record(1, key='studio-plan:action-a:0')
        self.run_record(2)
        history_service.rename_group(self.user, folder['key'], '新名')
        history_service.rename_group(self.user, 'folder:unfiled', '散件')
        history_service.rename_group(self.user, 'conversation:conversation-a', '咖啡广告终版')
        titles = {item['id']: item['title'] for item in history_service.list_history(self.user)['items']}
        self.assertEqual(titles, {folder['key']: '新名', 'folder:unfiled': '散件', 'conversation:conversation-a': '咖啡广告终版'})
        self.assertEqual(history_service.get_group(self.user, 'conversation:conversation-a')['title'], '咖啡广告终版')
        self.assertEqual(history_service.list_history(self.user, query='终版')['total'], 1)
        # 未归档 was renamed, so its default name is free again.
        self.assertEqual(history_service.create_folder(self.user, '未归档')['name'], '未归档')
        for key, status in (('folder:missing', 404), ('conversation:nope', 404), ('run:1', 400)):
            with self.assertRaises(HTTPException) as caught:
                history_service.rename_group(self.user, key, '名字')
            self.assertEqual(caught.exception.status_code, status)
        with self.assertRaises(HTTPException) as caught:
            history_service.rename_group(self.other, folder['key'], '抢名')
        self.assertEqual(caught.exception.status_code, 404)

    def test_move_refiles_direct_runs_and_survives_later_saves(self):
        folder = history_service.create_folder(self.user, '目标')
        self.plan()
        run = self.run_record(1)
        self.run_record(2, key='studio-plan:action-a:0')
        self.run_record(3, user=self.other)
        runtime_state.agent_runs[run.id] = run
        self.assertEqual(history_service.move_runs(self.user, ['1', '1'], folder['key'])['moved'], 1)
        self.assertEqual(run.folderKey, folder['key'])
        self.assertEqual(self.store.get_agent_run('1')['folderKey'], folder['key'])
        # A later full save of the run keeps it in the folder.
        self.store.upsert_agent_run(self.store.get_agent_run('1'))
        self.assertEqual([item['id'] for item in history_service.get_group(self.user, folder['key'])['runs']], ['1'])
        history_service.move_runs(self.user, ['1'], 'folder:unfiled')
        self.assertIsNone(run.folderKey)
        self.assertNotIn('folderKey', self.store.get_agent_run('1'))
        for run_ids, target, status in ((['2'], folder['key'], 400), (['3'], folder['key'], 404),
                                        (['1'], 'folder:missing', 404), (['1', 'gone'], folder['key'], 404)):
            with self.assertRaises(HTTPException) as caught:
                history_service.move_runs(self.user, run_ids, target)
            self.assertEqual(caught.exception.status_code, status)

    def test_delete_folder_keeps_records_in_unfiled(self):
        folder = history_service.create_folder(self.user, '临时')
        run = self.run_record(1, folder=folder['key'])
        runtime_state.agent_runs[run.id] = run
        self.assertEqual(history_service.delete_folder(self.user, folder['key']), {'moved': 1})
        self.assertIsNone(run.folderKey)
        page = history_service.list_history(self.user)
        self.assertEqual([(item['id'], item['shotCount']) for item in page['items']], [('folder:unfiled', 1)])
        for key, status in (('folder:unfiled', 400), (folder['key'], 404), ('conversation:x', 400)):
            with self.assertRaises(HTTPException) as caught:
                history_service.delete_folder(self.user, key)
            self.assertEqual(caught.exception.status_code, status)

    def test_folder_endpoints_round_trip(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        self.assertEqual(client.get('/agent/folders').status_code, 401)
        from backend import deps
        with patch.object(deps, 'get_state_store', return_value=self.store):
            headers = {'Authorization': 'Bearer ' + main.create_auth_token(self.user.email)}
            created = client.post('/agent/folders', json={'name': '接口文件夹'}, headers=headers)
            self.assertEqual(created.status_code, 201)
            key = created.json()['key']
            self.run_record(1)
            moved = client.post('/agent/history/move', json={'runIds': ['1'], 'folderKey': key}, headers=headers)
            self.assertEqual(moved.json(), {'moved': 1, 'folderKey': key})
            renamed = client.patch('/agent/history/group', json={'key': key, 'name': '改名'}, headers=headers)
            self.assertEqual(renamed.json(), {'key': key, 'name': '改名'})
            listed = client.get('/agent/folders', headers=headers).json()['folders']
            self.assertEqual([(item['key'], item['name'], item['runCount']) for item in listed],
                             [(key, '改名', 1), ('folder:unfiled', '未归档', 0)])
            group = client.get('/agent/history/group', params={'key': key, 'limit': 10}, headers=headers).json()
            self.assertEqual((group['title'], group['total']), ('改名', 1))
            self.assertEqual(client.post('/agent/folders', json={'name': ''}, headers=headers).status_code, 422)
            self.assertEqual(client.delete('/agent/folders', params={'key': key}, headers=headers).json(), {'moved': 1})

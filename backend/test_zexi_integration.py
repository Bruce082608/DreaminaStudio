"""Zexi in the studio: permissions, accounting and restart-safe queue routing."""
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.test_video_container import MP4_BYTES
from backend import agent_service, billing, main, video_service, zexi_settings
from backend.billing_service import calculate_external_provider_credit_cost
from backend.dreamina_capabilities import GenerationRequest
from backend.model_availability import set_model_availability
from backend.provider_errors import ExternalProviderError, ExternalTaskPending
from backend.jimeng_cli import JimengCliSubmissionUncertain
from backend.test_studio_actions import AcceptingScheduler
from backend.test_studio_agent import IsolatedDataMixin
from backend.zexi_catalog import ZEXI_VIDEO_SPECS
from backend.zexi_pricing import ZEXI_PRICING, zexi_cost_yuan

MODEL = 'zexi_seedance-select-mini'
KEY = 'test-key-for-zexi-select'
ADMIN = '/admin/providers/zexi'
CLIENT = httpx.AsyncClient


def transport(handler):
    return patch.object(httpx, 'AsyncClient', lambda **kw: CLIENT(transport=httpx.MockTransport(handler), **kw))


class ZexiPricingTest(unittest.TestCase):
    def test_all_resolutions_have_positive_quotes(self):
        self.assertEqual(set(ZEXI_VIDEO_SPECS), set(ZEXI_PRICING))
        pricing = billing.GenerationPricing()
        for model, spec in ZEXI_VIDEO_SPECS.items():
            for resolution in spec['resolutions']:
                with self.subTest(model=model, resolution=resolution):
                    req = GenerationRequest(task_type='text2video', prompt='a lake', model=model,
                                            resolution=resolution, ratio='16:9', duration=5)
                    self.assertGreaterEqual(calculate_external_provider_credit_cost(req, pricing), 10)

    def test_units_reference_tiers_and_served_model(self):
        def cost(model, seconds=0, usage=None):
            return zexi_cost_yuan('zexi_' + model, '720p', '16:9', 5, seconds, usage)
        self.assertAlmostEqual(cost('seedance-select-2.5'), 3.78)
        self.assertAlmostEqual(cost('seedance-select-2.5', 12), 4.08)
        self.assertAlmostEqual(cost('seedance-select-2.5', 12, {'billing_seconds': 4}), 3.264)
        self.assertAlmostEqual(cost('minimax-h3'), 1)
        self.assertAlmostEqual(cost('happywan', 2.49), 2.10)
        self.assertAlmostEqual(cost('happywan', 2.5), 2.40)
        self.assertAlmostEqual(cost('wan3.0-video', 2.49), 1.92)
        self.assertAlmostEqual(cost('wan3.0-video-prime', 3, {'billing_seconds': 8, 'served_model': 'wan3.0-video'}), 1.92)
        self.assertAlmostEqual(cost('doubao-seedance-2-0-fast-260128'), 1.5984)
        self.assertAlmostEqual(cost('doubao-seedance-2-0-fast-260128', 0, {'total_tokens': 10000}), .148)


class ZexiIntegrationTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    def enter(self, context):
        """``enterContext`` needs Python 3.11; production and CI run 3.10."""
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        for state in (main.agent_run_idempotency, main.shots_db, zexi_settings._paused):
            state.clear()
            self.addCleanup(state.clear)
        self.scheduler = AcceptingScheduler()
        self.enter(patch.object(agent_service, 'generation_scheduler', self.scheduler))
        self.enter(patch.dict(os.environ, ZEXI_API_KEY='', ZEXI_SELECT_API_KEY=''))
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.user = self.add_user('zexi-user', 'zexi-user@example.com', balance=500)
        self.account = next(a for a in agent_service.external_provider_accounts() if a.backend == 'zexi')
        self.payload = main.AgentCreatePayload(taskType='text2video', idea='海面上有一艘船', duration=5,
                                                ratio='16:9', jimengModel=MODEL, resolution='720p')
        set_model_availability(MODEL, True)

    def balance(self):
        return main.load_users()[self.user.email].creditBalance

    def test_super_admin_key_is_write_only_and_group_scoped(self):
        def auth(user):
            return {'Authorization': 'Bearer ' + main.create_auth_token(user.email)}
        self.assertEqual(self.client.get(ADMIN, headers=auth(self.user)).status_code, 403)
        admin = self.add_user('zexi-owner', 'zexi-owner@example.com', role='super_admin')
        headers = auth(admin)
        result = self.client.put(ADMIN, json={'group': 'select', 'apiKey': KEY}, headers=headers)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn(KEY, result.text)
        self.assertEqual(zexi_settings.zexi_api_key(MODEL), KEY)
        def handler(request):
            self.assertEqual(request.method, 'GET')
            self.assertEqual(request.url.path, '/v1/models')
            self.assertEqual(request.headers['Authorization'], 'Bearer ' + KEY)
            return httpx.Response(200, json={'data': [
                {'id': 'seedance-select-mini', 'input_schema_refs': [{'operation': 'videos.create', 'status': 'available'}]},
                {'id': 'seedance-select-fast', 'input_schema_refs': [{'operation': 'videos.create', 'status': 'unavailable'}]},
                {'id': 'happywan'},
            ]})
        with transport(handler):
            result = self.client.post(ADMIN + '/check', json={'group': 'select'}, headers=headers)
        self.assertCountEqual(result.json()['allowedModels'], [MODEL, 'zexi_seedance-select-fast'])
        self.assertEqual(result.json()['schemaModels'], [MODEL])
        self.assertFalse(zexi_settings.model_configured('zexi_seedance-select-2.5'))
        self.assertTrue(self.client.get('/models/availability').json()['enabled'][MODEL])
        self.client.put(ADMIN, json={'group': 'select', 'clearApiKey': True}, headers=headers)
        self.assertFalse(self.client.get('/models/availability').json()['enabled'][MODEL])

    async def test_rejection_before_charge_and_single_refund(self):
        with self.assertRaises(HTTPException) as error:
            await video_service.create_run(self.payload, self.user)
        self.assertEqual(error.exception.status_code, 503)
        zexi_settings.save_group('select', KEY)
        zexi_settings.pause_zexi_lane(MODEL, '401', 'denied')
        with self.assertRaises(HTTPException):
            await video_service.create_run(self.payload, self.user)
        self.assertEqual(self.balance(), 500)
        zexi_settings.save_group('select', KEY)
        run = await video_service.create_run(self.payload, self.user, idempotency_key='once')
        same = await video_service.create_run(self.payload, self.user, idempotency_key='once')
        self.assertEqual(run.id, same.id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual((run.creditCost, run.stage, self.balance()), (27, 'zexi_queued', 473))
        task = self.scheduler.tasks[0]
        self.assertEqual(task.provider, 'zexi')
        await agent_service.handle_generation_failure(task, self.account, ExternalProviderError('失败'), False)
        agent_service.maybe_refund_failed_run(main.agent_runs[run.id])
        self.assertEqual(self.balance(), 500)

    async def test_uncertain_submission_survives_restart_without_reposting(self):
        zexi_settings.save_group('select', KEY)
        run = await video_service.create_run(self.payload, self.user)
        task = self.scheduler.tasks[0]
        calls = []
        def timeout(request):
            calls.append(request.method)
            raise httpx.ReadTimeout('no receipt')
        with transport(timeout):
            with self.assertRaises(JimengCliSubmissionUncertain):
                await agent_service.execute_generation_task(task, self.account)
            saved = agent_service.get_state_store().list_shots(run_id=run.id)[0]
            self.assertTrue(saved['externalSubmissionUncertain'])
            main.shots_db[task.scene_id] = main.Shot(**saved)
            with self.assertRaises(JimengCliSubmissionUncertain) as lost:
                await agent_service.execute_generation_task(task, self.account)
            await agent_service.handle_generation_failure(task, self.account, lost.exception, False)
        self.assertEqual(calls, ['POST'])
        self.assertEqual(main.agent_runs[run.id].stage, 'manual_reconciliation')
        self.assertEqual(self.balance(), 473)

    async def test_interrupted_poll_resumes_original_paid_order(self):
        zexi_settings.save_group('select', KEY)
        run = await video_service.create_run(self.payload, self.user)
        task = self.scheduler.tasks[0]
        calls = []
        def handler(request):
            calls.append(request.method)
            if request.method == 'POST':
                return httpx.Response(200, json={'id': 'zexi-task-1'})
            if len(calls) == 2:
                return httpx.Response(502)
            if request.url.path.endswith('/content'):
                return httpx.Response(200, content=MP4_BYTES)
            return httpx.Response(200, json={'id': 'zexi-task-1', 'status': 'completed', 'usage': {'billing_seconds': 5}})
        with transport(handler):
            with self.assertRaises(ExternalTaskPending) as pending:
                await agent_service.execute_generation_task(task, self.account)
            await agent_service.handle_generation_failure(task, self.account, pending.exception, True)
            self.assertEqual(main.agent_runs[run.id].stage, 'zexi_waiting_external')
            self.assertEqual(main.shots_db[task.scene_id].externalTaskId, 'zexi-task-1')
            await agent_service.execute_generation_task(task, self.account)
        self.assertEqual(calls, ['POST', 'GET', 'GET', 'GET'])
        self.assertEqual(main.agent_runs[run.id].status, 'completed')
        self.assertEqual(main.shots_db[task.scene_id].providerCostYuan, 1.24)
        self.assertEqual(self.balance(), 473)

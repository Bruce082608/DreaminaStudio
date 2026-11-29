import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ModelResponse, UserPromptPart, TextPart, ModelMessagesTypeAdapter
from backend import conversation_view, app_config, studio_agent, main, deps
from backend.routes import studio_agent_routes
from backend.state_store import StateStore


class ConversationViewTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=StateStore(Path(self.temp.name)/'state.sqlite3')
        self.store.upsert_user({'id':'user','email':'view@example.com','name':'View','passwordHash':'unused','createdAt':time.time()})
        for module in (app_config,conversation_view):
            mock=patch.object(module,'get_state_store',return_value=self.store); mock.start(); self.addCleanup(mock.stop)
        self.store.create_studio_conversation(conversation_id='conversation-view',user_id='user',title='Long conversation')
        self.history=[]
        for index in range(130):
            self.history.extend([ModelRequest(parts=[UserPromptPart(content=f'question {index}')]),ModelResponse(parts=[TextPart(content=f'answer {index}')])])
        self.save()

    def save(self):
        self.store.save_studio_conversation_messages(conversation_id='conversation-view',user_id='user',
            messages_json=ModelMessagesTypeAdapter.dump_json(self.history).decode(),message_count=len(self.history))

    def test_pages_cover_every_message_without_returning_full_history(self):
        first=conversation_view.page('conversation-view','user',limit=50)
        self.assertEqual(len(first['messages']),50)
        self.assertEqual(first['totalMessages'],260)
        seen=[part['text'] for item in first['messages'] for part in item['parts'] if part['type']=='text']
        current=first
        while current['before'] is not None:
            current=conversation_view.page('conversation-view','user',limit=50,before=current['before'],version=first['version'])
            seen.extend(part['text'] for item in current['messages'] for part in item['parts'] if part['type']=='text')
        self.assertEqual(len(seen),260)
        self.assertEqual(len(set(seen)),260)
        self.assertIn('question 0',seen)
        self.assertEqual(len(studio_agent.load_history(self.store.get_studio_conversation('conversation-view'))),260)

    def test_hot_activity_and_paging_do_not_load_or_tokenize_message_blob(self):
        conversation_view.ensure_view('conversation-view','user')
        with patch.object(self.store,'get_studio_conversation',side_effect=AssertionError('full read')), patch.object(studio_agent,'context_usage',side_effect=AssertionError('retokenized')):
            metadata,count,usage=conversation_view.ensure_view('conversation-view','user')
            result=conversation_view.page('conversation-view','user',limit=10)
        self.assertEqual(count,260)
        self.assertNotIn('messages',metadata)
        self.assertEqual(len(result['messages']),10)
        self.assertGreater(usage['usedTokens'],0)

    def test_new_messages_invalidate_cache_and_stale_cursor(self):
        first=conversation_view.page('conversation-view','user')
        self.history.append(ModelRequest(parts=[UserPromptPart(content='new message')]))
        self.save()
        with self.assertRaises(HTTPException) as caught:
            conversation_view.page('conversation-view','user',before=first['before'],version=first['version'])
        self.assertEqual(caught.exception.status_code,409)
        self.assertEqual(conversation_view.page('conversation-view','user')['totalMessages'],261)

    def test_isolation_deletion_and_repeated_startup(self):
        with self.assertRaises(HTTPException) as caught: conversation_view.page('conversation-view','other')
        self.assertEqual(caught.exception.status_code,404)
        conversation_view.page('conversation-view','user')
        self.assertEqual(StateStore(self.store.database_path).database_info()['user_version'],15)
        self.store.delete_studio_conversation(conversation_id='conversation-view',user_id='user')
        with self.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM studio_conversation_ui_messages').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM studio_conversation_views').fetchone()[0],0)

    def test_http_paging_legacy_contract_and_activity_cache(self):
        client=TestClient(main.app)
        self.addCleanup(client.close)
        headers={'Authorization':'Bearer '+main.create_auth_token('view@example.com')}
        with patch.object(deps,'get_state_store',return_value=self.store), patch.object(studio_agent_routes,'get_state_store',return_value=self.store), patch.object(studio_agent_routes,'ensure_enabled'):
            self.assertEqual(client.get('/studio-agent/conversations/conversation-view?limit=50').status_code,401)
            latest=client.get('/studio-agent/conversations/conversation-view?limit=50',headers=headers)
            self.assertEqual(latest.status_code,200,latest.text)
            self.assertEqual(len(latest.json()['messages']),50)
            self.assertEqual(latest.json()['before'],210)
            older=client.get('/studio-agent/conversations/conversation-view',headers=headers,
                params={'limit':50,'before':latest.json()['before'],'version':latest.json()['version']})
            self.assertEqual(older.status_code,200,older.text)
            self.assertEqual(older.json()['before'],160)
            legacy=client.get('/studio-agent/conversations/conversation-view',headers=headers)
            self.assertEqual(len(legacy.json()['messages']),260)
            self.assertEqual(client.get('/studio-agent/conversations/conversation-view?limit=101',headers=headers).status_code,422)
            with patch.object(self.store,'get_studio_conversation',side_effect=AssertionError('full history read')):
                activity=client.get('/studio-agent/conversations/conversation-view/activity',headers=headers)
            self.assertEqual(activity.status_code,200,activity.text)
            self.assertEqual(activity.json()['uiMessageCount'],260)

    def test_context_cache_invalidates_when_reference_image_budget_changes(self):
        first=conversation_view.ensure_view('conversation-view','user')[2]
        with patch.object(app_config,'STUDIO_AGENT_IMAGE_INPUT',False):
            second=conversation_view.ensure_view('conversation-view','user')[2]
            self.assertEqual(second['maxTokens'],studio_agent.history_budget())
            self.assertGreaterEqual(second['maxTokens'],first['maxTokens'])
        restored=conversation_view.ensure_view('conversation-view','user')[2]
        self.assertEqual(restored['maxTokens'],first['maxTokens'])

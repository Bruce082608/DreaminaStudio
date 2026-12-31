"""Versioned, derived UI pages. Model history remains authoritative and complete."""
import json
from fastapi import HTTPException
from pydantic_ai.messages import ModelMessagesTypeAdapter

try:
    from .app_config import get_state_store
    from . import studio_agent
    from .studio_director_identity import public_messages
except ImportError:
    from app_config import get_state_store
    import studio_agent
    from studio_director_identity import public_messages


UI_VIEW_VERSION = 1


def ensure_view(conversation_id, user_id):
    store = get_state_store()
    for _ in range(3):
        metadata = store.get_studio_conversation_metadata(conversation_id)
        if not metadata or metadata['userId'] != user_id:
            raise HTTPException(status_code=404, detail='对话不存在')
        with store.connection() as connection:
            cached = connection.execute('SELECT * FROM studio_conversation_views WHERE conversation_id=? AND source_updated_at=?',
                                        (conversation_id, metadata['updatedAt'])).fetchone()
            if cached:
                usage = json.loads(cached['context_usage'])
                if usage.pop('_uiViewVersion', None) == UI_VIEW_VERSION and usage.get('maxTokens') == studio_agent.history_budget(metadata['modelChoice']):
                    return metadata, cached['message_count'], usage
        conversation = store.get_studio_conversation(conversation_id)
        if not conversation or conversation['userId'] != user_id:
            raise HTTPException(status_code=404, detail='对话不存在')
        history = list(ModelMessagesTypeAdapter.validate_json(conversation['messages']))
        serialized = [json.dumps(message, ensure_ascii=False) for message in public_messages(history, sdk_version=6)]
        usage = studio_agent.context_usage(conversation['messages'], conversation['modelChoice'])
        with store.transaction() as connection:
            current = connection.execute('SELECT updated_at,model_choice FROM studio_agent_conversations WHERE id=? AND user_id=?', (conversation_id,user_id)).fetchone()
            if not current:
                raise HTTPException(status_code=404, detail='对话不存在')
            if current['updated_at'] != conversation['updatedAt'] or current['model_choice'] != conversation['modelChoice']:
                continue
            connection.execute('DELETE FROM studio_conversation_ui_messages WHERE conversation_id=?', (conversation_id,))
            connection.executemany('INSERT INTO studio_conversation_ui_messages(conversation_id,sequence,payload) VALUES(?,?,?)',
                                   ((conversation_id,index,payload) for index,payload in enumerate(serialized)))
            connection.execute('''INSERT INTO studio_conversation_views(conversation_id,source_updated_at,message_count,context_usage)
                VALUES(?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET source_updated_at=excluded.source_updated_at,
                message_count=excluded.message_count,context_usage=excluded.context_usage''',
                (conversation_id,conversation['updatedAt'],len(serialized),json.dumps({**usage, '_uiViewVersion': UI_VIEW_VERSION})))
        return {key:value for key,value in conversation.items() if key!='messages'},len(serialized),usage
    raise HTTPException(status_code=409, detail='对话正在更新，请重试')


def page(conversation_id, user_id, *, limit=50, before=None, version=None):
    metadata, total, usage = ensure_view(conversation_id, user_id)
    if version is not None and version != metadata['updatedAt']:
        raise HTTPException(status_code=409, detail='对话已有新消息，请返回最新消息后重试')
    end = total if before is None else min(max(0,before),total)
    start = max(0,end-limit)
    store=get_state_store()
    with store.transaction(immediate=False) as connection:
        current=connection.execute('''SELECT v.source_updated_at,c.updated_at FROM studio_conversation_views v
            JOIN studio_agent_conversations c ON c.id=v.conversation_id WHERE c.id=? AND c.user_id=?''', (conversation_id,user_id)).fetchone()
        if not current or current['source_updated_at'] != metadata['updatedAt'] or current['updated_at'] != metadata['updatedAt']:
            raise HTTPException(status_code=409, detail='对话正在更新，请重试')
        messages=[json.loads(row['payload']) for row in connection.execute('''SELECT payload FROM studio_conversation_ui_messages
            WHERE conversation_id=? AND sequence>=? AND sequence<? ORDER BY sequence''', (conversation_id,start,end))]
    return {'id':metadata['id'],'title':metadata['title'],'updatedAt':metadata['updatedAt'],
            'reasoningEffort':metadata['reasoningEffort'],'videoMode':metadata['videoMode'],'modelChoice':metadata['modelChoice'],
            'executionMode':metadata.get('executionMode'),
            'contextUsage':usage,'messages':messages,
            'totalMessages':total,'before':start if start else None,'version':metadata['updatedAt']}

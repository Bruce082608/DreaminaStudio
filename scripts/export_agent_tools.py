"""Build the local-agent catalog from the same FastAPI contracts as the site."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import app
from backend.routes import (admin_routes, agent_routes, app_release_routes, auth_routes,
                            billing_routes, inspiration_routes, operating_routes, studio_agent_routes)
from backend import studio_gateway

OUTPUT = ROOT / 'src/config/agentTools.generated.json'
ROUTERS = [module.router for module in (admin_routes, agent_routes, app_release_routes, auth_routes,
           billing_routes, inspiration_routes, operating_routes, studio_agent_routes)] + [studio_agent_routes.admin_router]
PUBLIC = {'/submission-control', '/models/availability', '/pricing', '/creation-contract',
          '/auth/me', '/auth/me/settings', '/auth/me/usage', '/auth/me/avatar'}
# Settling an uncertain charge requires a human to verify the upstream
# outcome. Never synthesize a callable tool for that confirmation.
EXCLUDE = {'/notifications/stream', '/agent/events', '/admin/agent/runs/{run_id}/confirm-undelivered'}
SPECIAL = {
    ('/admin/studio-agent/gateway', 'put'): studio_gateway.GatewayUpdate.model_json_schema(),
    ('/admin/studio-agent/gateway/test', 'post'): studio_gateway.GatewayCredentials.model_json_schema(),
    ('/admin/studio-agent/gateway/models', 'post'): studio_gateway.GatewayKey.model_json_schema(),
    ('/studio-agent/chat', 'post'): {'example': {'id': 'conversation-uuid', 'trigger': 'submit-message',
        'messages': [{'id': 'message-uuid', 'role': 'user', 'parts': [{'type': 'text', 'text': '写分镜'}]}]}},
    ('/auth/me', 'patch'): {'type': 'object', 'properties': {'name': {'type': 'string'}}},
}


def generate():
    spec = app.openapi()
    schemas = spec['components']['schemas']
    operations = {}
    used = {}

    def collect(value):
        if isinstance(value, list):
            for part in value:
                collect(part)
        elif isinstance(value, dict):
            ref = value.get('$ref', '')
            if ref.startswith('#/components/schemas/'):
                name = ref.split('/')[-1]
                if name not in used:
                    used[name] = schemas[name]
                    collect(used[name])
            for part in value.values():
                collect(part)

    for router in ROUTERS:
        for route in router.routes:
            path = route.path
            if path in EXCLUDE or not (path in PUBLIC or path.startswith(('/admin/', '/studio-agent/', '/agent/', '/notifications', '/billing/', '/inspiration/'))):
                continue
            deps = {dep.call.__name__ for dep in route.dependant.dependencies}
            role = 'super_admin' if 'require_super_admin' in deps else 'admin' if path.startswith('/admin/') else 'user'
            for method in sorted(route.methods - {'HEAD'}):
                op = spec['paths'][path][method.lower()]
                params = [p for p in op.get('parameters', []) if p['in'] in ('query', 'path')]
                content = op.get('requestBody', {}).get('content', {})
                media = next(iter(content), '')
                body = SPECIAL.get((path, method.lower()), content.get(media, {}).get('schema'))
                entry = dict(path=path, method=method, role=role)
                if params:
                    entry['parameters'] = params
                if body:
                    entry['body'] = body
                if media.startswith(('multipart/', 'application/x-www-form')):
                    entry['form'] = True
                if any(p['name'].lower() == 'idempotency-key' for p in op.get('parameters', [])):
                    entry['idempotent'] = True
                assert route.name not in operations, route.name
                operations[route.name] = entry
                collect(entry)
    return json.dumps({'operations': operations, 'schemas': used}, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')) + '\n'


if __name__ == '__main__':
    data = generate()
    if '--check' in sys.argv:
        if OUTPUT.read_text(encoding='utf-8') != data:
            sys.exit('Run python scripts/export_agent_tools.py')
    else:
        OUTPUT.write_text(data, encoding='utf-8', newline='\n')
    print(len(json.loads(data)['operations']), 'operations')

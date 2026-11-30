import os
import sys
import base64
import json
import uuid
from pathlib import Path

base = Path(__file__).resolve().parent
checkout = base/'checkout' if (base/'checkout/server').is_dir() else base.parent
sys.path.insert(0, str(checkout / 'server/zhixue-agent-server'))
os.chdir(sys.path[0])
os.environ.update({
    'APP_ENV': 'development', 'ZHIXUE_ENV': 'development',
    'AGENTARTS_ENABLED': '0', 'DASHSCOPE_API_KEY': '', 'DEMO_ENABLED': '1',
    'FILE_STORAGE': 'local', 'FILE_STORAGE_DIR': str(base / 'demo-uploads'),
    'ZHIXUE_DB': 'sqlite:' + str(base / ('demo-' + uuid.uuid4().hex + '.sqlite')), 'ZHIXUE_QUIET': '1',
})
from werkzeug.serving import make_server
from app import create_app

app = create_app(base / 'unused.json')
client = app.test_client()
r = client.post('/api/v1/knowledge-bases', json={'courseName': '数据结构', 'name': '数据结构讲义'})
assert r.status_code in (200, 201, 409), r.status_code
if '--exercise-fixture' in sys.argv:
    from datetime import datetime, timezone
    from app.api import agentarts_api as gateway
    from app.agentarts import session as sessions
    from app.services import mcp_client
    from zhixue_mcp.registry import ToolContext
    from zhixue_mcp.tools import build_registry

    repo = gateway._repository
    with app.test_request_context():
        user = gateway.resolve_user_id(None)
    binding = sessions.bind_session(repo, user_id=user, chat_session_id='local-video', agent_id='local-video')
    registry = build_registry()
    ref = binding['sessionRef']
    def local_tool(name, args, timeout=20):
        return registry.call(name, {**args, 'sessionRef':ref}, ToolContext(repository=repo, user_id='', session_ref=ref))
    mcp_client.call_with_session = local_tool

    def seed_exercises():
        now = datetime.now(timezone.utc).isoformat()
        for eid, stem, options, key in [
            ('local-tree-1', '后序遍历最后访问哪一个节点？', ['A. 根节点','B. 左子树','C. 右子树'], 'A'),
            ('local-tree-2', '后序遍历中，左子树和右子树的访问顺序是什么？', ['A. 先右后左','B. 先左后右','C. 顺序不限'], 'B'),
        ]:
            repo.save('exercises', eid, {'exerciseId':eid,'userId':user,'stem':stem,'options':options,
                'answerKey':key,'knowledgePointId':'tree_postorder','knowledgePointName':'二叉树后序遍历',
                'createdAt':now,'explanation':'后序遍历依次访问左子树、右子树、根节点。',
                'sources':[{'fileName':'数据结构讲义.md','headingPath':'二叉树遍历'}]})
if '--stdio' in sys.argv:
    for line in sys.stdin:
        request = json.loads(line)
        if request['path'] == '/__fixture/seed' and '--exercise-fixture' in sys.argv:
            seed_exercises()
            print(json.dumps({'status':200,'contentType':'application/json','body':'e30='}), flush=True)
            continue
        response = client.open(request['path'], method=request['method'], data=request['body'] or None,
                               content_type='application/json')
        print(json.dumps({'status':response.status_code, 'contentType':response.content_type,
                          'body':base64.b64encode(response.get_data()).decode('ascii')}), flush=True)
    sys.exit(0)
listener = make_server('127.0.0.1', 5179, app, threaded=True)
print('ready on 5179', flush=True)
listener.serve_forever()

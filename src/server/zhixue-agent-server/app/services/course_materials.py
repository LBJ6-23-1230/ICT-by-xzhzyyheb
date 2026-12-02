"""Read indexed, current course material using the authenticated learner's scope."""
import hashlib


def bases(repo, owner, course='', kb_id=''):
    return [r for r in repo.list('knowledge_bases') if r.get('userId') == owner and r.get('kbId')
            and (not kb_id or kb_id == r['kbId'])
            and (not course or str(r.get('courseName') or '').strip().casefold() == course.strip().casefold())]


def search(repo, owner, query, course='', kb_id='', top_k=5):
    from app.agent import knowledge
    scoped = {r['kbId']: r for r in bases(repo, owner, course, kb_id)}
    if kb_id and not scoped:
        raise LookupError('该课程下没有这个资料库')
    docs = {r['documentId']: r for r in repo.list('documents') if r.get('userId') == owner
            and r.get('kbId') in scoped and r.get('status') == 'ready' and r.get('documentId')}
    chunks = [r for r in repo.list('chunks') if r.get('userId') == owner and r.get('documentId') in docs
              and docs[r['documentId']]['kbId'] == r.get('kbId')]
    hits, mode = knowledge.search(chunks, query, top_k=max(1, min(top_k, 10))) if chunks else ([], 'none')
    rows = []
    for hit in hits:
        doc = docs[hit['documentId']]
        text = hit.get('text') or ''
        rows.append(dict(chunkId=hit['chunkId'], documentId=doc['documentId'], kbId=doc['kbId'],
                         courseName=scoped[doc['kbId']].get('courseName', ''), fileName=doc.get('fileName') or '',
                         headingPath=hit.get('headingPath') or '', parsedAt=doc.get('parsedAt') or '',
                         contentHash=hashlib.sha256(text.encode('utf-8')).hexdigest(),
                         score=hit.get('score'), text=text[:600]))
    return dict(query=query, retrievalMode=mode, hits=rows, hitCount=len(rows))

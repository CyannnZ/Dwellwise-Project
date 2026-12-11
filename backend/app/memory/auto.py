"""Host side of memory auto-save. The model only proposes; every rule is enforced here."""
from datetime import datetime, timedelta, timezone
from ..memory.contracts import CreateMemory
from .rules import AUTO_CATEGORIES, MAX_AUTO_CHARS, MAX_AUTO_PER_PROJECT, MAX_AUTO_PER_TURN, duplicate, sensitive

# Auto-saved facts are re-checked by the user over time; they lapse unless edited or re-said.
AUTO_LIFETIME = timedelta(days=180)


def save_notes(repository, session, notes, segments):
    """Save valid notes as project memories. Returns what was saved, for the undo chip."""
    if not notes or not session.project_id:
        return []
    refs = {segment['source_ref'] for segment in segments}
    existing = repository.memories(session.owner_id, session.project_id)
    auto_count = sum(row['source'] == 'user_statement' and row['project_id'] == session.project_id for row in existing)
    saved = []
    for note in notes[:MAX_AUTO_PER_TURN]:
        content = ' '.join(note.content.split())[:MAX_AUTO_CHARS]
        if (note.category not in AUTO_CATEGORIES or note.source_ref not in refs or not content
                or sensitive(content) or duplicate(content, existing) or auto_count >= MAX_AUTO_PER_PROJECT):
            continue
        body = CreateMemory(scope='project', project_id=session.project_id, category=note.category, content=content,
                            confirmed=True, expires_at=datetime.now(timezone.utc) + AUTO_LIFETIME)
        row = repository.put_memory(session.owner_id, body, source='user_statement')
        existing.append(row)
        auto_count += 1
        saved.append({'id': row['id'], 'category': row['category'], 'content': row['content']})
    return saved

import {useRef, useState} from 'react';
import {Icon} from '../../components/Icon';

type Entry = {id: string; title: string};
type Props = {
  chapters: Entry[];
  hovered?: string;
  onHover: (id?: string) => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => Promise<void> | void;
};

export default function HistoryList({chapters, hovered, onHover, onOpen, onDelete}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState<Entry>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function confirm(entry: Entry) {
    setSelected(entry);
    setError('');
    dialog.current?.showModal();
  }

  async function remove() {
    if (!selected || busy) return;
    setBusy(true);
    setError('');
    try {
      await onDelete(selected.id);
      onHover(undefined);
      dialog.current?.close();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to delete this chapter. Please try again.');
    } finally {
      setBusy(false);
    }
  }

  return <div className="history-list">
    {chapters.length ? chapters.map(entry =>
      <div key={entry.id} className={hovered === entry.id ? 'history-row selected' : 'history-row'}
        onMouseEnter={()=>onHover(entry.id)} onMouseLeave={()=>onHover(undefined)}
        onFocus={()=>onHover(entry.id)} onBlur={()=>onHover(undefined)}>
        <button className="history-title" onClick={()=>onOpen(entry.id)}>{entry.title}</button>
        <button className="history-delete" aria-label={`Delete ${entry.title}`} title="Delete chapter"
          onClick={()=>confirm(entry)}><Icon name="trash" size={18}/></button>
      </div>
    ) : <div className="empty-history"><h2>Your next chapter starts here.</h2><p>Your conversations will appear here once you begin.</p></div>}
    <dialog ref={dialog} className="history-confirm" aria-labelledby="delete-chapter-title"
      aria-describedby="delete-chapter-scope" onCancel={event=>{if (busy) event.preventDefault();}}>
      <h2 id="delete-chapter-title">Delete “{selected?.title}”?</h2>
      <p id="delete-chapter-scope">This permanently deletes this chapter’s conversation, requirements, wishlist and project memories.</p>
      {error && <p role="alert">{error}</p>}
      <div className="history-confirm-actions">
        <button autoFocus className="dw-button secondary small" disabled={busy} onClick={()=>dialog.current?.close()}>Cancel</button>
        <button className="dw-button primary small" disabled={busy} onClick={()=>void remove()}>{busy ? 'Deleting…' : 'Delete chapter'}</button>
      </div>
    </dialog>
  </div>;
}

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Check, Images, Loader2, RefreshCw, Search, X } from 'lucide-react';
import useAssetThumb from '../hooks/useAssetThumb';
import { ASSET_CATEGORIES, assetCategory } from '../utils/assetLibrary';
import { MAX_IMAGES } from '../utils/localAgentImages';
import { registerNativeBackHandler } from '../utils/nativeBridge';

export function LibraryThumbnail({ asset, token, userId, name }) {
  const { ref, url, failed, onError } = useAssetThumb(asset?.id, token, '', false, {
    thumbUrl: asset?.thumbUrl, sessionKey: userId,
  });
  return (
    <span className="local-library-thumb" ref={ref}>
      {url && !failed ? <img src={url} alt={name || ''} loading="lazy" decoding="async" onError={onError} />
        : <Images size={18} aria-hidden="true" />}
    </span>
  );
}

export default function LocalAgentImagePicker({ library, token, userId, images, vision, onAdd, onClose }) {
  const dialogRef = useRef(null);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [selected, setSelected] = useState([]);
  const existing = new Set(images.map((image) => image.assetId).filter(Boolean));
  const room = MAX_IMAGES - images.length;
  const choices = selected.filter((id) => !existing.has(id) && library.items.some((item) => item.id === id));
  const matches = library.items.filter((item) => (!category || assetCategory(item) === category)
    && item.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  useEffect(() => registerNativeBackHandler(() => { onClose(); return true; }), [onClose]);

  return (
    <dialog className="local-library-dialog" aria-label="从素材库选择图片" ref={dialogRef}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section>
        <header>
          <h3><Images size={18} />素材库</h3>
          <button className="agent-icon-button" type="button" aria-label="刷新素材库" title="刷新素材库" disabled={library.loading}
            onClick={library.refresh}><RefreshCw size={15} className={library.loading ? 'spin' : ''} /></button>
          <button className="agent-icon-button" type="button" aria-label="关闭素材选择" onClick={onClose}><X size={17} /></button>
        </header>
        <label className="local-library-search">
          <Search size={15} />
          <input type="search" aria-label="搜索素材库图片" placeholder="搜索图片名称" value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <div className="local-agent-tabs" role="group" aria-label="素材分类">
          {[{ value: '', label: '全部' }, ...ASSET_CATEGORIES].map(({ value, label }) => (
            <button key={value} type="button" aria-pressed={category === value} onClick={() => setCategory(value)}>{label}</button>
          ))}
        </div>
        <div className="local-library-grid" key={category + ':' + query}>
          {library.loading ? <p role="status"><Loader2 size={15} className="spin" />正在读取素材库…</p>
            : library.error ? <p role="alert">{library.error} <button type="button" className="local-agent-link" onClick={library.refresh}>重新读取</button></p>
              : !matches.length ? <p>{library.items.length ? '没有匹配的图片' : '素材库里还没有图片，请先在资产库中上传。'}</p>
                : matches.map((asset) => {
                  const added = existing.has(asset.id);
                  const order = choices.indexOf(asset.id);
                  return (
                    <button type="button" key={asset.id} className="local-library-tile" aria-label={asset.name} title={asset.name}
                      aria-pressed={added || order >= 0} disabled={added || (order < 0 && choices.length >= room)}
                      onClick={() => setSelected(order < 0 ? [...choices, asset.id] : choices.filter((id) => id !== asset.id))}>
                      <LibraryThumbnail asset={asset} token={token} userId={userId} />
                      <span>{asset.name}</span>
                      {(added || order >= 0) && <b>{added ? <Check size={13} /> : images.length + order + 1}</b>}
                    </button>
                  );
                })}
        </div>
        <footer>
          <small>{vision ? '随消息发送图片和素材 ID' : '当前 Agent 不支持识图，仅发送名称、分类和素材 ID'}</small>
          <button className="local-agent-primary" type="button" disabled={!choices.length || choices.length > room || library.loading || Boolean(library.error)}
            onClick={() => { onAdd(choices.map((id) => ({ id }))); onClose(); }}>添加 {choices.length} / {room}</button>
        </footer>
      </section>
    </dialog>
  );
}

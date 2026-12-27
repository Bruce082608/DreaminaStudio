import { useEffect, useId, useRef, useState } from 'react';
import { Clapperboard, ImagePlus, Images, Loader2, X } from 'lucide-react';
import useAssetThumb from '../../hooks/useAssetThumb';
import { apiRequest } from '../../utils/api';
import { ASSET_CATEGORIES, ASSET_IMAGE_ACCEPT, assetCategory, isAssetImageFile } from '../../utils/assetLibrary';
import { rememberAssetBlob, sessionIdentity } from '../../utils/assetBlobs';
import { MAX_DIRECTOR_ATTACHMENTS } from '../../utils/studioAgentAttachments';
import { createUploadKey } from '../../utils/uploads';
import { formatUserError } from '../../utils/userErrors';

function ReferenceThumbnail({ asset, token }) {
  const { ref, url, failed, onError } = useAssetThumb(asset.id, token, '', false, { thumbUrl: asset.thumbUrl });
  return (
    <span className="inspiration-reference-thumb" ref={ref}>
      {url && !failed ? <img src={url} alt="" loading="lazy" decoding="async" onError={onError} /> : <Images size={17} aria-hidden="true" />}
    </span>
  );
}

const CHARACTER_LIMIT = 100;
const DIRECTION_LIMIT = 200;
const NOTES_LIMIT = 300;

export default function DirectorBriefEditor({
  item, idea, draft, token, upload, onChange, onLibraryChange, onHandoff,
}) {
  const titleId = useId();
  const section = useRef(null);
  const input = useRef(null);
  const uploadActive = useRef(false);
  const [catalog, setCatalog] = useState({ assets: null, error: '' });
  const [query, setQuery] = useState('');
  const [reload, setReload] = useState(0);
  const uploading = draft.referenceUpload?.status === 'uploading';
  const uploadFailure = draft.referenceUpload?.status === 'error' ? draft.referenceUpload : null;
  const references = draft.references || [];
  const atLimit = references.length >= MAX_DIRECTOR_ATTACHMENTS;
  const direction = draft.direction ?? item.creativeDirection ?? '';
  const characters = draft.characters ?? item.characters ?? '';
  const notes = draft.notes ?? '';
  const libraryMatches = catalog.assets?.filter((asset) => asset.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  useEffect(() => {
    section.current?.focus();
  }, []);

  const tokenRef = useRef(token);
  useEffect(() => { tokenRef.current = token; }, [token]);
  const sessionKey = sessionIdentity(token);

  useEffect(() => {
    if (uploading || !sessionKey) return undefined;
    const currentToken = tokenRef.current;
    if (!currentToken) return undefined;
    const controller = new AbortController();
    apiRequest('/agent/assets', { authToken: currentToken, signal: controller.signal })
      .then((list) => {
        if (!controller.signal.aborted) setCatalog({ assets: list, error: '' });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setCatalog({ assets: null, error: formatUserError(error.message) });
      });
    return () => controller.abort();
  }, [sessionKey, reload, uploading]);

  function changeReferences(update) {
    onChange((current) => ({ ...current, references: update(current.references || []) }));
  }

  function addReference(asset) {
    changeReferences((current) => current.length >= MAX_DIRECTOR_ATTACHMENTS || current.some(({ id }) => id === asset.id)
      ? current : [
        ...current,
        { id: asset.id, name: asset.name, category: assetCategory(asset), role: '', ...(asset.thumbUrl ? { thumbUrl: asset.thumbUrl } : {}) },
      ]);
  }

  function removeReference(id) {
    changeReferences((current) => current.filter((asset) => asset.id !== id));
  }

  async function uploadReference(file, key) {
    if (uploadActive.current || uploading || atLimit) return;
    if (!isAssetImageFile(file)) {
      onChange((current) => ({ ...current, referenceUpload: { status: 'error', message: '请选择 JPG、PNG 或 WebP 图片。' } }));
      return;
    }
    uploadActive.current = true;
    onChange((current) => ({ ...current, referenceUpload: { status: 'uploading' } }));
    try {
      const asset = await upload({ file, key, kind: 'image', library: true, category: 'character' });
      rememberAssetBlob(asset.id, file, token);
      addReference(asset);
      setCatalog((current) => ({ ...current, assets: [asset, ...(current.assets || []).filter(({ id }) => id !== asset.id)] }));
      onChange((current) => ({ ...current, referenceUpload: null }));
      onLibraryChange();
    } catch (error) {
      const referenceUpload = { status: 'error', file, key, message: formatUserError(error.message) };
      onChange((current) => ({ ...current, referenceUpload }));
    } finally {
      uploadActive.current = false;
    }
  }

  return (
    <section className="inspiration-brief" ref={section} tabIndex={-1} aria-labelledby={titleId}>
      <header>
        <h4 id={titleId}>制作简报</h4>
        <p className="inspiration-note">所选点子 · {idea.title}</p>
      </header>
      <div className="inspiration-brief-fields">
        <label>给导演的创作方向<textarea rows={2} maxLength={DIRECTION_LIMIT} value={direction} placeholder={item.theme === 'general' ? '如清晨的水乡，节奏舒缓，时长 15 秒' : '如甜蜜互动、俏皮调情'} onChange={(event) => {
          const value = event.target.value;
          onChange((current) => ({ ...current, direction: value }));
        }} /></label>
        <label>出演角色<input maxLength={CHARACTER_LIMIT} value={characters} placeholder={item.theme === 'general' ? '可选，如船夫和乘客' : '如菲欧妮 × 小照，可写角色关系'} onChange={(event) => {
          const value = event.target.value;
          onChange((current) => ({ ...current, characters: value }));
        }} /></label>
        <label>补充要求（可选）<textarea rows={2} maxLength={NOTES_LIMIT} value={notes} placeholder="如只用一个场景，结尾留一个反转" onChange={(event) => {
          const value = event.target.value;
          onChange((current) => ({ ...current, notes: value }));
        }} /></label>
      </div>
      <div className="inspiration-brief-reference">
        <div className="inspiration-brief-reference-heading">
          <strong>参考图</strong>
          <span className="inspiration-note">{references.length} / {MAX_DIRECTOR_ATTACHMENTS} 张</span>
        </div>
        {references.length ? (
          <ul className="inspiration-reference-list">
            {references.map((asset) => (
              <li key={asset.id}>
                <ReferenceThumbnail asset={asset} token={token} />
                <div>
                  <span className="inspiration-reference-name" title={asset.name}>{asset.name}</span>
                  {assetCategory(asset) === 'scene' ? <span className="inspiration-note">场景参考</span> : (
                    <input aria-label={`「${asset.name}」对应角色`} placeholder="对应角色（可选）" maxLength={40} value={asset.role} onChange={(event) => {
                      const role = event.target.value;
                      changeReferences((current) => current.map((image) => image.id === asset.id ? { ...image, role } : image));
                    }} />
                  )}
                </div>
                <button className="inspiration-icon" type="button" aria-label={`移除 ${asset.name}`} onClick={() => removeReference(asset.id)}><X size={16} /></button>
              </li>
            ))}
          </ul>
        ) : null}
        <details className="inspiration-notes">
          <summary>从素材库选择</summary>
          {catalog.error ? (
            <>
              <p className="inspiration-note" role="alert">{catalog.error}</p>
              <button className="inspiration-button" type="button" onClick={() => { setCatalog({ assets: null, error: '' }); setReload((value) => value + 1); }}>重试读取素材库</button>
            </>
          ) : catalog.assets === null ? <p className="inspiration-note" role="status">正在读取素材库…</p>
            : catalog.assets.length === 0 ? <p className="inspiration-note">素材库还没有参考图。</p> : (
              <>
                {catalog.assets.length > 6 ? <input type="search" aria-label="搜索参考图" placeholder="搜索图片名称" value={query} onChange={(event) => setQuery(event.target.value)} /> : null}
                {libraryMatches.length ? (
                  <div className="inspiration-library-groups">
                    {ASSET_CATEGORIES.map(({ value, label }) => {
                      const matches = libraryMatches.filter((asset) => assetCategory(asset) === value);
                      return matches.length > 0 && (
                        <section key={value}>
                          <h5>{label}</h5>
                          <div className="inspiration-library-grid">
                            {matches.map((asset) => {
                              const checked = references.some(({ id }) => id === asset.id);
                              return (
                                <label key={asset.id} className="inspiration-library-choice" title={asset.name}>
                                  <ReferenceThumbnail asset={asset} token={token} />
                                  <span>{asset.name}</span>
                                  <input type="checkbox" checked={checked} disabled={!checked && (atLimit || uploading)} onChange={() => checked ? removeReference(asset.id) : addReference(asset)} />
                                </label>
                              );
                            })}
                          </div>
                        </section>
                      );
                    })}
                  </div>
                ) : <p className="inspiration-note">没有找到匹配的图片。</p>}
              </>
            )}
        </details>
        <input ref={input} hidden type="file" accept={ASSET_IMAGE_ACCEPT} aria-label="上传到素材库的参考图" onChange={(event) => {
          const [file] = event.target.files;
          event.target.value = '';
          if (file) uploadReference(file, createUploadKey());
        }} />
        <div className="inspiration-brief-upload">
          <button className="inspiration-button" type="button" disabled={atLimit || uploading || (!catalog.error && catalog.assets === null)} onClick={() => input.current?.click()}>
            {uploading ? <Loader2 size={15} className="spin" /> : <ImagePlus size={15} />}
            {uploading ? '正在上传…' : '上传参考图'}
          </button>
          <span className="inspiration-note">上传后保存到素材库「角色」</span>
        </div>
        {uploadFailure ? (
          <div className="inspiration-error" role="alert">
            {uploadFailure.message}
            {uploadFailure.file ? <button className="inspiration-button" type="button" disabled={atLimit || uploading} onClick={() => uploadReference(uploadFailure.file, uploadFailure.key)}>重试上传</button> : null}
          </div>
        ) : null}
      </div>
      <p className="inspiration-note">简报会带入新对话，默认先确认方案。你可以在发送前修改内容和执行模式。</p>
      <button className="inspiration-button primary" type="button" disabled={uploading} onClick={() => onHandoff({
        direction: direction.trim(), characters: characters.trim(), notes: notes.trim(), references,
      })}>
        <Clapperboard size={16} />交给 AI 导演
      </button>
    </section>
  );
}

/* Antigravity-Inspired Minimalist Underwater USD Scene Generator & Asset Library */

const TPL_LABELS = {
  pipeline_inspection: '海底管线',
  offshore_jacket: '海洋导管架',
  wreck_search: '沉船搜寻',
  underwater_cave: '水下溶洞',
  dam_sluice_piles: '大坝水闸',
  aquaculture_lines: '养殖挂架',
  culvert_reef: '涵洞鱼礁',
  debris_field: '杂物场',
};

const EXAMPLES = [
  { label: '海管巡检', text: '在近岸起伏海床中央布置一条重型海底主干管线，两侧散落礁石和两个旧木桶，远处放一个海洋浮标作为巡检目标' },
  { label: '沉船搜寻', text: '清澈深海起伏海床，中央放置倾斜沉船残骸，周围散落三个旧木桶与两块礁石，远处放置宝箱作为搜寻目标' },
  { label: '溶洞穿行', text: '高浑浊水域起伏海床，中央放一个水下溶洞，洞口两侧分布礁石，穿过溶洞后方放置救生圈作为搜救目标' },
  { label: '大坝水闸', text: '近岸水域起伏海床，中间布置大坝水闸，左边放一个海洋浮标，水闸后方放一个宝箱作为目标' },
];

const state = {
  page: 'studio', // 'studio' | 'assets'
  meta: null,
  customTemplates: [],
  assetCatalog: null,
  assetFilter: 'all',
  assetMap: {},
  mode: 'template',
  previewMode: '2d',
  spec: null,
  preview: null,
  activeScene: null,
  brightnessPct: 100,
  cam: { zoom: 1.0, panX: 0, panY: 0, panning: false, lx: 0, ly: 0, scale: 20, cx: 0, cy: 0 },
  hitTargets: [],
  hoveredKey: null,
  dragTarget: null,
  p3d: { loading: false, images: {}, activeCam: 'overview', stale: true, workerWarm: false },
  timer: null,
  toastTimer: null,
  jobTimer: null,
  doneJobs: new Set(),
};

const $ = (id) => document.getElementById(id);

function notify(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => el.classList.add('hidden'), 3000);
}

async function api(url, body) {
  const opts = body !== undefined
    ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
    : { method: 'GET' };
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `请求失败 (${res.status})`);
  return data;
}

function assetLabel(id) {
  const a = state.assetMap[id];
  return (a && a.tags_zh && a.tags_zh[0]) ? a.tags_zh[0] : id;
}

function canBeTarget(assetId) {
  const a = state.assetMap[assetId];
  if (!a) return false;
  if (a.category === 'g1_parametric_structure') return false;
  if (assetId === 'portal_frame' || assetId === 'pipeline_chain') return false;
  return true;
}

function hasManualOverrides() {
  const m = state.spec?.manual_overrides;
  if (!m) return false;
  return Boolean(m.rov_xy || (m.placements && Object.keys(m.placements).length > 0));
}

async function init() {
  try {
    const [meta, catalog] = await Promise.all([api('/api/meta'), api('/api/assets')]);
    state.meta = meta;
    state.customTemplates = meta.custom_templates || [];
    state.p3d.workerWarm = Boolean(meta.rtx_worker_warm);
    applyCatalogState(catalog, meta.assets);

    renderTemplates();
    renderExamples();
    renderLlmPresets();
    loadLocalLlm();
    bindEvents();
    bindPreviewCanvas();

    await loadTemplate('pipeline_inspection', 'medium', 42);
    await refreshHistory();
    window.addEventListener('resize', drawPreview);
  } catch (err) {
    notify(err.message);
  }
}

function applyCatalogState(catalog, summaryAssets) {
  state.assetCatalog = catalog;
  state.assetMap = {};
  (summaryAssets || []).forEach((a) => { state.assetMap[a.id] = a; });
  (catalog?.items || []).forEach((it) => {
    if (!state.assetMap[it.id]) {
      state.assetMap[it.id] = { id: it.id, category: it.category, tags_zh: it.tags_zh || [it.name_zh] };
    }
  });
  $('nav-asset-count').textContent = (catalog?.items || []).length;
  renderAssetSelect();
  renderAssetLibraryPage();
}

function allTemplates() {
  return [...(state.meta?.templates || []), ...state.customTemplates];
}

function switchPage(page) {
  state.page = page;
  document.querySelectorAll('#top-nav .nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.page === page));
  $('page-studio').classList.toggle('hidden', page !== 'studio');
  $('page-assets').classList.toggle('hidden', page !== 'assets');
  if (page === 'studio' && state.previewMode === '2d') drawPreview();
  if (page === 'assets') renderAssetLibraryPage();
}

/* ==================== Asset Library Page ==================== */
function renderAssetLibraryPage() {
  if (!state.assetCatalog) return;
  const recWrap = $('ph-recommended');
  if (recWrap && !recWrap.childElementCount) {
    (state.assetCatalog.recommended_polyhaven || []).forEach((r) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'example-btn';
      btn.textContent = `${r.name_zh} (${r.slug})`;
      btn.addEventListener('click', () => {
        $('ph-slug').value = r.slug;
        $('ph-name-zh').value = r.name_zh;
        $('ph-material').value = r.material || 'metal';
        $('ph-target-size').value = r.suggested_size_m || '';
      });
      recWrap.appendChild(btn);
    });
  }

  const allItems = state.assetCatalog.items || [];
  const filtered = state.assetFilter === 'all'
    ? allItems
    : allItems.filter((it) => it.group === state.assetFilter);
  $('catalog-count-label').textContent = `共 ${filtered.length} 项`;

  const grid = $('catalog-grid');
  grid.innerHTML = '';
  filtered.forEach((it) => {
    const card = document.createElement('div');
    card.className = 'asset-card';
    const szTxt = `${it.size_m[0]} × ${it.size_m[1]} × ${it.size_m[2]} m`;
    const tagTxt = it.group === 'g1_structure' ? '参数化结构' : (it.group === 'custom' ? '自建/扩展' : 'CC0 贴图');
    card.innerHTML = `
      <div class="asset-card-head">
        <span class="asset-card-title">${it.name_zh}</span>
        <span class="asset-card-tag">${tagTxt}</span>
      </div>
      <div class="asset-card-id">${it.id}</div>
      <div class="asset-specs">
        <span>尺寸: ${szTxt}</span>
        <span>声呐反射: ${it.acoustic_reflectivity}</span>
        <span>碰撞: ${it.collider_type}</span>
        <span>来源: ${it.source}</span>
      </div>
      <div class="asset-card-actions">
        <button type="button" class="btn-secondary-sm" data-use-asset="${it.id}">加入当前场景</button>
        ${it.deletable ? `<button type="button" class="text-action" data-del-asset="${it.id}">移除</button>` : '<span class="preview-meta">内置</span>'}
      </div>
    `;
    grid.appendChild(card);
  });

  grid.querySelectorAll('[data-use-asset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const aid = btn.dataset.useAsset;
      addAssetToCurrentScene(aid);
      switchPage('studio');
      notify(`已将「${assetLabel(aid)}」加入当前场景`);
    });
  });

  grid.querySelectorAll('[data-del-asset]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const aid = btn.dataset.delAsset;
      try {
        const res = await api('/api/assets/delete', { id: aid });
        const meta = await api('/api/meta');
        state.meta = meta;
        applyCatalogState(res.catalog, meta.assets);
        notify(`已移除自建资产 ${aid}`);
      } catch (err) {
        notify(err.message);
      }
    });
  });
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取本地文件失败'));
    reader.readAsDataURL(file);
  });
}

async function handleImportLocalAsset() {
  const fileInput = $('import-file');
  const localPath = $('import-local-path').value.trim();
  const assetId = $('import-id').value.trim();
  const nameZh = $('import-name-zh').value.trim();
  const targetSize = $('import-target-size').value.trim();
  const material = $('import-material').value;
  const collider = $('import-collider').value;

  const file = fileInput.files && fileInput.files[0];
  if (!file && !localPath) {
    notify('请选择一个模型文件，或填写本机路径');
    return;
  }

  let derivedId = assetId;
  if (!derivedId) {
    const srcName = file ? file.name : localPath.split('/').pop();
    derivedId = (srcName || 'custom_asset').replace(/\.[^.]+$/, '');
  }

  const btn = $('btn-import-asset');
  btn.disabled = true;
  btn.textContent = '标准化导入中...';
  try {
    const payload = {
      asset_id: derivedId,
      name_zh: nameZh || derivedId,
      target_max_size_m: targetSize ? parseFloat(targetSize) : null,
      material_type: material,
      collider_type: collider,
      replace: true,
    };
    if (file) {
      payload.file_name = file.name;
      payload.file_base64 = await readFileAsBase64(file);
    } else {
      payload.local_path = localPath;
    }

    const res = await api('/api/assets/import', payload);
    const meta = await api('/api/meta');
    state.meta = meta;
    applyCatalogState(res.catalog, meta.assets);

    fileInput.value = '';
    $('import-local-path').value = '';
    $('import-id').value = '';
    $('import-name-zh').value = '';
    const sz = res.asset.size_m.map((v) => Number(v).toFixed(2)).join('×');
    notify(`已入库「${res.asset.tags_zh[0]}」(尺寸 ${sz} m)`);
  } catch (err) {
    notify(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '标准化导入资产库';
  }
}

async function handlePolyHavenDownload() {
  const slug = $('ph-slug').value.trim();
  if (!slug) {
    notify('请输入 Poly Haven 模型名或链接');
    return;
  }
  const btn = $('btn-ph-download');
  btn.disabled = true;
  btn.textContent = '下载任务启动中...';
  $('ph-dl-status').textContent = '正在后台下载并转换为 USD...';
  try {
    const res = await api('/api/assets/download-polyhaven', {
      slug_or_url: slug,
      name_zh: $('ph-name-zh').value.trim() || undefined,
      target_max_size_m: $('ph-target-size').value ? parseFloat($('ph-target-size').value) : null,
      material_type: $('ph-material').value,
    });
    notify(`已启动后台下载：${res.job.title}`);
    startJobsPoll();
  } catch (err) {
    notify(err.message);
    $('ph-dl-status').textContent = '';
  } finally {
    btn.disabled = false;
    btn.textContent = '下载并自动转 USD 入库';
  }
}

/* ==================== Studio Scene Controls ==================== */
function renderTemplates() {
  const wrap = $('tpl-list');
  wrap.innerHTML = '';
  allTemplates().forEach((t) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `chip ${state.spec?.template === t.id ? 'active' : ''}`;
    btn.dataset.tpl = t.id;
    const lbl = document.createElement('span');
    lbl.textContent = TPL_LABELS[t.id] || t.name_zh;
    btn.appendChild(lbl);

    if (t.is_custom) {
      const del = document.createElement('span');
      del.className = 'chip-del';
      del.textContent = '×';
      del.title = '删除该自定义模板';
      del.addEventListener('click', async (e) => {
        e.stopPropagation();
        await deleteCustomTemplate(t.id);
      });
      btn.appendChild(del);
    }

    btn.addEventListener('click', () => {
      const diff = document.querySelector('#diff-seg .seg-btn.active')?.dataset.diff || 'medium';
      loadTemplate(t.id, diff, state.spec?.seed || 42);
    });
    wrap.appendChild(btn);
  });

  const addBtn = document.createElement('button');
  addBtn.type = 'button';
  addBtn.className = 'chip chip-add';
  addBtn.textContent = '+ 存为模板';
  addBtn.addEventListener('click', () => {
    $('save-tpl-inline').classList.remove('hidden');
    $('input-tpl-name').focus();
  });
  wrap.appendChild(addBtn);
}

async function saveCurrentAsTemplate() {
  const name = $('input-tpl-name').value.trim();
  if (!name || !state.spec) {
    notify('请输入模板名称');
    return;
  }
  try {
    const res = await api('/api/custom-templates', { name, spec: state.spec });
    state.customTemplates.push(res.template);
    state.spec.template = res.template.id;
    $('input-tpl-name').value = '';
    $('save-tpl-inline').classList.add('hidden');
    renderTemplates();
    $('tpl-desc').textContent = res.template.description;
    notify(`已保存自定义模板「${res.template.name_zh}」`);
  } catch (err) {
    notify(err.message);
  }
}

async function deleteCustomTemplate(id) {
  try {
    await api('/api/custom-templates/delete', { id });
    state.customTemplates = state.customTemplates.filter((x) => x.id !== id);
    if (state.spec?.template === id) {
      await loadTemplate('pipeline_inspection', 'medium', state.spec?.seed || 42);
    } else {
      renderTemplates();
    }
    notify('已删除自定义模板');
  } catch (err) {
    notify(err.message);
  }
}

function renderExamples() {
  const wrap = $('example-list');
  wrap.innerHTML = '';
  EXAMPLES.forEach((ex) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'example-btn';
    btn.textContent = ex.label;
    btn.addEventListener('click', () => {
      $('input-prompt').value = ex.text;
      parseText();
    });
    wrap.appendChild(btn);
  });
}

function renderAssetSelect() {
  const sel = $('select-add-asset');
  sel.innerHTML = '';
  (state.assetCatalog?.items || []).forEach((a) => {
    const opt = document.createElement('option');
    opt.value = a.id;
    opt.textContent = `${a.name_zh} (${a.id})`;
    sel.appendChild(opt);
  });
}

function addAssetToCurrentScene(aid) {
  if (!aid || !state.spec) return;
  const existing = state.spec.items.find((x) => x.asset_id === aid && x.role !== 'target');
  if (existing && canBeTarget(aid)) {
    existing.count = Math.min(10, (existing.count || 1) + 1);
  } else {
    state.spec.items.push({
      asset_id: aid,
      count: 1,
      zone: 'any',
      pattern: 'scattered',
      anchor_asset_id: null,
      role: 'structure',
      scale_range: [1.0, 1.0],
    });
  }
  schedulePreview(80);
}

function llmPresets() {
  return state.meta?.llm_presets || [
    { id: 'rule', name: '内置离线规则（免配置）', mode: 'rule', base_url: '', model: '', requires_key: false, note: '零费用、离线瞬时解析。' },
  ];
}

function renderLlmPresets() {
  const sel = $('select-llm-preset');
  sel.innerHTML = '';
  llmPresets().forEach((p) => {
    const opt = document.createElement('option');
    opt.value = p.id;
    opt.textContent = p.name;
    sel.appendChild(opt);
  });
}

function applyLlmPreset(presetId, { overwriteInputs = false } = {}) {
  const presets = llmPresets();
  const p = presets.find((x) => x.id === presetId) || presets[0];
  $('select-llm-preset').value = p.id;
  $('llm-preset-note').textContent = p.note || '';

  const isRule = p.mode === 'rule';
  $('llm-fields').classList.toggle('hidden', isRule);
  $('btn-llm-test').classList.toggle('hidden', isRule);
  $('llm-test-status').textContent = '';
  $('llm-test-status').className = 'llm-test-status';

  if (!isRule && overwriteInputs) {
    if (p.base_url) $('llm-base-url').value = p.base_url;
    if (p.model) $('llm-model').value = p.model;
  }
  updateLlmActiveLabel();
}

function updateLlmActiveLabel() {
  const pid = $('select-llm-preset').value || 'rule';
  const p = llmPresets().find((x) => x.id === pid);
  if (!p || p.mode === 'rule') {
    $('llm-active-label').textContent = '离线规则';
  } else {
    const mdl = $('llm-model').value.trim() || p.model || p.id;
    $('llm-active-label').textContent = mdl.split('/').pop();
  }
}

function loadLocalLlm() {
  try {
    const savedPreset = localStorage.getItem('uw_llm_preset') || 'rule';
    $('llm-base-url').value = localStorage.getItem('uw_llm_url') || '';
    $('llm-model').value = localStorage.getItem('uw_llm_model') || '';
    $('llm-api-key').value = localStorage.getItem('uw_llm_key') || '';
    applyLlmPreset(savedPreset, { overwriteInputs: !$('llm-base-url').value && !$('llm-model').value });
  } catch (_) {
    applyLlmPreset('rule');
  }
}

function saveLocalLlm() {
  try {
    localStorage.setItem('uw_llm_preset', $('select-llm-preset').value || 'rule');
    localStorage.setItem('uw_llm_url', $('llm-base-url').value.trim());
    localStorage.setItem('uw_llm_model', $('llm-model').value.trim());
    localStorage.setItem('uw_llm_key', $('llm-api-key').value.trim());
  } catch (_) {}
  updateLlmActiveLabel();
}

async function testLlmConnection() {
  saveLocalLlm();
  const btn = $('btn-llm-test');
  const st = $('llm-test-status');
  btn.disabled = true;
  st.className = 'llm-test-status';
  st.textContent = '连接测试中...';
  try {
    const res = await api('/api/llm/test', {
      base_url: $('llm-base-url').value.trim(),
      model: $('llm-model').value.trim(),
      api_key: $('llm-api-key').value.trim(),
    });
    st.className = 'llm-test-status ok';
    st.textContent = `连接正常 (${res.latency_ms} ms)`;
  } catch (err) {
    st.className = 'llm-test-status err';
    st.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
}

function renderHarnessResult(res) {
  const card = $('harness-result');
  if (!res || !Array.isArray(res.gates)) {
    card.classList.add('hidden');
    return;
  }
  const meta = res.planner_meta || {};
  const eng = meta.mode === 'llm'
    ? `LLM · ${String(meta.model || '').split('/').pop()}`
    : (meta.mode === 'rule_fallback' ? '离线规则（自动回退）' : '内置离线规则');
  $('harness-engine').textContent = eng;

  const scoreEl = $('harness-score');
  scoreEl.textContent = `${res.gates_passed}/${res.gates_total} 门控通过`;
  scoreEl.classList.toggle('warn', !res.all_passed);

  $('harness-summary').textContent = res.summary_zh || '';

  const gatesEl = $('harness-gates');
  gatesEl.innerHTML = res.gates.map((g) => (
    `<span class="gate-pill ${g.passed ? 'pass' : 'fail'}" title="${g.detail}">${g.passed ? '✓' : '✗'} ${g.name}</span>`
  )).join('');

  const repEl = $('harness-repairs');
  const notes = [...(res.repairs || [])];
  if (meta.reason) notes.unshift(meta.reason);
  if (notes.length) {
    repEl.textContent = notes.join(' · ');
    repEl.classList.remove('hidden');
  } else {
    repEl.classList.add('hidden');
  }
  card.classList.remove('hidden');
}

async function loadTemplate(template, difficulty, seed) {
  try {
    const isCustom = String(template).startsWith('custom_');
    const res = await api('/api/template-spec', {
      template,
      difficulty,
      water_preset: 'coastal',
      seed,
      environment: isCustom ? undefined : state.spec?.environment,
    });
    syncUI(res.spec);
    mark3dStale();
    await validateAndPreview();
  } catch (err) {
    notify(err.message);
  }
}

async function parseText() {
  const prompt = $('input-prompt').value.trim();
  if (!prompt) {
    notify('请输入场景描述');
    return;
  }
  saveLocalLlm();
  const pid = $('select-llm-preset').value || 'rule';
  const preset = llmPresets().find((x) => x.id === pid);
  const plannerMode = (!preset || preset.mode === 'rule') ? 'rule' : 'llm';

  const btn = $('btn-parse');
  btn.disabled = true;
  btn.textContent = plannerMode === 'llm' ? '模型解析与门控检查中...' : '解析中...';
  try {
    const res = await api('/api/plan-text', {
      prompt,
      seed: state.spec?.seed || 42,
      planner: plannerMode,
      base_url: $('llm-base-url').value,
      model: $('llm-model').value,
      api_key: $('llm-api-key').value,
    });
    state.brightnessPct = 100;
    renderHarnessResult(res);
    syncUI(res.spec);
    mark3dStale();
    await validateAndPreview();
    notify(`解析完成（${res.gates_passed}/${res.gates_total} 项门控通过）`);
  } catch (err) {
    notify(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '解析场景';
  }
}

function syncUI(spec) {
  state.spec = JSON.parse(JSON.stringify(spec));

  renderTemplates();
  const tpl = allTemplates().find((t) => t.id === spec.template);
  $('tpl-desc').textContent = tpl ? tpl.description : '自定义资产组合';
  $('row-difficulty').classList.toggle('hidden', state.mode !== 'template' || Boolean(tpl?.is_custom));

  if (spec.difficulty) {
    document.querySelectorAll('#diff-seg .seg-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.diff === spec.difficulty);
    });
  }

  const w = Math.round(spec.seabed?.width_m || 20);
  const d = Math.round(spec.seabed?.depth_m || 14);
  $('slider-size').value = w;
  $('val-size').textContent = `${w} × ${d} m`;

  const mode = spec.seabed?.terrain_mode || 'flat';
  document.querySelectorAll('#terrain-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.terrain === mode);
  });
  const amp = Number(spec.seabed?.amplitude_m || 0.30);
  $('slider-amp').disabled = (mode === 'flat');
  $('slider-amp').value = mode === 'flat' ? 0.1 : amp;
  $('val-amp').textContent = mode === 'flat' ? '0.00 m' : `${amp.toFixed(2)} m`;

  const env = spec.environment || {};
  const turb = Number(env.turbidity ?? 0.45);
  $('slider-turbidity').value = turb;
  $('val-turbidity').textContent = turb.toFixed(2);

  $('slider-brightness').value = state.brightnessPct;
  $('val-brightness').textContent = `${state.brightnessPct}%`;

  $('chk-ecology').checked = env.ecology_enabled !== false;
  $('chk-robot').checked = spec.include_robot !== false;
  $('chk-dynamic').checked = Boolean(spec.dynamic_target);
  $('btn-reset-drag').classList.toggle('hidden', !hasManualOverrides() || state.previewMode !== '2d');

  renderAssetChips();
}

function renderAssetChips() {
  const wrap = $('asset-tags');
  const items = state.spec?.items || [];
  $('asset-count').textContent = items.length;
  wrap.innerHTML = '';

  items.forEach((it, idx) => {
    const isTarget = it.role === 'target';
    const eligibleTarget = canBeTarget(it.asset_id);
    const el = document.createElement('span');
    el.className = `asset-chip ${isTarget ? 'target' : ''} ${eligibleTarget && !isTarget ? 'clickable' : ''}`;
    if (eligibleTarget && !isTarget) el.title = '点击设为红色任务目标物';
    const qty = (!isTarget && (it.count || 1) > 1) ? ` ×${it.count}` : '';
    el.innerHTML = `
      <span data-set-target="${idx}">${assetLabel(it.asset_id)}${qty}${isTarget ? ' · 目标' : ''}</span>
      <button type="button" data-del="${idx}" title="移除">×</button>
    `;
    wrap.appendChild(el);
  });

  // One-click target toggle for any eligible prop/custom asset
  wrap.querySelectorAll('[data-set-target]').forEach((span) => {
    span.addEventListener('click', () => {
      const i = parseInt(span.dataset.setTarget, 10);
      const it = state.spec.items[i];
      if (!it || it.role === 'target' || !canBeTarget(it.asset_id)) return;
      state.spec.items.forEach((other, j) => {
        if (j === i) {
          other.role = 'target';
          other.count = 1;
          other.pattern = 'single';
          other.anchor_asset_id = null;
        } else {
          other.role = 'structure';
        }
      });
      state.spec.manual_overrides = {};
      notify(`已将「${assetLabel(it.asset_id)}」设为任务目标`);
      schedulePreview(60);
    });
  });

  wrap.querySelectorAll('button[data-del]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (state.spec.items.length <= 1) {
        notify('请至少保留一项资产');
        return;
      }
      state.spec.items.splice(parseInt(btn.dataset.del, 10), 1);
      schedulePreview();
    });
  });
}

function updateLightingFromSliders() {
  if (!state.spec) return;
  const t = Number($('slider-turbidity').value);
  const scale = state.brightnessPct / 100.0;
  state.spec.environment = state.spec.environment || {};
  state.spec.environment.turbidity = t;
  state.spec.environment.sun_intensity = Math.round((3400 - t * 1800) * scale);
  state.spec.environment.dome_intensity = Math.round((1550 - t * 600) * scale);
}

function mark3dStale() {
  state.p3d.stale = true;
  if (state.previewMode === '3d' && Object.keys(state.p3d.images).length > 0 && !state.p3d.loading) {
    $('p3d-stale-bar').classList.remove('hidden');
  }
}

function schedulePreview(ms = 120) {
  mark3dStale();
  clearTimeout(state.timer);
  state.timer = setTimeout(validateAndPreview, ms);
}

async function validateAndPreview() {
  if (!state.spec) return;
  const st = $('status-text');
  try {
    const res = await api('/api/preview', { spec: state.spec });
    state.spec = res.spec;
    state.preview = res;
    renderAssetChips();
    $('btn-reset-drag').classList.toggle('hidden', !hasManualOverrides() || state.previewMode !== '2d');

    const k = res.kpis;
    const sb = res.layout.seabed;
    if (k.reachable) {
      st.className = 'status-text';
      st.textContent = `校验通过 · ${k.total_objects} 个实体 · 能见度约 ${Math.round(k.estimated_visibility_m)} m`;
      $('preview-summary').textContent = `${sb.width_m} × ${sb.depth_m} m · 路径 ${k.path_length_m.toFixed(1)} m`;
    } else {
      st.className = 'status-text warn';
      st.textContent = '当前航线被障碍物遮挡，请拖动障碍移开航道';
      $('preview-summary').textContent = `${sb.width_m} × ${sb.depth_m} m · 航线受阻`;
    }
    drawPreview();
  } catch (err) {
    st.className = 'status-text warn';
    st.textContent = '空间略拥挤，请点击「重新随机位置」或调大空间尺寸';
  }
}

/* ---------- Isaac 3D Live Preview ---------- */
async function switchPreviewMode(mode) {
  state.previewMode = mode;
  document.querySelectorAll('#preview-mode-tabs .tab').forEach((t) => {
    t.classList.toggle('active', t.dataset.pmode === mode);
  });
  $('pane-preview-2d').classList.toggle('hidden', mode !== '2d');
  $('preview-foot-2d').classList.toggle('hidden', mode !== '2d');
  $('pane-preview-3d').classList.toggle('hidden', mode !== '3d');
  $('preview-foot-3d').classList.toggle('hidden', mode !== '3d');

  $('btn-reset-view').classList.toggle('hidden', mode !== '2d');
  $('btn-reset-drag').classList.toggle('hidden', mode !== '2d' || !hasManualOverrides());
  $('btn-refresh-3d').classList.toggle('hidden', mode !== '3d');
  $('btn-free-vram').classList.toggle('hidden', !state.p3d.workerWarm);

  if (mode === '2d') {
    drawPreview();
  } else if (state.p3d.stale || Object.keys(state.p3d.images).length === 0) {
    await request3dPreview();
  }
}

async function request3dPreview() {
  if (!state.spec || state.p3d.loading) return;
  state.p3d.loading = true;
  $('p3d-stale-bar').classList.add('hidden');
  $('p3d-loading').classList.remove('hidden');
  $('p3d-stage').classList.toggle('hidden', Object.keys(state.p3d.images).length === 0);
  $('p3d-loading-text').textContent = state.p3d.workerWarm
    ? '正在刷新 3D 实景（约 2 秒）...'
    : '正在启动无头 Isaac Sim 渲染器（首次约 15 秒，后续仅需 2 秒）...';
  $('btn-refresh-3d').disabled = true;

  try {
    const res = await api('/api/preview-3d', { spec: state.spec });
    state.p3d.workerWarm = Boolean(res.worker_warm);
    state.p3d.stale = false;
    state.p3d.images = {};
    (res.images || []).forEach((im) => {
      state.p3d.images[im.view] = `${im.url}?t=${Date.now()}`;
    });
    if (!state.p3d.images[state.p3d.activeCam]) {
      state.p3d.activeCam = Object.keys(state.p3d.images)[0] || 'overview';
    }
    update3dStageImage();
    $('p3d-timing').textContent = `${res.was_warm ? '热刷新' : '首次加载'} ${res.elapsed_s}s`;
    $('p3d-stage').classList.remove('hidden');
    $('btn-free-vram').classList.toggle('hidden', !state.p3d.workerWarm);
  } catch (err) {
    notify(`3D 预览失败: ${err.message}`);
    switchPreviewMode('2d');
  } finally {
    state.p3d.loading = false;
    $('p3d-loading').classList.add('hidden');
    $('btn-refresh-3d').disabled = false;
  }
}

function update3dStageImage() {
  const url = state.p3d.images[state.p3d.activeCam];
  if (url) $('p3d-image').src = url;
  document.querySelectorAll('#p3d-cam-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.cam === state.p3d.activeCam);
  });
}

/* ---------- 2D Blueprint Canvas with Direct Drag-and-Drop ---------- */
function screenToWorld(mx, my) {
  return [(mx - state.cam.cx) / state.cam.scale, (state.cam.cy - my) / state.cam.scale];
}

function findHitTarget(mx, my) {
  for (let i = state.hitTargets.length - 1; i >= 0; i -= 1) {
    const h = state.hitTargets[i];
    if (mx >= h.x && mx <= h.x + h.w && my >= h.y && my <= h.y + h.h) return h;
  }
  return null;
}

function bindPreviewCanvas() {
  const canvas = $('preview-canvas');

  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    state.cam.zoom = Math.max(0.55, Math.min(3.5, state.cam.zoom * (e.deltaY < 0 ? 1.1 : 0.9)));
    drawPreview();
  }, { passive: false });

  canvas.addEventListener('mousedown', (e) => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const hit = findHitTarget(mx, my);

    if (hit && state.preview?.layout) {
      const [wx, wy] = screenToWorld(mx, my);
      state.dragTarget = { ...hit, startWX: wx, startWY: wy, origWX: hit.wx, origWY: hit.wy };
      $('preview-tooltip').classList.add('hidden');
      canvas.style.cursor = 'grabbing';
      return;
    }

    state.cam.panning = true;
    state.cam.lx = e.clientX;
    state.cam.ly = e.clientY;
    canvas.style.cursor = 'grabbing';
  });

  window.addEventListener('mouseup', () => {
    if (state.dragTarget) {
      state.dragTarget = null;
      canvas.style.cursor = state.hoveredKey ? 'move' : 'grab';
      mark3dStale();
      validateAndPreview();
    }
    if (state.cam.panning) {
      state.cam.panning = false;
      canvas.style.cursor = 'grab';
    }
  });

  canvas.addEventListener('mousemove', (e) => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;

    if (state.dragTarget && state.preview?.layout && state.spec) {
      const [wx, wy] = screenToWorld(mx, my);
      const sw = Number(state.preview.layout.seabed.width_m);
      const sd = Number(state.preview.layout.seabed.depth_m);
      const nx = Math.max(-sw / 2 + 0.6, Math.min(sw / 2 - 0.6, state.dragTarget.origWX + (wx - state.dragTarget.startWX)));
      const ny = Math.max(-sd / 2 + 0.6, Math.min(sd / 2 - 0.6, state.dragTarget.origWY + (wy - state.dragTarget.startWY)));
      const dx = nx - state.dragTarget.wx;
      const dy = ny - state.dragTarget.wy;
      state.dragTarget.wx = nx;
      state.dragTarget.wy = ny;

      state.spec.manual_overrides = state.spec.manual_overrides || {};
      if (state.dragTarget.kind === 'rov') {
        state.preview.layout.rov_start_m[0] = nx;
        state.preview.layout.rov_start_m[1] = ny;
        state.spec.manual_overrides.rov_xy = [Number(nx.toFixed(4)), Number(ny.toFixed(4))];
      } else {
        state.spec.manual_overrides.placements = state.spec.manual_overrides.placements || {};
        if (state.dragTarget.kind === 'prop') {
          const p = state.preview.layout.placements.find((it) => it.prim_path === state.dragTarget.key);
          if (p) {
            p.position[0] = nx; p.position[1] = ny;
            p.box_xy = [p.box_xy[0] + dx, p.box_xy[1] + dy, p.box_xy[2] + dx, p.box_xy[3] + dy];
          }
          state.spec.manual_overrides.placements[state.dragTarget.key] = [Number(nx.toFixed(4)), Number(ny.toFixed(4))];
        } else if (state.dragTarget.kind === 'g1') {
          const g = state.preview.layout.g1_placements.find((it) => it.prim_path === state.dragTarget.key);
          if (g) {
            g.position[0] = nx; g.position[1] = ny;
            g.footprint_box_xy = [g.footprint_box_xy[0] + dx, g.footprint_box_xy[1] + dy, g.footprint_box_xy[2] + dx, g.footprint_box_xy[3] + dy];
            g.obstacle_boxes_xy = g.obstacle_boxes_xy.map((ob) => [ob[0] + dx, ob[1] + dy, ob[2] + dx, ob[3] + dy]);
          }
          state.spec.manual_overrides.placements[state.dragTarget.key] = [Number(nx.toFixed(4)), Number(ny.toFixed(4))];
        } else if (state.dragTarget.kind === 'portal') {
          state.preview.layout.portal_pillars.forEach((pil) => {
            pil.position[0] += dx; pil.position[1] += dy;
          });
          state.spec.manual_overrides.placements['/World/Structures/Frame'] = [Number(nx.toFixed(4)), Number(ny.toFixed(4))];
        }
      }
      drawPreview();
      return;
    }

    if (state.cam.panning) {
      state.cam.panX += e.clientX - state.cam.lx;
      state.cam.panY += e.clientY - state.cam.ly;
      state.cam.lx = e.clientX;
      state.cam.ly = e.clientY;
      drawPreview();
      return;
    }

    const tip = $('preview-tooltip');
    const hit = findHitTarget(mx, my);
    const nextHover = hit ? hit.key : null;
    if (nextHover !== state.hoveredKey) {
      state.hoveredKey = nextHover;
      canvas.style.cursor = hit ? 'move' : 'grab';
      drawPreview();
    }
    if (hit) {
      tip.textContent = `${hit.label} · 拖动可挪位置`;
      tip.style.left = `${Math.min(rect.width - 190, mx + 12)}px`;
      tip.style.top = `${Math.max(8, my - 10)}px`;
      tip.classList.remove('hidden');
    } else {
      tip.classList.add('hidden');
    }
  });

  canvas.addEventListener('mouseleave', () => {
    $('preview-tooltip').classList.add('hidden');
    if (state.hoveredKey) {
      state.hoveredKey = null;
      drawPreview();
    }
  });
}

function drawPreview() {
  const canvas = $('preview-canvas');
  if (!canvas || state.previewMode !== '2d' || state.page !== 'studio') return;
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 20) return;

  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const W = rect.width;
  const H = rect.height;
  ctx.clearRect(0, 0, W, H);
  state.hitTargets = [];

  if (!state.preview?.layout) return;
  const { layout, terrain_grid: grid } = state.preview;
  const sw = Number(layout.seabed.width_m);
  const sd = Number(layout.seabed.depth_m);
  const env = layout.environment || {};

  const pad = 42;
  const scale = Math.min((W - pad * 2) / sw, (H - pad * 2) / sd) * state.cam.zoom;
  const cx = W / 2 + state.cam.panX;
  const cy = H / 2 + state.cam.panY;
  state.cam.scale = scale;
  state.cam.cx = cx;
  state.cam.cy = cy;

  const toXY = (wx, wy) => [cx + wx * scale, cy - wy * scale];
  const toRect = (x0, y0, x1, y1) => {
    const [sx0, sy1] = toXY(x0, y1);
    const [sx1, sy0] = toXY(x1, y0);
    return { x: sx0, y: sy1, w: sx1 - sx0, h: sy0 - sy1 };
  };

  const sea = toRect(-sw / 2, -sd / 2, sw / 2, sd / 2);
  ctx.save();
  ctx.beginPath();
  ctx.roundRect(sea.x, sea.y, sea.w, sea.h, 6);
  ctx.fillStyle = '#f8fafc';
  ctx.fill();
  ctx.clip();

  if (grid && grid.mode === 'undulating' && grid.values) {
    const { nx, ny, min_z: minZ, max_z: maxZ } = grid;
    const cw = sea.w / (nx - 1);
    const ch = sea.h / (ny - 1);
    const span = Math.max(0.05, maxZ - minZ);
    for (let iy = 0; iy < ny - 1; iy += 1) {
      for (let ix = 0; ix < nx - 1; ix += 1) {
        const norm = (grid.values[iy][ix] - minZ) / span;
        const wx = -sw / 2 + (ix / (nx - 1)) * sw;
        const wy = -sd / 2 + ((iy + 1) / (ny - 1)) * sd;
        const [sx, sy] = toXY(wx, wy);
        ctx.fillStyle = `rgba(15, 23, 42, ${((1 - norm) * 0.055).toFixed(3)})`;
        ctx.fillRect(sx, sy, cw + 0.8, ch + 0.8);
      }
    }
  }

  const turb = Number(env.turbidity ?? 0.45);
  const bright = Math.min(1.3, Math.max(0.35, state.brightnessPct / 100));
  if (turb > 0.1) {
    ctx.fillStyle = `rgba(100, 116, 139, ${(turb * 0.12).toFixed(3)})`;
    ctx.fillRect(sea.x, sea.y, sea.w, sea.h);
  }
  if (bright < 0.95) {
    ctx.fillStyle = `rgba(15, 23, 42, ${((1 - bright) * 0.18).toFixed(3)})`;
    ctx.fillRect(sea.x, sea.y, sea.w, sea.h);
  }

  ctx.strokeStyle = 'rgba(0, 0, 0, 0.045)';
  ctx.lineWidth = 1;
  for (let x = Math.ceil(-sw / 2); x <= Math.floor(sw / 2); x += 2) {
    const [sx] = toXY(x, 0);
    ctx.beginPath(); ctx.moveTo(sx, sea.y); ctx.lineTo(sx, sea.y + sea.h); ctx.stroke();
  }
  for (let y = Math.ceil(-sd / 2); y <= Math.floor(sd / 2); y += 2) {
    const [, sy] = toXY(0, y);
    ctx.beginPath(); ctx.moveTo(sea.x, sy); ctx.lineTo(sea.x + sea.w, sy); ctx.stroke();
  }
  ctx.restore();

  ctx.strokeStyle = '#d4d4d8';
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.roundRect(sea.x, sea.y, sea.w, sea.h, 6);
  ctx.stroke();

  const path = layout.reachability?.path_xy || [];
  if (path.length > 1) {
    ctx.save();
    ctx.strokeStyle = state.dragTarget ? 'rgba(63, 63, 70, 0.35)' : '#3f3f46';
    ctx.lineWidth = 1.6;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    path.forEach((p, i) => {
      const [sx, sy] = toXY(p[0], p[1]);
      if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
    });
    ctx.stroke();
    ctx.restore();
  }

  const placedLabels = [];
  const drawLabel = (text, lx, ly, color = '#52525b', bold = false) => {
    ctx.font = `${bold ? '500 ' : ''}11px -apple-system, sans-serif`;
    const w = ctx.measureText(text).width;
    const box = { x0: lx - w / 2 - 4, y0: ly - 11, x1: lx + w / 2 + 4, y1: ly + 2 };
    if (placedLabels.some((b) => !(box.x1 < b.x0 || box.x0 > b.x1 || box.y1 < b.y0 || box.y0 > b.y1))) return;
    placedLabels.push(box);
    ctx.fillStyle = color;
    ctx.textAlign = 'center';
    ctx.fillText(text, lx, ly);
  };

  (layout.g1_placements || []).forEach((g1) => {
    const r = toRect(...g1.footprint_box_xy);
    const isHov = state.hoveredKey === g1.prim_path || state.dragTarget?.key === g1.prim_path;
    ctx.save();
    ctx.strokeStyle = isHov ? '#111111' : '#a1a1aa';
    ctx.lineWidth = isHov ? 1.5 : 1;
    ctx.setLineDash([3, 3]);
    ctx.strokeRect(r.x, r.y, r.w, r.h);
    ctx.setLineDash([]);

    ctx.fillStyle = '#27272a';
    (g1.obstacle_boxes_xy || []).forEach((ob) => {
      const or = toRect(...ob);
      ctx.fillRect(or.x, or.y, Math.max(2.5, or.w), Math.max(2.5, or.h));
    });
    drawLabel(assetLabel(g1.asset_id), r.x + r.w / 2, r.y - 6, '#18181b', true);
    ctx.restore();
    state.hitTargets.push({
      ...r,
      kind: 'g1',
      key: g1.prim_path,
      wx: g1.position[0],
      wy: g1.position[1],
      label: `${assetLabel(g1.asset_id)} (${g1.position[0].toFixed(1)}, ${g1.position[1].toFixed(1)}m)`,
    });
  });

  if (layout.portal_pillars?.length) {
    const pLeft = layout.portal_pillars[0].position;
    const pRight = layout.portal_pillars[1].position;
    const px = pLeft[0];
    const py = 0.5 * (pLeft[1] + pRight[1]);
    const gr = toRect(px - 0.18, py - 1.1, px + 0.18, py + 1.1);
    const isHov = state.hoveredKey === '/World/Structures/Frame';
    ctx.strokeStyle = isHov ? '#000000' : '#27272a';
    ctx.lineWidth = isHov ? 2.6 : 2;
    ctx.strokeRect(gr.x, gr.y, gr.w, gr.h);
    drawLabel('门架', gr.x + gr.w / 2, gr.y - 6, '#18181b', true);
    state.hitTargets.push({
      x: gr.x - 4, y: gr.y - 4, w: gr.w + 8, h: gr.h + 8,
      kind: 'portal',
      key: '/World/Structures/Frame',
      wx: px,
      wy: py,
      label: `穿行门架 (${px.toFixed(1)}, ${py.toFixed(1)}m)`,
    });
  }

  (layout.placements || []).forEach((p) => {
    const r = toRect(...p.box_xy);
    const isTarget = p.role === 'target';
    const isHov = state.hoveredKey === p.prim_path || state.dragTarget?.key === p.prim_path;
    const w = Math.max(7, r.w);
    const h = Math.max(7, r.h);
    const x = r.x + (r.w - w) / 2;
    const y = r.y + (r.h - h) / 2;

    ctx.save();
    if (isTarget) {
      const cxT = x + w / 2;
      const cyT = y + h / 2;
      ctx.beginPath();
      ctx.arc(cxT, cyT, Math.max(11, Math.max(w, h) * 0.8), 0, Math.PI * 2);
      ctx.strokeStyle = '#dc2626';
      ctx.lineWidth = isHov ? 2.2 : 1.5;
      ctx.stroke();

      ctx.fillStyle = '#dc2626';
      ctx.beginPath();
      ctx.arc(cxT, cyT, 3.8, 0, Math.PI * 2);
      ctx.fill();
      drawLabel(`${assetLabel(p.asset_id)} (目标)`, cxT, y - 7, '#b91c1c', true);
    } else {
      ctx.fillStyle = isHov ? '#71717a' : '#a1a1aa';
      ctx.strokeStyle = isHov ? '#111111' : '#52525b';
      ctx.lineWidth = isHov ? 1.6 : 1;
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, 2);
      ctx.fill();
      ctx.stroke();
      drawLabel(assetLabel(p.asset_id), x + w / 2, y - 5, '#52525b', false);
    }
    ctx.restore();

    state.hitTargets.push({
      x: x - 5, y: y - 5, w: w + 10, h: h + 10,
      kind: 'prop',
      key: p.prim_path,
      wx: p.position[0],
      wy: p.position[1],
      label: `${assetLabel(p.asset_id)}${isTarget ? ' · 目标' : ''} (${p.position[0].toFixed(1)}, ${p.position[1].toFixed(1)}m)`,
    });
  });

  if (layout.rov_start_m) {
    const [rx, ry] = toXY(layout.rov_start_m[0], layout.rov_start_m[1]);
    const isHov = state.hoveredKey === 'rov' || state.dragTarget?.key === 'rov';
    ctx.save();
    ctx.fillStyle = '#111111';
    ctx.beginPath();
    ctx.arc(rx, ry, isHov ? 6.5 : 5, 0, Math.PI * 2);
    ctx.fill();
    drawLabel('起点', rx, ry - 9, '#111111', true);
    ctx.restore();
    state.hitTargets.push({
      x: rx - 9, y: ry - 9, w: 18, h: 18,
      kind: 'rov',
      key: 'rov',
      wx: layout.rov_start_m[0],
      wy: layout.rov_start_m[1],
      label: `ROV 起点 (${layout.rov_start_m[0].toFixed(1)}, ${layout.rov_start_m[1].toFixed(1)}m)`,
    });
  }
}

/* ---------- Events ---------- */
function bindEvents() {
  // Topbar page navigation
  document.querySelectorAll('#top-nav .nav-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchPage(btn.dataset.page));
  });

  // Asset library tabs & filter
  document.querySelectorAll('#intake-tabs .tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      const m = tab.dataset.intake;
      document.querySelectorAll('#intake-tabs .tab').forEach((t) => t.classList.toggle('active', t === tab));
      $('intake-local').classList.toggle('hidden', m !== 'local');
      $('intake-polyhaven').classList.toggle('hidden', m !== 'polyhaven');
    });
  });

  document.querySelectorAll('#catalog-filter-tabs .tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      state.assetFilter = tab.dataset.filter;
      document.querySelectorAll('#catalog-filter-tabs .tab').forEach((t) => t.classList.toggle('active', t === tab));
      renderAssetLibraryPage();
    });
  });

  $('btn-import-asset').addEventListener('click', handleImportLocalAsset);
  $('btn-ph-download').addEventListener('click', handlePolyHavenDownload);

  // Studio mode tabs (template / text)
  document.querySelectorAll('.composer-top .tab[data-mode]').forEach((tab) => {
    tab.addEventListener('click', () => {
      state.mode = tab.dataset.mode;
      document.querySelectorAll('.composer-top .tab[data-mode]').forEach((t) => t.classList.toggle('active', t === tab));
      $('pane-template').classList.toggle('hidden', state.mode !== 'template');
      $('pane-text').classList.toggle('hidden', state.mode !== 'text');
      const tpl = allTemplates().find((t) => t.id === state.spec?.template);
      $('row-difficulty').classList.toggle('hidden', state.mode !== 'template' || Boolean(tpl?.is_custom));
    });
  });

  $('select-llm-preset').addEventListener('change', (e) => {
    applyLlmPreset(e.target.value, { overwriteInputs: true });
    saveLocalLlm();
  });
  $('llm-model').addEventListener('input', updateLlmActiveLabel);
  $('btn-llm-test').addEventListener('click', testLlmConnection);
  $('input-prompt').addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') parseText();
  });

  // Custom template inline save
  $('btn-confirm-tpl').addEventListener('click', saveCurrentAsTemplate);
  $('btn-cancel-tpl').addEventListener('click', () => $('save-tpl-inline').classList.add('hidden'));
  $('input-tpl-name').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') saveCurrentAsTemplate();
    if (e.key === 'Escape') $('save-tpl-inline').classList.add('hidden');
  });

  $('btn-reroll').addEventListener('click', () => {
    if (!state.spec) return;
    state.spec.seed = Math.floor(10 + Math.random() * 9900);
    state.spec.manual_overrides = {};
    mark3dStale();
    validateAndPreview();
  });

  $('btn-reset-drag').addEventListener('click', () => {
    if (!state.spec) return;
    state.spec.manual_overrides = {};
    mark3dStale();
    validateAndPreview();
    notify('已还原手动挪动的位置');
  });

  $('btn-reset-view').addEventListener('click', () => {
    state.cam.zoom = 1.0;
    state.cam.panX = 0;
    state.cam.panY = 0;
    drawPreview();
  });

  document.querySelectorAll('#preview-mode-tabs .tab').forEach((tab) => {
    tab.addEventListener('click', () => switchPreviewMode(tab.dataset.pmode));
  });
  $('btn-refresh-3d').addEventListener('click', request3dPreview);
  $('btn-stale-rerender').addEventListener('click', request3dPreview);
  document.querySelectorAll('#p3d-cam-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.p3d.activeCam = btn.dataset.cam;
      update3dStageImage();
    });
  });
  $('btn-free-vram').addEventListener('click', async () => {
    try {
      await api('/api/preview-3d/stop', {});
      state.p3d.workerWarm = false;
      $('btn-free-vram').classList.add('hidden');
      notify('已关闭后台 Isaac 渲染进程并释放显存');
    } catch (err) {
      notify(err.message);
    }
  });

  $('btn-llm-toggle').addEventListener('click', () => $('llm-box').classList.toggle('hidden'));
  $('btn-parse').addEventListener('click', parseText);

  document.querySelectorAll('#diff-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#diff-seg .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
      loadTemplate(state.spec?.template || 'pipeline_inspection', btn.dataset.diff, state.spec?.seed || 42);
    });
  });

  $('slider-size').addEventListener('input', (e) => {
    const w = parseInt(e.target.value, 10);
    const d = Math.max(10, Math.round((w * 0.75) / 2) * 2);
    $('val-size').textContent = `${w} × ${d} m`;
    state.spec.seabed.width_m = w;
    state.spec.seabed.depth_m = d;
    schedulePreview();
  });

  document.querySelectorAll('#terrain-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.terrain;
      document.querySelectorAll('#terrain-seg .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
      $('slider-amp').disabled = (mode === 'flat');
      const amp = mode === 'flat' ? 0 : (parseFloat($('slider-amp').value) || 0.30);
      $('val-amp').textContent = `${amp.toFixed(2)} m`;
      state.spec.seabed.terrain_mode = mode;
      state.spec.seabed.amplitude_m = amp;
      schedulePreview(80);
    });
  });

  $('slider-amp').addEventListener('input', (e) => {
    const amp = parseFloat(e.target.value);
    $('val-amp').textContent = `${amp.toFixed(2)} m`;
    state.spec.seabed.terrain_mode = 'undulating';
    state.spec.seabed.amplitude_m = amp;
    schedulePreview();
  });

  $('slider-turbidity').addEventListener('input', (e) => {
    $('val-turbidity').textContent = parseFloat(e.target.value).toFixed(2);
    updateLightingFromSliders();
    schedulePreview(100);
  });

  $('slider-brightness').addEventListener('input', (e) => {
    state.brightnessPct = parseInt(e.target.value, 10);
    $('val-brightness').textContent = `${state.brightnessPct}%`;
    updateLightingFromSliders();
    schedulePreview(120);
  });

  $('chk-ecology').addEventListener('change', (e) => {
    state.spec.environment.ecology_enabled = e.target.checked;
    state.spec.environment.ecology_density = e.target.checked ? 1.0 : 0.0;
    schedulePreview();
  });
  $('chk-robot').addEventListener('change', (e) => { state.spec.include_robot = e.target.checked; mark3dStale(); });
  $('chk-dynamic').addEventListener('change', (e) => { state.spec.dynamic_target = e.target.checked; });

  $('btn-add-asset').addEventListener('click', () => addAssetToCurrentScene($('select-add-asset').value));

  $('btn-batch').addEventListener('click', async () => {
    const count = Math.max(2, Math.min(20, parseInt($('batch-count').value, 10) || 5));
    try {
      await api('/api/generate-batch', {
        templates: [state.spec?.template || 'pipeline_inspection'],
        difficulties: [state.spec?.difficulty || 'medium'],
        seed_start: Math.floor(100 + Math.random() * 800),
        seeds_per_combo: count,
        water_preset: state.spec.water_preset,
        environment: state.spec.environment,
        include_robot: $('chk-robot').checked,
        dynamic_target: $('chk-dynamic').checked,
      });
      notify(`已在后台启动批量生成 (${count} 个场景)`);
      toggleDrawer(true);
      startJobsPoll();
    } catch (err) {
      notify(err.message);
    }
  });

  $('btn-generate').addEventListener('click', async () => {
    if (!state.spec) return;
    const btn = $('btn-generate');
    const trio = $('chk-water-trio').checked;
    btn.disabled = true;
    btn.textContent = trio ? '导出三档对照中...' : '生成中...';
    try {
      const res = await api('/api/generate', { spec: state.spec, export_water_trio: trio });
      showResult(res.scene, res.trio_scenes);
      await refreshHistory();
      notify(trio ? '已导出清澈 / 近岸 / 浑浊三套同布局场景' : `已生成 ${res.scene.dir_name}`);
    } catch (err) {
      notify(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = '生成 USD 场景';
    }
  });

  $('btn-open-isaac').addEventListener('click', () => openIsaac('overview'));
  $('btn-open-rov').addEventListener('click', () => openIsaac('rov'));
  $('btn-copy-path').addEventListener('click', () => {
    if (state.activeScene) {
      navigator.clipboard?.writeText(state.activeScene.scene_path);
      notify('路径已复制 (目录内含 episode_meta.json)');
    }
  });

  $('btn-history').addEventListener('click', () => toggleDrawer(true));
  $('btn-close-drawer').addEventListener('click', () => toggleDrawer(false));
  $('backdrop').addEventListener('click', () => toggleDrawer(false));
}

function showResult(sc, trioList) {
  state.activeScene = sc;
  if (!sc) return;
  $('result-name').textContent = (Array.isArray(trioList) && trioList.length === 3)
    ? `${sc.dir_name} (等 3 套水质对照 + episode_meta.json)`
    : `${sc.dir_name} (含 episode_meta.json)`;
  $('result-path').textContent = sc.scene_path;
  $('result-bar').classList.remove('hidden');
}

async function openIsaac(view) {
  if (!state.activeScene) return;
  try {
    await api('/api/actions/open-isaac', { scene: state.activeScene.scene_path, view });
    notify('正在启动 Isaac Sim...');
  } catch (err) {
    notify(err.message);
  }
}

function toggleDrawer(open) {
  $('drawer').classList.toggle('hidden', !open);
  $('backdrop').classList.toggle('hidden', !open);
  if (open) refreshHistory();
}

function startJobsPoll() {
  if (state.jobTimer) return;
  pollJobs();
  state.jobTimer = setInterval(pollJobs, 2000);
}

async function pollJobs() {
  try {
    const res = await api('/api/jobs');
    const jobs = res.jobs || [];
    const active = jobs.filter((j) => j.status === 'queued' || j.status === 'running');
    $('job-indicator').classList.toggle('hidden', active.length === 0);

    const area = $('jobs-area');
    if (active.length) {
      area.classList.remove('hidden');
      area.innerHTML = active.map((j) => `<div>${j.title} · ${j.message}</div>`).join('');
    } else {
      area.classList.add('hidden');
    }

    const dlActive = active.find((j) => j.kind === 'download_asset');
    if (dlActive) {
      $('ph-dl-status').textContent = dlActive.message;
    }

    for (const j of jobs) {
      if (j.status === 'completed' && !state.doneJobs.has(j.id)) {
        state.doneJobs.add(j.id);
        notify(`已完成：${j.title}`);
        if (j.kind === 'download_asset') {
          $('ph-dl-status').textContent = j.message;
          const [meta, cat] = await Promise.all([api('/api/meta'), api('/api/assets')]);
          state.meta = meta;
          applyCatalogState(cat, meta.assets);
        } else {
          await refreshHistory();
        }
      } else if (j.status === 'failed' && !state.doneJobs.has(j.id)) {
        state.doneJobs.add(j.id);
        notify(j.message || `任务失败: ${j.title}`);
        if (j.kind === 'download_asset') $('ph-dl-status').textContent = j.message;
      }
    }

    if (!active.length && state.jobTimer) {
      clearInterval(state.jobTimer);
      state.jobTimer = null;
    }
  } catch (_) {}
}

async function refreshHistory() {
  try {
    const res = await api('/api/history?limit=30');
    const items = res.items || [];
    const wrap = $('history-items');
    if (!items.length) {
      wrap.innerHTML = '<div style="color:#a1a1aa;padding:18px 4px;font-size:12.5px;">暂无记录</div>';
      return;
    }
    wrap.innerHTML = '';
    items.forEach((sc) => {
      const row = document.createElement('div');
      row.className = 'hist-row';
      const w = sc.seabed?.width_m || 16;
      const d = sc.seabed?.depth_m || 12;
      const canDel = sc.dir_name.startsWith('studio-');
      row.innerHTML = `
        <div class="hist-row-main">
          <span class="hist-row-title">${sc.dir_name}</span>
          <span class="hist-row-sub">${w}×${d}m</span>
        </div>
        ${canDel ? `<button type="button" class="hist-del-btn" data-del-hist="${sc.dir_name}" title="删除该记录">×</button>` : ''}
      `;
      row.querySelector('.hist-row-main').addEventListener('click', async () => {
        showResult(sc);
        if (sc.spec) {
          syncUI(sc.spec);
          mark3dStale();
          await validateAndPreview();
        }
        toggleDrawer(false);
        switchPage('studio');
        notify(`已载入 ${sc.dir_name}`);
      });
      const delBtn = row.querySelector('[data-del-hist]');
      if (delBtn) {
        delBtn.addEventListener('click', async (e) => {
          e.stopPropagation();
          try {
            await api('/api/history/delete', { dir_name: sc.dir_name });
            if (state.activeScene?.dir_name === sc.dir_name) {
              state.activeScene = null;
              $('result-bar').classList.add('hidden');
            }
            await refreshHistory();
            notify(`已清理 ${sc.dir_name}`);
          } catch (err) {
            notify(err.message);
          }
        });
      }
      wrap.appendChild(row);
    });
  } catch (_) {}
}

document.addEventListener('DOMContentLoaded', init);

/*
 * 受け箱のページの描画と安全の決まり。inbox:setup が inbox.html（印と骨組み）・inbox.css（見た目）・inbox-data.js と一緒に公開する。
 * inbox-data.js の後に読み込まれ、購読・状態・送信はそれに任せる（受け渡しは window.ipInboxData の1つの名前空間だけ）。選んだ並べ方だけをこの端末に覚える。
 * DB の形と状態の決め方は ../../ask/references/record.md にある。受け持ち: 印の JSON（#ip-inbox の template・name）を読み、
 * 見出しと状態の数・呼ぶ側の絞り込み・探す・状態の列（タスクの束）・タスクで並べる表示・詳細（#<問いの ID> で開く）・答えの履歴・答える欄を描く。
 * 答えは数えない（状態・件数・食い違いの印・履歴の1件ずつの扱いは inbox-data.js の関数から取る）。書きかけの答え（選んだ種類・選択肢・補足）は ui.draft に持ち、購読の更新で欄を描き直しても消さない。
 * 安全の決まり:
 * - 値はすべて文字として出す（textContent・createTextNode）。HTML として入れる関数（innerHTML など）・eval・Function・
 *   文字列を渡す setTimeout と setInterval は使わない。ページを移る処理（location への代入・window.open など）も使わない。
 * - リンクにするのは safeUrl（https:// で始まる URL）・blobUrl（assets の ID を確かめた /_blob/<ID>）・hashRef（問いの ID の形を確かめた #<問いの ID>）の結果だけ。
 *   画像は blobUrl の結果だけにする。URL を取るプロパティ（href・src）には、確かめた結果を入れた const を = で入れる形でだけ書く。el() は URL_ATTRS を受け付けない。
 * - 値をキーにして表を引くときは own() で自分の持つキーだけを引く（"constructor" などで崩れないため）。受け取る前の問いでは、どの答えが採られるかを名指ししない（ページからはサーバーの時刻が見えない）。
 */
(function () {
  'use strict';
  const data = window.ipInboxData;
  const store = data.store;
  const { asText, asList, asRecord, timeOf } = data;
  const KIND = { pick: '選ぶ', amend: '直して採る', text: '文章で返す', skip: '見送る' };
  const VIA = { page: '画面', chat: 'チャット' };
  const NOTE_LABEL = { pick: '補足（任意）', amend: 'どう直して採るか（必須）', text: '答え（必須）', skip: '見送る理由（任意）' };
  const COLUMNS = [
    ['waiting', '未回答', 'あなたの答えを待っている'],
    ['answered', '答えあり', 'エージェントの受け取り待ち'],
    ['taken', '受け取り済み', 'エージェントが受け取って再開した'],
    ['closed', '閉じた', '使い終わったもの'],
  ];
  const STATE_LABEL = Object.fromEntries(COLUMNS.map(([state, label]) => [state, label]));
  // 答えの履歴の1件の扱い（inbox-data.js の historyOf の role）ごとの札と色
  const ROLE = {
    answer: ['答え', ''],
    adopted: ['採られた答え', 'ok'],
    conflict: ['食い違い', 'warn'],
    late: ['受け取りの後に届いた答え（使われない）', 'late'],
    unclaimed: ['受け取られずに閉じた（使われない）', 'late'],
    shape: ['形の違う答え（使われない）', 'late'],
    secret: ['認証の値に見える文を含む答え（使われない）', 'late'],
  };
  const URL_ATTRS = new Set(['href', 'src', 'srcset', 'srcdoc', 'action', 'formaction', 'poster', 'data', 'cite',
    'background', 'ping', 'xlink:href']);

  // 画面の状態（受け箱の中身は inbox-data.js の store にある）
  const ui = {
    config: {}, // 印の JSON（template・name）
    view: 'board', // 並べ方: board（状態で並べる）| tasks（タスクで並べる）
    asker: '', // 絞り込む呼ぶ側（空ならすべて）
    query: '', // 探す文字
    selectedId: null, // 詳細に出している問いの ID
    drawerOpen: false,
    focusBack: null, // 詳細を閉じたときにフォーカスを戻す要素
    mainKey: null, // 詳細の問いの中身を描いたときの鍵（中身が変わったときだけ描き直す）
    formFor: null, // 答える欄を作った問いの ID
    syncForm: null, // 答える欄を、読み込みの状態と選んだ種類に合わせる関数
    draft: emptyDraft(), // 書きかけの答え
  };
  // 書きかけの答え。開く問いが変わる・詳細を閉じる・送れたときだけ空にする（購読の更新では空にしない）
  function emptyDraft() {
    return { kind: '', option: null, note: '' };
  }

  // 小さな道具
  const $ = (selector) => document.querySelector(selector);
  const own = (table, key) => (typeof key === 'string' && Object.hasOwn(table, key) ? table[key] : undefined);
  const present = (child) => child != null && child !== false;
  const toNode = (child) => (child instanceof Node ? child : document.createTextNode(String(child)));
  const toNodes = (children) => children.flat(9).filter(present).map(toNode);
  const fill = (node, ...children) => node.replaceChildren(...toNodes(children));
  const nameOf = (id) => (id && id === store.me ? 'あなた' : store.names.get(id) || 'だれか');
  const optionText = (entry) => (entry.option ? ' ・ ' + asText(entry.option) : '');
  const kindText = (entry) => (own(KIND, entry.kind) || asText(entry.kind)) + optionText(entry);
  const motion = () => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');
  const paragraph = (body) => el('p', { class: 'txt' }, asText(body));
  const block = (title, body) => (asText(body) ? [el('h3', null, title), paragraph(body)] : null);
  const loading = () => data.feed('decisions') === 'wait';
  function el(tag, attributes, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes || {})) {
      if (value == null || value === false) continue;
      if (URL_ATTRS.has(name.toLowerCase())) throw new TypeError('el() does not set URL attributes: ' + name);
      if (name === 'class') node.className = value;
      else if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? '' : String(value));
    }
    node.append(...toNodes(children));
    return node;
  }
  function formatTime(value) {
    if (!timeOf(value)) return asText(value);
    const parts = { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' };
    return new Date(value).toLocaleString('ja-JP', parts);
  }
  function timeAgo(value) {
    const time = timeOf(value);
    if (!time) return '';
    const minutes = Math.round((Date.now() - time) / 60000);
    if (minutes < 1) return 'たった今';
    if (minutes < 60) return minutes + '分前';
    const hours = Math.round(minutes / 60);
    if (hours < 24) return hours + '時間前';
    const days = Math.round(hours / 24);
    return days < 7 ? days + '日前' : formatTime(value);
  }

  // リンクと画像: 確かめた結果（値か null）だけを href・src に入れる
  function safeUrl(value) {
    return typeof value === 'string' && /^https:\/\//i.test(value) ? value : null;
  }
  function blobId(value) {
    return typeof value === 'string' && /^[A-Za-z0-9_-]+$/.test(value) ? value : null;
  }
  function blobUrl(value) {
    const id = blobId(value);
    return id ? '/_blob/' + id : null;
  }
  // 問いの ID の形（record.md の d-<YYYYMMDD>-<HHMMSS>-<英小文字と数字4つ>）
  function decisionId(value) {
    return typeof value === 'string' && /^d-[0-9]{8}-[0-9]{6}-[a-z0-9]{4}$/.test(value) ? value : null;
  }
  function hashRef(value) {
    const id = decisionId(value);
    return id ? '#' + id : null;
  }
  // ダウンロードの名前: 確かめた assets の ID に、ask が文字の材料を上げる拡張子（scan.py の ext の .txt）を足す
  function downloadName(asset, type) {
    const id = blobId(asset);
    if (!id) return null;
    return type === 'file' ? id + '.txt' : id;
  }
  function link(value, text) {
    const url = safeUrl(value);
    if (!url) return el('span', null, text || '');
    const anchor = el('a', { rel: 'noopener noreferrer', target: '_blank' }, text || url);
    anchor.href = url;
    return anchor;
  }
  function fileLink(asset, type, text) {
    const url = blobUrl(asset);
    if (!url) return el('span', { class: 'meta' }, '（ダウンロードできません）');
    const anchor = el('a', { class: 'dl', download: downloadName(asset, type) }, text);
    anchor.href = url;
    return anchor;
  }
  function image(asset, alt) {
    const url = blobUrl(asset);
    if (!url) return null;
    const picture = el('img', { alt, loading: 'lazy' });
    picture.src = url;
    return picture;
  }
  function cardLink(id, className, ...children) {
    const ref = hashRef(id);
    if (!ref) return el('div', { class: className }, ...children);
    const anchor = el('a', { class: className }, ...children);
    anchor.href = ref;
    // ハッシュを外せなかったとき（history が断るページ）も同じ問いをもう一度開けるようにする（同じハッシュでは hashchange が来ない）
    anchor.addEventListener('click', () => location.hash === ref && route());
    return anchor;
  }

  // 一覧（見出し・状態の数・絞り込み・状態の列・タスクの束）
  function render() {
    renderStatus();
    renderHead();
    renderChips();
    const decisions = data.filterDecisions(ui.asker, ui.query);
    $('#board').hidden = ui.view !== 'board';
    $('#tasks').hidden = ui.view !== 'tasks';
    for (const button of document.querySelectorAll('.seg button')) {
      button.setAttribute('aria-pressed', String(button.dataset.view === ui.view));
    }
    if (ui.view === 'board') renderBoard(decisions);
    else renderTasks(decisions);
    if (ui.drawerOpen) renderDrawer();
  }
  function statusText() {
    if (store.offline) return store.offline;
    if (data.feedFailed('decisions')) return '読み込めませんでした（' + data.feedFailure('decisions') + '）。';
    if (store.slow) return '受け箱からの返事がまだありません。表示が古いかもしれません。';
    return '';
  }
  function renderStatus() {
    const text = statusText();
    $('#status').textContent = text;
    $('#status').classList.toggle('bad', Boolean(text));
  }
  function headline(counts) {
    if (store.offline) return ['受け箱を開けません'];
    if (data.feedFailed('decisions')) return ['受け箱を読み込めませんでした'];
    if (loading()) return ['読み込んでいます…'];
    if (!store.decisions.length) return ['問いはありません'];
    const waiting = counts.get('waiting');
    if (waiting) return ['あなたの判断を待っている問い ', el('span', { class: 'num' }, waiting), ' 件'];
    return ['判断を待っている問いはありません'];
  }
  function lede(counts) {
    const answered = counts.get('answered');
    if (answered) return `答えた ${answered} 件は、エージェントが次の回に受け取ります。`;
    return '答えると、エージェントが次の回に受け取って作業を再開します。';
  }
  function renderHead() {
    const shown = !store.offline && !data.feedFailed('decisions') && !loading();
    const counts = data.stateCounts();
    const name = asText(ui.config.name);
    $('#boxname').textContent = name ? '受け箱「' + name + '」' : '受け箱';
    document.title = name ? '受け箱「' + name + '」' : '受け箱';
    fill($('#headline'), headline(counts));
    $('#lede').textContent = shown ? lede(counts) : '';
    const count = (state) => el('b', null, shown ? counts.get(state) : '–');
    const stat = ([state, label]) => el('button',
      { type: 'button', class: 'stat s-' + state, onclick: () => jump(state) },
      el('span', { class: 'dot' }), label, count(state));
    fill($('#stats'), COLUMNS.map(stat));
  }
  function jump(state) {
    if (ui.view !== 'board') setView('board');
    const column = $('#col-' + state);
    if (column) column.scrollIntoView({ behavior: motion(), block: 'nearest', inline: 'start' });
  }
  function renderChips() {
    const askers = data.askers();
    if (ui.asker && !askers.includes(ui.asker)) ui.asker = '';
    const choose = (asker) => () => filterBy(asker, ui.query);
    const chip = ([asker, label]) => el('button',
      { type: 'button', class: 'chip', 'aria-pressed': String(ui.asker === asker), onclick: choose(asker) }, label);
    fill($('#chips'), [['', 'すべて'], ...askers.map((asker) => [asker, asker])].map(chip));
  }
  function cardAnswer(decision, state) {
    const adopted = data.copiesOf(decision).adopted;
    if (state === 'answered') return el('span', { class: 'ca' }, '答え ' + data.answerCount(decision) + ' 件');
    if ((state === 'taken' || state === 'closed') && adopted) {
      return el('span', { class: 'ca' }, kindText(adopted) + ' ・ ' + nameOf(adopted.by));
    }
    return null;
  }
  function cardBadges(decision, state) {
    const recommended = asRecord(decision.data.recommended);
    const copies = data.copiesOf(decision);
    const conflicts = state === 'taken' || state === 'closed' ? copies.conflicts.length + copies.conflictsMore : 0;
    const badges = [];
    if (data.conflicting(decision)) badges.push(el('span', { class: 'b warn' }, '食い違いあり'));
    if (conflicts) badges.push(el('span', { class: 'b warn' }, '食い違い ' + conflicts));
    if (state === 'waiting' && recommended) badges.push(el('span', { class: 'b' }, '推奨 ' + asText(recommended.option)));
    return badges.length ? el('span', { class: 'badges' }, badges) : null;
  }
  function card(decision) {
    const state = data.stateOf(decision);
    const since = timeAgo(state === 'closed' ? decision.data.closedAt : decision.data.createdAt);
    const meta = el('span', { class: 'cm' }, el('span', null, asText(decision.data.asker)), el('span', null, since));
    const title = el('span', { class: 'ct' }, asText(decision.data.title));
    return cardLink(decision.id, 'card', title, meta, cardAnswer(decision, state), cardBadges(decision, state));
  }
  function emptyText(state) {
    if (data.feedFailed('decisions')) return '読み込めませんでした';
    if (loading()) return '…';
    return state === 'waiting' ? '答えを待っている問いはありません' : 'なし';
  }
  function column([state, label, hint], decisions) {
    const inColumn = data.inState(decisions, state);
    const keepDays = data.shownKeepDays();
    const days = state === 'closed' && keepDays != null ? '（' + keepDays + ' 日で消える）' : '';
    const head = el('header', { class: 'col-h' }, el('span', { class: 'dot' }), el('h2', null, label),
      el('span', { class: 'cnt' }, inColumn.length), el('p', { class: 'hint' }, hint + days));
    const empty = el('p', { class: 'empty' }, emptyText(state));
    const body = inColumn.length ? data.groupByTask(inColumn).map(groupBlock) : empty;
    return el('section',
      { class: 'col c-' + state + ' s-' + state, id: 'col-' + state, 'aria-label': label }, head, body);
  }
  function groupBlock(group) {
    const key = group.key ? el('span', { class: 'key' }, group.key) : null;
    const head = el('div', { class: 'grp-h' }, key, el('span', { class: 'gt' }, group.title));
    return el('div', { class: 'grp' }, head, el('div', { class: 'cards' }, group.decisions.map(card)));
  }
  function renderBoard(decisions) {
    fill($('#board'), COLUMNS.map((columnInfo) => column(columnInfo, decisions)));
  }
  // 問いを読み込めていない間はそのことを、読み込めたら loaded を出す（「問いはありません」「見つかりません」と取り違えない）
  function unloadedText(loaded) {
    if (data.feedFailed('decisions')) return '読み込めませんでした';
    if (loading()) return '読み込んでいます…';
    return loaded;
  }
  function renderTasks(decisions) {
    const summaries = data.taskSummaries(decisions);
    const empty = unloadedText(store.decisions.length ? '当てはまる問いはありません' : '問いはありません');
    fill($('#tasks'), summaries.length ? summaries.map(taskBlock) : el('p', { class: 'empty' }, empty));
  }
  function taskBlock(summary) {
    const total = summary.decisions.length;
    const bar = el('span', null);
    bar.style.width = (total ? Math.round((summary.answered / total) * 100) : 0) + '%';
    const key = summary.key ? el('span', { class: 'key' }, summary.key) : null;
    const title = el('h2', null, summary.url ? link(summary.url, summary.title) : summary.title);
    const counts = `${summary.askers.join('・')} ・ ${total} 件のうち ${summary.answered} 件に答えあり`;
    const head = el('header', { class: 'task-h' }, key, title, el('span', { class: 'task-m' }, counts));
    const progress = el('div', { class: 'prog', 'aria-hidden': 'true' }, bar);
    return el('section', { class: 'task' }, head, progress, el('ul', { class: 'tl' }, summary.decisions.map(taskRow)));
  }
  function taskRow(decision) {
    const state = data.stateOf(decision);
    const pill = el('span', { class: 'pill s-' + state }, own(STATE_LABEL, state));
    return el('li', null, cardLink(decision.id, 'row', pill, el('span', null, asText(decision.data.title))));
  }

  // 詳細（問いの中身・答えの履歴・答える欄）
  const optionRadios = () => [...document.querySelectorAll('#dw-main input[name=option]')];
  function evidenceItem(item) {
    const label = asText(item.label);
    const parts = [item.url ? link(item.url, label || asText(item.url)) : label];
    if (item.asset && item.type !== 'image') parts.push(' ', fileLink(item.asset, item.type, 'ダウンロード'));
    if (item.text) parts.push(' ', el('q', null, asText(item.text)));
    if (item.asset && item.type === 'image') parts.push(image(item.asset, label));
    return el('li', null, parts);
  }
  // 選択肢のカード。答えられる問いでは選べるようにし、書きかけの答えで選んだものを選んだまま描く
  function optionCard(option, recommended, answerable) {
    const id = asText(option.id);
    const facts = [['メリット', option.pros], ['デメリット', option.cons], ['使う人から見て変わること', option.userImpact]];
    const mark = recommended && recommended.option === option.id ? el('span', { class: 'rec' }, '推奨') : null;
    const what = el('b', null, asText(option.what));
    const head = el('span', { class: 'oh' }, el('span', { class: 'oid' }, id), what, mark);
    const fact = ([term, value]) => [el('dt', null, term), el('dd', null, asText(value) || '—')];
    const list = el('dl', null, facts.map(fact));
    if (!answerable) return el('div', { class: 'opt' }, head, list);
    const choose = () => (ui.draft.option = id);
    const chosen = ui.draft.option === id;
    const radio = el('input',
      { type: 'radio', name: 'option', value: id, form: 'af', checked: chosen, onchange: choose });
    return el('label', { class: 'opt' }, radio, head, list);
  }
  function impactList(impact) {
    const blocked = asList(impact.blocked).map(asText).join('、') || 'なし';
    return el('dl', null, el('dt', null, '再開する所'), el('dd', null, asText(impact.resume) || '—'),
      el('dt', null, '一緒に止まっているもの'), el('dd', null, blocked));
  }
  function renderMain(decision, answerable) {
    const fields = decision.data;
    const recommended = asRecord(fields.recommended);
    const task = data.taskOf(decision);
    const options = asList(fields.options).filter(asRecord);
    const evidence = asList(fields.evidence).filter(asRecord);
    const refs = asList(fields.refs).filter(asRecord);
    const optionsTitle = answerable ? '選択肢（選んで答える）' : '選択肢';
    const optionCards = options.map((option) => optionCard(option, recommended, answerable));
    const refLinks = refs.map((ref, index) => [index ? '　' : '', link(ref.url, asText(ref.label))]);
    const taskKey = task.key ? [el('span', { class: 'key' }, task.key), ' '] : null;
    fill($('#dw-main'),
      el('p', { class: 'meta' }, taskKey, task.url ? link(task.url, task.title) : task.title),
      el('h2', { id: 'dw-title' }, asText(fields.title)),
      el('p', { class: 'meta' }, `${asText(fields.asker)} ・ ${formatTime(fields.createdAt)}`),
      block('問い', fields.question),
      block('背景（なぜ自動で決めなかったか）', fields.background),
      options.length ? [el('h3', null, optionsTitle), el('div', { class: 'opts' }, optionCards)] : null,
      recommended ? block('推奨の理由', recommended.reason) : null,
      evidence.length ? [el('h3', null, '根拠'), el('ul', { class: 'ev' }, evidence.map(evidenceItem))] : null,
      el('h3', null, '影響'),
      impactList(asRecord(fields.impact) || {}),
      refs.length ? [el('h3', null, '関係するもの'), el('p', { class: 'txt' }, refLinks)] : null);
  }
  // 答えの1件。entry は inbox-data.js の historyOf が返す形で、札と色は role で決める
  function answerBlock(entry) {
    const [badge, tone] = own(ROLE, entry.role) || ['', ''];
    const badgeClass = tone === 'ok' ? 'b ok' : tone ? 'b warn' : 'b';
    const kind = kindText(entry);
    const note = entry.note ? el('p', { class: 'txt' }, asText(entry.note)) : null;
    const via = own(VIA, entry.via) || asText(entry.via);
    const time = formatTime(entry.at) + (entry.received ? ' に届いた' : '（答えた側の時刻）');
    const meta = nameOf(entry.by) + ' ・ ' + time + (via ? ' ・ ' + via + 'で答えた' : '');
    return el('div', { class: tone === 'late' ? 'ans late' : 'ans' },
      el('span', { class: badgeClass }, badge), ' ', kind ? el('b', null, kind) : null, note, el('small', null, meta));
  }
  // 答えの履歴（「画面の見せ方」）: 受け取る前は採られる答えを名指しせず、受け取った後は問いの写しから出す
  function answerHistory(decision, state) {
    const entries = data.historyOf(decision);
    if (!entries.length) return el('p', { class: 'meta' }, state === 'waiting' ? 'まだ答えがありません' : '答えはありません');
    const notice = '受け取るときに、受け箱に先に届いた答えが採られ、ほかは食い違いになります。';
    const before = data.answerable(state) && data.answerCount(decision) > 0;
    // 件数の上限か文書の大きさで写さず、数だけ残した答え（conflictsMore・invalidMore）
    const { conflictsMore, invalidMore } = data.copiesOf(decision);
    const moreText = `ほかに、食い違い ${conflictsMore} 件・形の違う答え ${invalidMore} 件を、数だけ残しています。`;
    const more = conflictsMore || invalidMore ? el('p', { class: 'meta' }, moreText) : null;
    const list = el('div', { class: 'hist' }, entries.map(answerBlock));
    return [before ? el('p', { class: 'meta' }, notice) : null, list, more];
  }
  function renderHistory(decision, state) {
    const fields = decision.data;
    const closeNote = fields.closeNote ? '：' + asText(fields.closeNote) : '';
    const takenText = `エージェントが ${formatTime(fields.takenAt)} に答えを受け取りました。答える欄はありません。`;
    const closedText = `閉じました（${formatTime(fields.closedAt)}）${closeNote}。答える欄はありません。`;
    const taken = state === 'taken' ? el('p', { class: 'banner' }, takenText) : null;
    const closed = state === 'closed' ? el('p', { class: 'banner' }, closedText) : null;
    fill($('#dw-hist'), el('h3', null, '答え'), taken, closed, answerHistory(decision, state));
  }
  function kindRadio(kind, chosen, hasOptions) {
    const disabled = data.needsOption(kind) && !hasOptions;
    const radio = el('input', { type: 'radio', name: 'kind', value: kind, checked: kind === chosen, disabled });
    return el('label', null, radio, own(KIND, kind));
  }
  // 答える欄。種類と補足は ui.draft から戻して残す。補足は欄で切らずに残りの文字数（data.NOTE_MAX から。超えた分も）を出す
  function makeForm(decision) {
    const hasOptions = asList(decision.data.options).filter(asRecord).length > 0;
    const defaultKind = hasOptions ? 'pick' : 'text';
    const room = el('p', { class: 'meta', id: 'af-room', 'aria-live': 'polite' });
    const note = el('textarea', { name: 'note', id: 'af-note', 'aria-describedby': 'af-room', oninput: showRoom });
    note.value = ui.draft.note;
    const label = el('label', { class: 'lbl', for: 'af-note' }, '補足（任意）');
    const blocked = el('p', { class: 'warnbox', hidden: true });
    const warning = el('div', { class: 'warnbox', hidden: true });
    const button = el('button', { type: 'submit', class: 'go' }, '答えを残す');
    const message = el('span', { class: 'meta', role: 'status' });
    const kindRadios = Object.keys(KIND).map((kind) => kindRadio(kind, ui.draft.kind || defaultKind, hasOptions));
    const kinds = el('fieldset', { class: 'kinds' }, el('legend', { class: 'sr' }, '答えの種類'), kindRadios);
    const actions = el('div', { class: 'act' }, button, message);
    const form = el('form', { class: 'af', id: 'af', 'aria-label': 'この問いに答える' },
      el('h3', null, '答える'), blocked, kinds, label, note, room, warning, actions);
    let sending = false;
    let confirmed = false;
    const tell = (text) => (message.textContent = text);
    function sync() {
      const kind = form.elements.kind.value;
      for (const radio of optionRadios()) radio.disabled = !data.needsOption(kind);
      $('#dw-main').classList.toggle('nopick', !data.needsOption(kind));
      label.textContent = own(NOTE_LABEL, kind) || '補足（任意）';
      const reason = data.gate();
      blocked.hidden = !reason;
      blocked.textContent = reason;
      button.disabled = sending || Boolean(reason);
    }
    function clear() {
      ui.draft = emptyDraft();
      form.elements.kind.value = defaultKind;
      for (const radio of optionRadios()) radio.checked = false;
      note.value = '';
      showRoom();
      confirmed = false;
      warning.hidden = true;
      button.textContent = '答えを残す';
    }
    function readAnswer() {
      const chosen = optionRadios().find((radio) => radio.checked);
      return data.answerFrom(decision.id, form.elements.kind.value, chosen ? chosen.value : null, note.value.trim());
    }
    async function submit(event) {
      event.preventDefault();
      const answer = data.gate() || readAnswer();
      if (typeof answer === 'string') return tell(answer);
      if (data.answerCount(data.findDecision(decision.id) || decision) && !confirmed) {
        confirmed = true;
        warning.hidden = false;
        warning.textContent = 'この問いには既に答えがあります。受け取るときに、受け箱に先に届いた答えが採られ、'
          + 'この答えは食い違いになることがあります。それでも残すなら、もう一度押してください。';
        button.textContent = 'それでも残す';
        return null;
      }
      sending = true;
      sync();
      try {
        const problem = await data.send(answer, tell);
        if (problem) return tell(problem);
        clear();
        return tell('答えを残しました。');
      } finally {
        sending = false;
        sync();
      }
    }
    function changeKind() {
      ui.draft.kind = form.elements.kind.value;
      sync();
    }
    function showRoom() {
      const left = data.NOTE_MAX - [...note.value.trim()].length;
      room.textContent = left >= 0 ? `あと ${left} 文字` : `${-left} 文字超えています（${data.NOTE_MAX} 文字まで）`;
    }
    const changeNote = () => (ui.draft.note = note.value);
    form.addEventListener('change', changeKind);
    note.addEventListener('input', changeNote);
    showRoom();
    form.addEventListener('submit', submit);
    ui.syncForm = sync;
    return form;
  }
  function renderDrawer() {
    const decision = data.findDecision(ui.selectedId);
    if (!decision) {
      const missing = unloadedText('この問いは見つかりません。消えたか、見る権限がありません。');
      for (const part of ['#dw-state', '#dw-hist', '#dw-form']) $(part).replaceChildren();
      fill($('#dw-main'), el('p', { class: 'meta', id: 'dw-title' }, missing));
      ui.mainKey = null;
      ui.formFor = null;
      return;
    }
    const state = data.stateOf(decision);
    const answerable = data.answerable(state);
    const mainKey = decision.id + '|' + answerable + '|' + JSON.stringify(decision.data);
    fill($('#dw-state'), el('span', { class: 'pill s-' + state }, own(STATE_LABEL, state)));
    if (ui.mainKey !== mainKey) renderMain(decision, answerable);
    ui.mainKey = mainKey;
    renderHistory(decision, state);
    if (!answerable) $('#dw-form').replaceChildren();
    else if (ui.formFor !== decision.id) fill($('#dw-form'), makeForm(decision));
    ui.formFor = answerable ? decision.id : null;
    if (ui.formFor && ui.syncForm) ui.syncForm();
  }

  // 開き方: #<問いの ID> で詳細を開く。閉じるとハッシュを外す。Esc・背景を押しても閉じる。読めないハッシュでは閉じたままにする
  function openDrawer(id) {
    if (ui.selectedId !== id) resetDrawer(id);
    if (!ui.drawerOpen) {
      ui.focusBack = document.activeElement;
      ui.drawerOpen = true;
      $('#drawer').hidden = false;
      $('#scrim').hidden = false;
      document.body.classList.add('lock');
      requestAnimationFrame(() => requestAnimationFrame(() => $('#drawer').classList.add('in')));
    }
    renderDrawer();
    $('#dw-scroll').scrollTop = 0;
    $('#dw-x').focus({ preventScroll: true });
  }
  function resetDrawer(id) {
    ui.selectedId = id;
    ui.mainKey = null;
    ui.formFor = null;
    ui.draft = emptyDraft();
  }
  function closeDrawer() {
    if (!ui.drawerOpen) return;
    ui.drawerOpen = false;
    resetDrawer(null);
    $('#drawer').classList.remove('in');
    $('#drawer').hidden = true;
    $('#scrim').hidden = true;
    document.body.classList.remove('lock');
    if (/^#d-/.test(location.hash)) dropHash();
    if (ui.focusBack && ui.focusBack.focus) ui.focusBack.focus({ preventScroll: true });
  }
  function dropHash() {
    try {
      window.history.replaceState(null, '', location.pathname + location.search);
    } catch (error) {
      // ハッシュが残っても、詳細は閉じている
    }
  }
  function route() {
    let hash = '';
    try {
      hash = decodeURIComponent(location.hash.slice(1));
    } catch (error) {
      hash = '';
    }
    const id = decisionId(hash);
    if (id) openDrawer(id);
    else closeDrawer();
  }

  // 覚えること: 選んだ並べ方だけをこの端末に覚える（使えなくても動く）
  function setView(view) {
    ui.view = view;
    try {
      localStorage.setItem('ip-inbox-view', view);
    } catch (error) {
      // 覚えられなくても、この表示の間は選んだ並べ方で出す
    }
    render();
  }
  function restore() {
    try {
      const view = localStorage.getItem('ip-inbox-view');
      if (view === 'board' || view === 'tasks') ui.view = view;
    } catch (error) {
      ui.view = 'board';
    }
    try {
      ui.config = asRecord(JSON.parse($('#ip-inbox').textContent)) || {};
    } catch (error) {
      ui.config = {};
    }
  }
  function filterBy(asker, query) {
    ui.asker = asker;
    ui.query = query;
    render();
  }
  function bind() {
    addEventListener('hashchange', route);
    $('#dw-x').addEventListener('click', closeDrawer);
    $('#scrim').addEventListener('click', closeDrawer);
    addEventListener('keydown', (event) => event.key === 'Escape' && ui.drawerOpen && closeDrawer());
    for (const button of document.querySelectorAll('.seg button')) {
      button.addEventListener('click', () => setView(button.dataset.view));
    }
    $('#q').addEventListener('input', (event) => filterBy(ui.asker, event.target.value));
  }

  restore();
  bind();
  render();
  route();
  data.start(render);
})();

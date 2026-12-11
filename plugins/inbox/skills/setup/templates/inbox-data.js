/*
 * 受け箱のページの購読・状態・送信。inbox.html から inbox-patterns.js の後、inbox.js より先に読み込まれ、画面には触れない。
 * inbox.js（描画と安全の決まり）には window.ipInboxData の1つの名前空間だけで渡し、中身が変わるたびに start() に渡された
 * 関数を呼ぶ。DB の形と状態の決め方は ../../ask/references/record.md にある。受け持ち:
 * - DB をクエリごとに1回だけ購読する（decisions・answers・答えた人ごとの items・meta/settings）。どの購読も subscribe()
 *   で付け、失敗したら（同期の例外も）解除して RETRY_FIRST_MS から倍にして RETRY_LAST_MS までの間を置いて付け直す
 *   （STAY_FAILED の理由では付け直さない）。答えた人の一覧から外れた人の items の購読と答えは忘れる。
 * - 読み込みの状態（購読ごとに wait | cache | fresh | fail:<理由>）を持ち、decisions・answers・答えた人全員の items がサーバーから届くまでと、購読の失敗中は送らない。
 * - 問いの状態・件数・食い違いの印・履歴の扱い（historyOf の role）を、「答えの形の確かめ」（写す値が window.ipInboxPatterns
 *   の形に当たらないことを含む）を通り invalid に載っていない答えだけで決める（check と同じ判定）。タスクで束ねて絞り込む。
 * - 送る前に補足を長さと認証の値の形で確かめ、合わなければ書き直してもらう（正本は scripts/record.py）。直前に問いを読み直し、自分の ID の下に書く。
 */
(function () {
  'use strict';
  // やり直しても変わらない失敗（取り消された・権限や形が違う・機能が無い）。この理由では購読を付け直さない
  const STAY_FAILED = ['revoked', 'invalid_argument', 'not_granted', 'capability_disabled', 'capability_removed'];
  const DEFAULT_KEEP_DAYS = 90;
  const LOAD_MS = 10000;
  const RETRY_FIRST_MS = 5000;
  const RETRY_LAST_MS = 300000;
  const STATES = ['waiting', 'answered', 'taken', 'closed'];
  const KINDS = ['pick', 'amend', 'text', 'skip'];
  const VIAS = ['page', 'chat'];
  const NOTE_MAX = 2000; // 補足の文字数の上限（コードポイントで数える。record.py の NOTE_MAX と同じ）
  const ID_MAX = 128; // 答えた人の ID と答えの ID の文字数の上限（同じく record.py の ID_MAX と同じ）

  // 受け箱の中身と読み込みの状態。書くのはこのファイルだけで、inbox.js は読むだけにする
  const store = {
    offline: '', // 受け箱につながらない理由（つながっていれば空）
    slow: false, // LOAD_MS を過ぎても、サーバーから問いが届いていない
    me: null, // 自分の ID（答えた人の ID）
    decisions: [], // 問い [{ id, data }]
    answerers: [], // 答えた人の ID
    answersByAnswerer: new Map(), // 答えた人の ID → 答え [{ id, data }]
    names: new Map(), // 答えた人の ID → 名前（見る人ごとに違いうるので保存しない）
    feeds: new Map(), // 購読の名前 → wait | cache | fresh | fail:<理由>
    keepDays: null, // 閉じた問いを消すまでの日数（meta/settings。読めなければ null）
  };
  const subscriptions = new Map();
  let database = null;
  let userApi = null;
  let loadTimer = null;
  let onChange = () => null;

  const asText = (value) => (typeof value === 'string' ? value : value == null ? '' : String(value));
  const asList = (value) => (Array.isArray(value) ? value : []);
  const asRecord = (value) => (value && typeof value === 'object' && !Array.isArray(value) ? value : null);
  const fromCache = (snap) => Boolean(snap && snap.metadata && snap.metadata.fromCache);
  const toEntry = (doc) => ({ id: doc.id, data: asRecord(doc.data()) || {} });
  const timeOf = (value) => new Date(value).getTime() || 0;
  const countOf = (value) => (Number.isInteger(value) && value >= 0 ? value : 0);
  const tooLong = (note) => typeof note === 'string' && [...note].length > NOTE_MAX;
  const namesFit = (answer) => [answer.uid, answer.id].every((id) => [...asText(id)].length <= ID_MAX);

  // 認証の値の形（inbox-patterns.js の写し。u で Python と同じくコードポイントで数える）。読めない形は unreadableShapes に出す
  function compileShape(pattern) {
    try {
      return { name: asText(pattern.name), regex: new RegExp(asText(pattern.source), 'u') };
    } catch (error) {
      return { name: asText(pattern.name), regex: null };
    }
  }
  const SHAPES = asList(window.ipInboxPatterns).filter(asRecord).map(compileShape);
  const unreadableShapes = SHAPES.length ? SHAPES.filter((shape) => !shape.regex).map((shape) => shape.name) : ['一覧'];
  // 値を scan.py と同じく行に分けて（区切りは Python の str.splitlines と同じ）形に当て、当たった形の名前を返す
  const LINE_BREAK = /\r\n|[\n\v\f\r\x1c-\x1e\x85\u2028\u2029]/;
  function shapesIn(value) {
    const lines = typeof value === 'string' ? value.split(LINE_BREAK) : [];
    const hit = (shape) => shape.regex && lines.some((line) => shape.regex.test(line));
    return SHAPES.filter(hit).map((shape) => shape.name);
  }

  const feed = (name) => store.feeds.get(name) || 'wait';
  const feedFailed = (name) => feed(name).startsWith('fail:');
  const feedFailure = (name) => (feedFailed(name) ? feed(name).slice('fail:'.length) : '');
  // 答えを送れない理由（送れるなら空）
  function gate() {
    if (!database || !store.me) return '受け箱につながっていないため、答えを書けません。';
    const failing = [...store.feeds.keys()].filter(feedFailed);
    if (failing.length) return '受け箱の一部を読み込めていないため、送れません（' + failing.map(feedFailure).join('・') + '）。';
    const needed = ['decisions', 'answers', ...store.answerers.map((uid) => 'items:' + uid)];
    if (needed.some((name) => feed(name) !== 'fresh')) return '受け箱の最新の中身をまだ読み終えていないため、送れません。少し待ってください。';
    return '';
  }

  // 購読: 名前ごとに1回だけ付け、失敗したら解除して、間を置いて付け直す（付け直す間も、失敗の状態のまま送らない）
  function subscribe(name, source, receive) {
    if (subscriptions.has(name)) return;
    const subscription = { name, source, receive, unsubscribe: null, attempt: null, retryDelay: RETRY_FIRST_MS };
    subscriptions.set(name, subscription);
    attach(subscription);
  }
  // attempt は付けた回ごとの印。前の回の知らせ（解除した後に届いたもの）を捨てる
  function attach(subscription) {
    const attempt = {};
    subscription.attempt = attempt;
    const current = () => subscription.attempt === attempt;
    const onData = (snap) => current() && subscriptionReceived(subscription, snap);
    const onError = (error) => current() && subscriptionFailed(subscription, error);
    try {
      const unsubscribe = subscription.source().onSnapshot(onData, onError);
      if (current()) subscription.unsubscribe = unsubscribe;
      else stop(unsubscribe);
    } catch (error) {
      onError(error);
    }
  }
  function subscriptionReceived(subscription, snap) {
    subscription.retryDelay = RETRY_FIRST_MS;
    store.feeds.set(subscription.name, fromCache(snap) ? 'cache' : 'fresh');
    subscription.receive(snap);
    onChange();
  }
  function subscriptionFailed(subscription, error) {
    const code = asText(error && error.code) || 'unknown';
    subscription.attempt = null;
    stop(subscription.unsubscribe);
    subscription.unsubscribe = null;
    store.feeds.set(subscription.name, 'fail:' + code);
    if (!STAY_FAILED.includes(code)) retryLater(subscription);
    onChange();
  }
  function retryLater(subscription) {
    subscription.retryTimer = setTimeout(() => attach(subscription), subscription.retryDelay);
    subscription.retryDelay = Math.min(subscription.retryDelay * 2, RETRY_LAST_MS);
  }
  function stop(unsubscribe) {
    try {
      if (typeof unsubscribe === 'function') unsubscribe();
    } catch (error) {
      // 既に止まっている購読は、解除できなくてよい
    }
  }
  function watchDecisions() {
    subscribe('decisions', () => database.collection('decisions'), (snap) => {
      if (!fromCache(snap)) settle();
      store.decisions = snap.docs.map(toEntry);
      refreshNames();
    });
  }
  function watchAnswers() {
    subscribe('answers', () => database.collection('answers'), (snap) => {
      const listed = snap.docs.map((doc) => doc.id);
      for (const uid of store.answerers.filter((answerer) => !listed.includes(answerer))) forgetItems(uid);
      store.answerers = listed;
      for (const uid of store.answerers) watchItems(uid);
      refreshNames();
    });
  }
  // 答えごとに、受け取りで写す値（check と同じ ref・by・答えの ID・kind・option・note・via）が形に当たるかを1回だけ確かめる
  function watchItems(uid) {
    const copied = (answer) => [uid + '/' + answer.id, uid, answer.id, ...Object.values(contentOf(answer.data))];
    const judged = (answer) => ({ ...answer, secret: copied(answer).some((value) => shapesIn(value).length > 0) });
    subscribe('items:' + uid, () => database.collection('answers/' + uid + '/items'), (snap) => {
      store.answersByAnswerer.set(uid, snap.docs.map(toEntry).map(judged));
    });
  }
  // 一覧から外れた人の items の購読を外して忘れる（届いていない知らせを捨て、付け直しの予定を取り消し、答えも消す）
  function forgetItems(uid) {
    const name = 'items:' + uid;
    const subscription = subscriptions.get(name) || {};
    subscription.attempt = null;
    clearTimeout(subscription.retryTimer);
    stop(subscription.unsubscribe);
    subscriptions.delete(name);
    store.feeds.delete(name);
    store.answersByAnswerer.delete(uid);
  }
  function watchSettings() {
    subscribe('settings', () => database.doc('meta/settings'), (snap) => {
      store.keepDays = keepDaysOf(snap);
    });
  }
  // 残す日数: meta/settings の keepDays（0 以上の整数）。無ければ close と同じ 90。キャッシュだけで無い・値が違うなら null
  function keepDaysOf(snap) {
    if (!snap || !snap.exists) return fromCache(snap) ? null : DEFAULT_KEEP_DAYS;
    const days = (asRecord(snap.data()) || {}).keepDays;
    return Number.isInteger(days) && days >= 0 ? days : null;
  }
  const shownKeepDays = () => (feedFailed('settings') ? null : store.keepDays); // 閉じた列の日数。読めていなければ出さない

  // 答えと状態: 答えの並びは答えた側の時刻（採られる順ではない）。受け取った後は問いの写し（adopted・conflicts・invalid）を使う
  function answersOf(decisionId) {
    const listOf = ([uid, answers]) => answers.map((answer) => ({ uid, ref: uid + '/' + answer.id, ...answer }));
    const found = [...store.answersByAnswerer].flatMap(listOf).filter((answer) => answer.data.decision === decisionId);
    return found.sort((first, second) => timeOf(first.data.at) - timeOf(second.data.at));
  }
  const copiesOf = (decision) => ({
    adopted: asRecord(decision.data.adopted), conflicts: asList(decision.data.conflicts).filter(asRecord),
    invalid: asList(decision.data.invalid).filter(asRecord),
    conflictsMore: countOf(decision.data.conflictsMore), invalidMore: countOf(decision.data.invalidMore),
  });
  const answerable = (state) => state === 'waiting' || state === 'answered';
  const needsOption = (kind) => kind === 'pick' || kind === 'amend';
  const needsNote = (kind) => kind === 'amend' || kind === 'text';
  // 答えの形の確かめ（record.md の「答えの形の確かめ」の、認証の値の形のほかの部分。補足の長さを含む）
  function fitsShape(decision, fields) {
    const optionIds = asList(decision.data.options).filter(asRecord).map((option) => option.id);
    const chosen = typeof fields.option === 'string' && optionIds.includes(fields.option);
    const written = typeof fields.note === 'string' && fields.note.trim() !== '';
    const optionFits = needsOption(fields.kind) ? chosen : fields.option === null;
    const noteFits = needsNote(fields.kind) ? written : fields.note === null || typeof fields.note === 'string';
    const known = KINDS.includes(fields.kind) && VIAS.includes(fields.via);
    return fields.decision === decision.id && known && optionFits && noteFits && !tooLong(fields.note);
  }
  const reasonOf = (copy) => (copy.reason === 'secret' ? 'secret' : 'shape');
  // 写しがその答えのものか。invalid の ref は形の当たった部分（by・答えの ID、まれに全体）が ? に伏せられ、? はそこが形に当たれば同じ
  function sameRef(copy, answer) {
    const part = (masked, value) => masked === value || (masked === '?' && shapesIn(value).length > 0);
    const parts = asText(copy.ref).split('/');
    if (parts.length !== 2) return parts.length === 1 && part(parts[0], answer.ref);
    return part(parts[0], answer.uid) && part(parts[1], answer.id);
  }
  // 答えごとの使わない理由: invalid に載っていればその理由、写す値が形に当たれば secret、ほか（ID の長さも）が合わなければ shape
  function judgedAnswers(decision) {
    const listed = (answer) => copiesOf(decision).invalid.filter((copy) => sameRef(copy, answer)).map(reasonOf)[0];
    const fits = (answer) => namesFit(answer) && fitsShape(decision, answer.data);
    const unlisted = (answer) => (answer.secret ? 'secret' : '') || (fits(answer) ? '' : 'shape');
    return answersOf(decision.id).map((answer) => ({ ...answer, reason: listed(answer) || unlisted(answer) }));
  }
  const answerCount = (decision) => judgedAnswers(decision).filter((answer) => !answer.reason).length;
  function stateOf(decision) {
    if (['closed', 'taken'].includes(decision.data.status)) return decision.data.status;
    return answerCount(decision) ? 'answered' : 'waiting';
  }
  // 食い違いの印: 受け取る前に、形の合う答えが2つ以上ある
  const conflicting = (decision) => stateOf(decision) === 'answered' && answerCount(decision) > 1;
  // タスクで並べる表示の「答えあり」: 受け取る前は形の合う答えのあるもの、受け取った後は採った答えの写しのあるもの
  const hasAnswer = (decision) => (answerable(stateOf(decision)) ? answerCount(decision) > 0
    : copiesOf(decision).adopted !== null);
  const findDecision = (id) => store.decisions.find((decision) => decision.id === id);
  // 状態ごとの問いの数（STATES の順の Map）と、問いを出した呼ぶ側（文字の順）
  function stateCounts() {
    const counts = new Map(STATES.map((state) => [state, 0]));
    for (const state of store.decisions.map(stateOf)) counts.set(state, counts.get(state) + 1);
    return counts;
  }
  const askerOf = (decision) => asText(decision.data.asker);
  const askers = () => [...new Set(store.decisions.map(askerOf))].filter(Boolean).sort();

  // 並べ方: タスクごとに束ねる（キーと名前が同じものを1つに）。呼ぶ側と、問い・タスクの文字で絞り込む
  function taskOf(decision) {
    const task = asRecord(decision.data.task) || {};
    return { key: asText(task.key), title: asText(task.title) || '（タスクの指定なし）', url: asText(task.url) };
  }
  function groupByTask(decisions) {
    const byTask = new Map();
    for (const decision of decisions) {
      const task = taskOf(decision);
      const key = task.key + '\u0000' + task.title;
      if (!byTask.has(key)) byTask.set(key, { ...task, decisions: [] });
      byTask.get(key).decisions.push(decision);
    }
    return [...byTask.values()];
  }
  const byCreated = (first, second) => timeOf(first.data.createdAt) - timeOf(second.data.createdAt);
  const byClosed = (first, second) => timeOf(second.data.closedAt) - timeOf(first.data.closedAt);
  // 状態の列の中身: 閉じた列は閉じた新しい順、ほかは出した古い順
  function inState(decisions, state) {
    const found = decisions.filter((decision) => stateOf(decision) === state);
    return found.sort(state === 'closed' ? byClosed : byCreated);
  }
  // タスクで並べる表示: タスクごとに呼ぶ側と答えのそろい具合を数え、未回答のあるタスクを先に、新しい順に並べる
  function taskSummaries(decisions) {
    const summaries = groupByTask(decisions).map((group) => ({
      ...group,
      decisions: group.decisions.slice().sort(byCreated), askers: [...new Set(group.decisions.map(askerOf))],
      answered: group.decisions.filter(hasAnswer).length,
      waiting: group.decisions.filter((decision) => stateOf(decision) === 'waiting').length,
      last: Math.max(...group.decisions.map((decision) => timeOf(decision.data.createdAt))),
    }));
    return summaries.sort((first, second) => (second.waiting > 0) - (first.waiting > 0) || second.last - first.last);
  }
  function filterDecisions(asker, query) {
    const words = query.trim().toLowerCase();
    const taskWords = (task) => [task.key, task.title];
    const texts = (decision) => [decision.data.title, ...taskWords(taskOf(decision)), decision.data.asker];
    const hit = (decision) => texts(decision).some((text) => asText(text).toLowerCase().includes(words));
    const asked = (decision) => !asker || askerOf(decision) === asker;
    return store.decisions.filter((decision) => asked(decision) && (!words || hit(decision)));
  }

  // 答えの履歴の1件 { role, by, at, received, kind, option, note, via }。received なら at は受け箱に届いた時刻（写しの receivedAt）
  const contentOf = (fields) => ({ kind: fields.kind, option: fields.option, note: fields.note, via: fields.via });
  const answerEntry = (answer, role) => ({ role, by: answer.uid, at: answer.data.at, received: false,
    ...contentOf(answer.data) });
  const copyEntry = (copy, role) => ({ role, by: copy.by, at: copy.receivedAt, received: true, ...contentOf(copy) });
  // 形の違う答えの写し（invalid）には中身が無いので、答えの文書が読めれば中身をそこから出す
  function invalidEntry(copy, answers) {
    const answer = answers.find((candidate) => sameRef(copy, candidate));
    return { ...copyEntry(answer ? answer.data : {}, reasonOf(copy)), by: copy.by, at: copy.receivedAt };
  }
  // 答えの履歴: 受け取る前は answer、受け取らずに閉じた問いは unclaimed、使わない答えは理由（shape・secret）を role にする。
  // 受け取った後は写しから adopted・conflict・invalid（理由）を出し、写しに無い答えを late にする
  function historyOf(decision) {
    const judged = judgedAnswers(decision);
    const { adopted, conflicts, invalid } = copiesOf(decision);
    const before = answerable(stateOf(decision));
    const role = before ? 'answer' : 'unclaimed';
    if (before || !adopted) return judged.map((answer) => answerEntry(answer, answer.reason || role));
    const copied = (answer) => [adopted, ...conflicts, ...invalid].some((copy) => sameRef(copy, answer));
    const late = judged.filter((answer) => !copied(answer)).map((answer) => answerEntry(answer, 'late'));
    const copies = [copyEntry(adopted, 'adopted'), ...conflicts.map((copy) => copyEntry(copy, 'conflict'))];
    return [...copies, ...invalid.map((copy) => invalidEntry(copy, judged)), ...late];
  }

  // 名前は見る人ごとに違いうるので保存せず、データが変わるたびに引き直す（変わったときだけ知らせる）
  async function refreshNames() {
    if (!userApi || typeof userApi.profiles !== 'function') return;
    const allCopies = (copies) => [copies.adopted, ...copies.conflicts, ...copies.invalid];
    const copiedBy = store.decisions.map(copiesOf).flatMap(allCopies).filter(Boolean).map((copy) => asText(copy.by));
    const ids = [...new Set([...store.answerers, ...copiedBy])].filter((id) => id && id !== store.me);
    if (!ids.length) return;
    const profiles = asRecord(await orNull(() => userApi.profiles(ids))) || {};
    const profileOf = (id) => (Object.hasOwn(profiles, id) && asRecord(profiles[id])) || {};
    const nameOf = (id) => (typeof profileOf(id).name === 'string' ? profileOf(id).name : '');
    const named = ids.map((id) => [id, nameOf(id)]).filter(([id, name]) => name && store.names.get(id) !== name);
    for (const [id, name] of named) store.names.set(id, name);
    if (named.length) onChange();
  }

  // 答える欄の中身から答えの文書（record.md の「答え」）を作る。足りなければ理由の文を返す
  function answerFrom(decisionId, kind, option, note) {
    if (needsOption(kind) && !option) return '選択肢を1つ選んでください。';
    if (needsNote(kind) && !note) return '補足を書いてください。';
    if (tooLong(note)) return '補足は ' + NOTE_MAX + ' 文字までです。短くしてください。';
    const unread = note ? unreadableShapes : [];
    if (unread.length) return '認証の値の形を読めず、補足を確かめられないため送れません（' + unread.join('・') + '）。';
    const found = shapesIn(note);
    if (found.length) return '補足に認証の値に見える文があります（' + found.join('・') + '）。書き直してください。';
    const chosen = needsOption(kind) ? option : null;
    const at = new Date().toISOString();
    return { decision: decisionId, kind, option: chosen, note: note || null, at, via: 'page' };
  }
  // 送る: 送る直前に問いをサーバーから読み直し、キャッシュだけ・無い・受け取り済み・閉じたなら送らない
  async function staleReason(decisionId) {
    const snap = await database.doc('decisions/' + decisionId).get();
    if (fromCache(snap)) return '最新の状態を確かめられないため、送りませんでした。少し待って、もう一度押してください。';
    if (!snap.exists) return 'この問いは見つかりません。消えたか、見る権限がありません。';
    if ((asRecord(snap.data()) || {}).status !== 'open') return 'この問いはもう受け取られたか閉じたため、答えを足せません。';
    return '';
  }
  function writeError(error) {
    const code = asText(error && error.code);
    if (code === 'invalid_argument') return '書けませんでした。答えるには、この受け箱を Contributor 以上で共有してもらう必要があります。';
    if (code === 'quota_exceeded') return '受け箱が上限に達していて書けませんでした。受け箱の持ち主に知らせてください。';
    return '書けませんでした（' + (code || '不明') + '）。';
  }
  // 答えを自分の ID の下に書き、送れなければ理由を返す。一括の書き込みが無いので目印が無ければ先に set してから足す
  async function send(answer, report) {
    const blocked = gate();
    if (blocked) return blocked;
    report('確かめています…');
    try {
      const problem = await staleReason(answer.decision);
      if (problem) return problem;
      report('書いています…');
      if (!store.answerers.includes(store.me)) await database.doc('answers/' + store.me).set({ role: 'answerer' });
      await database.collection('answers/' + store.me + '/items').add(answer);
      return '';
    } catch (error) {
      return writeError(error);
    }
  }

  // つなぐ: db が null なら claude.ai で開くよう伝える。LOAD_MS で問いがサーバーから届かなければ、表示が古いかもしれないと出す
  function settle() {
    clearTimeout(loadTimer);
    store.slow = false;
  }
  function goOffline(reason) {
    settle();
    store.offline = reason;
    onChange();
  }
  const orNull = (action) => Promise.resolve().then(action).catch(() => null);
  async function start(listener) {
    onChange = listener;
    const claude = window.claude;
    if (!claude || typeof claude.use !== 'function') return goOffline('このページは claude.ai で開くと、受け箱の中身が出ます。');
    loadTimer = setTimeout(() => {
      store.slow = true;
      onChange();
    }, LOAD_MS);
    database = await orNull(() => claude.use('db'));
    if (!database) return goOffline('受け箱につながりません。claude.ai にサインインして開いてください。');
    userApi = await orNull(() => claude.use('user'));
    store.me = userApi ? await orNull(() => userApi.id()) : null;
    watchDecisions();
    watchAnswers();
    watchSettings();
    return null;
  }

  window.ipInboxData = Object.freeze({
    store, start, send, gate, feed, feedFailed, feedFailure, shownKeepDays, findDecision, stateCounts, askers,
    copiesOf, stateOf, answerable, needsOption, answerCount, conflicting, historyOf, answerFrom,
    taskOf, groupByTask, filterDecisions, inState, taskSummaries, asText, asList, asRecord, timeOf, NOTE_MAX,
  });
})();

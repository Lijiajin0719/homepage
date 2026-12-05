// admin/admin.js —— 后台入口：状态、按数据形状自动生成的渲染器、保存/构建/发布。
//
// 设计要点：
//  1. renderNode(path, value) 按 value 的形状分派，content.json 里每一个叶子字段
//     都能编辑；以后 content.json 加字段不需要改这里的代码。
//  2. 鉴权完全靠 `/` 路由种下的 admin_token cookie（httponly + SameSite=Strict）。
//     这里只带 credentials: 'same-origin'，不碰任何 token。
//  3. 所有请求走 api()，403 时在页面顶部亮出常驻横幅而不是静默失败。
//  4. 经典脚本（非 ES module）的原因见 fields.js 顶部说明。

(function (NS) {
  'use strict';

  const el = NS.el;
  const makeButton = NS.makeButton;
  const bilingualField = NS.bilingualField;
  const listEditor = NS.listEditor;
  const initMedia = NS.initMedia;
  const openPicker = NS.openPicker;
  const initPublish = NS.initPublish;

  // ---------------------------------------------------------------- 状态

  const panel = document.querySelector('#panel');
  const tabsEl = document.querySelector('#tabs');
  const tabTitle = document.querySelector('#tab-title');
  const dirtyFlag = document.querySelector('#dirty-flag');
  const meter = document.querySelector('#meter');
  const btnPreviewSite = document.querySelector('#btn-preview-site');
  const btnSave = document.querySelector('#btn-save');
  const btnBuild = document.querySelector('#btn-build');
  const btnPublish = document.querySelector('#btn-publish');

  let content = null;      // content.json 的内存副本
  let dirty = false;
  let busy = false;
  let currentTab = 'profile';
  let publishApi = null;
  let mediaApi = null;

  // ---------------------------------------------------------------- 字段名 → 中文标签
  //
  // 查找顺序：完整点号路径 → 数字段换成 [] 的模式路径 → 真实键名 → 回退原始键名。
  // 映射缺失时回退显示原始键名，绝不静默隐藏字段。

  const LABELS = {
    // 顶层 / 容器
    site: '站点',
    ui: '界面文案',
    profile: '个人信息',
    education: '教育经历',
    news: '最新动态',
    interests: '研究兴趣',
    publications: '论文',
    research: '研究项目',
    achievements: '获奖与成果',
    funding: '科研基金',
    opensource: '开源项目',
    counter: '访问统计',
    typography: '首页字号（px）',
    competitions: '学科竞赛',
    patent: '发明专利',
    software: '软件著作权',
    conference: '学术会议',
    links: '社交链接',
    stats: '统计数字',
    badges: '徽章',
    paragraphs: '段落',
    // 精确路径覆盖（同一个键名在不同位置含义不同）
    'profile.name': '姓名',
    'profile.title': '头衔',
    'profile.affiliation': '单位',
    'profile.statement': '一句话定位',
    'profile.bio': '个人简介长文',
    'profile.basic': '基本信息',
    'profile.avatar': '头像',
    'profile.email': '邮箱',
    'profile.phone': '电话',
    'achievements.software[].name': '名称',
    'opensource[].name': '名称',
    'research[].paragraphs[].label': '小标题',
    'research[].paragraphs[].text': '正文',
    'site.typography': '首页字号（单位 px）',
    // 末段键
    name: '姓名',
    cardTitle: '卡片标题字号（px，12–28）',
    cardBody: '卡片正文字号（px，12–22）',
    title: '标题',
    affiliation: '单位',
    statement: '一句话定位',
    basic: '基本信息',
    avatar: '头像',
    email: '邮箱',
    phone: '电话',
    date: '时间',
    school: '学校',
    dept: '院系',
    note: '备注',
    authors: '作者',
    venue: '期刊会议',
    year: '年份',
    category: '类别',
    doi: 'DOI',
    pdf: 'PDF',
    code: '代码',
    arxiv: 'arXiv',
    bibtex: 'BibTeX',
    section: '方向',
    section_title: '方向标题',
    image: '图片',
    number: '编号',
    inventors: '发明人',
    desc: '描述',
    report: '报告题目',
    extra: '补充说明',
    level: '级别',
    text: '文本',
    url: '地址',
    id: '标识',
    tone: '色调',
    endpoint: '端点',
    provider: '提供方',
    show_total: '显示总数',
    label: '标签',
    value: '数值',
    icon: '图标',
  };

  // ---------------------------------------------------------------- 枚举 / 长文本 / 图片

  // 按**路径模式**（数字下标统一成 []）匹配，命中才渲染成 <select>。
  // value 必须是后端 validate() 认的原始取值。
  //
  // 早期版本按裸键名（category / section / tone / level）匹配，虽然当前 content.json
  // 只命中预期的 5 种结构，但以后任何位置新增同名字段都会被悄悄渲染成下拉，
  // 而下拉只放行预设取值 —— 用户改不动的字段会被静默丢弃。改成路径模式后，
  // 新增同名字段一律退回普通输入框。
  const ENUM_OPTIONS = {
    'publications[].category': [
      { value: 'published', label: 'published（已接收）' },
      { value: 'conference', label: 'conference（会议论文）' },
      { value: 'review', label: 'review（审稿中）' },
    ],
    'research[].section': [
      { value: 'fpm', label: 'fpm（傅里叶叠层显微）' },
      { value: 'photoacoustic', label: 'photoacoustic（光声）' },
      { value: 'sperm', label: 'sperm（精子分析）' },
      { value: 'ultrasound', label: 'ultrasound（超声）' },
    ],
    'achievements.competitions[].level': [
      { value: 'gold', label: 'gold（金奖）' },
      { value: 'silver', label: 'silver（银奖）' },
      { value: 'other', label: 'other（其他）' },
    ],
  };

  // 徽章色调在 publications / research 两处都有，用「以 .badges[].tone 结尾」通配。
  const ENUM_SUFFIXES = [
    {
      re: /(^|\.)badges\[\]\.tone$/,
      options: [
        { value: 'blue', label: 'blue（蓝）' },
        { value: 'green', label: 'green（绿）' },
        { value: 'yellow', label: 'yellow（黄）' },
        { value: 'gray', label: 'gray（灰）' },
      ],
    },
  ];

  // 这些键名（或值长度 > 120）用 <textarea rows=4>。
  const LONG_KEYS = new Set(['bibtex', 'statement', 'bio']);

  // 字段名是这两个，或值以 assets/images/ 开头 → 挂 datalist#media-paths 并给「选图」按钮。
  const IMAGE_KEYS = new Set(['avatar', 'image']);
  const IMAGE_PREFIX = 'assets/images/';

  // ---------------------------------------------------------------- 路径读写

  function hasOwn(node, key) {
    return node !== null && typeof node === 'object'
      && Object.prototype.hasOwnProperty.call(node, key);
  }

  /**
   * 把点号路径解析成 {parent, key}。
   *
   * content.ui 的键本身就带点号（"nav.home"、"about.funding.item1"），
   * 朴素的 path.split('.') 逐段下钻会直接解析失败。这里在每一层**从长到短**试
   * 候选键并回溯，优先吃掉最长的那个键，所以 ui.nav.home.zh 能正确落到
   * content.ui["nav.home"]["zh"]。
   */
  function walkIn(root, path) {
    const parts = path.split('.');
    const last = parts.length - 1;

    const walk = (node, i) => {
      if (i > last) return null;
      if (i === last) return hasOwn(node, parts[i]) ? { parent: node, key: parts[i] } : null;
      for (let j = last; j >= i; j -= 1) {
        const key = parts.slice(i, j + 1).join('.');
        if (!hasOwn(node, key)) continue;
        if (j === last) return { parent: node, key };
        const found = walk(node[key], j + 1);
        if (found) return found;
      }
      return null;
    };
    return walk(root, 0);
  }

  /**
   * 抽屉的编辑作用域：打开时对条目做 structuredClone，之后落在 base 之下的
   * 路径一律读写拷贝，不碰 content；保存时才把整个对象替换回去。
   * 恰好等于 base 的路径落到 holder.root，于是「替换整个条目」只需一次 setPath。
   */
  let draft = null;

  function resolve(path) {
    if (draft) {
      if (path === draft.base) return { parent: draft.holder, key: 'root', draft: true };
      if (path.startsWith(`${draft.base}.`)) {
        const hit = walkIn(draft.holder.root, path.slice(draft.base.length + 1));
        // 落在抽屉范围内却解析不出来：返回 null，绝不回退去写真实的 content。
        return hit ? Object.assign(hit, { draft: true }) : null;
      }
    }
    return walkIn(content, path);
  }

  /** 开始编辑一份深拷贝，返回抽屉要用的句柄（见 fields.js 的 openDrawer）。 */
  function beginEdit(itemPath, seed) {
    draft = null;
    const source = seed !== undefined ? seed : getPath(itemPath);
    const holder = { root: structuredClone(source === undefined ? {} : source) };
    draft = { base: itemPath, holder };
    const segments = itemPath.split('.');
    const listKey = segments.length > 1 ? segments[segments.length - 2] : itemPath;
    return {
      render: (container) => {
        container.append(renderNode(itemPath, holder.root, listKey,
          { noTitle: true, inline: true }));
      },
      finish: () => {
        const value = holder.root;
        draft = null;
        return value;
      },
      cancel: () => { draft = null; },
    };
  }

  function getPath(path) {
    const hit = resolve(path);
    return hit ? hit.parent[hit.key] : undefined;
  }

  const warnedPaths = new Set();

  function setPath(path, value) {
    const hit = resolve(path);
    if (!hit) {
      if (!warnedPaths.has(path)) {
        warnedPaths.add(path);
        showErrors('字段路径无法解析', [`${path} 在 content.json 里找不到对应字段，本次修改未写入。`]);
      }
      return false;
    }
    hit.parent[hit.key] = value;
    // 抽屉里的修改落在深拷贝上：保存前不算「未保存改动」，翻译完整度也不刷新。
    if (!hit.draft) markDirty();
    return true;
  }

  function join(path, key) {
    return path ? `${path}.${key}` : key;
  }

  /**
   * 数字段换成 [] 的模式路径，用来查「这一类条目」的标签 / 枚举。
   *
   * `publications.0.category` → `publications[].category`，与 LABELS / ENUM_OPTIONS
   * 里手写的键一致（注意是 `[]` 直接贴在上一段后面，不留点号）。
   */
  function normalize(path) {
    return path.replace(/(^|\.)\d+(?=\.|$)/g, '[]');
  }

  /**
   * 从映射表里取**自有**键的值。
   *
   * 裸下标读（`LABELS[key]`）会命中 Object.prototype 上继承来的 constructor /
   * toString / valueOf 之类，content.json 一旦出现这类键名，标签就会被渲染成
   * 函数源码字符串。enumOptionsFor() 一直是这个写法，这里统一。
   */
  function ownValue(map, key) {
    return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : undefined;
  }

  function labelFor(path, key) {
    const exact = ownValue(LABELS, path);
    if (exact) return exact;
    const pattern = ownValue(LABELS, normalize(path));
    if (pattern) return pattern;
    const byKey = ownValue(LABELS, key);
    if (byKey) return byKey;
    return key; // 映射缺失时回退原始键名，不静默隐藏字段
  }

  /** 该路径是不是枚举字段；是则返回选项数组，否则 null。 */
  function enumOptionsFor(path) {
    const pattern = normalize(path);
    if (Object.prototype.hasOwnProperty.call(ENUM_OPTIONS, pattern)) {
      return ENUM_OPTIONS[pattern];
    }
    const hit = ENUM_SUFFIXES.find((entry) => entry.re.test(pattern));
    return hit ? hit.options : null;
  }

  function lastSegment(path) {
    const parts = path.split('.');
    return parts[parts.length - 1];
  }

  // ---------------------------------------------------------------- 新增条目模板
  //
  // 「新增」必须推入字段齐全的条目，否则 validate() 会因为缺 id / category / year
  // 立刻报错、用户无从下手。查不到模板时退化成「按现有条目的键并集生成骨架」。

  function emptyBilingual() {
    return { zh: '', en: '' };
  }

  /**
   * 生成一个没被占用的 id。
   *
   * 后端 validate() 的 id 去重是**跨 publications + research** 共用一个 seen 集合，
   * 所以这里不能只看本列表：把 publications[0].id 手改成 res-1 之后再「新增研究项目」，
   * 只扫 research 就会又发一个 res-1，保存时才报跨类重复。直接并入两个列表的全部 id。
   */
  function nextId(prefix, listPath) {
    const used = new Set();
    const collect = (list) => {
      if (!Array.isArray(list)) return;
      list.forEach((item) => {
        if (item && typeof item === 'object' && item.id !== undefined && item.id !== null) {
          used.add(String(item.id));
        }
      });
    };
    collect(getPath('publications'));
    collect(getPath('research'));
    collect(getPath(listPath));
    let n = 1;
    while (used.has(`${prefix}-${n}`)) n += 1;
    return `${prefix}-${n}`;
  }

  const NEW_ITEM = {
    publications: () => ({
      id: nextId('pub', 'publications'),
      year: new Date().getFullYear(),
      category: 'published',
      title: emptyBilingual(),
      authors: '',
      venue: emptyBilingual(),
      link: '',
      doi: '',
      pdf: '',
      code: '',
      arxiv: '',
      bibtex: '',
      badges: [],
    }),
    research: () => ({
      id: nextId('res', 'research'),
      section: 'ultrasound',
      section_title: emptyBilingual(),
      title: emptyBilingual(),
      image: '',
      // validate() 要求 paragraphs 非空，模板里先带一段。
      paragraphs: [{ label: emptyBilingual(), text: emptyBilingual() }],
      badges: [],
    }),
    education: () => ({
      date: emptyBilingual(),
      school: emptyBilingual(),
      dept: emptyBilingual(),
      note: emptyBilingual(),
    }),
    news: () => ({ date: '', text: emptyBilingual() }),
    interests: () => emptyBilingual(),
    funding: () => emptyBilingual(),
    competitions: () => ({ level: 'other', text: emptyBilingual() }),
    software: () => ({ name: emptyBilingual(), number: '' }),
    badges: () => ({ tone: 'blue', text: emptyBilingual() }),
    paragraphs: () => ({ label: emptyBilingual(), text: emptyBilingual() }),
    // 开源页会渲染 kind（徽章）与 license（可选徽章），新建条目必须带这两个键，
    // 否则「新增」造出的条目在页面上是空徽章，且后台不会给出补填的输入框。
    opensource: () => ({ id: '', name: emptyBilingual(), desc: emptyBilingual(),
                         url: '', kind: 'code', license: '' }),
    links: () => ({ id: '', label: '', url: '', icon: '' }),
    stats: () => ({ value: '', label: emptyBilingual() }),
  };

  /** 把一个现值「清空」成同形状的骨架。 */
  function skeleton(value) {
    if (Array.isArray(value)) return [];
    if (value && typeof value === 'object') {
      const out = {};
      Object.keys(value).forEach((k) => { out[k] = skeleton(value[k]); });
      return out;
    }
    if (typeof value === 'number') return 0;
    if (typeof value === 'boolean') return false;
    return '';
  }

  /** 取所有现有条目的键并集生成骨架，异构条目也不会漏字段。 */
  function skeletonFromItems(items) {
    const out = {};
    items.forEach((item) => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) return;
      Object.keys(item).forEach((k) => {
        if (!Object.prototype.hasOwnProperty.call(out, k)) out[k] = skeleton(item[k]);
      });
    });
    return out;
  }

  function newItemFor(path) {
    // 裸下标读 `NEW_ITEM[path]` 会取到 Object.prototype 上的 constructor，
    // 「新增」就会把 Object 构造函数塞进数组。必须走 hasOwnProperty。
    const tpl = ownValue(NEW_ITEM, path) || ownValue(NEW_ITEM, lastSegment(path));
    if (tpl) return tpl();
    const list = getPath(path);
    if (Array.isArray(list) && list.length) {
      const first = list[0];
      if (first && typeof first === 'object' && !Array.isArray(first)) return skeletonFromItems(list);
      return skeleton(first);
    }
    return {};
  }

  // ---------------------------------------------------------------- 形状判定

  function isBilingual(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
    const keys = Object.keys(value);
    if (!keys.length) return false;
    return keys.every((k) => (k === 'zh' || k === 'en') && typeof value[k] === 'string');
  }

  function isLongKey(path, key) {
    return LONG_KEYS.has(key) || lastSegment(path) === 'statement';
  }

  function isImageField(key, value) {
    return IMAGE_KEYS.has(key) || value.startsWith(IMAGE_PREFIX);
  }

  /**
   * 预览图只加载 assets/images/ 下的相对路径。
   *
   * 旧实现是 `'/' + text.replace(/^\/+/, '')`：用户输入的任何相对路径都会被加载
   * （`/` 前缀让 javascript: / data: 不可达，所以不是 XSS，但仍是「任意同源路径探测」）。
   * 这里把白名单收死，并且拒绝 .. 段，免得预览去拉 assets/images/ 之外的文件。
   *
   * 补三处加固：
   *  - typeof 守卫：非字符串以前会直接抛 TypeError（现有调用方 syncPreview 传的是
   *    `input.value.trim()`，恒为字符串，所以这一行不改变现有行为，纯加固）。
   *  - 整类拒掉含 `%` 的路径：`text.split('/')` 永远产不出字面 `..` 段，但 WHATWG URL
   *    解析器把 `%2e%2e` 当成 double-dot 段，于是 `assets/images/%2e%2e/secret.png`
   *    的 `preview.src` 实际解析到 `/secret.png`（复审实测）。单次 decodeURIComponent
   *    也挡不住 `%252e%252e`（解一次得到 `%2e%2e`，浏览器仍按 double-dot 处理），
   *    所以不去解码、直接拒整类。
   *  - 整类拒掉含 `\` 的路径：对 http/https 这类特殊 scheme，WHATWG URL 解析器把
   *    `\` 当 `/`，于是 `assets/images/..\..\secret.png` 同样解析到 `/secret.png`
   *    （复审实测）。只按 `/` 切段是挡不住的。
   *  代价是文件名真含 `%` 或 `\` 的图不显示缩略图 —— 只影响预览，
   *  字段值照旧写回 content.json。
   */
  function isPreviewable(text) {
    if (typeof text !== 'string') return false;
    if (!text.startsWith(IMAGE_PREFIX)) return false;
    if (text.includes('%') || text.includes('\\')) return false;
    // 控制字符与空白整类拒掉：WHATWG URL 解析器在切段之前会剔除 \t \n \r
    // 以及其它 C0 控制字符与空格，于是 `..\t/..\t/secret.png` 同样解析到
    // `/secret.png`（复审实测）。`%` 与 `\` 在上面，这是第三类。
    if (/[\u0000-\u0020]/.test(text)) return false;
    return text.split('/').every((segment) => segment !== '..');
  }

  // ---------------------------------------------------------------- 叶子控件

  function fieldWrap(label) {
    const wrap = el('div', 'field');
    wrap.append(el('label', 'field-label', label));
    return wrap;
  }

  function textField(label, path, value, key) {
    const wrap = fieldWrap(label);

    const options = enumOptionsFor(path);
    if (options) {
      const select = el('select');
      select.dataset.path = path;
      const list = options.slice();
      // 当前值不在预设里（例如手工写进 content.json 的新取值）时补一个选项，
      // 否则 <select> 会把它悄悄丢掉。
      if (!list.some((o) => o.value === value)) {
        list.unshift({ value, label: `${value}（当前值，不在预设内）` });
      }
      list.forEach((opt) => {
        const node = el('option', null, opt.label);
        node.value = opt.value;
        if (opt.value === value) node.selected = true;
        select.append(node);
      });
      select.addEventListener('change', () => setPath(path, select.value));
      wrap.append(select);
      return wrap;
    }

    const image = isImageField(key, value);
    const long = isLongKey(path, key) || value.length > 120;
    const input = el(long ? 'textarea' : 'input');
    if (long) input.rows = 4;
    else input.type = 'text';
    input.value = value;
    input.dataset.path = path;
    if (image) input.setAttribute('list', 'media-paths');

    const commit = () => setPath(path, input.value);
    input.addEventListener('input', commit);
    wrap.append(input);

    if (image) {
      const row = el('div', 'field-inline');
      const pick = makeButton('从媒体库选择', 'btn btn-small', () => {
        openPicker({
          api,
          onPick: (picked) => {
            input.value = picked;
            commit();
            // 从媒体库选完图要立刻刷新缩略图：只 commit 的话预览会一直停在上一张，
            // 直到用户再敲一次键（复审的范围内观察）。
            syncPreview();
          },
          onError: (msg) => showErrors('媒体库', [msg]),
        });
      });
      const preview = el('img', 'image-preview');
      preview.alt = '';
      preview.loading = 'lazy';
      preview.hidden = true;
      const notice = el('span', 'muted');
      notice.hidden = true;
      const syncPreview = () => {
        const text = input.value.trim();
        const ok = isPreviewable(text);
        preview.hidden = !ok;
        if (ok) {
          preview.src = `/${text}`;
          notice.hidden = true;
          notice.textContent = '';
          return;
        }
        preview.removeAttribute('src');
        // 空值不算「路径不对」，不必提示；其它一律明说为什么不显示预览。
        notice.hidden = text === '';
        notice.textContent = text === ''
          ? ''
          : `未显示预览：只接受 ${IMAGE_PREFIX} 开头的相对路径（不含 .. 段、% 或 \\ 字符）。`;
      };
      input.addEventListener('input', syncPreview);
      syncPreview();
      row.append(pick, preview, notice);
      wrap.append(row);
    }
    return wrap;
  }

  // 数字输入框原本没有 id，aria-describedby 需要一个稳定且唯一的目标，
  // 所以这里用模块级计数器发 id（重绘会继续递增，同页内不会撞）。
  let numberFieldSeq = 0;

  function numberField(label, path, value) {
    const wrap = fieldWrap(label);
    const input = el('input');
    input.type = 'number';
    input.step = '1';
    input.value = String(value);
    input.dataset.path = path;
    if (!input.id) {
      numberFieldSeq += 1;
      input.id = `number-${numberFieldSeq}`;
    }

    // 原值是整数（publications[].year 就是）时必须写回整数：validate() 只认
    // isinstance(int)，1.5 会被拒，而 1e5 / 1.5 这类输入如果不拦就直接落库。
    const mustBeInteger = Number.isInteger(value);
    const error = el('p', 'muted');
    // 错误节点要有 id，屏幕阅读器才读得到原因（否则只播报「invalid」）。
    const errId = `${input.id}-err`;
    error.id = errId;
    error.hidden = true;
    error.style.color = 'var(--danger)';

    const reject = (message) => {
      input.style.borderColor = 'var(--danger)';
      input.setAttribute('aria-invalid', 'true');
      input.setAttribute('aria-describedby', errId);
      error.textContent = message;
      error.hidden = false;
    };
    const accept = () => {
      input.style.borderColor = '';
      input.removeAttribute('aria-invalid');
      input.removeAttribute('aria-describedby');
      error.textContent = '';
      error.hidden = true;
    };

    input.addEventListener('input', () => {
      const raw = input.value.trim();
      // 真实浏览器会把非数值输入（abc）的 value **净化成 ''**，所以只看空串会把
      // 「不是数字」误报成「已清空」。先查 validity.badInput，它才是唯一可信的信号。
      // 两个分支都不写回：sitekit/content.py::validate() 接受任何 int（含 0），
      // 一旦把清空/非法输入 coerce 成 0 落库就再也纠不回来。
      if (input.validity && input.validity.badInput === true) {
        reject(`输入的不是数字，未写回；原值仍是 ${getPath(path)}。`);
        return;
      }
      // 空串不写回：Number('') === 0，旧实现会把清空静默变成 0（站点显示「0 年」）。
      if (raw === '') {
        // 现读当前值而不是渲染时捕获的 value：先改成 2026 再清空，提示不能还写 2025。
        reject(`已清空，未写回；原值仍是 ${getPath(path)}。`);
        return;
      }
      const num = Number(raw);
      if (!Number.isFinite(num)) {
        reject(`「${raw}」不是数字，未写回。`);
        return;
      }
      if (mustBeInteger && !Number.isInteger(num)) {
        reject(`这里必须是整数，「${raw}」未写回。`);
        return;
      }
      accept();
      setPath(path, num);
    });
    wrap.append(input, error);
    // input 有了 id，label 就能程序化关联（boolField 早就这么做了）。
    const labelEl = wrap.querySelector('label');
    if (labelEl) labelEl.htmlFor = input.id;
    return wrap;
  }

  function boolField(label, path, value) {
    const wrap = el('div', 'field field-inline');
    const input = el('input');
    input.type = 'checkbox';
    input.checked = value === true;
    input.dataset.path = path;
    input.id = `bool-${path.replace(/[^a-zA-Z0-9]+/g, '-')}`;
    input.addEventListener('change', () => setPath(path, input.checked));
    const text = el('label', 'field-label', label);
    text.htmlFor = input.id;
    wrap.append(input, text);
    return wrap;
  }

  function nullField(label, path) {
    const wrap = fieldWrap(label);
    const input = el('input');
    input.type = 'text';
    input.value = '';
    input.placeholder = '当前是 null，填写后保存为字符串';
    // 和其它控件一样带上 data-path：覆盖度检查按这个属性点数，null 字段不能漏。
    input.dataset.path = path;
    input.addEventListener('input', () => setPath(path, input.value));
    wrap.append(input);
    return wrap;
  }

  // ---------------------------------------------------------------- 容器渲染

  function renderObject(path, value, key, opts) {
    const options = opts || {};
    const wrap = el('div', options.noTitle ? 'obj' : 'obj obj-card');
    if (!options.noTitle) wrap.append(el('h3', 'obj-title', labelFor(path, key)));

    const keys = Object.keys(value);
    if (!keys.length) {
      // 空对象既不是双语也没有任何键可渲染。直说，而不是留一块空白让用户以为坏了。
      wrap.append(el('p', 'muted',
        '（空对象：这个列表既没有内置模板，也没有现成条目可以参考字段结构。'
        + '请先在 content.json 里补一条，再回到后台编辑。）'));
      return wrap;
    }

    const body = el('div', 'obj-body');
    // 抽屉里的对象把 inline 继续往下传：嵌套数组（badges / paragraphs）在抽屉里
    // 直接摊开编辑，不再套第二只抽屉。noTitle 只作用于本层，不往下传。
    const childOpts = options.inline ? { inline: true } : undefined;
    const plain = [];
    const groups = new Map();
    keys.forEach((childKey) => {
      const childValue = value[childKey];
      const dot = childKey.indexOf('.');
      if (dot > 0) {
        // 带点号的键（content.ui 就是这样）按前缀分组，否则 49 个键平铺成一长条。
        const prefix = childKey.slice(0, dot);
        if (!groups.has(prefix)) groups.set(prefix, []);
        groups.get(prefix).push([childKey, childValue]);
      } else {
        plain.push([childKey, childValue]);
      }
    });

    plain.forEach(([childKey, childValue]) => {
      body.append(renderNode(join(path, childKey), childValue, childKey, childOpts));
    });
    groups.forEach((entries, prefix) => {
      const group = el('div', 'obj-group');
      group.append(el('h4', 'obj-group-title', `${prefix}（${entries.length} 项）`));
      const groupBody = el('div', 'obj-body');
      entries.forEach(([childKey, childValue]) => {
        groupBody.append(renderNode(join(path, childKey), childValue, childKey, childOpts));
      });
      group.append(groupBody);
      body.append(group);
    });

    wrap.append(body);
    return wrap;
  }

  /**
   * 行摘要（列表里一行只显示这些）：
   *  主行 = 第一个有值的双语 title / name / text / desc / label（zh 空则取 en），
   *         都没有回退到 id，再回退「条目 N」；
   *  次行 = 年份（如有）· venue.zh（论文）或 school（教育），没有就不显示。
   * 摘要是纯展示：编辑到哪个字段都还是靠抽屉里的全量控件。
   */
  function itemSummary(item, index) {
    const fallback = `条目 ${index + 1}`;
    if (item === null || item === undefined) return { title: fallback, meta: '' };
    if (typeof item !== 'object') return { title: String(item), meta: '' };
    if (Array.isArray(item)) return { title: `（${item.length} 项）`, meta: '' };

    const read = (value) => {
      if (typeof value === 'string') return value.trim();
      if (isBilingual(value)) return String(value.zh || value.en || '').trim();
      return '';
    };

    if (isBilingual(item)) {
      // interests / funding 的条目本身就是 {zh, en}。
      return { title: read(item) || fallback, meta: '' };
    }

    let title = '';
    // label 排在最后：profile.stats 这类条目只有双语 label，没有它会全变成「条目 N」。
    const titleKeys = ['title', 'name', 'text', 'desc', 'label'];
    for (let i = 0; i < titleKeys.length && !title; i += 1) {
      title = read(item[titleKeys[i]]);
    }
    if (!title) title = read(item.id) || fallback;

    const metaParts = [];
    if (typeof item.year === 'number' || typeof item.year === 'string') {
      const year = String(item.year).trim();
      if (year) metaParts.push(year);
    }
    const venue = read(item.venue);
    if (venue) metaParts.push(venue);
    const school = read(item.school);
    if (school) metaParts.push(school);

    return { title, meta: metaParts.join(' · ') };
  }

  function renderList(path, key, opts) {
    const label = labelFor(path, key);
    const inline = Boolean(opts && opts.inline);
    return listEditor({
      label,
      path,
      // 面板里的列表 = 行 + 抽屉；抽屉里的嵌套数组直接摊开，不再套第二只抽屉。
      variant: inline ? 'inline' : 'rows',
      getItems: () => getPath(path),
      onChange: (p, next) => setPath(p, next),
      renderItem: (item, index, itemPath) =>
        renderNode(itemPath, getPath(itemPath), key, { noTitle: true, inline: true }),
      editItem: (itemPath, seed) => beginEdit(itemPath, seed),
      newItem: () => newItemFor(path),
      addLabel: `新增${label}`,
      summaryOf: (item, index) => itemSummary(item, index),
    });
  }

  /**
   * 核心：按数据形状分派。
   *
   *  bilingual 对象            → bilingualField
   *  数组                      → listEditor（元素再递归回本函数；opts.inline 时直接摊开）
   *  普通对象                  → 逐键递归（带点号的键按前缀分组）
   *  字符串                    → <input> / <textarea> / <select> / 图片输入框
   *  数字                      → <input type=number>，只有合法数字才写回（见 numberField）
   *  布尔                      → <input type=checkbox>，写回 true/false
   *
   * opts.inline：当前渲染在抽屉里——嵌套数组用 inline 形态（字段摊开，不再套抽屉）。
   */
  function renderNode(path, value, key, opts) {
    const label = labelFor(path, key);
    if (isBilingual(value)) {
      return bilingualField(label, path, () => getPath(path), setPath,
        { long: isLongKey(path, key) });
    }
    if (Array.isArray(value)) return renderList(path, key, opts);
    if (value !== null && typeof value === 'object') return renderObject(path, value, key, opts);
    if (typeof value === 'boolean') return boolField(label, path, value);
    if (typeof value === 'number') return numberField(label, path, value);
    if (value === null) return nullField(label, path);
    return textField(label, path, String(value), key);
  }

  // ---------------------------------------------------------------- 标签页

  const TAB_KEYS = {
    profile: ['profile'],
    education: ['education', 'news', 'interests', 'funding'],
    publications: ['publications'],
    research: ['research'],
    achievements: ['achievements'],
    opensource: ['opensource'],
    ui: ['ui'],
    site: ['site'],
  };

  const KNOWN_TOP = new Set(
    Object.keys(TAB_KEYS).reduce((acc, k) => acc.concat(TAB_KEYS[k]), []),
  );

  function renderTopSection(key) {
    const section = el('section', 'top-section');
    section.append(el('h2', 'top-title', labelFor(key, key)));
    section.append(renderNode(key, content[key], key, { noTitle: true }));
    return section;
  }

  function renderTab(tab) {
    currentTab = tab;
    publishApi = null;
    // 切页前先关掉抽屉：抽屉里的深拷贝绑定的是当前列表的路径，留着会指向错误条目。
    if (NS.closeDrawer) NS.closeDrawer();
    // 离开媒体库时把粘贴接管摘掉（media.js 的 document 级 paste 监听器只绑一次，
    // 靠 activeMedia 指向「当前挂载的实例」来路由，destroy() 就是把指针清空）。
    if (mediaApi) {
      mediaApi.destroy();
      mediaApi = null;
    }
    panel.replaceChildren();

    if (tab === 'media') {
      const wrap = el('div', 'tab-body');
      panel.append(wrap);
      mediaApi = initMedia(wrap, {
        api,
        isActive: () => currentTab === 'media',
        onPick: (path) => copyPath(path),
        onError: (msg) => showErrors('媒体库操作失败', [msg]),
        onUploaded: async (path) => {
          toast(`已上传 ${path}`);
          await refreshMediaPaths();
        },
        onDeleted: async (name) => {
          toast(`已删除 ${name}`);
          await refreshMediaPaths();
        },
      });
      mediaApi.refresh();
      return;
    }

    if (tab === 'publish') {
      const wrap = el('div', 'tab-body');
      panel.append(wrap);
      // /api/status 只在这里拉一次，publish.js 的 refresh() 与 runPreview() 共用同一份，
      // 不再各发一次。包成永不 reject 的 promise：用户切走标签页时不会留下
      // unhandled rejection，失败信息由 publish.js 自己显示。
      const status = api('/api/status').then(
        (data) => ({ data }),
        (err) => ({ err }),
      );
      publishApi = initPublish(wrap, {
        api,
        status,
        toast,
        onError: (title, errors) => showErrors(title, errors),
        onRestored: async () => { await reloadContent(); },
      });
      publishApi.refresh();
      return;
    }

    const frag = document.createDocumentFragment();
    (TAB_KEYS[tab] || []).forEach((key) => {
      if (!hasOwn(content, key)) return;
      frag.append(renderTopSection(key));
    });
    // 以后 content.json 加了新的顶层键，这里兜底渲染出来，不会静默消失。
    if (tab === 'site') {
      const extras = Object.keys(content).filter((k) => !KNOWN_TOP.has(k));
      if (extras.length) {
        const section = el('section', 'top-section');
        section.append(el('h2', 'top-title', '其他顶层字段'));
        extras.forEach((key) => section.append(renderTopSection(key)));
        frag.append(section);
      }
    }
    panel.append(frag);
  }

  function switchTab(tab) {
    Array.prototype.forEach.call(
      tabsEl.querySelectorAll('button[data-tab]'),
      (btn) => btn.classList.toggle('active', btn.dataset.tab === tab),
    );
    const active = tabsEl.querySelector(`button[data-tab="${tab}"]`);
    if (active && tabTitle) {
      const name = active.textContent.trim();
      tabTitle.textContent = name;
      document.title = `${name} · 主页后台`;
    }
    renderTab(tab);
  }

  tabsEl.addEventListener('click', (event) => {
    const btn = event.target.closest('button[data-tab]');
    if (btn) switchTab(btn.dataset.tab);
  });

  // ---------------------------------------------------------------- 未保存提醒 / 翻译完整度

  function setDirty(value) {
    dirty = value;
    dirtyFlag.hidden = !value;
  }

  function markDirty() {
    setDirty(true);
    updateMeter();
  }

  function updateMeter() {
    let total = 0;
    let filled = 0;
    const walk = (node) => {
      if (Array.isArray(node)) {
        node.forEach(walk);
        return;
      }
      if (node && typeof node === 'object') {
        const keys = Object.keys(node);
        if (keys.length && keys.every((k) => k === 'zh' || k === 'en')) {
          total += 1;
          if (String(node.en || '').trim()) filled += 1;
          return;
        }
        keys.forEach((k) => walk(node[k]));
      }
    };
    walk(content);
    meter.textContent = `英文翻译 ${filled}/${total}`;
    meter.classList.toggle('incomplete', filled < total);
  }

  window.addEventListener('beforeunload', (event) => {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = '';
  });

  // ---------------------------------------------------------------- 错误面板 / 提示条

  const errorPanel = document.querySelector('#error-panel');
  const errorTitle = document.querySelector('#error-title');
  const errorList = document.querySelector('#error-list');
  const warnBox = document.querySelector('#warn-box');
  const warnSummary = document.querySelector('#warn-summary');
  const warnList = document.querySelector('#warn-list');
  const toastEl = document.querySelector('#toast');
  const authBanner = document.querySelector('#auth-banner');

  document.querySelector('#error-close').addEventListener('click', hideErrors);

  /** 页面内可见的错误面板；errors / warnings 逐条用 textContent 渲染。 */
  function showErrors(title, errors, warnings) {
    const errs = errors || [];
    const warns = warnings || [];
    errorTitle.textContent = title;
    errorList.replaceChildren();
    errs.forEach((line) => errorList.append(el('li', null, line)));
    errorList.hidden = errs.length === 0;

    warnList.replaceChildren();
    warns.forEach((line) => warnList.append(el('li', null, line)));
    warnBox.hidden = warns.length === 0;
    warnSummary.textContent = `警告 ${warns.length} 条`;
    warnBox.open = errs.length === 0;

    errorPanel.classList.toggle('notice-error', errs.length > 0);
    errorPanel.classList.toggle('notice-warn', errs.length === 0);
    errorPanel.hidden = false;
    errorPanel.scrollIntoView({ block: 'nearest' });
  }

  function hideErrors() {
    errorPanel.hidden = true;
    errorList.replaceChildren();
    warnList.replaceChildren();
    warnBox.hidden = true;
  }

  let toastTimer = null;

  function toast(message, kind) {
    toastEl.textContent = message;
    toastEl.dataset.kind = kind || 'ok';
    toastEl.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove('show'), 3200);
  }

  function showAuthBanner() {
    authBanner.hidden = false;
  }

  // ---------------------------------------------------------------- 统一的 api()

  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.data = data;
    }
  }

  /**
   * 所有 fetch 的唯一出口。
   *  - credentials: 'same-origin' 让浏览器带上 / 种下的 admin_token cookie；
   *  - 写方法的 Origin 头由浏览器自动发，这里不手动加；
   *  - 403 → 顶部常驻横幅；非 2xx → 抛 ApiError（带解析好的 JSON 响应体）。
   */
  async function api(path, options) {
    const opts = options || {};
    const init = {
      method: opts.method || 'GET',
      credentials: 'same-origin',
    };
    if (opts.body !== undefined) {
      init.body = opts.body;
      // FormData 必须让浏览器自己带 multipart 边界，不能手写 Content-Type。
      if (!(opts.body instanceof FormData)) {
        init.headers = { 'Content-Type': 'application/json' };
      }
    }

    let resp;
    try {
      resp = await fetch(path, init);
    } catch (err) {
      throw new ApiError('网络请求失败，后台可能已经停止运行', 0, null);
    }

    let data = null;
    try {
      data = await resp.json();
    } catch (err) {
      data = null;
    }

    if (resp.status === 403) {
      showAuthBanner();
      throw new ApiError('未授权', 403, data);
    }
    if (!resp.ok) {
      let message = `请求失败（HTTP ${resp.status}）`;
      if (data && typeof data.message === 'string' && data.message) message = data.message;
      else if (data && Array.isArray(data.errors) && data.errors.length) message = data.errors[0];
      throw new ApiError(message, resp.status, data);
    }
    return data || {};
  }

  function errorLines(err) {
    if (err && err.data && Array.isArray(err.data.errors) && err.data.errors.length) {
      return err.data.errors;
    }
    return [err && err.message ? err.message : '未知错误'];
  }

  // ---------------------------------------------------------------- 媒体路径 datalist

  async function refreshMediaPaths() {
    const list = document.querySelector('#media-paths');
    if (!list) return;
    try {
      const data = await api('/api/images');
      list.replaceChildren();
      (Array.isArray(data.images) ? data.images : []).forEach((name) => {
        const option = el('option');
        option.value = `assets/images/${name}`;
        list.append(option);
      });
    } catch (err) {
      // 媒体列表拿不到不影响编辑内容，静默降级即可。
    }
  }

  function copyPath(path) {
    const done = () => toast(`已复制 ${path}`);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(path).then(done, () => toast(`请手动复制：${path}`));
    } else {
      toast(`请手动复制：${path}`);
    }
  }

  // ---------------------------------------------------------------- 保存 / 构建

  async function doSave() {
    try {
      const data = await api('/api/content', {
        method: 'PUT',
        body: JSON.stringify(content),
      });
      setDirty(false);
      hideErrors();
      toast(data.backup ? `已保存（备份：${data.backup}）` : '已保存');
      return true;
    } catch (err) {
      showErrors('保存失败', errorLines(err));
      return false;
    }
  }

  async function doBuild() {
    try {
      const data = await api('/api/build', { method: 'POST' });
      const errors = Array.isArray(data.errors) ? data.errors : [];
      const warnings = Array.isArray(data.warnings) ? data.warnings : [];
      // /api/build 是 HTTP 200 + status 字段，必须看 errors 而不是状态码。
      if (errors.length) {
        showErrors('构建校验未通过', errors, warnings);
        return false;
      }
      if (warnings.length) {
        showErrors('构建完成，但有警告', [], warnings);
        toast('构建完成');
        return true;
      }
      hideErrors();
      toast('构建完成');
      return true;
    } catch (err) {
      showErrors('构建失败', errorLines(err));
      return false;
    }
  }

  function setBusy(value) {
    busy = value;
    [btnPreviewSite, btnSave, btnBuild, btnPublish].forEach((btn) => {
      if (btn) btn.disabled = value;
    });
  }

  async function withBusy(fn) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  }

  /**
   * 预览 = 保存 → 构建 → 打开 /preview/index.html（只读，走同一份 token 鉴权）。
   * 构建失败时 doBuild 已经把错误放进错误面板，这里不打开窗口。
   * 浏览器拦截弹窗时 window.open 返回 null，明确提示用户放行。
   */
  async function doPreview() {
    if (!(await doSave())) return;
    if (!(await doBuild())) return;
    const win = window.open('/preview/index.html', '_blank');
    if (!win) toast('预览窗口被拦截，请允许弹窗后重试', 'error');
  }

  btnPreviewSite.addEventListener('click', () => withBusy(doPreview));

  btnSave.addEventListener('click', () => withBusy(async () => { await doSave(); }));

  btnBuild.addEventListener('click', () => withBusy(async () => {
    if (await doSave()) await doBuild();
  }));

  // 「保存并发布」只做到预览为止，绝不直接推送。
  btnPublish.addEventListener('click', () => withBusy(async () => {
    if (!(await doSave())) return;
    if (!(await doBuild())) return;
    switchTab('publish');
    if (publishApi) {
      const ok = await publishApi.runPreview();
      toast(ok ? '预览完成：确认无误后点「发布」上线' : '预览未通过，请查看发布页日志', ok ? 'ok' : 'error');
    }
  }));

  document.addEventListener('keydown', (event) => {
    if (!(event.ctrlKey || event.metaKey)) return;
    if (event.key.toLowerCase() !== 's') return;
    event.preventDefault();
    // 抽屉打开时 Ctrl+S 只保存抽屉（fields.js 在捕获阶段已经处理并阻止冒泡），
    // 这里再兜一层：绝不能在编辑一条时把整页内容提交上去。
    if (NS.isDrawerOpen && NS.isDrawerOpen()) return;
    withBusy(async () => { await doSave(); });
  });

  // ---------------------------------------------------------------- 载入

  async function reloadContent() {
    content = await api('/api/content');
    setDirty(false);
    updateMeter();
    renderTab(currentTab);
    toast('内容已重新载入');
  }

  (async function init() {
    try {
      content = await api('/api/content');
    } catch (err) {
      showErrors('无法载入 content.json', errorLines(err));
      return;
    }
    updateMeter();
    switchTab('profile');
    refreshMediaPaths();
  }());
}(window.HomepageAdmin = window.HomepageAdmin || {}));

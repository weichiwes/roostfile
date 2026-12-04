// 设计稿共用外壳：主题切换（?theme=dark）、图标、侧边栏、顶栏。只用于渲染设计稿。
const theme = new URLSearchParams(location.search).get("theme") || "light";
document.documentElement.dataset.theme = theme;

// 24 格、1.6 线宽、圆头圆角的线性图标（风格同 Lucide / Tabler，可直接换成它们的 SVG）。
const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9 6.8 19.6l1-5.8L3.5 9.7l5.9-.9z"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  route: '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h6.5"/>',
  list: '<path d="M4 6l1.5 1.5L8 5"/><path d="M4 12l1.5 1.5L8 11"/><path d="M4 18l1.5 1.5L8 17"/><path d="M12 6h8M12 12h8M12 18h8"/>',
  branch: '<circle cx="6" cy="5" r="2.2"/><circle cx="6" cy="19" r="2.2"/><circle cx="18" cy="8" r="2.2"/><path d="M6 7.2v9.6M18 10.2c0 4-6 3-12 6"/>',
  chart: '<path d="M4 20h16"/><path d="M7 20v-7M12 20V5M17 20v-10"/>',
  plug: '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  flag: '<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  sliders: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  printer: '<path d="M7 8V4h10v4"/><rect x="4" y="8" width="16" height="8" rx="2"/><rect x="7" y="13" width="10" height="7" rx="1"/>',
  pin: '<path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.500C5 14.800 12 21 12 21z"/><circle cx="12" cy="9.500" r="2.5"/>',
  moon: '<path d="M20 14.500A8 8 0 0 1 9.500 4a8 8 0 1 0 10.500 10.500z"/>',
  cal: '<rect x="4" y="5" width="16" height="15" rx="2.5"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  bag: '<path d="M6 8h12l1 12H5z"/><path d="M9 8V7a3 3 0 0 1 6 0v1"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M9 7h6"/>',
  file: '<path d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M14 3v5h5"/>',
  open: '<path d="M14 5h5v5M19 5l-8 8"/><path d="M19 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4"/>',
  rows: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  fan: '<rect x="8" y="5" width="8" height="12" rx="1.500"/><path d="M5.500 8L4 16.500l3 .800M18.500 8l1.500 8.500-3 .800"/>',
  spark: '<path d="M12 4l1.800 4.700L18.500 10.500l-4.700 1.800L12 17l-1.800-4.700L5.500 10.500l4.700-1.800z"/><path d="M19 16v4M17 18h4"/>',
};
window.icon = (name, extra = "") => `<svg class="i ${extra}" viewBox="0 0 24 24">${ICONS[name] || ""}</svg>`;
document.querySelectorAll("[data-i]").forEach((el) => { el.outerHTML = icon(el.dataset.i, el.className); });

const active = document.body.dataset.page;
const nav = (key, ic, label, tail = "") => `<div class="nav ${key === active ? "on" : ""}">${icon(ic)}<span>${label}</span>${tail}</div>`;
const n = (v) => `<span class="n">${v}</span>`;
document.querySelector(".side").innerHTML = `
  <div class="brand"><div class="logo">${icon("book")}</div><b>栖档</b><span class="fold">${icon("panel")}</span></div>
  ${nav("all", "grid", "全部资料", n(40))}
  ${nav("recent", "clock", "最近用过", n(4))}
  ${nav("fav", "star", "收藏")}
  <h6>我的模块</h6>
  ${nav("kaoyan", "flag", "考研冲刺", '<span class="pill">18 天</span>')}
  ${nav("timeline", "route", "上岸线路图")}
  ${nav("checklist", "list", "材料清单", n("4/8"))}
  ${nav("versions", "branch", "版本族谱")}
  ${nav("report", "chart", "资料年报")}
  ${nav("connect", "plug", "软件协同")}
  ${nav("library", "plus", "添加模块")}
  <div class="grow"></div>
  <div class="foot">
    ${nav("sources", "folder", "资料来源", n(1))}
    ${nav("settings", "sliders", "设置")}
  </div>`;
const topbar = document.querySelector(".top");
if (topbar) topbar.innerHTML = `
  <div class="search">${icon("search")}<span>搜名称、正文或标签，比如“准考证”</span><kbd>Ctrl K</kbd></div>
  <div class="sp"></div>
  <div class="btn ghost">${icon("refresh")}更新</div>
  <div class="btn ${topbar.dataset.primary ? "primary" : "secondary"}">${icon("plus")}接入文件夹</div>`;

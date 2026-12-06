import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { basename, join, relative, resolve } from "node:path";

// Usage: node scripts/ui-review-gallery.mjs <Nexus evidence directory> <OpenDesign screenshot directory>
const [output, reference] = process.argv
  .slice(2)
  .map((value) => resolve(value));
if (!output || !reference)
  throw new Error("Both evidence directories are required");
const json = (p) => JSON.parse(readFileSync(p, "utf8").replace(/^\uFEFF/, ""));
const refRows = new Map(
  json(join(reference, "screens.json")).map((row) => [row.id, row]),
);
const refDir = relative(output, reference).replaceAll("\\", "/");
const rows = [];
const names = {
  "01-login-desktop": "桌面登录",
  "02-login-reveal": "密码可见性切换",
  "03-login-error": "凭据错误",
  "04-register": "注册表单",
  "05-login-mobile": "移动端登录",
  "06-forgot": "找回密码",
  "07-mobile-login": "390px 登录页",
  "08-login-busy-reduced-motion": "提交中与减少动效（受控网络延迟）",
  "09-login-limited": "登录限流并提示稍后重试",
  "10-member-menu": "成员头像菜单",
  "11-account-security": "账户与登录设备",
  "12-appearance-dark": "深色主题刷新后保留",
  "13-personal-models": "个人模型",
  "14-personal-provider-editor": "新增个人提供商",
  "15-skills": "技能目录空状态",
  "16-skill-editor": "创建技能",
  "17-skill-import": "导入技能包",
  "18-mcp-directory": "MCP 目录",
  "19-mcp-editor": "创建 MCP 服务",
  "20-administrator-menu": "管理员头像菜单",
  "21-executors": "执行器管理",
  "22-platform-models": "平台模型",
  "23b-user-directory-page-two": "用户目录翻页",
  "29b-logout-retry": "登出失败后保留会话并重试（受控网络错误）",
  "23-user-directory": "本地用户目录",
  "24-provision": "设置临时密码",
  "25a-password-refused": "拒绝继续使用临时密码",
  "25b-session-devices": "识别两台已登录设备",
  "25c-device-revoked": "撤销另一台设备的登录",
  "25d-password-saved": "在安全设置修改密码",
  "25-first-password-change": "首次改密前的登录关卡",
  "26-disable-confirm": "停用账户",
  "27-disabled-persisted": "刷新后仍停用",
  "27b-enabled-promoted": "启用并授予管理员权限",
  "27c-member-restored": "恢复普通成员角色",
  "28-mobile-avatar": "移动端键盘打开头像菜单",
  "29-mobile-settings": "移动端设置导航",
  "31-provider-saved": "个人提供商保存并刷新",
  "32-model-saved-untested": "模型已保存、等待验证",
  "33-model-testing": "原生沙箱验证中",
  "34-model-verified": "验证通过",
  "35-model-active": "个人路线生效并刷新",
  "36-use-platform-model": "明确恢复平台默认",
  "37-provider-revoke": "删除确认",
  "40-executors-installed": "镜像内已安装的执行器",
  "41-executors-rescan": "重新扫描镜像",
  "42-executors-tested-claude-code": "Claude Code 原生验证",
  "42-executors-tested-codex": "Codex 原生验证",
  "43-executors-switch": "切换平台执行器",
  "44-executors-validation-error": "执行器验证失败",
};
const initial = existsSync(join(output, "login.json"))
  ? json(join(output, "login.json"))
  : [];
function add(name, file, ref, detail, group) {
  if (!existsSync(join(output, file)))
    throw new Error(`Missing screenshot ${file}`);
  const references = String(ref ?? "")
    .split(",")
    .map((id) => id.trim())
    .filter(Boolean);
  for (const id of references)
    if (!refRows.has(id)) throw new Error(`Unknown reference ${id}`);
  rows.push({ name, file, ref: references[0], references, detail, group });
}
for (const file of readdirSync(join(output, "screens"))
  .filter((n) => /^\d.*\.png$/.test(n))
  .sort()) {
  const id = basename(file, ".png");
  const p = join(output, id + ".json");
  const meta = existsSync(p)
    ? json(p)
    : (initial.find((r) => r.id === id) ?? {});
  const ref = meta.reference ?? meta.ref ?? (/^4/.test(id) ? "004" : null);
  const group = /^(1[5-9])/.test(id)
    ? "技能与 MCP"
    : /^(3|4|21|22|13|14)/.test(id)
      ? "模型与执行器"
      : "登录与设置";
  add(
    names[id] ??
      (id.startsWith("12-theme-") ? `选中配色并刷新 · ${id.slice(9)}` : id),
    `screens/${file}`,
    ref,
    [
      meta.path,
      meta.viewport && `${meta.viewport.width} × ${meta.viewport.height}`,
      Array.isArray(meta.controls) && `可见控件 ${meta.controls.length} 个`,
    ]
      .filter(Boolean)
      .join(" · "),
    group,
  );
}
const resourceDir = join(output, "resource-visual");
if (existsSync(join(resourceDir, "states.json")))
  for (const row of json(join(resourceDir, "states.json")))
    add(
      row.title,
      `resource-visual/${row.screen}`,
      row.ref,
      row.proof,
      "技能与 MCP",
    );
const runtimeDir = join(output, "platform-evidence");
if (existsSync(join(runtimeDir, "pairs.json"))) {
  for (const evidence of json(join(runtimeDir, "pairs.json")).cases) {
    const row = json(join(runtimeDir, evidence.metadata));
    const detail = [
      evidence.scope,
      row.deltaFrames ? `收到 ${row.deltaFrames} 个增量帧` : "",
    ]
      .filter(Boolean)
      .join(" · ");
    add(
      evidence.label,
      `platform-evidence/${evidence.screenshot}`,
      evidence.reference,
      detail,
      /private-chat|owner-project|owner-after/.test(evidence.state)
        ? "项目与会话"
        : "执行进度",
    );
  }
}
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const image = (path, caption) =>
  `<figure><a href="${esc(path)}"><img loading="lazy" src="${esc(path)}" alt="${esc(caption)}"></a><figcaption>${esc(caption)}</figcaption></figure>`;
const groups = [...new Set(rows.map((r) => r.group))];
const sections = groups
  .map(
    (group) =>
      `<section id="g${groups.indexOf(group)}"><h2>${esc(group)}</h2>${rows
        .filter((r) => r.group === group)
        .map(
          (r) =>
            `<article><h3>${esc(r.name)}</h3><div class="pair">${image(r.file, "Nexus 本轮实测")}${r.ref ? image(`${refDir}/screens/${r.ref}.png`, `OpenDesign ${r.ref} · ${refRows.get(r.ref).title}`) : ""}</div>${r.detail ? `<p>${esc(r.detail)}</p>` : ""}${
              r.references.length > 1
                ? `<p>${r.references
                    .slice(1)
                    .map(
                      (id) =>
                        `<a href="${esc(refDir)}/screens/${id}.png">参考图 ${id}</a>`,
                    )
                    .join(" · ")}</p>`
                : ""
            }</article>`,
        )
        .join("")}</section>`,
  )
  .join("");
writeFileSync(
  join(output, "index.html"),
  `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Nexus 交互验收</title><style>*{box-sizing:border-box}body{margin:0 auto;max-width:1500px;padding:32px;background:#f4f5f2;color:#172827;font:16px/1.5 system-ui,"Microsoft YaHei",sans-serif}h1{margin:0}nav{display:flex;flex-wrap:wrap;gap:20px;margin:18px 0}a{color:#135754}article{margin:12px 0;background:white;padding:16px;border:1px solid #d6ded9;border-radius:14px}.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:14px}figure{margin:0}img{width:100%;height:auto;max-height:460px;object-fit:contain;object-position:top;background:#f6f7f5}figcaption,p{font-size:14px;color:#3e5453}h3{margin:0 0 9px}</style><h1>Nexus 浏览器交互验收</h1><p>共 ${rows.length} 项页面状态。点击截图可查看原图。项目筛选与会话权限按 Nexus 的个人历史规则验收。</p><nav>${groups.map((g, i) => `<a href="#g${i}">${esc(g)}</a>`).join("")}<a href="resource-visual/index.html">Skill / MCP 操作清单</a></nav>${sections}</html>`,
);
writeFileSync(join(output, "visual-index.json"), JSON.stringify(rows, null, 2));
console.log(`${rows.length} screenshot states`);

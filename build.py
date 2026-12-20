import base64
import json
import mimetypes
import re
import shutil
from pathlib import Path
from urllib.parse import unquote

# ============================================================
# 配置
# ============================================================
ROOT = Path(__file__).resolve().parent
TEMPLATE_FILE = ROOT / "index.template.html"
CONTENT_DIR = ROOT / "content"
CONFIG_FILE = ROOT / "config.json"
ASSETS_DIR = ROOT / "assets"

LOCAL_OUTPUT = ROOT / "index.html"
DOCS_DIR = ROOT / "docs"
DOCS_OUTPUT = DOCS_DIR / "index.html"

DEFAULT_SITE = {
    "emoji": "📚",
    "title": "资源索引",
    "notice": "",
    "categories": ["全部", "房屋分享", "家具CC", "服装CC", "作者推荐", "模组推荐", "实用工具"],
    "authorCategories": ["房屋作者", "家具作者", "服装作者", "动画作者"],
    "pageSize": 12,
}

# 兼容旧开关，但本版本不再使用 base64 内联
INLINE_LOCAL_COVERS = False


# ============================================================
# 工具
# ============================================================
def read_text(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except Exception as exc:
        print(f"[读取失败] {path}: {exc}")
        return ""


def file_to_data_uri(path: Path):
    if not path.exists() or not path.is_file():
        return None
    mime, _ = mimetypes.guess_type(str(path))
    mime = mime or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


# ============================================================
# Frontmatter 解析
# ============================================================
def parse_frontmatter(text):
    src = text.replace("\r\n", "\n")
    if not src.startswith("---"):
        return {}, src

    lines = src.split("\n")
    end = -1
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            end = i
            break
    if end == -1:
        return {}, src

    meta = {}
    current_list_key = None

    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        list_match = re.match(r"^\s*-\s*(.*)$", line)
        if list_match and current_list_key:
            meta[current_list_key].append(strip_yaml(list_match.group(1)))
            continue

        kv = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not kv:
            continue

        key = kv.group(1).strip()
        raw = kv.group(2).strip()

        if raw == "":
            meta[key] = []
            current_list_key = key
        elif raw == "[]":
            meta[key] = []
            current_list_key = None
        else:
            meta[key] = strip_yaml(raw)
            current_list_key = None

    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body


def strip_yaml(v):
    v = str(v).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        if v[0] == '"':
            try:
                return json.loads(v)
            except Exception:
                return v[1:-1]
        return v[1:-1]
    return v


# ============================================================
# 封面处理（关键改动）
# ============================================================
def is_external(url: str) -> bool:
    return bool(re.match(r"^https?://", url, re.IGNORECASE))


def resolve_cover_raw(cover: str):
    """返回原样的 cover 值（去掉首尾空白）。"""
    if not cover:
        return ""
    return unquote(str(cover).strip())


def local_cover_abs_path(cover: str, md_path: Path):
    """
    把 md 里的 cover 路径解析成项目内的绝对路径。
    支持：
      - assets/covers/xxx.png           （相对项目根）
      - ../assets/covers/xxx.png        （相对 md 文件）
      - assets/covers/xxx.png 之外的相对路径（相对 md 文件目录）
    返回 Path 或 None。
    """
    if not cover:
        return None
    cover = cover.strip()
    if is_external(cover) or cover.startswith("data:"):
        return None

    cover = unquote(cover)
    cover = cover.replace("\\", "/")

    # 以项目根为基准的写法
    if cover.startswith("assets/"):
        candidate = (ROOT / cover).resolve()
    else:
        candidate = (md_path.parent / cover).resolve()

    root = ROOT.resolve()
    if candidate != root and root not in candidate.parents:
        print(f"[安全] 拒绝访问项目外文件：{cover}")
        return None

    return candidate


def rewrite_cover_for_docs(cover: str, md_path: Path, docs_assets_rel: str = "assets"):
    """
    为 docs/index.html 生成正确的封面路径：
      - 外链：原样
      - 本地图：把文件复制到 docs/{docs_assets_rel}/... 下，返回新的相对路径
      - 无法解析：原样返回（让浏览器 404，构建日志会提示）
    """
    if not cover:
        return ""
    if is_external(cover) or cover.startswith("data:"):
        return cover

    src = local_cover_abs_path(cover, md_path)
    if not src or not src.exists():
        print(f"[封面缺失] {cover}（{md_path.name}）")
        return cover

    # 目标：docs/assets/covers/xxx.png
    try:
        rel_from_root = src.relative_to(ROOT.resolve())
    except ValueError:
        print(f"[封面越界] {cover}（{md_path.name}）")
        return cover

    # docs 里保持相对项目根的目录结构（assets/... -> docs/assets/...）
    dst = (DOCS_DIR / rel_from_root).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
        shutil.copy2(src, dst)

    # docs/index.html 里引用路径直接用相对项目根的路径
    return rel_from_root.as_posix()


# ============================================================
# 解析单个 md
# ============================================================
def parse_markdown(path: Path, cover_rewriter=None):
    raw = read_text(path)
    if not raw:
        return None

    meta, body = parse_frontmatter(raw)

    raw_cover = resolve_cover_raw(meta.get("cover", ""))
    if cover_rewriter:
        cover = cover_rewriter(raw_cover, path)
    else:
        cover = raw_cover

    item = {
        "title": str(meta.get("title") or path.stem).strip(),
        "author": str(meta.get("author") or "").strip(),
        "category": str(meta.get("category") or "").strip(),
        "type": str(meta.get("type") or "").strip(),
        "tags": meta.get("tags") if isinstance(meta.get("tags"), list) else [],
        "link": str(meta.get("link") or "").strip(),
        "cover": cover,
        "code": str(meta.get("code") or "").strip(),
        "gameVer": str(meta.get("gameVer") or "").strip(),
        "desc": body.strip(),
    }
    if item["category"] == "作者推荐":
        item["authorCategory"] = str(meta.get("authorCategory") or "").strip()

    return item


# ============================================================
# 校验
# ============================================================
def validate(items, site):
    warnings = []
    valid_cats = set(site.get("categories", []))
    valid_author_cats = set(site.get("authorCategories", []))

    for item in items:
        title = item.get("title", "?")
        if not item.get("author"):
            warnings.append(f"{title}：缺作者")
        if item.get("category") not in valid_cats:
            warnings.append(f"{title}：分类无效「{item.get('category')}」")
        if not item.get("link"):
            warnings.append(f"{title}：缺链接")
        if item.get("category") == "作者推荐":
            ac = item.get("authorCategory", "")
            if ac and ac not in valid_author_cats:
                warnings.append(f"{title}：作者子分类无效「{ac}」")
    return warnings


# ============================================================
# 渲染 HTML（同一套模板，数据不同）
# ============================================================
def render_html(template: str, site: dict, items: list) -> str:
    data = {"site": site, "items": items}
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return template.replace("__DATA__", data_json)


# ============================================================
# 主流程
# ============================================================
def main():
    print("=" * 60)
    print("Sims4 资源索引 - 构建")
    print("=" * 60)

    if not TEMPLATE_FILE.exists():
        print("[错误] 找不到 index.template.html")
        return
    if not CONTENT_DIR.exists():
        print("[错误] 找不到 content/ 目录")
        return

    template = read_text(TEMPLATE_FILE)
    if "__DATA__" not in template:
        print("[错误] 模板缺少 __DATA__ 占位符")
        return

    # site 配置
    site = dict(DEFAULT_SITE)
    if CONFIG_FILE.exists():
        try:
            site.update(json.loads(read_text(CONFIG_FILE)))
        except Exception as exc:
            print(f"[config.json 解析失败] {exc}，使用默认值")

    md_files = sorted(CONTENT_DIR.rglob("*.md"))
    print(f"\n发现 Markdown：{len(md_files)} 个")

    # ============ 第一遍：本地版（cover 原样） ============
    local_items = []
    for path in md_files:
        item = parse_markdown(path, cover_rewriter=None)
        if item:
            local_items.append(item)

    # ============ 第二遍：docs 版（cover 复制到 docs/assets/） ============
    docs_items = []
    for path in md_files:
        item = parse_markdown(path, cover_rewriter=rewrite_cover_for_docs)
        if item:
            docs_items.append(item)

    # 校验（两版一致，只校验一次）
    warnings = validate(local_items, site)
    if warnings:
        print("\n构建提醒：")
        for w in warnings:
            print(" - " + w)

    # ============ 输出本地版 ============
    local_html = render_html(template, site, local_items)
    LOCAL_OUTPUT.write_text(local_html, encoding="utf-8")

    # ============ 输出 docs 版 ============
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    docs_html = render_html(template, site, docs_items)
    DOCS_OUTPUT.write_text(docs_html, encoding="utf-8")
    (DOCS_DIR / ".nojekyll").touch()

    # ============ 汇总日志 ============
    print("\n" + "=" * 60)
    print(f"构建完成，共 {len(local_items)} 条资源")
    print(f"  本地版：{LOCAL_OUTPUT}  {LOCAL_OUTPUT.stat().st_size / 1024:.1f} KB")
    print(f"  发布版：{DOCS_OUTPUT}  {DOCS_OUTPUT.stat().st_size / 1024:.1f} KB")

    # 统计 docs 里复制了多少图
    docs_assets = DOCS_DIR / "assets"
    if docs_assets.exists():
        count = sum(1 for _ in docs_assets.rglob("*") if _.is_file())
        print(f"  docs/assets 下图片：{count} 个")
    print("=" * 60)


if __name__ == "__main__":
    main()
import base64
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import unquote

# ============================================================
# 配置
# ============================================================
ROOT = Path(__file__).resolve().parent
TEMPLATE_FILE = ROOT / "index.template.html"
CONTENT_DIR = ROOT / "content"
CONFIG_FILE = ROOT / "config.json"
OUTPUT_FILES = [
    ROOT / "index.html",
    ROOT / "docs" / "index.html",
]

DEFAULT_SITE = {
    "emoji": "📚",
    "title": "资源索引",
    "notice": "",
    "categories": ["全部", "房屋分享", "家具CC", "服装CC", "作者推荐", "模组推荐", "实用工具"],
    "authorCategories": ["房屋作者", "家具作者", "服装作者", "动画作者"],
    "pageSize": 12,
}

INLINE_LOCAL_COVERS = False  # True：本地图片封面转 data URI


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
# Frontmatter 解析（与 tool.html 逻辑一致）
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
# 封面处理
# ============================================================
def resolve_cover(cover: str, md_path: Path):
    if not cover:
        return ""
    cover = unquote(cover.strip())
    if cover.startswith(("http://", "https://", "data:")):
        return cover
    if not INLINE_LOCAL_COVERS:
        return cover

    candidate = (md_path.parent / cover).resolve()
    root = ROOT.resolve()
    if candidate != root and root not in candidate.parents:
        print(f"[安全] 拒绝访问项目外文件：{cover}")
        return cover

    uri = file_to_data_uri(candidate)
    if uri is None:
        print(f"[封面不存在] {cover}（{md_path.name}）")
        return cover
    return uri


# ============================================================
# 解析单个 md
# ============================================================
def parse_markdown(path: Path):
    raw = read_text(path)
    if not raw:
        return None

    meta, body = parse_frontmatter(raw)

    item = {
        "title": str(meta.get("title") or path.stem).strip(),
        "author": str(meta.get("author") or "").strip(),
        "category": str(meta.get("category") or "").strip(),
        "tags": meta.get("tags") if isinstance(meta.get("tags"), list) else [],
        "link": str(meta.get("link") or "").strip(),
        "cover": resolve_cover(meta.get("cover", ""), path),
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

    # 解析所有 md
    md_files = sorted(CONTENT_DIR.rglob("*.md"))
    print(f"\n发现 Markdown：{len(md_files)} 个")

    items = []
    for path in md_files:
        item = parse_markdown(path)
        if item:
            items.append(item)
            print(f"  [{item['category'] or '?'}] {item['title']}")

    # 校验
    warnings = validate(items, site)
    if warnings:
        print("\n构建提醒：")
        for w in warnings:
            print(" - " + w)

    # 注入
    data = {"site": site, "items": items}
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    output = template.replace("__DATA__", data_json)

    for out in OUTPUT_FILES:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(output, encoding="utf-8")

    (ROOT / "docs" / ".nojekyll").touch()

    print("\n" + "=" * 60)
    print(f"构建完成，共 {len(items)} 条资源")
    for out in OUTPUT_FILES:
        print(f"  {out}  {out.stat().st_size / 1024:.1f} KB")
    print("=" * 60)


if __name__ == "__main__":
    main()
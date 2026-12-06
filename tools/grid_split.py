#!/usr/bin/env python3
"""把图片切割成 N x N（默认 3x3）的正方形九宫格小图。

规则：
  * 不做不等比缩放。若原图不是正方形，取最短边为边长，从图片正中间截取最大内接正方形作为源图。
  * 若正方形边长不能被 N 整除，再从中心各裁掉不足 1 格的余数像素（最多 N-1 像素），保证每格严格等大。
  * 结果放在与原图同级目录下、与原图同名（去掉扩展名）的子目录里，按行优先命名 01.jpg ~ 09.jpg。
  * 原图不会被修改或删除。
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageOps

DEFAULT_EXTS = (".jpg", ".jpeg")

EPILOG = """\
示例:
  # 切割单张图片
  python tools/grid_split.py "/path/to/poster.jpg"

  # 处理目录下所有 jpg/jpeg（不递归）
  python tools/grid_split.py /Volumes/Expansion/TheNewDetectives

  # 递归处理子目录，同时包含 png
  python tools/grid_split.py ./images -r --ext .jpg .jpeg .png

  # 只看会处理哪些文件，不写入
  python tools/grid_split.py ./images --dry-run

输出:
  /dir/foo.jpg  ->  /dir/foo/01.jpg ... /dir/foo/09.jpg
  编号按行优先：第一行 01 02 03，第二行 04 05 06，第三行 07 08 09。
"""


def square_crop_box(w, h, n):
    """返回中心正方形（边长可被 n 整除）的裁剪框和每格边长。"""
    side = min(w, h)
    tile = side // n
    side = tile * n
    left = (w - side) // 2
    top = (h - side) // 2
    return (left, top, left + side, top + side), tile


def split_image(path, n=3, quality=95, overwrite=False, dry_run=False):
    path = Path(path)
    out_dir = path.parent / path.stem
    if out_dir.exists() and not out_dir.is_dir():
        return "error", f"{out_dir} 已存在且不是目录"
    names = [f"{i:02d}{path.suffix.lower()}" for i in range(1, n * n + 1)]
    if not overwrite and out_dir.is_dir() and all((out_dir / x).exists() for x in names):
        return "skip", "已切割过（加 --overwrite 可重做）"

    with Image.open(path) as im:
        fmt = (im.format or "JPEG").upper()
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)  # 按 EXIF 方向摆正
        w, h = im.size
        box, tile = square_crop_box(w, h, n)
        if tile < 1:
            return "error", f"图片太小 ({w}x{h})"
        if dry_run:
            return "dry", f"{w}x{h} -> 裁剪 {box}，每格 {tile}x{tile}"
        src = im.crop(box)
        if fmt == "JPEG" and src.mode not in ("RGB", "L", "CMYK"):
            src = src.convert("RGB")

    out_dir.mkdir(exist_ok=True)
    k = 0
    for r in range(n):
        for c in range(n):
            piece = src.crop((c * tile, r * tile, (c + 1) * tile, (r + 1) * tile))
            kwargs = {}
            if fmt == "JPEG":
                kwargs.update(quality=quality, subsampling=0)
            if icc:
                kwargs["icc_profile"] = icc
            piece.save(out_dir / names[k], format=fmt, **kwargs)
            k += 1
    return "ok", f"{w}x{h} -> {n}x{n} 格，每格 {tile}x{tile}"


def collect(inputs, exts, recursive):
    files = []
    for p in map(Path, inputs):
        if p.is_dir():
            it = p.rglob("*") if recursive else p.iterdir()
            files += sorted(
                f for f in it
                if f.is_file() and f.suffix.lower() in exts and not f.name.startswith("._")
            )
        elif p.is_file():
            files.append(p)
        else:
            print(f"[警告] 找不到: {p}", file=sys.stderr)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="grid_split.py",
        description="把图片切割成 N x N（默认 3x3）等大正方形九宫格。非正方形图片取中心最大内接正方形，"
                    "不做拉伸缩放。结果保存在原图同级目录下的同名子目录中，原图保留不动。",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("inputs", nargs="+", help="图片文件或目录（目录则处理其中所有匹配扩展名的图片）")
    ap.add_argument("-n", "--grid", type=int, default=3, help="每行/列格数，默认 3（即九宫格）")
    ap.add_argument("-r", "--recursive", action="store_true", help="目录输入时递归处理子目录")
    ap.add_argument("--ext", nargs="+", default=list(DEFAULT_EXTS),
                    help="目录输入时匹配的扩展名，默认 .jpg .jpeg")
    ap.add_argument("-q", "--quality", type=int, default=95, help="JPEG 输出质量 1-100，默认 95")
    ap.add_argument("--overwrite", action="store_true", help="已切割过的图片也重新生成")
    ap.add_argument("--dry-run", action="store_true", help="只列出将要处理的内容，不写文件")
    args = ap.parse_args(argv)

    if args.grid < 1:
        ap.error("--grid 必须 >= 1")
    exts = {e.lower() if e.startswith(".") else "." + e.lower() for e in args.ext}
    files = collect(args.inputs, exts, args.recursive)
    if not files:
        print("没有找到要处理的图片。")
        return 1

    stats = {"ok": 0, "skip": 0, "error": 0, "dry": 0}
    for i, f in enumerate(files, 1):
        try:
            status, msg = split_image(f, args.grid, args.quality, args.overwrite, args.dry_run)
        except Exception as e:  # 坏图等
            status, msg = "error", f"{type(e).__name__}: {e}"
        stats[status] += 1
        print(f"[{i}/{len(files)}] {status.upper():5} {f.name}  {msg}")

    print(f"\n完成：成功 {stats['ok']}，跳过 {stats['skip']}，失败 {stats['error']}"
          + (f"，预演 {stats['dry']}" if args.dry_run else ""))
    return 1 if stats["error"] else 0


if __name__ == "__main__":
    sys.exit(main())

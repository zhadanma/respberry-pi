"""把 FallDown 数据集（VOC XML）转换为 YOLO 检测格式。

输出 data/yolo_falldown/：
  images/{train,val,test}/*.jpg
  labels/{train,val,test}/*.txt   (class cx cy w h，归一化)
  dataset.yaml
只保留 person(0) / down(1) 两类，丢弃 10+、dog，并排除 badfile_list.txt。
"""

from __future__ import annotations

import argparse
import shutil
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

CLASS_MAP = {"person": 0, "down": 1}


def parse_annotation(xml_path: Path) -> tuple[float, float, list[tuple[int, float, float, float, float]]]:
    root = ET.parse(xml_path).getroot()
    size = root.find("size")
    width = float(size.findtext("width", "0") or 0) if size is not None else 0.0
    height = float(size.findtext("height", "0") or 0) if size is not None else 0.0

    boxes: list[tuple[int, float, float, float, float]] = []
    for obj in root.findall("object"):
        name = (obj.findtext("name") or "").strip().lower()
        if name not in CLASS_MAP:
            continue
        bnd = obj.find("bndbox")
        if bnd is None:
            continue
        try:
            x1 = float(bnd.findtext("xmin"))
            y1 = float(bnd.findtext("ymin"))
            x2 = float(bnd.findtext("xmax"))
            y2 = float(bnd.findtext("ymax"))
        except (TypeError, ValueError):
            continue
        boxes.append((CLASS_MAP[name], x1, y1, x2, y2))
    return width, height, boxes


def image_size(image_path: Path) -> tuple[float, float]:
    from PIL import Image

    with Image.open(image_path) as im:
        return float(im.width), float(im.height)


def read_list(path: Path) -> list[str]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    return [line.strip() for line in lines if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", default="data/FallDown")
    parser.add_argument("--dst", default="data/yolo_falldown")
    parser.add_argument("--force", action="store_true", help="目标目录已存在时清空重建")
    args = parser.parse_args()

    src = Path(args.src)
    dst = Path(args.dst)
    images_dir = src / "JPEGImages"
    ann_dir = src / "Annotations"
    if not images_dir.is_dir() or not ann_dir.is_dir():
        print(f"数据集目录不完整：{src}", file=sys.stderr)
        return 1

    bad = {name.strip() for name in read_list(src / "badfile_list.txt")}
    if dst.exists():
        if not args.force:
            print(f"{dst} 已存在，加 --force 重新生成", file=sys.stderr)
            return 1
        shutil.rmtree(dst)

    box_counts: Counter[int] = Counter()
    total = 0
    for split in ("train", "val", "test"):
        names = [Path(line.split()[0]).name for line in read_list(src / f"{split}.txt")]
        names = [n for n in names if n not in bad]
        img_out = dst / "images" / split
        lbl_out = dst / "labels" / split
        img_out.mkdir(parents=True, exist_ok=True)
        lbl_out.mkdir(parents=True, exist_ok=True)

        written = 0
        skipped_missing = 0
        skipped_empty = 0
        for name in names:
            image_path = images_dir / name
            xml_path = ann_dir / f"{Path(name).stem}.xml"
            if not image_path.exists() or not xml_path.exists():
                skipped_missing += 1
                continue
            try:
                width, height, boxes = parse_annotation(xml_path)
            except ET.ParseError:
                skipped_missing += 1
                continue
            if width <= 0 or height <= 0:
                width, height = image_size(image_path)

            lines: list[str] = []
            for cls, x1, y1, x2, y2 in boxes:
                x1 = min(max(x1, 0.0), width)
                x2 = min(max(x2, 0.0), width)
                y1 = min(max(y1, 0.0), height)
                y2 = min(max(y2, 0.0), height)
                w = x2 - x1
                h = y2 - y1
                if w < 1.0 or h < 1.0:
                    continue
                cx = (x1 + x2) / 2.0 / width
                cy = (y1 + y2) / 2.0 / height
                lines.append(f"{cls} {cx:.6f} {cy:.6f} {w / width:.6f} {h / height:.6f}")
                box_counts[cls] += 1
            if not lines:
                skipped_empty += 1
                continue
            shutil.copy2(image_path, img_out / name)
            (lbl_out / f"{Path(name).stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            written += 1
            total += 1

        print(
            f"{split}: 写入 {written} 张（缺文件 {skipped_missing}，无有效框 {skipped_empty}）",
            file=sys.stderr,
        )

    yaml_path = dst / "dataset.yaml"
    yaml_path.write_text(
        "\n".join(
            [
                f"path: {dst.resolve().as_posix()}",
                "train: images/train",
                "val: images/val",
                "test: images/test",
                "names:",
                "  0: person",
                "  1: down",
                "",
            ]
        ),
        encoding="utf-8",
    )

    print(f"总计 {total} 张；person 框 {box_counts[0]}，down 框 {box_counts[1]}")
    print(f"数据集配置：{yaml_path.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

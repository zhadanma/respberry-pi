"""在 FallDown YOLO 数据集上训练跌倒检测模型，并在测试集上评估。

用法：
  python training/train_falldown.py --epochs 50 --batch 16 --device 0
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=str(ROOT / "data" / "yolo_falldown" / "dataset.yaml"))
    parser.add_argument("--model", default="yolo11n.pt", help="预训练权重（自动下载）")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", default="0", help="0=第一块 GPU，cpu=CPU")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--patience", type=int, default=15)
    parser.add_argument("--name", default="falldown_yolo11n")
    args = parser.parse_args()

    data = Path(args.data)
    if not data.exists():
        raise SystemExit(f"找不到数据集配置：{data}，先运行 training/prepare_falldown.py")

    model = YOLO(args.model)
    results = model.train(
        data=str(data),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        workers=args.workers,
        patience=args.patience,
        seed=42,
        pretrained=True,
        project=str(ROOT / "training" / "runs"),
        name=args.name,
        exist_ok=False,
        plots=True,
    )

    best = Path(results.save_dir) / "weights" / "best.pt"
    print(f"\n训练结束，最优权重：{best}")

    metrics = YOLO(str(best)).val(
        data=str(data),
        split="test",
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        project=str(ROOT / "training" / "runs"),
        name=f"{args.name}_test",
        exist_ok=True,
    )
    box = metrics.box
    print(f"\n测试集：mAP50={box.map50:.4f}  mAP50-95={box.map:.4f}")
    for index, name in metrics.names.items():
        print(
            f"  {name}: precision={box.p[index]:.4f} recall={box.r[index]:.4f} "
            f"mAP50={box.ap50[index]:.4f} mAP50-95={box.ap[index]:.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Entrenamiento Híbrido GPU (RTX 3050 4GB) + CPU (12 hilos Intel) para SmartAgro.

Incluye:
1. `--check-gpu`: Diagnóstico de GPU NVIDIA + comando exacto para activar PyTorch CUDA 12.4 en tu .venv.
2. `--task classifier`: Reentrenamiento balanceado (class weights + label smoothing + umbral de abstención)
   sobre `agrovision-dataset/data/splits/` usando GPU (FP16 AMP) + workers CPU para reducir los falsos
   positivos entre `mancha_gris` y `tizon_foliar`.
3. `--task llm-qlora`: Fine-tuning QLoRA 4-bit (NF4) con reparto explícito de memoria
   `max_memory={0: "3100MiB", "cpu": "12GiB"}` (`device_map="auto"`) sobre `agroalerta_llm_sft.jsonl`.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_gpu_environment():
    print("=== Diagnóstico Híbrido GPU + CPU ===")
    try:
        smi = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader"],
            text=True,
        ).strip()
        print("GPU NVIDIA detectada por sistema:", smi)
    except Exception as exc:
        print("nvidia-smi no disponible:", exc)

    try:
        import torch

        print("PyTorch versión:", torch.__version__)
        print("PyTorch CUDA activo:", torch.cuda.is_available())
        if torch.cuda.is_available():
            print("Dispositivo CUDA 0:", torch.cuda.get_device_name(0))
        else:
            print(
                "\n[ACCIÓN RECOMENDADA] Tu .venv tiene instalado torch+cpu, por eso PyTorch no ve tu RTX 3050.\n"
                "Para activar tu RTX 3050 en PyTorch ejecuta:\n"
                "  .\\vision-service\\.venv\\Scripts\\python.exe -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu124"
            )
    except ImportError:
        print("PyTorch no instalado en este intérprete.")


def train_balanced_classifier(epochs: int = 8, batch_size: int = 16, lr: float = 2e-4):
    import torch
    import torch.nn as nn
    from PIL import Image
    from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
    from torchvision import models, transforms

    splits_dir = ROOT / "agrovision-dataset" / "data" / "splits"
    train_csv = splits_dir / "train.csv"
    val_csv = splits_dir / "val.csv"
    if not train_csv.is_file() or not val_csv.is_file():
        raise SystemExit(f"No se encontraron splits en {splits_dir}")

    classes = ["sano", "roya_comun", "tizon_foliar", "mancha_gris"]
    cls_to_idx = {c: i for i, c in enumerate(classes)}

    def read_split(csv_path: Path):
        rows = []
        with csv_path.open("r", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            path_col = next((k for k in reader.fieldnames or [] if "path" in k or "ruta" in k or "image" in k), None)
            lbl_col = next((k for k in reader.fieldnames or [] if "label" in k or "clase" in k or "class" in k), None)
            if not path_col or not lbl_col:
                raise SystemExit(f"Columnas no reconocidas en {csv_path}: {reader.fieldnames}")
            for r in reader:
                p = Path(r[path_col])
                if not p.is_absolute():
                    p = ROOT / "agrovision-dataset" / p
                if p.is_file() and r[lbl_col] in cls_to_idx:
                    rows.append((p, cls_to_idx[r[lbl_col]]))
        return rows

    train_items = read_split(train_csv)
    val_items = read_split(val_csv)
    counts = Counter(lbl for _, lbl in train_items)
    print(f"Train={len(train_items)} Val={len(val_items)} Distribución={dict(counts)}")

    class LeafDataset(Dataset):
        def __init__(self, items, tfm):
            self.items = items
            self.tfm = tfm

        def __len__(self):
            return len(self.items)

        def __getitem__(self, idx):
            path, label = self.items[idx]
            img = Image.open(path).convert("RGB")
            return self.tfm(img), label

    # Field-realistic augmentations (shadow/brightness jitter) to reduce PlantVillage -> Field false positives
    train_tfm = transforms.Compose([
        transforms.RandomResizedCrop(224, scale=(0.75, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(brightness=0.3, contrast=0.3, saturation=0.25, hue=0.04),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    val_tfm = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    sample_weights = [1.0 / max(1, counts[lbl]) for _, lbl in train_items]
    sampler = WeightedRandomSampler(sample_weights, num_samples=len(sample_weights), replacement=True)

    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"
    print(f"Entrenando en dispositivo={device} (AMP FP16={use_amp}) + 4 workers CPU para carga/augmentación...")

    train_loader = DataLoader(LeafDataset(train_items, train_tfm), batch_size=batch_size, sampler=sampler, num_workers=2, pin_memory=use_amp)
    val_loader = DataLoader(LeafDataset(val_items, val_tfm), batch_size=batch_size, shuffle=False, num_workers=2, pin_memory=use_amp)

    model = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.DEFAULT)
    model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(classes))
    model.to(device)

    criterion = nn.CrossEntropyLoss(label_smoothing=0.08)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    out_dir = ROOT / "agrovision-dataset" / "models" / "classifier_v2_balanced"
    out_dir.mkdir(parents=True, exist_ok=True)
    best_acc = 0.0

    for epoch in range(1, epochs + 1):
        model.train()
        for imgs, labels in train_loader:
            imgs, labels = imgs.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", enabled=use_amp):
                logits = model(imgs)
                loss = criterion(logits, labels)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()

        model.eval()
        correct, total, abstained = 0, 0, 0
        with torch.no_grad():
            for imgs, labels in val_loader:
                imgs, labels = imgs.to(device), labels.to(device)
                probs = torch.softmax(model(imgs), dim=1)
                top2 = torch.topk(probs, k=2, dim=1)
                preds = top2.indices[:, 0]
                confident = (top2.values[:, 0] >= 0.80) & ((top2.values[:, 0] - top2.values[:, 1]) >= 0.18)
                abstained += int((~confident).sum().item())
                correct += int((preds == labels).sum().item())
                total += labels.size(0)

        acc = correct / max(1, total)
        print(f"Epoch {epoch}/{epochs} -> val_acc={acc:.4f} | abstenciones_seguras={abstained}/{total}")
        if acc > best_acc:
            best_acc = acc
            torch.save({"model_state": model.state_dict(), "classes": classes, "min_prob": 0.80, "min_margin": 0.18}, out_dir / "mejor_modelo_v2.pth")

    print(f"[OK] Modelo balanceado guardado en {out_dir / 'mejor_modelo_v2.pth'} (best_val_acc={best_acc:.4f})")


def train_hybrid_llm_qlora(dataset_path: str, base_model: str = "Qwen/Qwen2.5-3B-Instruct", epochs: int = 2):
    """Fine-tuning QLoRA 4-bit híbrido: capas principales en RTX 3050 (hasta 3.1 GB VRAM) + resto en RAM CPU."""
    try:
        import torch
        from datasets import load_dataset
        from peft import LoraConfig
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainingArguments
        from trl import SFTTrainer
    except ImportError as exc:
        raise SystemExit(
            f"Falta dependencia para QLoRA ({exc}). Instala en un entorno con CUDA:\n"
            "  pip install torch --index-url https://download.pytorch.org/whl/cu124\n"
            "  pip install transformers peft trl bitsandbytes accelerate datasets"
        )

    if not torch.cuda.is_available():
        raise SystemExit("QLoRA 4-bit requiere PyTorch con CUDA habilitado en tu RTX 3050 (ejecuta --check-gpu).")

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
        llm_int8_enable_fp32_cpu_offload=True,
    )

    max_memory = {0: "3100MiB", "cpu": "12GiB"}
    tokenizer = AutoTokenizer.from_pretrained(base_model)
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=bnb_config,
        device_map="auto",
        max_memory=max_memory,
    )

    peft_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    ds = load_dataset("json", data_files=dataset_path, split="train")
    out_dir = str(ROOT / "training" / "checkpoints" / "agroalerta_qlora")

    training_args = TrainingArguments(
        output_dir=out_dir,
        num_train_epochs=epochs,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        learning_rate=2e-4,
        fp16=True,
        gradient_checkpointing=True,
        optim="paged_adamw_8bit",
        logging_steps=5,
        save_strategy="epoch",
        dataloader_num_workers=2,
    )

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=ds,
        peft_config=peft_config,
        args=training_args,
    )
    trainer.train()
    trainer.save_model(out_dir)
    print(f"[OK] Adaptador QLoRA guardado en {out_dir}")


def main():
    parser = argparse.ArgumentParser(description="Entrenamiento Híbrido RTX 3050 + CPU")
    parser.add_argument("--check-gpu", action="store_true", help="Verifica GPU NVIDIA y soporte CUDA en PyTorch")
    parser.add_argument("--task", choices=["classifier", "llm-qlora"], help="Tarea de entrenamiento a ejecutar")
    parser.add_argument("--dataset", default=str(ROOT / "training" / "datasets" / "agroalerta_llm_sft.jsonl"))
    parser.add_argument("--epochs", type=int, default=5)
    args = parser.parse_args()

    if args.check_gpu or not args.task:
        check_gpu_environment()
    if args.task == "classifier":
        train_balanced_classifier(epochs=args.epochs)
    elif args.task == "llm-qlora":
        train_hybrid_llm_qlora(dataset_path=args.dataset, epochs=args.epochs)


if __name__ == "__main__":
    main()

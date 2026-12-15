"""Fine-tunes a Tusome model on the school's own questions and answers (LoRA), then builds a new model
file from it. The original model is never changed: the result is a new file in models/trained.

    python scripts/finetune.py <job folder>

The job folder holds job.json (written by app/ai/finetune.py) and data.jsonl (one
{"system", "question", "answer"} per line). Progress is written to progress.json as it goes; the API
reads it. Steps:

1. LoRA (low-rank adaptation): small extra matrices are trained on every attention and MLP layer of
   the original Hugging Face model, so the model learns the school's answers; only the answer tokens
   count towards the loss.
2. The LoRA matrices are merged into a copy of the weights (W' = W + B*A*scale).
3. llama.cpp's converter writes the merged model as GGUF, and llama-quantize shrinks it to Q4_K_M,
   the same format as the other models.
"""

import json
import math
import random
import subprocess
import sys
import time
import traceback
from pathlib import Path

JOB = Path(sys.argv[1]).resolve()
ROOT = Path(__file__).resolve().parents[2]
PROGRESS = JOB / "progress.json"


def report(stage: str, **more) -> None:
    data = {"stage": stage, "at": time.time(), **more}
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(PROGRESS)


def main() -> None:
    job = json.loads((JOB / "job.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (JOB / "data.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    report("loading", total_steps=0, step=0)

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(1234)
    random.seed(1234)
    torch.set_num_threads(int(job.get("threads", 8)))
    base = ROOT / job["base_hf"]
    tok = AutoTokenizer.from_pretrained(base)
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.float32)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=int(job.get("rank", 16)), lora_alpha=int(job.get("alpha", 32)), lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))

    max_len = int(job.get("max_len", 384))
    examples = []
    for r in rows:
        msgs = ([{"role": "system", "content": r["system"]}] if r.get("system") else []) + \
               [{"role": "user", "content": r["question"]}]
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
        a_ids = tok(r["answer"] + "<|im_end|>", add_special_tokens=False)["input_ids"]
        ids = (p_ids + a_ids)[:max_len]
        labels = ([-100] * len(p_ids) + a_ids)[:max_len]  # learn the answer, not the question
        if any(x != -100 for x in labels):
            examples.append((ids, labels))
    if not examples:
        raise SystemExit("No usable examples")

    epochs = int(job.get("epochs", 3))
    batch = int(job.get("batch", 4))
    steps_per_epoch = math.ceil(len(examples) / batch)
    total = steps_per_epoch * epochs
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=float(job.get("lr", 2e-4)),
                            weight_decay=0.0)
    warm = max(1, total // 20)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / warm) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / max(1, total)))))
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    model.train()
    step, started, losses = 0, time.time(), []
    report("training", total_steps=total, step=0, examples=len(examples), epochs=epochs)
    for epoch in range(epochs):
        random.shuffle(examples)
        for i in range(0, len(examples), batch):
            chunk = examples[i:i + batch]
            width = max(len(x[0]) for x in chunk)
            ids = torch.tensor([x[0] + [pad] * (width - len(x[0])) for x in chunk])
            lab = torch.tensor([x[1] + [-100] * (width - len(x[1])) for x in chunk])
            att = torch.tensor([[1] * len(x[0]) + [0] * (width - len(x[0])) for x in chunk])
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            step += 1
            losses.append(float(loss))
            per = (time.time() - started) / step
            report("training", total_steps=total, step=step, epoch=epoch + 1, epochs=epochs,
                   loss=round(sum(losses[-10:]) / len(losses[-10:]), 4), first_loss=round(losses[0], 4),
                   seconds_left=round(per * (total - step)), examples=len(examples))
            if (JOB / "stop").exists():
                raise SystemExit("Stopped")

    report("merging", total_steps=total, step=total, loss=round(sum(losses[-10:]) / len(losses[-10:]), 4),
           first_loss=round(losses[0], 4))
    merged = model.merge_and_unload()
    merged_dir = JOB / "merged"
    merged.save_pretrained(merged_dir, safe_serialization=True)
    tok.save_pretrained(merged_dir)

    report("converting", total_steps=total, step=total)
    py = sys.executable
    f16 = JOB / "model-f16.gguf"
    subprocess.run([py, str(ROOT / "backend" / "scripts" / "to_gguf.py"), str(merged_dir), str(f16)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    out = ROOT / job["out"]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_suffix(".gguf.part")
    subprocess.run([str(ROOT / "runtime" / "llama.cpp" / "llama-quantize.exe"), str(f16), str(tmp_out), "Q4_K_M"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    tmp_out.replace(out)
    # the big in-between files are not kept
    f16.unlink(missing_ok=True)
    for f in merged_dir.glob("*"):
        f.unlink()
    merged_dir.rmdir()
    report("done", total_steps=total, step=total, loss=round(sum(losses[-10:]) / len(losses[-10:]), 4),
           first_loss=round(losses[0], 4), minutes=round((time.time() - started) / 60, 1), out=job["out"])


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        report("failed", error=str(e) or "Stopped")
        sys.exit(1)
    except Exception as e:  # noqa: BLE001
        detail = e.stderr.decode(errors="replace")[-600:] if isinstance(e, subprocess.CalledProcessError) and e.stderr else str(e)
        report("failed", error=f"{type(e).__name__}: {detail}"[:800], trace=traceback.format_exc()[-1500:])
        sys.exit(1)

"""Picture generation on the local machine: Stable Diffusion 1.5 with the
LCM-LoRA adapter, so 4 steps are enough instead of 25.

Runs on CPU here (slow); on a GPU server the same code is many times faster.
Text and labels inside generated pictures come out garbled, so diagrams
with labels should be made as charts or drawn, not generated.
"""

import asyncio
import io
import re
import threading
from pathlib import Path

from .config import BACKEND_DIR

MODEL_DIR = BACKEND_DIR.parent / "models" / "image"
BASE = MODEL_DIR / "sd15"
LCM = MODEL_DIR / "lcm-lora-sdv1-5"

_pipe = None
_lock = threading.Lock()

# Style added to every request: clear, school-friendly illustrations.
STYLE = "clear educational illustration, simple clean background, bright natural colours, high detail"
NEGATIVE = "text, letters, words, watermark, logo, blurry, distorted, extra limbs, nsfw, violence, gore"


def available() -> bool:
    try:
        import diffusers  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return False
    return (
        (BASE / "model_index.json").exists()
        and (BASE / "unet" / "diffusion_pytorch_model.fp16.safetensors").exists()
        and (BASE / "safety_checker" / "model.fp16.safetensors").exists()
        and any(LCM.glob("*.safetensors"))
    )


def _load():
    global _pipe
    if _pipe is None:
        import torch
        from diffusers import LCMScheduler, StableDiffusionPipeline

        torch.set_num_threads(max(1, (torch.get_num_threads() or 4)))
        # The half-size (fp16) files are stored; they are loaded as float32
        # because CPUs compute float32 far better. The safety checker stays
        # on: students can type anything.
        pipe = StableDiffusionPipeline.from_pretrained(str(BASE), variant="fp16", torch_dtype=torch.float32)
        pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
        pipe.load_lora_weights(str(LCM))
        pipe.fuse_lora()
        pipe.set_progress_bar_config(disable=True)
        _pipe = pipe
    return _pipe


class Refused(ValueError):
    """The request or the picture is not suitable for school."""


# Requests are refused before any drawing if they ask for these.
_BLOCKED = re.compile(
    # "blood" alone is allowed: blood cells and circulation are Biology topics.
    r"\b(nude|naked|nsfw|sexy|sexual|porn\w*|erotic|lingerie|undress\w*|gore|gory|bloody|bloodied|corpse|dead body|"
    r"behead\w*|suicide|self[- ]harm|weapon|gun|rifle|pistol|bomb|drugs?|cocaine|weed|marijuana)\b",
    re.I,
)


def check_prompt(prompt: str) -> None:
    if _BLOCKED.search(prompt):
        raise Refused("That picture can't be made here. Try describing something for learning.")


def _generate_sync(prompt: str, steps: int = 4, size: int = 512) -> bytes:
    check_prompt(prompt)
    with _lock:  # one picture at a time: it uses every CPU core
        pipe = _load()
        out = pipe(
            prompt=f"{prompt}, {STYLE}",
            negative_prompt=NEGATIVE,
            num_inference_steps=steps,
            guidance_scale=1.0,
            width=size,
            height=size,
        )
    if out.nsfw_content_detected and any(out.nsfw_content_detected):
        raise Refused("The picture was not suitable for school, so it was not kept. Try a different description.")
    img = out.images[0]
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def generate(prompt: str) -> bytes:
    return await asyncio.to_thread(_generate_sync, prompt)

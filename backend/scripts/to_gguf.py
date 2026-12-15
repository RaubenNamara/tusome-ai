"""Turns a Hugging Face model folder into a GGUF file llama-server can load (llama.cpp's own
converter, in runtime/llama.cpp-convert, same build as runtime/llama.cpp).

    python scripts/to_gguf.py <model folder> <out.gguf>

Qwen 2.5 uses a BPE tokenizer (tokenizer.json), so it is read directly: the converter would first try
the sentencepiece reader, which is not installed here and not needed.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONVERT = ROOT / "runtime" / "llama.cpp-convert"
sys.path[:0] = [str(CONVERT), str(CONVERT / "gguf-py")]

import convert_hf_to_gguf  # noqa: E402
from conversion import qwen  # noqa: E402

for name in dir(qwen):
    cls = getattr(qwen, name)
    if isinstance(cls, type) and "set_vocab" in vars(cls) and hasattr(cls, "_set_vocab_gpt2") and name.startswith("Qwen2"):
        cls.set_vocab = lambda self: self._set_vocab_gpt2()

if __name__ == "__main__":
    src, out = sys.argv[1], sys.argv[2]
    sys.argv = ["convert_hf_to_gguf.py", src, "--outfile", out, "--outtype", "f16"]
    convert_hf_to_gguf.main()

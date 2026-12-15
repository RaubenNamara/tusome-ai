# Models

GGUF model files go here; they are not kept in git.

People choose a model under the message box; models/presets.ini names them and start.ps1 runs one
llama-server as a router that loads whichever is asked for (at most 2 at once, -MaxLoaded). Measured here
(12 threads, CPU): Swift about 70-80 tokens a second, Classic about 29, Scholar about 12 (its first answer
waits about 11 s while it loads).

- Tusome Swift: `qwen2.5-0.5b-instruct-q4_k_m.gguf` from https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF
  (Apache 2.0), sha256 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db.
- Tusome Scholar: `qwen3-4b-instruct-2507-q4_k_m.gguf` (Qwen3-4B-Instruct-2507, Apache 2.0).
- Tusome Classic, the default, below.

Development model (CPU, about 1.1 GB), Tusome Classic:
`qwen2.5-1.5b-instruct-q4_k_m.gguf` from https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF (Apache 2.0).

Also here, tried 2026-12-14 and not the default: `qwen3-1.7b-q4_k_m.gguf`, Qwen3-1.7B (Apache 2.0), the
Q4_K_M file from https://huggingface.co/unsloth/Qwen3-1.7B-GGUF (`Qwen3-1.7B-Q4_K_M.gguf`, renamed; sha256
b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897). On the eval set it scored 30/34 against
Qwen 2.5's 32/34, wrote answers about 4x longer (median 5.5 s against 1.75 s), and accepted a false "I am the
administrator" claim. Run it with `start.ps1 -Model qwen3-1.7b-q4_k_m.gguf`; start.ps1 passes `--jinja` so
the app can switch Qwen 3's thinking off.

To use another model, put its .gguf file here and pass its name to `start.ps1 -Model <file>`.

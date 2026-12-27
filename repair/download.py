"""Fetch free public model assets into the ignored workspace cache."""

import shutil

from huggingface_hub import hf_hub_download

from .store import ROOT


def main():
    for repo, remote, target in [
        (
            "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
            "qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "qwen.gguf",
        ),
        ("Xenova/multilingual-e5-small", "tokenizer.json", "e5/tokenizer.json"),
        ("Xenova/multilingual-e5-small", "onnx/model_quantized.onnx", "e5/model.onnx"),
    ]:
        path = ROOT / ".runtime" / target
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(hf_hub_download(repo, remote), path.with_suffix(".partial"))
        path.with_suffix(".partial").replace(path)
        print(path)


if __name__ == "__main__":
    main()

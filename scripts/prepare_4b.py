"""Prepare a local GGUF or pin the imported Ollama tag. No server access or downloads."""

import argparse
import hashlib
import json
from pathlib import Path

GGUF_SHA256 = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
MANIFEST_SHA256 = "520875d606086860807c5c5e02110d1adde33e904ab0daa01d15fbf69418dd85"
TAG = "qwen3-4b-instruct-2507:q4_k_m"

# Adapt the GGUF's tool prompts to Ollama's native chat format. Instruct-2507
# uses a plain assistant prefix, without the hybrid model's thinking controls.
TEMPLATE = """{{- if or .System .Tools }}<|im_start|>system
{{ if .System }}{{ .System }}
{{ end }}{{ if .Tools }}
# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range .Messages }}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ .Content }}{{ if .ToolCalls }}<tool_call>
{{ range .ToolCalls }}{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
{{ end }}</tool_call>{{ end }}<|im_end|>
{{ else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- end }}<|im_start|>assistant
"""
PARAMETERS = """PARAMETER repeat_penalty 1
PARAMETER stop "<|im_start|>"
PARAMETER stop "<|im_end|>"
PARAMETER temperature 0.6
PARAMETER top_k 20
PARAMETER top_p 0.95
"""


def modelfile(path):
    path = path.resolve(strict=True)
    if not path.is_file() or any(c in str(path) for c in '"\r\n'):
        raise ValueError("Expected a single local GGUF path")
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != GGUF_SHA256:
            raise ValueError("Expected the pinned Qwen3-4B-Instruct-2507 Q4_K_M GGUF")
    return f'FROM "{path}"\nTEMPLATE """{TEMPLATE}"""\n{PARAMETERS}'


def pin(store):
    """Publish a path-independent study tag from Ollama's temporary import tag."""
    name, tag = TAG.split(":")
    folder = store / "manifests/registry.ollama.ai/library" / name
    doc = json.loads((folder / "import").read_text())
    # Ollama 0.12.3 stores the local blob path as optional source metadata.
    doc["layers"][0].pop("from", None)
    payload = json.dumps(doc, separators=(",", ":")).encode()
    if hashlib.sha256(payload).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Unexpected imported configuration, weights, template or parameters")
    for layer in [doc["config"], *doc["layers"]]:
        sha = layer["digest"].removeprefix("sha256:")
        path = store / "blobs" / ("sha256-" + sha)
        with path.open("rb") as file:
            if (
                path.stat().st_size != layer["size"]
                or hashlib.file_digest(file, "sha256").hexdigest() != sha
            ):
                raise ValueError(f"Unexpected bytes for {layer['mediaType']}")
    with (folder / tag).open("xb") as file:
        file.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--gguf", type=Path, help="Print a Modelfile for this GGUF")
    commands.add_argument(
        "--pin", type=Path, help="Verify an import and add the study tag in this model store"
    )
    args = parser.parse_args()
    try:
        if args.gguf:
            print(modelfile(args.gguf), end="")
        else:
            pin(args.pin)
            print(f"Verified {TAG} {MANIFEST_SHA256}")
    except (OSError, KeyError, TypeError, AttributeError, IndexError, ValueError) as error:
        parser.error(str(error))

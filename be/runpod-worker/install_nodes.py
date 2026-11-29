"""Build step of the worker image: every custom node from its Comfy Registry archive, each
checked against its sha256 before it is unpacked, and Frame-Interpolation's config pointing
at the network volume for its checkpoint (plans/milestones/M31/M31-decisions.md). Standard library
only.

The registry's own installer (`comfy-node-install`) pins only a version number. These
archives were reviewed (docs/runpod.md "What was checked"): WanVideoWrapper 1.4.8 and
VideoHelperSuite 1.7.9 on 2026-11-18, each byte-identical to its GitHub repository at the
release commit (`a7439db`, `3234937`); Frame-Interpolation and MMAudio for M31; KJNodes
1.5.0 for M37 (its `WanVideoNAG`). A new version is reviewed before its hash goes here."""

import hashlib
import io
import urllib.request
import zipfile

CUSTOM_NODES_DIR = "/comfyui/custom_nodes"
# Folder names as `comfy-node-install` made them before (the Dockerfile reads the
# requirements of the first two from there).
NODES = {
    "ComfyUI-WanVideoWrapper": (
        "https://cdn.comfy.org/kijai/ComfyUI-WanVideoWrapper/1.4.8/node.zip",
        "23d2d9b6f6e974ea35e330bacf39a336900b08aeab406fb23358f2b652e20c5a",
    ),
    "comfyui-videohelpersuite": (
        "https://cdn.comfy.org/kosinkadink/comfyui-videohelpersuite/1.7.9/node.zip",
        "ac63991d8b237afe5b2cd2b287a14b4a4d40ff203c0f2ee9d5fe61059f57cdf8",
    ),
    "comfyui-frame-interpolation": (
        "https://cdn.comfy.org/fannovel16/comfyui-frame-interpolation/1.0.11/node.zip",
        "179bb5ec8bc8d435aa4c14465ddd463bd4ff30c84ae286bddcdeead1c31bbe2d",
    ),
    "comfyui-mmaudio": (
        "https://cdn.comfy.org/kijai/comfyui-mmaudio/1.0.3/node.zip",
        "0133c372f6b3baf59000f7e754535811858d71ceeb38ca85df0114f16614a142",
    ),
    # M37: `WanVideoNAG` (negative guidance at cfg 1). 1.5.0 is the newest release the
    # registry lists as active (1.5.1-1.5.5 carry its automated flag); reviewed 2026-11-20.
    # Its requirements are not installed: opencv-python-headless would clash with the
    # wrapper's opencv-python, and the rest is imported only by nodes we never use.
    "comfyui-kjnodes": (
        "https://cdn.comfy.org/kijai/comfyui-kjnodes/1.5.0/node.zip",
        "a7a41da994ecd1fa4327a6a41f0df54c743132d2db21f620890ff6570982a39e",
    ),
}
# RIFE's checkpoint lives on the volume: <ckpts_path>/rife/rife49.pth (workflows.py).
FRAME_INTERPOLATION_CONFIG = (
    'ckpts_path: "/runpod-volume/models/frame_interpolation"\nops_backend: "cupy"\n'
)


def main() -> None:
    for folder, (url, sha256) in NODES.items():
        with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 (pinned https)
            data = response.read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != sha256:
            raise SystemExit(f"{url}: sha256 {digest}, expected {sha256}")
        zipfile.ZipFile(io.BytesIO(data)).extractall(f"{CUSTOM_NODES_DIR}/{folder}")
        print(f"{folder}: {len(data)} bytes, sha256 OK")
    config = f"{CUSTOM_NODES_DIR}/comfyui-frame-interpolation/config.yaml"
    with open(config, "w", encoding="utf-8") as file:
        file.write(FRAME_INTERPOLATION_CONFIG)


if __name__ == "__main__":
    main()

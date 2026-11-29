# The studio's RunPod video worker (M25, docs/runpod.md): ComfyUI with the custom nodes the
# workflows need, and our handler. No models in the image: they live on the endpoint's
# network volume (/runpod-volume). One image, three engines (M31: + `foley`).
#
# Base, checked 2026-11-17 (runpod-workers/worker-comfyui): `5.10.0-base` is the newest base
# tag on Docker Hub (release 5.11.0 has no base image). It holds ComfyUI 0.34.0, torch 2.11
# with CUDA 12.8, and the runpod SDK; its /start.sh starts ComfyUI on 127.0.0.1:8188 and then
# runs `python -u /handler.py`.
FROM runpod/worker-comfyui:5.10.0-base

# A C compiler and Python's headers for Triton (M30 benchmark round 1, 2026-11-18:
# `attention: sageattn` failed with "Failed to find C compiler. Please specify via CC
# environment variable"). Triton 3.6.0 (torch 2.11's) builds its CUDA launcher at run time
# with $CC (else gcc, else clang) against the interpreter's include dir: the base image's
# /opt/venv is made from Ubuntu 24.04's python3.12, so that is /usr/include/python3.12
# (python3.12-dev). torch.compile's inductor uses the same compiler. The build fails unless
# gcc compiles a module against those headers as Triton does (`runtime/build.py`).
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends build-essential python3.12-dev; \
    rm -rf /var/lib/apt/lists/*; \
    gcc --version; \
    INCLUDE="$(python -c 'import sysconfig; print(sysconfig.get_paths()["include"])')"; \
    printf '#include <Python.h>\nint check(void) { return Py_IsInitialized(); }\n' > /tmp/check.c; \
    gcc /tmp/check.c -O3 -shared -fPIC -o /tmp/check.so -I"$INCLUDE"; \
    rm /tmp/check.c /tmp/check.so
ENV CC=gcc

# Custom nodes, each from its reviewed Comfy Registry archive and checked against its sha256
# before it is unpacked (install_nodes.py; their requirements are installed by the next
# step): WanVideoWrapper 1.4.8 runs InfiniteTalk, VideoHelperSuite 1.7.9 saves the MP4s and
# reads the foley clip, M31's Frame-Interpolation 1.0.11 (RIFE) and MMAudio 1.0.3 (foley,
# plans/milestones/M31/M31-decisions.md). Not with comfy-node-install: it pins only the version, and the
# registry flags WanVideoWrapper 1.4.8 (an automated "path-traversal" policy flag; reviewed
# 2026-11-18, docs/runpod.md "What was checked"); and Frame-Interpolation's install.py would
# add cupy and opencv-contrib-python, which clashes with the opencv-python the others need
# (RIFE needs neither). Frame-Interpolation reads its checkpoint from the volume
# (config.yaml): the handler checks it is there, so the node never downloads one. Nothing
# uses either M31 node until a job asks for `finish` or runs on the `foley` endpoint.
# M37: KJNodes 1.5.0 for `WanVideoNAG`, used only by a job with `use_nag` (its requirements
# are left out, see install_nodes.py; the build fails if the node is not registered).
COPY install_nodes.py /tmp/install_nodes.py
RUN set -eux; \
    PY="$(command -v python)"; \
    "$PY" /tmp/install_nodes.py; \
    rm /tmp/install_nodes.py; \
    grep -q '"WanVideoNAG": {"class": WanVideoNAG' /comfyui/custom_nodes/comfyui-kjnodes/__init__.py; \
    grep -q '"WanVideoApplyNAG": WanVideoApplyNAG' /comfyui/custom_nodes/ComfyUI-WanVideoWrapper/nodes.py

# The nodes' requirements, installed with the Python that runs ComfyUI (first real job,
# 2026-11-17: comfy-node-install had not, `No module named 'cv2'`, both nodes IMPORT FAILED;
# gguf: the talking head's GGUF model), and the build fails when they still do not import,
# so a broken image never reaches a worker.
# ComfyUI's own requirements are resolved together with them, so nothing it needs is broken.
# transformers < 5: with transformers 5 the wrapper's wav2vec2 subclass gets no hidden states
# (second real job, 2026-11-17: multitalk/nodes.py `embeddings.hidden_states[1:]` on None).
# sageattention 1.0.6 (M30, plans/milestones/M30/M30-decisions.md): the newest on PyPI, pure Python with
# Triton kernels (torch brings Triton), no other requirements. Used only by a job whose
# `tuning.attention` is `sageattn`; ComfyUI itself uses it only with --use-sage-attention,
# which this image does not pass, so every other job runs as before.
# M31 (plans/milestones/M31/M31-decisions.md): MMAudio's requirements, pinned (each at least two weeks old,
# satisfying its own `>=`; librosa stays on 0.11, whose `filters.mel` keywords it calls);
# torchaudio, accelerate, and huggingface_hub are already here. Frame interpolation (RIFE)
# needs nothing new. M37: KJNodes imports tqdm and scipy at module level (both already
# here through ComfyUI); the check below proves it.
RUN set -eux; \
    PY="$(command -v python)"; \
    REQS="-r /comfyui/requirements.txt -r /comfyui/custom_nodes/ComfyUI-WanVideoWrapper/requirements.txt -r /comfyui/custom_nodes/comfyui-videohelpersuite/requirements.txt gguf transformers<5 sageattention==1.0.6 librosa==0.11.0 torchdiffeq==0.2.5 timm==1.0.30 omegaconf==2.3.0 open_clip_torch==3.3.0"; \
    if command -v uv >/dev/null 2>&1; then uv pip install --python "$PY" $REQS; else "$PY" -m pip install --no-cache-dir $REQS; fi; \
    "$PY" -c "import cv2, gguf, ftfy, tqdm, scipy, accelerate, diffusers, einops, transformers, triton, librosa, torchdiffeq, timm, omegaconf, open_clip, torchaudio, huggingface_hub; from sageattention import sageattn; print('custom node requirements OK, transformers', transformers.__version__, 'triton', triton.__version__, 'librosa', librosa.__version__)"

# Less ComfyUI logging (the base defaults to DEBUG).
ENV COMFY_LOG_LEVEL=INFO

# Models from the network volume, and our handler in place of the base image's.
COPY extra_model_paths.yaml /comfyui/extra_model_paths.yaml
COPY handler.py workflows.py /

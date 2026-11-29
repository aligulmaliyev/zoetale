"""M33 Q6: the worker's Wan workflow is exactly the one before M33 without a last frame (and,
M35a, without its tuning), and ends on the given frame with one (`runpod-worker/workflows.py`,
loaded from its file: the worker is not part of the app)."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = Path(__file__).parent / "data" / "wan_i2v_workflow.json"
# M37: the talking head's workflow as the worker built it before M37.
TALK_GOLDEN = Path(__file__).parent / "data" / "talking_head_workflow.json"
TALK_INPUT: dict[str, Any] = {
    "image_url": "https://example.invalid/first.png",
    "prompt": "The man on the bench looks at the camera.",
    "width": 832,
    "height": 480,
    "output_put_url": "https://example.invalid/clip.mp4",
    "output_content_type": "video/mp4",
    "audio_url": "https://example.invalid/a.wav",
}
WAN_INPUT: dict[str, Any] = {
    "image_url": "https://example.invalid/first.png",
    "prompt": "The lava flows.",
    "width": 1280,
    "height": 720,
    "output_put_url": "https://example.invalid/clip.mp4",
    "output_content_type": "video/mp4",
    "negative_prompt": "text, watermark",
    "num_frames": 81,
    "fps": 16,
}


@pytest.fixture(scope="module")
def workflows() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "worker_workflows", ROOT / "runpod-worker" / "workflows.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wan(workflows: ModuleType, job_input: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    job = workflows.check_input("wan_i2v", job_input)
    workflow: dict[str, Any] = workflows.wan_workflow(
        job, image_name="studio-t-first-frame.png", prefix="studio/t/clip", seed=7, **kwargs
    )
    return workflow


def test_without_a_last_frame_the_wan_workflow_is_unchanged(workflows: ModuleType) -> None:
    built = json.dumps(_wan(workflows, WAN_INPUT), indent=2, sort_keys=True) + "\n"
    assert built == GOLDEN.read_text()


def test_a_last_frame_ends_the_clip_on_it(workflows: ModuleType) -> None:
    job_input = {**WAN_INPUT, "last_image_url": "https://example.invalid/last.png"}
    assert workflows.check_input("wan_i2v", job_input).last_image_url == job_input["last_image_url"]
    workflow = _wan(workflows, job_input, last_image_name="studio-t-last-frame.png")
    golden = json.loads(GOLDEN.read_text())

    assert workflow["12"]["class_type"] == "WanFirstLastFrameToVideo"
    assert workflow["12"]["inputs"] == {**golden["12"]["inputs"], "end_image": ["17", 0]}
    assert workflow["17"] == {
        "class_type": "LoadImage",
        "inputs": {"image": "studio-t-last-frame.png"},
    }
    assert {key: node for key, node in workflow.items() if key not in {"12", "17"}} == {
        key: node for key, node in golden.items() if key != "12"
    }


def test_a_last_frame_is_refused_for_lip_sync(workflows: ModuleType) -> None:
    with pytest.raises(workflows.WorkflowError):
        workflows.check_input(
            "talking_head",
            {
                **WAN_INPUT,
                "audio_url": "https://example.invalid/a.wav",
                "last_image_url": "https://example.invalid/last.png",
            },
        )


def test_a_weaker_high_noise_lora_changes_only_its_strength(workflows: ModuleType) -> None:
    """M35a: `high_noise_lora_strength` sets node 3; everything else is the template."""
    workflow = _wan(workflows, {**WAN_INPUT, "tuning": {"high_noise_lora_strength": 0.7}})
    golden = json.loads(GOLDEN.read_text())

    assert workflow["3"]["inputs"] == {**golden["3"]["inputs"], "strength_model": 0.7}
    assert {key: node for key, node in workflow.items() if key != "3"} == {
        key: node for key, node in golden.items() if key != "3"
    }


def test_base_steps_run_the_high_noise_expert_without_the_lora_first(
    workflows: ModuleType,
) -> None:
    """M35a: three passes over 6 steps sharing one schedule: base (cfg 3.5), then the two
    Lightning passes; the noise is added once and removed by the last pass."""
    workflow = _wan(workflows, {**WAN_INPUT, "tuning": {"base_steps": 2}})

    def pass_of(node: str) -> tuple[Any, ...]:
        inputs = workflow[node]["inputs"]
        return (
            inputs["model"],
            inputs["latent_image"],
            inputs["steps"],
            inputs["start_at_step"],
            inputs["end_at_step"],
            inputs["cfg"],
            inputs["add_noise"],
            inputs["return_with_leftover_noise"],
        )

    assert workflow["18"] == {
        "class_type": "ModelSamplingSD3",
        "inputs": {"model": ["1", 0], "shift": 5.0},
    }
    assert pass_of("19") == (["18", 0], ["12", 2], 6, 0, 2, 3.5, "enable", "enable")
    assert pass_of("13") == (["5", 0], ["19", 0], 6, 2, 4, 1.0, "disable", "enable")
    assert pass_of("14") == (["6", 0], ["13", 0], 6, 4, 6, 1.0, "disable", "disable")
    assert workflow["15"]["inputs"]["samples"] == ["14", 0]


@pytest.mark.parametrize(
    "tuning",
    [
        {"high_noise_lora_strength": 1.5},
        {"high_noise_lora_strength": 0.1},
        {"high_noise_lora_strength": True},
        {"base_steps": 1},
        {"steps": 6},
    ],
)
def test_wan_tuning_outside_its_choices_is_refused(
    workflows: ModuleType, tuning: dict[str, Any]
) -> None:
    with pytest.raises(workflows.WorkflowError):
        workflows.check_input("wan_i2v", {**WAN_INPUT, "tuning": tuning})


def test_a_lip_sync_clip_avoids_stray_hands(workflows: ModuleType) -> None:
    """M36-0: a job input as the app sent it before (no negative prompt of its own) is still
    accepted, and the talking head's negative prompt keeps its words and adds the hands."""
    job = workflows.check_input(
        "talking_head",
        {
            "image_url": "https://example.invalid/first.png",
            "prompt": "The man on the bench looks at the camera.",
            "width": 832,
            "height": 480,
            "output_put_url": "https://example.invalid/clip.mp4",
            "output_content_type": "video/mp4",
            "audio_url": "https://example.invalid/a.wav",
        },
    )
    workflow: dict[str, Any] = workflows.talking_head_workflow(
        job,
        image_name="studio-t-first-frame.png",
        audio_names=["studio-t-voice.wav"],
        frames=125,
        prefix="studio/t/clip",
        seed=7,
    )
    negative = workflow["6"]["inputs"]["negative_prompt"]
    assert negative.startswith("text, captions, subtitles, speech bubbles, watermark, logo, ")
    for words in ("extra hands", "hand entering frame", "gesturing hands", "extra person"):
        assert words in negative


def _talk(workflows: ModuleType, job_input: dict[str, Any]) -> dict[str, Any]:
    job = workflows.check_input("talking_head", job_input)
    workflow: dict[str, Any] = workflows.talking_head_workflow(
        job,
        image_name="studio-t-first-frame.png",
        audio_names=["studio-t-voice.wav"],
        frames=125,
        prefix="studio/t/clip",
        seed=7,
    )
    return workflow


def test_without_use_nag_both_workflows_are_unchanged(workflows: ModuleType) -> None:
    """M37: an input without `use_nag` (an older backend), or with it off, builds exactly
    the workflows from before M37, whatever other NAG keys it carries."""
    for extra in ({}, {"use_nag": False}, {"use_nag": False, "nag_scale": 5}):
        built = json.dumps(_wan(workflows, {**WAN_INPUT, **extra}), indent=2, sort_keys=True)
        assert built + "\n" == GOLDEN.read_text()
        talk = json.dumps(_talk(workflows, {**TALK_INPUT, **extra}), indent=2, sort_keys=True)
        assert talk + "\n" == TALK_GOLDEN.read_text()


def test_nag_guides_every_wan_sampler(workflows: ModuleType) -> None:
    workflow = _wan(
        workflows,
        {**WAN_INPUT, "use_nag": True, "nag_prompt": "extra person", "tuning": {"base_steps": 2}},
    )
    assert workflow["20"] == {
        "class_type": "CLIPTextEncode",
        "inputs": {"text": "extra person", "clip": ["7", 0]},
    }
    for model, node in (("5", "21"), ("6", "22"), ("18", "23")):
        assert workflow[node] == {
            "class_type": "WanVideoNAG",
            "inputs": {
                "model": [model, 0],
                "conditioning": ["20", 0],
                "nag_scale": 11.0,
                "nag_alpha": 0.25,
                "nag_tau": 2.5,
            },
        }
    samplers = [node for node in workflow.values() if node["class_type"] == "KSamplerAdvanced"]
    assert sorted(node["inputs"]["model"][0] for node in samplers) == ["21", "22", "23"]


def test_nag_on_the_talking_head_uses_its_negative_embeds(workflows: ModuleType) -> None:
    workflow = _talk(workflows, {**TALK_INPUT, "use_nag": True, "nag_scale": 8})
    assert workflow["6"]["inputs"]["negative_prompt"] == workflows.TALK_NEGATIVE_PROMPT
    assert workflow["60"]["class_type"] == "WanVideoApplyNAG"
    assert workflow["60"]["inputs"]["nag_text_embeds"] == ["6", 1]
    assert workflow["60"]["inputs"]["nag_scale"] == 8.0
    assert workflow["15"]["inputs"]["text_embeds"] == ["60", 0]


@pytest.mark.parametrize(
    "extra",
    [
        {"use_nag": "yes"},
        {"use_nag": True, "nag_scale": 101},
        {"use_nag": True, "nag_alpha": -0.1},
        {"use_nag": True, "nag_prompt": "x" * 501},
        {"seed": -1},
        {"seed": 2**32},
    ],
)
def test_bad_nag_or_seed_inputs_are_refused(workflows: ModuleType, extra: dict[str, Any]) -> None:
    with pytest.raises(workflows.WorkflowError):
        workflows.check_input("wan_i2v", {**WAN_INPUT, **extra})


def test_a_sent_seed_is_used_and_reported(workflows: ModuleType) -> None:
    job = workflows.check_input("wan_i2v", {**WAN_INPUT, "seed": 1234})
    workflow, _, _ = workflows.build_workflow(
        "wan_i2v", job, image_name="first.png", output_prefix="studio/t/clip"
    )
    assert workflows.workflow_seed(workflow) == 1234

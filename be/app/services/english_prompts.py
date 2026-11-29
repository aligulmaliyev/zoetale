"""M34b: written image prompts are English.

A script (narration, episode, or the image prompts of the user's own words), its recurring
subjects' descriptions, and a scene rewrite's image prompt are checked with the pure
`non_english_words`. On a hit the text provider translates the flagged texts once
(`english_image_texts`: every non-English word into English, the rest word for word). It
never fails the job: a failed or still non-English answer keeps what was written, logged.
"""

import logging
from collections.abc import Sequence

from app.errors import ProviderError
from app.providers.base import (
    MAX_SUBJECT_DESCRIPTION_LENGTH,
    GeneratedEpisodeScript,
    GeneratedScript,
    RewrittenScene,
    TextProvider,
)
from app.services.prompt_language import flagged_indexes, non_english_words

logger = logging.getLogger(__name__)


async def english_texts(
    texts: Sequence[str], *, names: Sequence[str], text_provider: TextProvider
) -> list[str]:
    """`texts` with every flagged one translated once into English; unchanged when none
    is flagged, when the call fails, or when its answer has the wrong count."""
    flagged = flagged_indexes(texts, names=names)
    result = list(texts)
    if not flagged:
        return result
    words = sorted(
        {word for index in flagged for word in non_english_words(texts[index], names=names)}
    )
    logger.info("Image prompts with non-English words, asking for English once: %s", words)
    try:
        fixed = await text_provider.english_image_texts(
            texts=[texts[index] for index in flagged], names=list(names)
        )
    except ProviderError as error:
        logger.warning("English image prompts failed; the prompts are kept: %s", error)
        return result
    if len(fixed) != len(flagged):
        logger.warning("English image prompts came back with another count; kept as written.")
        return result
    for index, text in zip(flagged, fixed, strict=True):
        if text.strip():
            result[index] = text.strip()
    left = sorted({word for text in result for word in non_english_words(text, names=names)})
    if left:
        logger.warning("Image prompts still hold non-English words after one retry: %s", left)
    return result


async def english_script(
    script: GeneratedScript | GeneratedEpisodeScript,
    *,
    names: Sequence[str],
    text_provider: TextProvider,
) -> GeneratedScript | GeneratedEpisodeScript:
    """The script with English image prompts and (narration) recurring subject
    descriptions; names of the cast and the subjects may keep their own letters."""
    if isinstance(script, GeneratedEpisodeScript):
        prompts = await english_texts(
            [scene.image_prompt for scene in script.scenes],
            names=names,
            text_provider=text_provider,
        )
        return script.model_copy(
            update={
                "scenes": [
                    scene.model_copy(update={"image_prompt": prompt})
                    for scene, prompt in zip(script.scenes, prompts, strict=True)
                ]
            }
        )
    subjects = script.recurring_subjects
    allowed = [*names, *(subject.name for subject in subjects)]
    texts = [scene.image_prompt for scene in script.scenes] + [
        subject.description for subject in subjects
    ]
    fixed = await english_texts(texts, names=allowed, text_provider=text_provider)
    count = len(script.scenes)
    return script.model_copy(
        update={
            "scenes": [
                scene.model_copy(update={"image_prompt": prompt})
                for scene, prompt in zip(script.scenes, fixed[:count], strict=True)
            ],
            "recurring_subjects": [
                subject.model_copy(update={"description": description})
                if len(description) <= MAX_SUBJECT_DESCRIPTION_LENGTH
                else subject
                for subject, description in zip(subjects, fixed[count:], strict=True)
            ],
        }
    )


async def english_rewrite(
    rewrite: RewrittenScene, *, names: Sequence[str], text_provider: TextProvider
) -> RewrittenScene:
    """A scene rewrite with an English image prompt."""
    (prompt,) = await english_texts(
        [rewrite.image_prompt], names=names, text_provider=text_provider
    )
    return rewrite.model_copy(update={"image_prompt": prompt})

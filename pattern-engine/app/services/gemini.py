from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import get_settings


logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class GeminiServiceError(RuntimeError):
    """Raised when the Gemini service cannot return a usable response."""


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    settings = get_settings()
    if not settings.gemini_configured:
        raise GeminiServiceError("GEMINI_API_KEY is not configured")
    assert settings.gemini_api_key is not None
    return genai.Client(
        api_key=settings.gemini_api_key.get_secret_value(),
        http_options=types.HttpOptions(timeout=60_000),
    )


def generate_structured(
    *, model: str, prompt: str, response_model: type[T], temperature: float = 0.1,
    system_instruction: str | None = None,
) -> T:
    """Call Gemini with JSON MIME and a Pydantic response schema, then validate."""
    try:
        response = get_gemini_client().models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=temperature,
                response_mime_type="application/json",
                response_schema=response_model,
                system_instruction=system_instruction,
            ),
        )
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, response_model):
            return parsed
        if isinstance(parsed, BaseModel):
            return response_model.model_validate(parsed.model_dump())
        response_text = getattr(response, "text", None)
        if not response_text:
            raise GeminiServiceError("Gemini returned an empty response")
        return response_model.model_validate(json.loads(response_text))
    except GeminiServiceError:
        raise
    except (ValidationError, json.JSONDecodeError) as exc:
        logger.warning("Gemini response failed schema validation: %s", exc)
        raise GeminiServiceError("Gemini returned a response with an invalid schema") from exc
    except Exception as exc:  # SDK transport, quota, and upstream errors
        logger.exception("Gemini content generation failed")
        raise GeminiServiceError("Gemini content generation failed") from exc


def embed_text(text: str, *, task_type: str) -> list[float]:
    settings = get_settings()
    is_embedding_2 = settings.gemini_embedding_model.startswith("gemini-embedding-2")
    if is_embedding_2:
        if task_type == "RETRIEVAL_QUERY":
            text = f"task: search result | query: {text}"
        else:
            text = f"title: structural fingerprint | text: {text}"
        config = types.EmbedContentConfig(
            output_dimensionality=settings.embedding_dimensions
        )
    else:
        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=settings.embedding_dimensions,
        )
    try:
        response = get_gemini_client().models.embed_content(
            model=settings.gemini_embedding_model,
            contents=text,
            config=config,
        )
        if not response.embeddings or not response.embeddings[0].values:
            raise GeminiServiceError("Gemini returned an empty embedding")
        values = [float(value) for value in response.embeddings[0].values]
        if len(values) != settings.embedding_dimensions:
            raise GeminiServiceError(
                "Embedding dimension mismatch: expected "
                f"{settings.embedding_dimensions}, received {len(values)}"
            )
        if not is_embedding_2 and settings.embedding_dimensions != 3072:
            norm = sum(value * value for value in values) ** 0.5
            if norm > 0:
                values = [value / norm for value in values]
        return values
    except GeminiServiceError:
        raise
    except Exception as exc:
        logger.exception("Gemini embedding request failed")
        raise GeminiServiceError("Gemini embedding request failed") from exc

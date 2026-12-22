"""Immutable prompt registry with SHA-256 content hashes, diffs, and rollback.

Rules:
- Prompts referenced by any experiment cannot be mutated in place (immutability).
- Every prompt version carries a SHA-256 content hash for experiment auditability.
- Activating / rolling back switches `is_active` within a single `prompt_type`.
"""

from __future__ import annotations

import difflib

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import Conversation, Experiment, PromptVersion
from app.db.repositories import compute_content_hash


class PromptImmutabilityError(ValueError):
    """Raised when attempting to modify a prompt locked by historical experiments."""


def is_prompt_locked(db: Session, prompt_id: str) -> bool:
    """Return True if prompt is referenced by any experiment or conversation."""
    exp_cnt = db.execute(
        select(func.count(Experiment.id)).where(Experiment.prompt_version_id == prompt_id)
    ).scalar_one()
    if exp_cnt > 0:
        return True
    conv_cnt = db.execute(
        select(func.count(Conversation.id)).where(Conversation.prompt_version_id == prompt_id)
    ).scalar_one()
    return conv_cnt > 0


def create_prompt_version(
    db: Session,
    *,
    prompt_id: str,
    name: str,
    content: str,
    prompt_type: str = "collections",
    change_description: str = "",
    parent_version_id: str | None = None,
    activate: bool = False,
) -> PromptVersion:
    if db.get(PromptVersion, prompt_id) is not None:
        raise ValueError(f"Prompt version '{prompt_id}' already exists.")
    if not content.strip():
        raise ValueError("Prompt content cannot be empty.")

    content_hash = compute_content_hash(content)
    dup = db.execute(
        select(PromptVersion).where(
            PromptVersion.prompt_type == prompt_type,
            PromptVersion.content_hash == content_hash,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ValueError(
            f"Identical prompt content already exists under version '{dup.id}' "
            f"(hash={content_hash[:12]})."
        )

    if activate:
        db.execute(
            update(PromptVersion)
            .where(PromptVersion.prompt_type == prompt_type)
            .values(is_active=False)
        )

    prompt = PromptVersion(
        id=prompt_id,
        name=name,
        prompt_type=prompt_type,
        content=content,
        content_hash=content_hash,
        change_description=change_description,
        parent_version_id=parent_version_id,
        is_active=activate,
    )
    db.add(prompt)
    db.commit()
    db.refresh(prompt)
    return prompt


def update_prompt_version(
    db: Session,
    *,
    prompt_id: str,
    content: str | None = None,
    name: str | None = None,
    change_description: str | None = None,
) -> PromptVersion:
    """Update a draft prompt only if it is NOT referenced by experiments/conversations."""
    prompt = db.get(PromptVersion, prompt_id)
    if prompt is None:
        raise ValueError(f"Prompt version '{prompt_id}' not found.")
    if is_prompt_locked(db, prompt_id):
        raise PromptImmutabilityError(
            f"Prompt version '{prompt_id}' is immutable because it is referenced by "
            "existing experiments or conversations. Create a new prompt version instead."
        )
    if content is not None:
        if not content.strip():
            raise ValueError("Prompt content cannot be empty.")
        new_hash = compute_content_hash(content)
        dup = db.execute(
            select(PromptVersion).where(
                PromptVersion.prompt_type == prompt.prompt_type,
                PromptVersion.content_hash == new_hash,
                PromptVersion.id != prompt_id,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ValueError(f"Content matches existing prompt '{dup.id}'.")
        prompt.content = content
        prompt.content_hash = new_hash
    if name is not None:
        prompt.name = name
    if change_description is not None:
        prompt.change_description = change_description
    db.commit()
    db.refresh(prompt)
    return prompt


def activate_prompt_version(db: Session, prompt_id: str) -> PromptVersion:
    """Activate (or roll back to) an existing prompt version within its prompt_type."""
    prompt = db.get(PromptVersion, prompt_id)
    if prompt is None:
        raise ValueError(f"Prompt version '{prompt_id}' not found.")
    db.execute(
        update(PromptVersion)
        .where(PromptVersion.prompt_type == prompt.prompt_type)
        .values(is_active=False)
    )
    prompt.is_active = True
    db.commit()
    db.refresh(prompt)
    return prompt


def diff_prompt_versions(db: Session, base_id: str, target_id: str) -> dict:
    """Return unified diff and metadata comparing two prompt versions."""
    base = db.get(PromptVersion, base_id)
    target = db.get(PromptVersion, target_id)
    if base is None:
        raise ValueError(f"Base prompt '{base_id}' not found.")
    if target is None:
        raise ValueError(f"Target prompt '{target_id}' not found.")

    diff_lines = list(
        difflib.unified_diff(
            base.content.splitlines(keepends=False),
            target.content.splitlines(keepends=False),
            fromfile=f"{base.id} ({base.content_hash[:8]})",
            tofile=f"{target.id} ({target.content_hash[:8]})",
            lineterm="",
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return {
        "base_id": base.id,
        "base_hash": base.content_hash,
        "target_id": target.id,
        "target_hash": target.content_hash,
        "identical": base.content_hash == target.content_hash,
        "lines_added": added,
        "lines_removed": removed,
        "unified_diff": "\n".join(diff_lines),
    }

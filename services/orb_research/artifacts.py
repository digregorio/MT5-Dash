"""Escrita de artefatos ORB sem sobrescrever hash diferente (plano G1-G3, T4).

``write_artifact`` e idempotente para o mesmo conteudo (mesmo SHA-256 =>
retorna o path sem tocar no arquivo) e recusa conteudo diferente para um
path ja existente com ``ResearchError('artifact_conflict')`` -- nunca
sobrescreve.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from services.research.contracts import ResearchError

__all__ = ["write_artifact"]


def write_artifact(path: str | Path, content: bytes) -> Path:
    """Escreve ``content`` em ``path`` (criando pais) ou valida idempotencia.

    Se ``path`` ja existe: mesmo hash SHA-256 => retorna ``Path(path)``
    inalterado; hash diferente => ``ResearchError('artifact_conflict')`` e o
    arquivo existente permanece intacto. Conteudo nao-bytes =>
    ``TypeError`` (nunca ``artifact_conflict``); alvo diretorio =>
    ``ResearchError('artifact_conflict')`` tratado, sem tocar no diretorio.
    """
    if not isinstance(content, (bytes, bytearray, memoryview)):
        raise TypeError(f"content must be bytes, got {type(content).__name__}")
    data = bytes(content)
    target = Path(path)
    if target.is_dir():
        raise ResearchError(
            "artifact_conflict", f"refusing to write artifact over directory: {target}"
        )
    digest = hashlib.sha256(data).hexdigest()
    if target.exists():
        existing = hashlib.sha256(target.read_bytes()).hexdigest()
        if existing == digest:
            return target
        raise ResearchError(
            "artifact_conflict",
            f"refusing to overwrite {target}: existing sha256 {existing} != new {digest}",
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target

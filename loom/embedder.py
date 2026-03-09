"""Embed anything into the universal space."""

import numpy as np
from sentence_transformers import SentenceTransformer
from typing import Union


class Embedder:
    """Wraps a sentence-transformer model. Turns any text into a vector."""

    def __init__(self, model_name: str = "all-mpnet-base-v2", device: str = "cuda"):
        self.model = SentenceTransformer(model_name, device=device)
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, texts: Union[str, list[str]], batch_size: int = 256) -> np.ndarray:
        """Embed one or many texts. Returns (N, dim) array."""
        if isinstance(texts, str):
            texts = [texts]
        embeddings = self.model.encode(
            texts,
            batch_size=batch_size,
            show_progress_bar=len(texts) > 1000,
            normalize_embeddings=True,  # unit vectors — cosine sim = dot product
        )
        return np.array(embeddings)

    def similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """Cosine similarity between two embeddings."""
        return float(np.dot(a, b))

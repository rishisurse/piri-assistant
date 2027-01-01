import json
from pathlib import Path

import numpy as np
from pypdf import PdfReader

from core.llm import chat_text, embed_texts
from core.paths import APP_DIR as ROOT

INDEX_FILE = ROOT / "docs_index.json"


def _chunk_text(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    text = " ".join(text.split())
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + size])
        start += size - overlap
    return [c for c in chunks if c.strip()]


def _load_index() -> dict:
    if INDEX_FILE.exists():
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    return {}


def _save_index(store: dict) -> None:
    INDEX_FILE.write_text(json.dumps(store), encoding="utf-8")


def index_documents(config: dict) -> int:
    docs_dir = ROOT / config["paths"]["docs"]
    embed_model = config["models"]["embed_model"]
    store = _load_index()

    ids, docs, metas = [], [], []
    for file_path in docs_dir.rglob("*"):
        if not file_path.is_file():
            continue
        rel = str(file_path.relative_to(docs_dir))
        ext = file_path.suffix.lower()

        if ext in (".txt", ".md", ".py", ".csv"):
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            for idx, chunk in enumerate(_chunk_text(content), start=1):
                ids.append(f"{rel}::chunk_{idx}")
                docs.append(chunk)
                metas.append({"source": rel, "location": f"chunk {idx}"})

        elif ext == ".pdf":
            reader = PdfReader(str(file_path))
            for page_num, page in enumerate(reader.pages, start=1):
                page_text = page.extract_text() or ""
                for idx, chunk in enumerate(_chunk_text(page_text), start=1):
                    ids.append(f"{rel}::p{page_num}_c{idx}")
                    docs.append(chunk)
                    metas.append({"source": rel, "location": f"page {page_num}"})

    if not docs:
        return 0

    batch_size = 32
    for i in range(0, len(docs), batch_size):
        batch_docs = docs[i : i + batch_size]
        vectors = embed_texts(embed_model, batch_docs)
        for doc_id, text, meta, vec in zip(ids[i : i + batch_size], batch_docs, metas[i : i + batch_size], vectors):
            store[doc_id] = {"document": text, "metadata": meta, "embedding": vec}

    _save_index(store)
    return len(docs)


def ask_research(config: dict, question: str, k: int = 5) -> str:
    store = _load_index()
    if not store:
        if index_documents(config) == 0:
            return "No documents available in ./docs to search."
        store = _load_index()

    items = list(store.values())
    mat = np.array([item["embedding"] for item in items], dtype=np.float32)
    q_vec = np.array(embed_texts(config["models"]["embed_model"], [question])[0], dtype=np.float32)

    norms = np.linalg.norm(mat, axis=1) * (np.linalg.norm(q_vec) + 1e-10)
    scores = (mat @ q_vec) / (norms + 1e-10)
    top_indices = np.argsort(scores)[::-1][: min(k, len(items))]

    passages = []
    for idx in top_indices:
        item = items[int(idx)]
        meta = item["metadata"]
        cite = f"{meta['source']}, {meta['location']}"
        passages.append(f"[{cite}]\n{item['document']}")

    context = "\n\n---\n\n".join(passages)
    prompt = (
        f"Context passages:\n{context}\n\n"
        f"Question: {question}\n\n"
        "Answer using ONLY the context above. Cite your sources inline like [filename, page X]. "
        "If the answer is not in the context, say you could not find it in the local documents."
    )
    return chat_text(
        model=config["models"]["chat_model"],
        system="You are a rigorous local research assistant. Always include accurate citations.",
        prompt=prompt,
        stream=False,
    )
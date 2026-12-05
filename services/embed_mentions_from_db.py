# scripts/embed_mentions_from_db.py

from sqlalchemy import text as sql_text
from services.db_setup import engine
from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS
from langchain_text_splitters import RecursiveCharacterTextSplitter
from services.llm import get_embeddings

def build_vectorstore_from_db(company):
    with engine.connect() as conn:
        result = conn.execute(
            sql_text("""
                SELECT type, sentiment, keywords, text, translated
                FROM mentions
                WHERE company = :company
            """),
            {"company": company}
        ).fetchall()

    docs = []
    for row in result:
        page_content = row._mapping["translated"] or row._mapping["text"]
        if not page_content:
            continue

        docs.append(Document(
            page_content=page_content,
            metadata={
                "type": row._mapping["type"],
                "sentiment": row._mapping["sentiment"],
                "keywords": row._mapping["keywords"],
                "company": company
            }
        ))

    if not docs:
        print(f"⚠️ No documents found for {company}. Skipping vectorstore creation.")
        return

    # Local embedding models have short context windows (nomic-embed-text: 2048 tokens) and
    # some Reddit posts are far longer, so split long mentions; each chunk keeps the metadata.
    splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)
    chunks = splitter.split_documents(docs)

    embeddings = get_embeddings()
    vectorstore = FAISS.from_documents(chunks, embeddings)
    vectorstore.save_local(f"vectorstores/{company.lower()}_mentions")

    print(f"✅ Saved vector store for {company} ({len(docs)} documents, {len(chunks)} chunks)")

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("❌ Please provide a company name as an argument.")
    else:
        build_vectorstore_from_db(sys.argv[1])

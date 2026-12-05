# services/rag/retriever.py

from langchain_community.vectorstores import FAISS
from services.llm import get_embeddings

def get_company_retriever(company: str):
    path = f"vectorstores/{company.lower()}_mentions"
    embeddings = get_embeddings()
    vectorstore = FAISS.load_local(path, embeddings, allow_dangerous_deserialization=True)
    
    # Broad questions ("What are the main complaints?") need evidence from many posts; with
    # k=5 the hits were mostly generic complaint threads about other companies. k=12 surfaced
    # the real recurring points in testing; MMR diversification made answers worse.
    return vectorstore.as_retriever(search_kwargs={"k": 12})
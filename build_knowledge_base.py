import os

from dotenv import load_dotenv

load_dotenv(override=True)

# Free-tier Gemini via its OpenAI-compatible endpoint.
# Get a key (no credit card) at https://aistudio.google.com/apikey
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# 1. Load the document
from langchain_community.document_loaders import PyPDFLoader

loader = PyPDFLoader("vpn_user_guide.pdf")
documents = loader.load()

# 2. Split the document into chunks
from langchain_text_splitters import RecursiveCharacterTextSplitter

splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
chunks = splitter.split_documents(documents)

# 3. Create embeddings and build the FAISS vector store
from langchain_community.vectorstores import FAISS
from langchain_openai import OpenAIEmbeddings

embeddings = OpenAIEmbeddings(
    model="gemini-embedding-2",
    base_url=GEMINI_BASE_URL,
    api_key=GEMINI_API_KEY,
    check_embedding_ctx_length=False,
    model_kwargs={"encoding_format": "float"},
)
vectorstore = FAISS.from_documents(chunks, embeddings)

# 4. Save the vector store to disk
vectorstore.save_local("faiss_index")
print(f"Knowledge base created from {len(documents)} pages, {len(chunks)} chunks.")
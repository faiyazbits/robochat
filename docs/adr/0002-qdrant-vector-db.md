# Qdrant as the vector database

RAG over the product docs needs a vector store that runs locally in Docker with
no managed-service dependency. We chose **Qdrant** (`qdrant/qdrant`): it self-hosts
cleanly, ships a built-in dashboard, and speaks both HTTP and gRPC. Collections
store **1024-dim** vectors to match the `bge-m3` embedding model. We picked it
over pgvector (didn't want to overload the relational store with ANN workloads)
and over a managed cloud vector DB (the whole system must run locally end-to-end).

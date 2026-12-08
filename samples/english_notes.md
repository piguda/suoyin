# Notes on local semantic search

A short design log comparing retrieval strategies for the offline file search tool.

## Why not plain substring search

Substring matching misses paraphrases: a user remembers "the script that fixes the QR code"
but the file says "generate share card". Character n-gram hashing bridges part of that gap
and costs nothing at index time, which makes it a reasonable baseline before shipping an
embedding model.

## Embedding model options

| model | dim | notes |
| --- | --- | --- |
| Qwen3-Embedding-0.6B | 1024 | runs on a 4 GB laptop GPU with fp16, good Chinese support |
| bge-m3 | 1024 | strong multilingual, heavier |
| all-MiniLM-L6-v2 | 384 | tiny and fast, weaker on Chinese |

Index time for 100k chunks on CPU is roughly 3-6 minutes with the 0.6B model; query time
is under 50 ms once vectors are cached in memory.

## Storage

SQLite plus a vector extension is enough for a single-user desktop app. Brute-force cosine
over 100k float32 vectors of 1024 dims is ~400 MB and takes about 30 ms with numpy, so an
ANN index is a later optimization, not a requirement.

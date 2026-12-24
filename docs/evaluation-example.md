# GoClip · retrieval ablation

offline, fixture similarity scores · 6 questions

|variant|recall5|precision5|mrr|ndcg10|empty_correct|rank_p95_ms|
|---|---|---|---|---|---|---|
|bm25|0.6|0.16|0.6|0.6|1|3.5325|
|vector|0.8|0.2|0.8|0.8|1|0.0064|
|rrf|0.8|0.2|0.8|0.8|1|0.1643|
|rerank|0.8|0.2|0.8|0.8|1|0.1682|
|rerank+ocr|1.0|0.24|1.0|1.0|1|0.1505|

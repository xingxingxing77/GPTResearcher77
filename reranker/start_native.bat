@echo off
REM 原生重排器一键启动（plan/39 第二阶段，2026-11-23）：替代 gptr-reranker 容器。
REM 端口 8081 与容器一致，调用方零改动；模型从宿主盘快照加载，禁止联网下载。
REM 环境与模型同盘存放：E:\Hugging Face\reranker-native\.venv（torch 2.15.0+cpu /
REM transformers 4.57.6，与容器打分一致性验收通过，见
REM outputs/memory_eval_v4/frozen/work/rerank_parity_native_check.json）。
set "RERANK_MODEL_DIR=E:/Hugging Face/hub/models--BAAI--bge-reranker-v2-m3/snapshots/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
"E:\Hugging Face\reranker-native\.venv\Scripts\python.exe" -m uvicorn server:app --host 127.0.0.1 --port 8081 --workers 1 --app-dir "E:\GPT Researcher\reranker"

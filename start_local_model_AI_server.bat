@echo off
chcp 65001 > nul
title Local LLM Hub Dashboard

echo starting local LLM Hub Dashboard...
start http://127.0.0.1:8090
python D:\workdir\SynologyDrive\prog_main\python\AI_localserver\app.py

pause


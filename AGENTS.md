# Project: AI Chatbot & Document Editing Platform (DOCX first)

## Stack
Python 3.11, FastAPI, python-docx, lxml, Pydantic v2, pytest, LangGraph, LangChain, PostgreSQL (SQLAlchemy), React (Vite).

## Core rules
1. The LLM NEVER edits files. It only outputs a structured "edit plan" JSON. Our code applies it.
2. Edits are always applied to a COPY of the original file. Never modify the upload.
3. Never build a document from a blank file when a template/original exists. Edit paragraphs/runs in place so styles carry over.
4. Format-specific code lives in its own module (analyzers/, appliers/, validators/) behind a common DocumentHandler interface, so PPTX/XLSX can be added later.
5. Every function has type hints and a docstring. Use Pydantic models for all JSON schemas.
6. Handle errors explicitly (corrupt file, missing target id, bad image). No bare except. Return clear error messages.
7. Pin all dependency versions in requirements.txt.
8. Work on ONE task at a time. Do not add features I did not ask for.
9. Before finishing any task: install dependencies, run pytest, and fix failures. Show me the test output.
10. Explain in simple language what you wrote and why.

## Folder structure
backend/app/{api,agents,analyzers,appliers,validators,schemas,db,rag}/
backend/tests/
frontend/
samples/
docs/
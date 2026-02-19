
from __future__ import annotations

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)


import json
from pathlib import Path
from typing import Any, Dict, Optional
import requests

import re

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from kit_repository import KitNotFoundError, get_kit_by_id, get_kit_by_identifier
from ml_layer import age_tuned_tone, classify_stage


class SessionStartRequest(BaseModel):
    identifier: str = Field(..., description="Order ID or kit ID")


class ChatRequest(BaseModel):
    identifier: str
    message: str


app = FastAPI(title="Brand X Unified Chatbot API", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _extract_stage_names(kit: Dict[str, Any]) -> list[str]:
    return [stage["stage_name"] for stage in kit["stages"]]


def _normalize_tokens(text: str) -> Set[str]:
    return set(re.findall(r"[a-zA-Z0-9]+", text.lower()))


def _kit_context_keywords(kit: Dict[str, Any]) -> Set[str]:
    tokens: Set[str] = set()
    tokens |= _normalize_tokens(kit["kit_name"])
    for stage in kit["stages"]:
        tokens |= _normalize_tokens(stage["stage_name"])
        tokens |= _normalize_tokens(stage["technical_content"])
        tokens |= _normalize_tokens(stage["story_explanation"])
    return {token for token in tokens if len(token) > 2}


def _is_kit_context_message(message: str, kit: Dict[str, Any]) -> bool:
    msg_tokens = _normalize_tokens(message)
    if not msg_tokens:
        return False
    return bool(msg_tokens & _kit_context_keywords(kit))


@app.get("/")
def root() -> Dict[str, Any]:
    return {
        "name": "Brand X Unified Chatbot API",
        "status": "running",
        "endpoints": {
            "health": "/health",
            "docs": "/docs",
            "start_session": "/api/session/start",
            "chat": "/api/chat",
            "get_kit_by_id": "backend.kit_repository.get_kit_by_id(kit_id)",
        },
        "policy": "Responses are restricted to the learner's identified robotics kit context.",
    }


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/api/kits/{kit_id}")
def read_kit(kit_id: str) -> Dict[str, Any]:
    try:
        return get_kit_by_id(kit_id)
    except KitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/session/start")
def start_session(req: SessionStartRequest) -> Dict[str, Any]:
    kit = get_kit_by_identifier(req.identifier)
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found for provided order/kit ID")

    return {
        "kit_id": kit["kit_id"],
        "kit_name": kit["kit_name"],
        "age_group": kit["age_group"],
        "difficulty": kit["difficulty"],
        "next_questions": [
            "Do you need help with mechanical assembly?",
            "Are you working on wiring or calibration?",
            "Would you like a story-based explanation first?",
        ],
    }


@app.post("/api/chat")
def chat(req: ChatRequest) -> Dict[str, Any]:
    kit = get_kit_by_identifier(req.identifier)
    if not kit:
        raise HTTPException(status_code=404, detail="Unknown identifier")

    # Compose base prompt from kit content
    base_prompt = (
        f"You are a knowledgeable assistant. Provide detailed information about the kit below, especially its name, content, and stages. If the kit does not mention sensors or specific robotics concepts, provide general educational information about those topics.\n"
        f"If the user asks about sensors, robotics, or educational concepts and the kit details are limited, answer with helpful general information.\n"
        f"Do not roleplay as the kit.\n"
        f"Kit Name: {kit['kit_name']}\n"
        f"Kit ID: {kit['kit_id']}\n"
        f"Age Group: {kit['age_group']}\n"
        f"Difficulty: {kit['difficulty']}\n"
        f"Stages:\n" + "\n".join([
            f"- {stage.get('stage_name', stage.get('name', ''))}: {stage.get('technical_content', stage.get('content', ''))} (Story: {stage.get('story_explanation', stage.get('story_card', ''))})" for stage in kit['stages']
        ])
    )

    # Prepare Groq API call
    import os
    api_key = os.environ.get("GROQ_API_KEY")
    groq_url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "llama-3.1-8b-instant",
        "messages": [
            {"role": "system", "content": base_prompt},
            {"role": "user", "content": req.message}
        ],
        "max_tokens": 256,
        "temperature": 0.7
    }
    try:
        groq_resp = requests.post(groq_url, headers=headers, json=payload, timeout=15)
        if not groq_resp.ok:
            try:
                error_detail = groq_resp.json()
            except Exception:
                error_detail = groq_resp.text
            print(f"GROQ API ERROR DETAIL: {error_detail}")
            raise Exception(f"{groq_resp.status_code} {groq_resp.reason}: {error_detail}")
        groq_data = groq_resp.json()
        groq_message = groq_data["choices"][0]["message"]["content"]
    except Exception as e:
        groq_message = f"[Groq API error: {e}]"

    return {
        "kit": {"id": kit["kit_id"], "name": kit["kit_name"]},
        "response": groq_message
    }
